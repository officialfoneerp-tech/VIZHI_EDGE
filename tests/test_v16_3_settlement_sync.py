"""V16.3 — funding settlement synchronization at 4-hour boundaries.

The V16.2 window recorded six `funding_financial` failures at exactly the
4-hour boundary samples. Measured live evidence: each XAU settlement was booked
30.4–31.4 s after the nominal boundary, while the monitor sampled 15.7–17.7 s
after it. The settlement was not overdue; it was **pending**.

These tests pin the corrected contract:

* a boundary younger than the explicit settlement deadline is `pending`, not
  `missing`, and is reported with its age and remaining time;
* a missing/overdue settlement after the deadline still fails;
* the verifier waits, bounded, for pending settlements and records the initial
  observation and every retry (`settled_after_s`);
* an exhausted wait budget never passes;
* zero-rate and non-zero settlements, duplicate events and concurrent customer
  books behave correctly on both Binance and Gate.io;
* all reads use one snapshot, so a booking cannot be half-visible.
"""
import json
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest

from database.db_handler import DBHandler
from database.models import Trade
from tools import staging_verify as sv

H = 3600 * 1000
T0 = int(datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp() * 1000)
BOUNDARY = T0 + 4 * H


class FakeService:
    """Authoritative 4-hour schedule, no network."""

    def __init__(self, interval_ms=4 * H, source='fake venue settlement history'):
        self.interval_ms = interval_ms
        self.source = source
        self.calls = 0

    def resolve(self, venue, pair, at_ms):
        self.calls += 1
        return {'interval_ms': self.interval_ms, 'from_ms': 0,
                'source': self.source}

    def coverage(self, venue, pair, at_ms=None):
        return {'ok': True, 'status': 'fresh', 'age_s': 1.0,
                'interval_h': self.interval_ms / H, 'source': self.source}


def _lookup(exchange, pair):
    return {'kind': 'swap', 'settle': 'USDT', 'symbol': pair, 'id': pair,
            'listed_ms': None}


@pytest.fixture()
def dbf(tmp_path):
    return DBHandler(f"sqlite:///{(tmp_path / 'v163.db').as_posix()}")


def _user(dbf, tag='v163'):
    r = dbf.create_user(f'{tag}-{threading.get_ident()}@test.local',
                        'password-a1', 'V163')
    assert r['ok'], r
    return r['user_id']


def _trade(dbf, uid, *, exchange='binance', pair='XAU/USDT', side='SHORT',
           amount=1.0, entry=T0, strategy='gold_oil', close_at=None):
    row = dbf.log_trade({'user_id': uid, 'pair': pair, 'side': side,
                         'entry_price': 100.0, 'amount': amount,
                         'stop_loss': 90.0, 'take_profit': 120.0,
                         'strategy': strategy, 'is_paper': True,
                         'status': 'CLOSED' if close_at else 'OPEN',
                         'exchange': exchange})
    tid = int(row['id'])
    session = dbf.get_session()
    try:
        t = session.query(Trade).filter_by(id=tid).one()
        t.entry_time = datetime.fromtimestamp(entry / 1000, tz=timezone.utc)
        if close_at:
            t.exit_time = datetime.fromtimestamp(close_at / 1000,
                                                 tz=timezone.utc)
            t.status = 'CLOSED'
        else:
            t.status = 'OPEN'
        session.commit()
    finally:
        session.close()
    dbf.Session.remove()
    return tid


def _book(dbf, uid, tid, *, exchange='binance', pair='XAU/USDT',
          settlement_ms=BOUNDARY, rate=0.0, mark=100.0, amount=1.0,
          side='SHORT', event_suffix=''):
    if side == 'SHORT':
        signed = rate * amount * mark
    else:
        signed = -rate * amount * mark
    venue = 'gate-usdt' if exchange == 'gate' else 'binance-usdm'
    return dbf.record_paper_funding({
        'user_id': uid, 'trade_id': tid, 'strategy': 'gold_oil',
        'pair': pair, 'side': side, 'settlement_ms': settlement_ms,
        'rate': rate, 'notional': amount * mark, 'amount': signed,
        'mark_source': 'venue_mark', 'venue': venue,
        'exchange_event_id': f'{pair}:{settlement_ms}{event_suffix}',
        'settlement_id': f'{tid}:{settlement_ms}{event_suffix}',
    })


