"""V7: per-trade funding ledger — signed, idempotent, isolated, reconciled."""
from datetime import datetime, timedelta, timezone

import pytest

from database.db_handler import DBHandler
from database.models import PaperFunding, Trade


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
    tid = _trade(dbf, uid)
    _settle(dbf, uid, tid, amount=-0.25)
    _settle(dbf, uid, tid, amount=+0.10, ms=1796601600000,
            settlement_id=f'{tid}:1796601600000')
    rec = dbf.paper_funding_reconciliation(uid, 'supply_demand')
    assert rec['rows'] == 2
    assert rec['signed_total'] == pytest.approx(-0.15)
    assert rec['reconciled'] is True
    assert rec['isolated'] is True
    assert rec['ownership_mismatches'] == 0


def test_reconcile_tool_flags_uncovered_open_position(dbf):
    from tools import funding_reconcile
    uid = dbf.create_user('fund6@test.local', 'password-a1', 'F6')['user_id']
    tid = _trade(dbf, uid)
    # backdate the entry so one 8h settlement has already been crossed
    s = dbf.get_session()
    try:
        t = s.query(Trade).filter_by(id=tid).one()
        t.entry_time = datetime.now(timezone.utc) - timedelta(hours=9)
        s.commit()
    finally:
        dbf.Session.remove()
    out = funding_reconcile.audit(dbf)
    assert out['ok'] is False
    assert any('first crossed settlement' in p for p in out['problems'])
    ms = int(out['open_positions_missing_first_settlement'][0]['first_settlement_ms'])
    _settle(dbf, uid, tid, ms=ms)
    out2 = funding_reconcile.audit(dbf)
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
    rec = dbf.paper_funding_reconciliation(uid, 'supply_demand', since_ms=0)
    assert rec['missing_count'] == 2             # 8h and 16h settlements
    ms = rec['missing_settlements'][0]['settlement_ms']
    _settle(dbf, uid, tid, ms=ms)
    rec2 = dbf.paper_funding_reconciliation(uid, 'supply_demand', since_ms=0)
    assert rec2['missing_count'] == 1            # delayed record accepted, one left
    _settle(dbf, uid, tid, ms=rec2['missing_settlements'][0]['settlement_ms'])
    rec3 = dbf.paper_funding_reconciliation(uid, 'supply_demand', since_ms=0)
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
    _settle(dbf, uid, tid, venue='binance', venue_account='acct-B',
            exchange_event_id='evt-1')
    _settle(dbf, uid, tid, ms=1796601600000, venue='binance',
            venue_account='acct-A', exchange_event_id='evt-1',
            settlement_id=f'{tid}:1796601600000')
    rec = dbf.paper_funding_reconciliation(uid, 'supply_demand', since_ms=0)
    assert rec['account_mismatches'] == 1
    assert rec['duplicate_event_ids'] == 1
    assert rec['isolated'] is False
