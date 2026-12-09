"""V7: per-trade funding ledger — signed, idempotent, isolated, reconciled."""
from datetime import datetime, timedelta, timezone

import pytest

from database.db_handler import DBHandler
from database.models import PaperFunding, Trade

from _instruments import lookup as instrument_lookup


@pytest.fixture()
def dbf(tmp_path):
    return DBHandler(f"sqlite:///{(tmp_path / 'fund.db').as_posix()}")


def _trade(dbf, uid, pair='BTC/USDT:USDT', side='SHORT'):
    row = dbf.log_trade({'user_id': uid, 'pair': pair, 'side': side,
                         'amount': 0.002, 'entry_price': 50000.0,
                         'stop_loss': 52000.0, 'take_profit': 46000.0,
                         'status': 'OPEN', 'is_paper': True,
                         'strategy': 'supply_demand', 'exchange': 'binance'})
    return int(row['id'])


def _settle(dbf, uid, tid, amount=-0.01017418, ms=1796572800000, **over):
    data = {'user_id': uid, 'trade_id': tid, 'strategy': 'supply_demand',
            'pair': 'BTC/USDT:USDT', 'side': 'SHORT', 'settlement_ms': ms,
            'rate': -0.0001, 'notional': 101.7418, 'amount': amount,
            'mark_source': 'venue_mark_close',
            'settlement_id': f'{tid}:{ms}'}
    data.update(over)
    return dbf.record_paper_funding(data)


def test_signed_amount_and_exchange_event_are_stored(dbf):
    uid = dbf.create_user('fund1@test.local', 'password-a1', 'F1')['user_id']
    tid = _trade(dbf, uid)
    row, applied = _settle(dbf, uid, tid, venue='binance',
                           venue_account='demo-account-1',
                           exchange_event_id='tran-abc-1')
    assert applied is True and row['amount'] == pytest.approx(-0.01017418)
    s = dbf.get_session()
    try:
        rec = s.query(PaperFunding).filter_by(trade_id=tid).one()
        assert rec.amount == pytest.approx(-0.01017418)
        assert rec.exchange_event_id == 'tran-abc-1'
        assert rec.venue_account == 'demo-account-1'
    finally:
        dbf.Session.remove()


def test_idempotent_replay_and_conflicting_evidence(dbf):
    uid = dbf.create_user('fund2@test.local', 'password-a1', 'F2')['user_id']
    tid = _trade(dbf, uid)
    first, applied = _settle(dbf, uid, tid)
    again, applied2 = _settle(dbf, uid, tid)
    assert applied is True and applied2 is False
    assert again['id'] == first['id']
    bad, applied3 = _settle(dbf, uid, tid, amount=+0.5)
    assert bad is None and applied3 is False
    s = dbf.get_session()
    try:
        assert s.query(PaperFunding).filter_by(trade_id=tid).count() == 1
    finally:
        dbf.Session.remove()


def test_cross_user_settlement_is_refused(dbf):
    u1 = dbf.create_user('fund3@test.local', 'password-a1', 'F3')['user_id']
    u2 = dbf.create_user('fund4@test.local', 'password-a1', 'F4')['user_id']
    tid = _trade(dbf, u1)
    row, applied = _settle(dbf, u2, tid)
    assert row is None and applied is False
    assert dbf.paper_funding_total(u2, 'supply_demand') == 0.0


def test_reconciliation_matches_equity_delta(dbf):
    uid = dbf.create_user('fund5@test.local', 'password-a1', 'F5')['user_id']
    tid, base = _trade_at(dbf, uid, 'BTC/USDT:USDT', 0, 16)
    _record_at(dbf, uid, tid, 'BTC/USDT:USDT', base, 8, amount=-0.25,
               rate=-0.0025)
    _record_at(dbf, uid, tid, 'BTC/USDT:USDT', base, 16, amount=+0.10,
               rate=0.001)
    rec = dbf.paper_funding_reconciliation(
        uid, 'supply_demand', since_ms=0, funding_schedules=E8, instrument_lookup=instrument_lookup)
    assert rec['rows'] == 2
    assert rec['signed_total'] == pytest.approx(-0.15)
    assert rec['reconciled'] is True
    assert rec['isolated'] is True
    assert rec['ownership_mismatches'] == 0