def _reconcile(dbf, uid, now_ms, deadline_s=120, exchange='binance'):
    return dbf.paper_funding_reconciliation(
        uid, 'gold_oil', since_ms=0, instrument_lookup=_lookup,
        funding_service=FakeService(), settlement_deadline_s=deadline_s,
        now_ms=now_ms)


class TestBoundaryReproduction:
    def test_audited_behaviour_without_a_deadline_calls_it_missing(self, dbf):
        """Reproduce the V16.2 failure: at +16 s the boundary was 'missing'."""
        uid = _user(dbf)
        _trade(dbf, uid)
        rec = _reconcile(dbf, uid, BOUNDARY + 16_000, deadline_s=0)
        assert rec['missing_count'] == 1
        assert rec['pending_count'] == 0
        assert rec['ok'] is False

    def test_just_passed_boundary_is_pending_not_missing(self, dbf):
        uid = _user(dbf)
        _trade(dbf, uid)
        rec = _reconcile(dbf, uid, BOUNDARY + 16_000, deadline_s=120)
        assert rec['pending_count'] == 1
        assert rec['missing_count'] == 0
        assert rec['pending_settlements'][0]['settlement_ms'] == BOUNDARY
        assert rec['pending_settlements'][0]['age_s'] == 16.0
        assert rec['pending_settlements'][0]['remaining_s'] == 104.0
        assert rec['ok'] is True and rec['reconciled'] is True

    def test_boundary_after_the_deadline_is_missing(self, dbf):
        uid = _user(dbf)
        _trade(dbf, uid)
        rec = _reconcile(dbf, uid, BOUNDARY + 121_000, deadline_s=120)
        assert rec['pending_count'] == 0
        assert rec['missing_count'] == 1
        assert rec['ok'] is False and rec['reconciled'] is False

    def test_exactly_at_the_deadline_is_missing(self, dbf):
        uid = _user(dbf)
        _trade(dbf, uid)
        rec = _reconcile(dbf, uid, BOUNDARY + 120_000, deadline_s=120)
        assert rec['missing_count'] == 1 and rec['pending_count'] == 0

    def test_booked_boundary_reconciles_immediately(self, dbf):
        uid = _user(dbf)
        tid = _trade(dbf, uid)
        _book(dbf, uid, tid, settlement_ms=BOUNDARY)
        rec = _reconcile(dbf, uid, BOUNDARY + 16_000)
        assert rec['pending_count'] == 0 and rec['missing_count'] == 0
        assert rec['reconciled'] is True and rec['ok'] is True
        assert rec['last_settlement_ms'] == BOUNDARY
        assert rec['next_boundary_ms'] == BOUNDARY + 4 * H


class TestSettlementValues:
    def test_zero_rate_settlement_is_booked_and_reconciled(self, dbf):
        uid = _user(dbf)
        tid = _trade(dbf, uid)
        _book(dbf, uid, tid, rate=0.0, mark=33.03)
        rec = _reconcile(dbf, uid, BOUNDARY + 31_000)
        assert rec['reconciled'] is True
        assert rec['signed_total'] == 0.0
        assert rec['missing_count'] == 0

    def test_non_zero_rate_short_receives(self, dbf):
        uid = _user(dbf)
        tid = _trade(dbf, uid, side='SHORT')
        _book(dbf, uid, tid, rate=0.0001, mark=100.0, side='SHORT')
        rec = _reconcile(dbf, uid, BOUNDARY + 31_000)
        assert rec['reconciled'] is True
        assert rec['signed_total'] == pytest.approx(0.01)

    def test_non_zero_rate_long_pays(self, dbf):
        uid = _user(dbf)
        tid = _trade(dbf, uid, side='LONG')
        _book(dbf, uid, tid, rate=0.0001, mark=100.0, side='LONG')
        rec = _reconcile(dbf, uid, BOUNDARY + 31_000)
        assert rec['reconciled'] is True
        assert rec['signed_total'] == pytest.approx(-0.01)

    def test_duplicate_event_for_one_trade_is_detected(self, dbf):
        uid = _user(dbf)
        tid = _trade(dbf, uid)
        _book(dbf, uid, tid)
        # A replayed historical row for the same trade and venue event, with a
        # different internal id (the writer itself only allows the canonical
        # id, so this reproduces a contaminated import).
        con = dbf.engine.raw_connection()
        try:
            con.execute(
                'INSERT INTO paper_funding (user_id, trade_id, strategy, pair,'
                ' side, settlement_ms, rate, notional, amount, mark_source,'
                ' settlement_id, venue, exchange_event_id, created_at)'
                ' VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (uid, tid, 'gold_oil', 'XAU/USDT', 'SHORT', BOUNDARY, 0.0,
                 100.0, 0.0, 'venue_mark', f'{tid}:{BOUNDARY}:replay',
                 'binance-usdm', f'XAU/USDT:{BOUNDARY}',
                 datetime.now(timezone.utc)))
            con.commit()
        finally:
            con.close()
        rec = _reconcile(dbf, uid, BOUNDARY + 31_000)
        assert rec['duplicate_event_ids'] >= 1
        assert rec['ok'] is False

    def test_concurrent_customer_books_share_one_event(self, dbf):
        uid1 = _user(dbf, 'a')
        uid2 = _user(dbf, 'b')
        t1 = _trade(dbf, uid1, strategy='gold_oil')
        t2 = _trade(dbf, uid2, strategy='gold_oil')
        _book(dbf, uid1, t1)
        _book(dbf, uid2, t2)
        for uid, tid in ((uid1, t1), (uid2, t2)):
            rec = _reconcile(dbf, uid, BOUNDARY + 31_000)
            assert rec['reconciled'] is True
            assert rec['duplicate_event_ids'] == 0
            assert rec['missing_count'] == 0


class TestVenueIndependence:
    @pytest.mark.parametrize('exchange,venue', [
        ('binance', 'binance-usdm'), ('gate', 'gate-usdt')])
    def test_pending_and_booked_on_each_venue(self, dbf, exchange, venue):
        uid = _user(dbf)
        tid = _trade(dbf, uid, exchange=exchange, pair='BTC/USDT')
        rec = _reconcile(dbf, uid, BOUNDARY + 16_000, exchange=exchange)
        assert rec['pending_count'] == 1
        _book(dbf, uid, tid, exchange=exchange, pair='BTC/USDT', rate=0.0002)
        rec = _reconcile(dbf, uid, BOUNDARY + 31_000, exchange=exchange)
        assert rec['reconciled'] is True
        assert rec['signed_total'] == pytest.approx(0.02)

    def test_venue_is_never_borrowed(self, dbf):
        """A Gate trade must not reconcile against a Binance booking."""
        uid = _user(dbf)
        tid = _trade(dbf, uid, exchange='gate', pair='BTC/USDT')
        # The writer refuses a cross-venue booking outright.
        row, applied = _book(dbf, uid, tid, exchange='binance',
                             pair='BTC/USDT', rate=0.0002)
        assert row is None and applied is False
        # A contaminated historical row is reported and does NOT satisfy the
        # Gate obligation.
        con = dbf.engine.raw_connection()
        try:
            con.execute(
                'INSERT INTO paper_funding (user_id, trade_id, strategy, pair,'
                ' side, settlement_ms, rate, notional, amount, mark_source,'
                ' settlement_id, venue, exchange_event_id, created_at)'
                ' VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (uid, tid, 'gold_oil', 'BTC/USDT', 'SHORT', BOUNDARY,
                 0.0002, 100.0, 0.02, 'venue_mark', f'{tid}:{BOUNDARY}',
                 'binance-usdm', f'BTC/USDT:{BOUNDARY}',
                 datetime.now(timezone.utc)))
            con.commit()
        finally:
            con.close()
        rec = _reconcile(dbf, uid, BOUNDARY + 121_000, exchange='gate')
        assert rec['venue_mismatches']
        assert rec['missing_count'] == 1
        assert rec['ok'] is False