def test_reconcile_tool_flags_uncovered_open_position(dbf):
    from tools import funding_reconcile
    uid = dbf.create_user('fund6@test.local', 'password-a1', 'F6')['user_id']
    tid = _trade(dbf, uid)
    # Deterministic: enter 1h before the most recent 8h boundary, so exactly
    # one settlement has crossed and the next is still in the future.
    now = datetime.now(timezone.utc)
    fms = 8 * 3600 * 1000
    last_boundary = (int(now.timestamp() * 1000) // fms) * fms
    entry = datetime.fromtimestamp(last_boundary / 1000, tz=timezone.utc) \
        - timedelta(hours=1)
    s = dbf.get_session()
    try:
        t = s.query(Trade).filter_by(id=tid).one()
        t.entry_time = entry
        s.commit()
    finally:
        dbf.Session.remove()
    out = funding_reconcile.audit(
        dbf, instrument_lookup=instrument_lookup,
        interval_resolver=lambda venue, pair, at_ms: 8 * 3600 * 1000)
    assert out['ok'] is False
    assert any('first crossed settlement' in p for p in out['problems'])
    ms = int(out['open_positions_missing_first_settlement'][0]['first_settlement_ms'])
    _settle(dbf, uid, tid, ms=ms)
    # A slow test can cross the next 8h boundary; settle every reported gap.
    out2 = funding_reconcile.audit(
        dbf, instrument_lookup=instrument_lookup,
        interval_resolver=lambda venue, pair, at_ms: 8 * 3600 * 1000)
    for _ in range(4):
        gaps = out2.get('open_positions_missing_first_settlement') or []
        if out2['ok'] or not gaps:
            break
        _settle(dbf, uid, tid, ms=int(gaps[0]['first_settlement_ms']))
        out2 = funding_reconcile.audit(
            dbf, instrument_lookup=instrument_lookup,
            interval_resolver=lambda venue, pair, at_ms: 8 * 3600 * 1000)
    assert out2['ok'] is True, out2['problems']


def test_closed_trade_missing_settlement_then_delayed_record(dbf):
    uid = dbf.create_user('fund7@test.local', 'password-a1', 'F7')['user_id']
    tid = _trade(dbf, uid)
    base = datetime.now(timezone.utc)
    s = dbf.get_session()
    try:
        t = s.query(Trade).filter_by(id=tid).one()
        t.entry_time = base - timedelta(hours=20)
        t.exit_time = base - timedelta(hours=4)
        t.status = 'CLOSED'
        s.commit()
    finally:
        dbf.Session.remove()
    rec = dbf.paper_funding_reconciliation(
        uid, 'supply_demand', since_ms=0, funding_schedules=E8, instrument_lookup=instrument_lookup)
    assert rec['missing_count'] == 2             # 8h and 16h settlements
    ms = rec['missing_settlements'][0]['settlement_ms']
    _settle(dbf, uid, tid, ms=ms)
    rec2 = dbf.paper_funding_reconciliation(
        uid, 'supply_demand', since_ms=0, funding_schedules=E8, instrument_lookup=instrument_lookup)
    assert rec2['missing_count'] == 1            # delayed record accepted, one left
    _settle(dbf, uid, tid, ms=rec2['missing_settlements'][0]['settlement_ms'])
    rec3 = dbf.paper_funding_reconciliation(
        uid, 'supply_demand', since_ms=0, funding_schedules=E8, instrument_lookup=instrument_lookup)
    assert rec3['missing_count'] == 0 and rec3['reconciled']


def test_restart_recovery_is_idempotent(tmp_path):
    path = tmp_path / 'restart.db'
    db1 = DBHandler(f'sqlite:///{path}')
    uid = db1.create_user('fund8@test.local', 'password-a1', 'F8')['user_id']
    tid = _trade(db1, uid)
    _, applied = _settle(db1, uid, tid)
    assert applied
    db2 = DBHandler(f'sqlite:///{path}')          # simulated process restart
    _, applied2 = _settle(db2, uid, tid)
    assert applied2 is False
    assert db2.paper_funding_total(uid, 'supply_demand') == pytest.approx(-0.01017418)


def test_provenance_sign_and_duplicate_checks(dbf):
    uid = dbf.create_user('fund9@test.local', 'password-a1', 'F9')['user_id']
    tid = _trade(dbf, uid)
    s = dbf.get_session()
    try:
        t = s.query(Trade).filter_by(id=tid).one()
        t.venue_account = 'acct-A'
        s.commit()
    finally:
        dbf.Session.remove()
    # A01: the recording API now REFUSES a settlement that names another
    # account or venue, so the contaminated row can only arrive as legacy
    # data. Simulate that directly, then require reconciliation to flag it.
    rec_bad, applied_bad = _settle(dbf, uid, tid, venue='binance',
                                   venue_account='acct-B',
                                   exchange_event_id='evt-1')
    assert applied_bad is False and rec_bad is None
    s = dbf.get_session()
    try:
        s.add(PaperFunding(user_id=uid, trade_id=tid, strategy='supply_demand',
                           pair='BTC/USDT:USDT', side='SHORT',
                           settlement_ms=1796572800000, rate=-0.0001,
                           notional=101.7418, amount=-0.01017418,
                           mark_source='venue_mark_close', venue='binance',
                           venue_account='acct-B',
                           settlement_id=f'{tid}:1796572800000',
                           exchange_event_id='evt-1'))
        s.commit()
    finally:
        dbf.Session.remove()
    _settle(dbf, uid, tid, ms=1796601600000, venue='binance',
            venue_account='acct-A', exchange_event_id='evt-1',
            settlement_id=f'{tid}:1796601600000')
    rec = dbf.paper_funding_reconciliation(
        uid, 'supply_demand', since_ms=0, funding_schedules=E8, instrument_lookup=instrument_lookup)
    assert rec['account_mismatches'] == 1
    assert rec['duplicate_event_ids'] == 1
    assert rec['isolated'] is False


# ---- V9: exchange/instrument-specific funding schedules -------------------

def _trade_at(dbf, uid, pair, entry_h, exit_h=None, side='SHORT'):
    row = dbf.log_trade({'user_id': uid, 'pair': pair, 'side': side,
                         'amount': 0.002, 'entry_price': 50000.0,
                         'stop_loss': 52000.0, 'take_profit': 46000.0,
                         'status': 'OPEN', 'is_paper': True,
                         'strategy': 'supply_demand', 'exchange': 'binance'})
    tid = int(row['id'])
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    s = dbf.get_session()
    try:
        t = s.query(Trade).filter_by(id=tid).one()
        t.entry_time = base + timedelta(hours=entry_h)
        if exit_h is not None:
            t.exit_time = base + timedelta(hours=exit_h)
            t.status = 'CLOSED'
        s.commit()
    finally:
        dbf.Session.remove()
    return tid, base


def _record_at(dbf, uid, tid, pair, base, hours, amount=0.01, interval_h=8,
               event=None, rate=0.0001, notional=100.0):
    ms = int((base + timedelta(hours=hours)).timestamp() * 1000)
    return dbf.record_paper_funding({
        'user_id': uid, 'trade_id': tid, 'strategy': 'supply_demand',
        'pair': pair, 'side': 'SHORT', 'settlement_ms': ms,
        'rate': rate, 'notional': notional, 'amount': amount,
        'venue': 'binance', 'exchange_event_id': event or f'e{tid}-{hours}',
        'settlement_id': f'{tid}:{ms}'})


def _evidence(mapping):
    from core.funding_schedule import FundingScheduleStore
    return FundingScheduleStore.from_mapping(mapping)


H8 = [[(0, 8 * 3600 * 1000)]]
E8 = {'BTC/USDT:USDT': 8 * 3600 * 1000, 'SOL/USDT:USDT': 8 * 3600 * 1000}


def test_four_hour_schedule_is_not_judged_on_the_8h_grid(dbf):
    uid = dbf.create_user('v9a@test.local', 'password-a1', 'V9A')['user_id']
    tid, base = _trade_at(dbf, uid, 'BTC/USDT:USDT', 0, 16)
    for h in (4, 8, 12, 16):
        _record_at(dbf, uid, tid, 'BTC/USDT:USDT', base, h)
    rec = dbf.paper_funding_reconciliation(
        uid, 'supply_demand', since_ms=0,
        funding_schedules={'BTC/USDT:USDT': 4 * 3600 * 1000}, instrument_lookup=instrument_lookup)
    assert rec['missing_count'] == 0, rec['missing_settlements']
    assert rec['unexpected_settlements'] == []
    assert rec['schedule'][0]['interval_h'] == 4.0


def test_one_hour_schedule_and_interval_change(dbf):
    uid = dbf.create_user('v9b@test.local', 'password-a1', 'V9B')['user_id']
    tid, base = _trade_at(dbf, uid, 'ETH/USDT:USDT', 0, 12)
    for h in (1, 2, 3, 4):
        _record_at(dbf, uid, tid, 'ETH/USDT:USDT', base, h)
    for h in (8, 12):
        _record_at(dbf, uid, tid, 'ETH/USDT:USDT', base, h)
    change = int((base + timedelta(hours=4)).timestamp() * 1000)
    rec = dbf.paper_funding_reconciliation(
        uid, 'supply_demand', since_ms=0,
        funding_schedules=_evidence({'ETH/USDT:USDT': [
            (0, 3600 * 1000), (change, 4 * 3600 * 1000)]}), instrument_lookup=instrument_lookup)
    assert rec['missing_count'] == 0, rec['missing_settlements']
    assert rec['schedule'][0]['interval_h'] == 1.0


def test_spot_instrument_is_excluded_from_funding(dbf):
    uid = dbf.create_user('v9c@test.local', 'password-a1', 'V9C')['user_id']
    tid, base = _trade_at(dbf, uid, 'PAXG/USDT', 0, 40)
    rec = dbf.paper_funding_reconciliation(
        uid, 'supply_demand', since_ms=0,
        instrument_lookup=instrument_lookup)
    assert rec['missing_count'] == 0
    assert rec['funding_instruments'] == []
    assert rec['schedule'][0]['instrument'] == 'spot'


def test_non_aligned_since_ms_does_not_create_a_phantom_gap(dbf):
    uid = dbf.create_user('v9d@test.local', 'password-a1', 'V9D')['user_id']
    tid, base = _trade_at(dbf, uid, 'BTC/USDT:USDT', 0, 16)
    for h in (8, 16):
        _record_at(dbf, uid, tid, 'BTC/USDT:USDT', base, h)
    since = int((base + timedelta(hours=7, minutes=17)).timestamp() * 1000)
    rec = dbf.paper_funding_reconciliation(
        uid, 'supply_demand', since_ms=since, funding_schedules=E8, instrument_lookup=instrument_lookup)
    assert rec['missing_count'] == 0, rec['missing_settlements']


def test_delayed_and_unexpected_are_reported(dbf):
    uid = dbf.create_user('v9e@test.local', 'password-a1', 'V9E')['user_id']
    tid, base = _trade_at(dbf, uid, 'BTC/USDT:USDT', 0, 16)
    for h in (8, 16):
        _record_at(dbf, uid, tid, 'BTC/USDT:USDT', base, h)
    # a row on the wrong grid (03:00) is unexpected
    _record_at(dbf, uid, tid, 'BTC/USDT:USDT', base, 3, event='wrong-grid')
    rec = dbf.paper_funding_reconciliation(
        uid, 'supply_demand', since_ms=0, funding_schedules=E8, instrument_lookup=instrument_lookup)
    assert rec['unexpected_settlements'], rec
    # a delayed settlement is accepted and flagged, not treated as missing
    tid2, _ = _trade_at(dbf, uid, 'SOL/USDT:USDT', 20, 28)
    _record_at(dbf, uid, tid2, 'SOL/USDT:USDT', base, 24)
    rec2 = dbf.paper_funding_reconciliation(
        uid, 'supply_demand', since_ms=0, funding_schedules=E8, instrument_lookup=instrument_lookup)
    assert rec2['delayed_settlements'], rec2


def test_foreign_trade_reference_is_detected(dbf):
    u1 = dbf.create_user('foreign1@test.local', 'password-a1', 'FA')['user_id']
    u2 = dbf.create_user('foreign2@test.local', 'password-a1', 'FB')['user_id']
    tid2, base = _trade_at(dbf, u2, 'BTC/USDT:USDT', 0, 8)
    # bypass the API guard: simulate contaminated data written elsewhere
    from database.models import PaperFunding
    s = dbf.get_session()
    try:
        s.add(PaperFunding(user_id=u1, trade_id=tid2, strategy='supply_demand',
                           pair='BTC/USDT:USDT', side='SHORT',
                           settlement_ms=int(base.timestamp() * 1000),
                           rate=0.0001, notional=100.0, amount=0.01,
                           settlement_id=f'foreign-{tid2}',
                           venue='binance', venue_account='x',
                           exchange_event_id='foreign-evt'))
        s.commit()
    finally:
        dbf.Session.remove()
    rec = dbf.paper_funding_reconciliation(
        u1, 'supply_demand', since_ms=0, funding_schedules=E8, instrument_lookup=instrument_lookup)
    assert rec['ownership_mismatches'] == 1
    assert rec['isolated'] is False and rec['ok'] is False


def test_orphan_row_and_conflicting_event_ids_fail(dbf):
    uid = dbf.create_user('orphan@test.local', 'password-a1', 'OR')['user_id']
    tid, base = _trade_at(dbf, uid, 'BTC/USDT:USDT', 0, 16)
    from database.models import PaperFunding
    s = dbf.get_session()
    try:
        s.add(PaperFunding(user_id=uid, trade_id=999999,
                           strategy='supply_demand', pair='BTC/USDT:USDT',
                           side='SHORT', settlement_ms=1796572800000,
                           rate=0.0001, notional=100.0, amount=0.01,
                           settlement_id='orphan-1', venue='binance',
                           exchange_event_id='evt-dup'))
        s.add(PaperFunding(user_id=uid, trade_id=tid,
                           strategy='supply_demand', pair='BTC/USDT:USDT',
                           side='SHORT', settlement_ms=1796601600000,
                           rate=0.0001, notional=100.0, amount=0.01,
                           settlement_id='dup-2', venue='binance',
                           exchange_event_id='evt-dup'))
        s.commit()
    finally:
        dbf.Session.remove()
    rec = dbf.paper_funding_reconciliation(
        uid, 'supply_demand', since_ms=0, funding_schedules=E8, instrument_lookup=instrument_lookup)
    assert rec['orphan_rows']
    assert rec['duplicate_event_ids'] == 1
    assert rec['conflicting_event_ids']
    assert rec['ok'] is False


def test_spot_funding_row_is_unexpected(dbf):
    uid = dbf.create_user('spotf@test.local', 'password-a1', 'SF')['user_id']
    tid, base = _trade_at(dbf, uid, 'PAXG/USDT', 0, 16)
    _record_at(dbf, uid, tid, 'PAXG/USDT', base, 8)
    rec = dbf.paper_funding_reconciliation(
        uid, 'supply_demand', since_ms=0, funding_schedules=E8, instrument_lookup=instrument_lookup)
    assert rec['unexpected_settlements']
    assert rec['ok'] is False


def test_concurrent_settlement_write_applies_once(tmp_path):
    import threading
    path = tmp_path / 'conc.db'
    db1 = DBHandler(f'sqlite:///{path}')
    uid = db1.create_user('conc@test.local', 'password-a1', 'CC')['user_id']
    tid, base = _trade_at(db1, uid, 'BTC/USDT:USDT', 0, 8)
    results = []
    barrier = threading.Barrier(2)

    def worker():
        db = DBHandler(f'sqlite:///{path}')
        barrier.wait(timeout=5)
        try:
            results.append(_settle(db, uid, tid, ms=int(base.timestamp() * 1000))[1])
        except Exception:
            results.append(False)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == [False, True]
    s = db1.get_session()
    try:
        from database.models import PaperFunding
        assert s.query(PaperFunding).count() == 1
    finally:
        db1.Session.remove()


# ---- V10: authoritative schedules only; missing != schedule change --------

def test_missing_settlement_never_becomes_an_interval_change(dbf):
    uid = dbf.create_user('v10a@test.local', 'password-a1', 'XA')['user_id']
    tid, base = _trade_at(dbf, uid, 'BTC/USDT:USDT', 0, 24)
    _record_at(dbf, uid, tid, 'BTC/USDT:USDT', base, 8)
    _record_at(dbf, uid, tid, 'BTC/USDT:USDT', base, 24)   # 16h is missing
    rec = dbf.paper_funding_reconciliation(
        uid, 'supply_demand', since_ms=0, funding_schedules=E8, instrument_lookup=instrument_lookup)
    assert rec['schedule'][0]['interval_h'] == 8.0
    assert rec['missing_count'] == 1
    assert rec['missing_settlements'][0]['settlement_ms'] == int(
        (base + timedelta(hours=16)).timestamp() * 1000)
    assert rec['unexpected_settlements'] == []


def test_ledger_rows_never_establish_the_schedule(dbf):
    uid = dbf.create_user('v10b@test.local', 'password-a1', 'XB')['user_id']
    tid, base = _trade_at(dbf, uid, 'BTC/USDT:USDT', 0, 8)
    _record_at(dbf, uid, tid, 'BTC/USDT:USDT', base, 4)    # off-grid row
    rec = dbf.paper_funding_reconciliation(
        uid, 'supply_demand', since_ms=0, funding_schedules=E8, instrument_lookup=instrument_lookup)
    assert rec['schedule'][0]['interval_h'] == 8.0
    assert rec['unexpected_settlements']


def test_pair_without_evidence_is_unresolved_not_pass(dbf):
    uid = dbf.create_user('v10c@test.local', 'password-a1', 'XC')['user_id']
    tid, base = _trade_at(dbf, uid, 'NOPE/USDT:USDT', 0, 8)
    _record_at(dbf, uid, tid, 'NOPE/USDT:USDT', base, 8)
    rec = dbf.paper_funding_reconciliation(
        uid, 'supply_demand', since_ms=0, funding_schedules=E8, instrument_lookup=instrument_lookup)
    assert rec['coverage'] == 'unresolved'
    assert rec['unresolved'][0]['pair'] == 'NOPE/USDT:USDT'
    assert rec['ok'] is False and rec['reconciled'] is False
    assert rec['missing_count'] == 0          # no grid to judge against


def test_authoritative_change_point_is_honoured(dbf):
    uid = dbf.create_user('v10d@test.local', 'password-a1', 'XD')['user_id']
    tid, base = _trade_at(dbf, uid, 'ETH/USDT:USDT', 0, 16)
    change = int((base + timedelta(hours=8)).timestamp() * 1000)
    sched = _evidence({'ETH/USDT:USDT': [(0, 8 * 3600 * 1000),
                                         (change, 4 * 3600 * 1000)]})
    for h in (8, 12, 16):
        _record_at(dbf, uid, tid, 'ETH/USDT:USDT', base, h)
    rec = dbf.paper_funding_reconciliation(
        uid, 'supply_demand', since_ms=0, funding_schedules=sched, instrument_lookup=instrument_lookup)
    assert rec['missing_count'] == 0, rec['missing_settlements']
    assert rec['unexpected_settlements'] == []
    assert rec['schedule'][0]['interval_h'] == 8.0


def test_shipped_evidence_has_venue_provenance():
    from core.funding_schedule import get_default_store, pair_symbol
    store = get_default_store()
    ev = store.resolve('binance-usdm', 'BTC/USDT:USDT', 1796601600000)
    assert ev and ev['interval_ms'] == 8 * 3600 * 1000
    assert 'fundingRate' in ev['source']
    assert pair_symbol('BTC/USDT:USDT') == 'BTCUSDT'


def test_interval_inference_requires_consistent_venue_samples():
    from core.funding_schedule import infer_interval_ms
    eight = [0, 28800000, 57600000, 86400000]
    assert infer_interval_ms(eight)[0] == 28800000
    jittered = [0, 28799993, 57600000, 86399994]
    assert infer_interval_ms(jittered)[0] == 28800000
    assert infer_interval_ms([0, 3600000, 7200000, 40000000])[0] is None
    assert infer_interval_ms([0, 3600000])[0] is None