class TestSynchronizedVerifier:
    def _pending_setup(self, dbf):
        uid = _user(dbf)
        tid = _trade(dbf, uid)
        return uid, tid

    def test_waits_for_a_booking_and_records_the_retry_trail(self, dbf):
        uid, tid = self._pending_setup(dbf)

        def book_later():
            time.sleep(0.6)
            _book(dbf, uid, tid, settlement_ms=BOUNDARY)

        thread = threading.Thread(target=book_later)
        thread.start()
        started = time.monotonic()
        rec = sv._reconcile_with_pending(
            dbf, uid, 'gold_oil', _lookup, FakeService(),
            deadline_s=5.0, retry_s=0.1,
            wait_until=time.monotonic() + 5.0, now_ms=BOUNDARY + 2_000)
        thread.join()
        assert rec['initial_pending'] == 1
        assert rec['pending_count'] == 0
        assert rec['pending_unresolved'] is False
        assert rec['ok'] is True and rec['reconciled'] is True
        assert rec['settled_after_s'] >= 0.5
        assert len(rec['settle_attempts']) >= 2
        assert rec['settle_attempts'][0]['pending'] == 1
        assert rec['settle_attempts'][-1]['pending'] == 0
        assert time.monotonic() - started < 3.0

    def test_exhausted_wait_budget_fails_closed(self, dbf):
        uid, _tid = self._pending_setup(dbf)
        rec = sv._reconcile_with_pending(
            dbf, uid, 'gold_oil', _lookup, FakeService(),
            deadline_s=120.0, retry_s=0.1,
            wait_until=time.monotonic() + 0.35, now_ms=BOUNDARY + 16_000)
        assert rec['initial_pending'] == 1
        assert rec['pending_count'] == 1
        assert rec['pending_unresolved'] is True
        assert rec['ok'] is False and rec['reconciled'] is False
        assert 'budget' in rec['pending_reason']

    def test_deadline_shorter_than_age_is_missing_not_pending(self, dbf):
        uid, _tid = self._pending_setup(dbf)
        rec = sv._reconcile_with_pending(
            dbf, uid, 'gold_oil', _lookup, FakeService(),
            deadline_s=2.0, retry_s=0.1,
            wait_until=time.monotonic() + 2.0, now_ms=BOUNDARY + 16_000)
        assert rec['missing_count'] == 1
        assert rec['pending_count'] == 0
        assert rec['ok'] is False


class TestSnapshotConsistency:
    def test_one_transaction_sees_one_snapshot(self, tmp_path):
        path = tmp_path / 'snap.db'
        db = DBHandler(f'sqlite:///{path.as_posix()}')
        uid = db.create_user('snap@test.local', 'password-a1', 'S')['user_id']
        tid = _trade(db, uid)
        db.Session.remove()

        writer = DBHandler(f'sqlite:///{path.as_posix()}')
        reader = sqlite3.connect(str(path), isolation_level=None)
        reader.execute('PRAGMA journal_mode=WAL')
        reader.execute('BEGIN')
        before = reader.execute(
            'SELECT COUNT(*) FROM paper_funding').fetchone()[0]
        _book(writer, uid, tid, settlement_ms=BOUNDARY)
        writer.Session.remove()
        during = reader.execute(
            'SELECT COUNT(*) FROM paper_funding').fetchone()[0]
        reader.execute('ROLLBACK')
        after = reader.execute(
            'SELECT COUNT(*) FROM paper_funding').fetchone()[0]
        reader.close()
        assert before == 0 and during == 0 and after == 1


class TestMonitorQualityAndTiming:
    def _sample(self, monkeypatch, books):
        from tools import stability_monitor as mon

        def fake_verify(db, dashboard=None, since=None,
                        require_log_evidence=False, funding_kwargs=None):
            return {'ok': True, 'critical': [], 'checks': {
                'heartbeat': {'age_s': 1, 'ok': True},
                'services': {'x': True}, 'writers': [],
                'paper_only': {'ok': True},
                'customer_heartbeat': {'ok': True},
                'strategy_evaluations': {'ok': True},
                'funding_ledger': {'ok': True},
                'funding_coverage': {'ok': True},
                'funding_evidence': {'ok': True},
                'funding_observability': {'ok': True, 'books': {}},
                'funding_financial': {'ok': True, 'books': books},
                'position_recovery': {'ok': True},
                'account_isolation': {'ok': True},
                'fees': {'ok': True},
                'dashboard': {'ok': True},
            }}
        monkeypatch.setattr(mon.sv, 'verify', fake_verify)
        monkeypatch.setattr(mon, 'process_stats', lambda n: {})
        monkeypatch.setattr(mon, 'disk_usage', lambda: {})
        monkeypatch.setattr(mon, 'db_files', lambda db: {})
        monkeypatch.setattr(mon, 'service_identities', lambda: {})
        monkeypatch.setattr(mon, 'collector_state',
                            lambda: {'pids': [], 'running': True})
        return mon.sample('unused.db', None, 'since')

    def test_exact_quality_record_is_not_mislabelled(self, monkeypatch):
        sample = self._sample(monkeypatch, {
            '1/adaptive': {'ok': True, 'coverage': 'complete',
                           'reconciled': True, 'pending_count': 0,
                           'mark_quality': {'quality': 'exact',
                                            'exact_rows': 21,
                                            'estimated_rows': 0}}})
        assert sample['financial']['mark_quality'] == {'1/adaptive': 'exact'}
        assert sample['financial']['mark_quality_not_exact'] == []

    def test_estimated_quality_record_is_named(self, monkeypatch):
        sample = self._sample(monkeypatch, {
            '1/adaptive': {'ok': True,
                           'mark_quality': {'quality': 'estimated',
                                            'exact_rows': 0,
                                            'estimated_rows': 3}}})
        assert sample['financial']['mark_quality'] == {
            '1/adaptive': 'estimated'}
        assert sample['financial']['mark_quality_not_exact'] == ['1/adaptive']

    def test_per_book_settlement_timing_is_captured(self, monkeypatch):
        sample = self._sample(monkeypatch, {
            '1/adaptive': {
                'ok': True, 'coverage': 'complete', 'reconciled': True,
                'pending_count': 0, 'pending_initial': 2,
                'settled_after_s': 15.2, 'settle_attempts': [1, 2, 3, 4],
                'last_settlement_ms': BOUNDARY,
                'next_boundary_ms': BOUNDARY + 4 * H,
                'settlement_deadline_s': 120.0,
                'pending': [{'pair': 'XAU/USDT',
                             'settlement_ms': BOUNDARY}],
                'mark_quality': {'quality': 'exact'}}})
        book = sample['financial']['books']['1/adaptive']
        assert book['pending_initial'] == 2
        assert book['settled_after_s'] == 15.2
        assert book['settle_attempts'] == 4
        assert book['last_settlement_ms'] == BOUNDARY
        assert book['next_boundary_ms'] == BOUNDARY + 4 * H
        assert book['pending'][0]['settlement_ms'] == BOUNDARY
