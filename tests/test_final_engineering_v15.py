"""V15 final-engineering regressions (F01–F08).

Each test pins a defect confirmed in the final audit phase of
`release/v14-financial-integrity`. They are written against observable
behaviour, not implementation details.

Fixtures are offline by contract: every venue call is injected.
"""
import json
import time
from datetime import datetime, timezone

import pytest

from core import funding_schedule as fs
from core import funding_summary as fsum
from core.funding_worker import FundingWorker
from core.paper_funding import settle_book
from core.funding_provider import Settlement
from database.models import Trade
from database.db_handler import DBHandler

from tests.test_chatgpt_audit_v14 import (FakeProvider, H, NOW, T0, _lookup,
                                          _service, _trade, _user)


@pytest.fixture()
def dbf(tmp_path):
    return DBHandler(f"sqlite:///{(tmp_path / 'final15.db').as_posix()}")


# ---------------------------------------------------------------- F01 ----
class TestF01FundingWorkerConcurrency:
    def test_a_slow_book_does_not_block_a_fast_book(self):
        started, finished = {}, {}

        def settle(uid, strategy):
            started[strategy] = time.monotonic()
            if strategy == 'slow':
                time.sleep(0.4)
            finished[strategy] = time.monotonic()
            return {'ok': True, 'coverage': 'complete', 'booked': 1}

        worker = FundingWorker(db=None, settle=settle, max_workers=2)
        worker.start()
        try:
            worker.enqueue(1, 'slow')
            worker.enqueue(2, 'fast')
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline and 'fast' not in finished:
                time.sleep(0.01)
            assert 'fast' in finished, worker.status()
            # The fast book must complete while the slow call is still in
            # flight, not after it (the old single-thread worker serialised
            # every customer behind one venue call).
            assert finished['fast'] < started['slow'] + 0.2, (
                started, finished, worker.status())
        finally:
            worker.stop()

    def test_concurrency_is_bounded(self):
        worker = FundingWorker(db=None)
        assert worker.status()['max_workers'] == 3


# ---------------------------------------------------------------- F02 ----
class TestF02VenueBreakerIsEnforced:
    def test_a_blocked_venue_is_not_queried(self, dbf):
        uid = _user(dbf, 'f02a')
        _trade(dbf, uid, pair='WIF/USDT', entry=T0, exchange='gateio')
        provider = FakeProvider({'WIF/USDT': [(T0 + 4 * H, 0.001, 1.0)]})
        out = settle_book(dbf, uid, 'adaptive', now_ms=NOW,
                          service=_service(provider),
                          instrument_lookup=_lookup(),
                          skip_venues=('gate-usdt',))
        assert provider.calls == [], provider.calls
        assert out['deferred'], out
        assert out['booked'] == 0
        assert out['pairs']['WIF/USDT@gate-usdt']['status'] == 'deferred'

    def test_a_breaker_clears_after_a_successful_pass(self):
        calls = []

        def settle(uid, strategy):
            calls.append(1)
            if len(calls) == 1:
                return {'ok': False, 'coverage': 'unresolved',
                        'failing_venues': ['binance-usdm'],
                        'venues': ['binance-usdm']}
            return {'ok': True, 'coverage': 'complete', 'booked': 1,
                    'failing_venues': [], 'venues': ['binance-usdm']}

        worker = FundingWorker(db=None, settle=settle,
                               retry_interval_s=0.05, backoff_s=(0.05,),
                               max_workers=1)
        worker.start()
        try:
            worker.enqueue(1, 'adaptive')
            assert worker.join(timeout=5), worker.status()
            st = worker.status()
            assert st['books']['1/adaptive']['ok'] is True, st
            assert st['breakers'] == {}, st
        finally:
            worker.stop()


# ---------------------------------------------------------------- F03 ----
class TestF03DeferredScopesProgress:
    def test_a_budget_limited_pass_advances_the_scope_cursor(self, dbf):
        uid = _user(dbf, 'f03a')
        pairs = ['AAA/USDT', 'BBB/USDT', 'CCC/USDT', 'DDD/USDT']
        for pair in pairs:
            _trade(dbf, uid, pair=pair, entry=T0)
        provider = FakeProvider(
            {p: [(T0 + 4 * H, 0.001, 1.0)] for p in pairs}, delay=0.15)
        svc = _service(provider, ttl_s=0)
        first = settle_book(dbf, uid, 'adaptive', now_ms=NOW, service=svc,
                            instrument_lookup=_lookup(), budget_s=0.1)
        assert first['deferred'], first
        assert first['scope_cursor'], first
        first_calls = [c[0] for c in provider.calls]
        assert first_calls == ['AAA/USDT'], first_calls
        provider.calls.clear()
        second = settle_book(dbf, uid, 'adaptive', now_ms=NOW, service=svc,
                             instrument_lookup=_lookup(), budget_s=0.1,
                             scope_cursor=first['scope_cursor'])
        assert provider.calls and provider.calls[0][0] == 'BBB/USDT', (
            provider.calls, second)
        # Progress, not a restart at the first scope.
        assert first['scope_cursor'] != ['binance-usdm', 'AAA/USDT', '']


# ---------------------------------------------------------------- F04 ----
class TestF04PersistedEvidenceReload:
    def test_a_reloaded_cache_reloads_settlements_instead_of_an_empty_window(
            self, tmp_path):
        path = tmp_path / 'schedules.json'
        rows = [(T0 + i * 8 * H, 0.0001, 1.0) for i in range(6)]
        first = FakeProvider({'BTC/USDT': rows})
        clock = lambda: (T0 + 48 * H) / 1000.0
        svc = fs.FundingScheduleService(
            provider_factory=lambda v: first, clock=clock,
            cache_path=str(path), max_age_s=30 * 24 * 3600)
        svc.refresh('binance-usdm', 'BTC/USDT', T0, T0 + 48 * H)
        svc._flush_disk()

        second = FakeProvider({'BTC/USDT': rows})
        reloaded = fs.FundingScheduleService(
            provider_factory=lambda v: second, clock=clock,
            cache_path=str(path), max_age_s=30 * 24 * 3600)
        events, error = reloaded.evidence(
            'binance-usdm', 'BTC/USDT', T0, T0 + 40 * H)
        assert error is None, error
        assert events and len(events) >= 5, (events, second.calls)
        assert second.calls, 'a reload without rows must refresh'

    def test_the_on_disk_cache_is_bounded(self, tmp_path):
        path = tmp_path / 'schedules.json'
        rows = {f'S{i}/USDT': [(T0 + j * 8 * H, 0.0, 1.0) for j in range(6)]
                for i in range(10)}
        provider = FakeProvider(rows)
        svc = fs.FundingScheduleService(
            provider_factory=lambda v: provider,
            clock=lambda: (T0 + 48 * H) / 1000.0,
            cache_path=str(path), max_entries=3)
        for pair in rows:
            svc.refresh('binance-usdm', pair, T0, T0 + 48 * H)
        svc._flush_disk()
        data = json.loads(path.read_text())
        count = sum(len(block) for block in data['schedules'].values())
        assert count <= 3, data

    def test_an_empty_answer_is_cached_for_the_ttl(self):
        provider = FakeProvider({'BTC/USDT': []})
        svc = fs.FundingScheduleService(
            provider_factory=lambda v: provider,
            clock=lambda: (T0 + 8 * H) / 1000.0, persist=False,
            ttl_s=3600)
        first, err1 = svc.evidence('binance-usdm', 'BTC/USDT',
                                   T0, T0 + 8 * H)
        second, err2 = svc.evidence('binance-usdm', 'BTC/USDT',
                                    T0, T0 + 8 * H)
        assert first == [] and err1 is None
        assert second == [] and err2 is None
        assert len(provider.calls) == 1, provider.calls

    def test_a_reloaded_narrow_cache_still_refreshes_old_history(self,
                                                                 tmp_path):
        class WindowProvider:
            def __init__(self):
                self.calls = []

            def settlements(self, symbol, since_ms, until_ms):
                self.calls.append((symbol, since_ms, until_ms))
                if int(since_ms) < T0 + 10 * 86400_000:
                    return [Settlement(T0 + i * 8 * H, 0.0001, 1.0)
                            for i in range(60)]
                return [Settlement(T0 + 18 * 86400_000 + i * H, 0.0001, 1.0)
                        for i in range(48)]

        path = tmp_path / 'narrow.json'
        now = T0 + 20 * 86400_000
        provider = WindowProvider()
        svc = fs.FundingScheduleService(
            provider_factory=lambda v: provider, clock=lambda: now / 1000.0,
            cache_path=str(path), ttl_s=3600)
        svc.evidence('binance-usdm', 'BTC/USDT', T0 + 18 * 86400_000, now)
        svc._flush_disk()
        reloaded = fs.FundingScheduleService(
            provider_factory=lambda v: provider, clock=lambda: now / 1000.0,
            cache_path=str(path), ttl_s=3600)
        ev = reloaded.resolve('binance-usdm', 'BTC/USDT', T0)
        assert ev and ev['interval_ms'] == 8 * H, (ev, provider.calls)

    def test_a_narrow_cache_warm_cannot_lend_its_cadence_to_history(self):
        class WindowProvider:
            def __init__(self):
                self.calls = []

            def settlements(self, symbol, since_ms, until_ms):
                self.calls.append((symbol, since_ms, until_ms))
                if int(since_ms) < T0 + 10 * 86400_000:
                    return [Settlement(T0 + i * 8 * H, 0.0001, 1.0)
                            for i in range(60)]
                return [Settlement(T0 + 18 * 86400_000 + i * H, 0.0001, 1.0)
                        for i in range(48)]

        provider = WindowProvider()
        now = T0 + 20 * 86400_000
        svc = fs.FundingScheduleService(
            provider_factory=lambda v: provider,
            clock=lambda: now / 1000.0, persist=False, ttl_s=3600)
        # Warm the cache with only the last two days (1 h cadence there).
        svc.evidence('binance-usdm', 'BTC/USDT',
                     T0 + 18 * 86400_000, now)
        # An old timestamp must trigger a history refresh, not borrow the
        # recent 1 h cadence.
        ev = svc.resolve('binance-usdm', 'BTC/USDT', T0)
        assert ev and ev['interval_ms'] == 8 * H, (ev, provider.calls)


class TestF04bProviderCallBudget:
    def test_a_paged_evidence_call_stops_at_its_budget(self):
        from core.funding_provider import BinanceUsdmFunding, FundingEvidenceError
        calls = {'n': 0}

        def transport(url, params):
            calls['n'] += 1
            time.sleep(0.05)
            start = int(params.get('startTime') or 0)
            return [{'fundingTime': start + i * 60_000,
                     'fundingRate': '0.0001', 'markPrice': '1.0'}
                    for i in range(1000)]

        prov = BinanceUsdmFunding(transport=transport, sleep=lambda s: None,
                                  min_gap_s=0, retries=1, max_pages=10,
                                  call_budget_s=0.08)
        with pytest.raises(FundingEvidenceError):
            prov.settlements('BTC/USDT', T0, T0 + 1000 * 60_000)
        assert calls['n'] <= 2, calls


# ---------------------------------------------------------------- F05 ----
class TestF05SharedExchangeEventIds:
    def _book(self, dbf, uid, tid, ms, event, side='SHORT'):
        amount = 0.1 if side == 'SHORT' else -0.1
        row, applied = dbf.record_paper_funding({
            'user_id': uid, 'trade_id': tid, 'strategy': 'adaptive',
            'pair': 'WIF/USDT', 'side': side, 'settlement_ms': ms,
            'rate': 0.001, 'notional': 100.0, 'amount': amount,
            'mark_source': 'venue_mark', 'venue': 'binance-usdm',
            'exchange_event_id': event,
            'settlement_id': f'{tid}:{ms}'})
        assert applied, row

    def test_the_same_venue_event_on_two_trades_is_not_a_duplicate(self, dbf):
        uid = _user(dbf, 'f05a')
        t1 = _trade(dbf, uid, pair='WIF/USDT', entry=T0, exit_=T0 + 8 * H)
        t2 = _trade(dbf, uid, pair='WIF/USDT', entry=T0, exit_=T0 + 8 * H)
        for tid in (t1, t2):
            self._book(dbf, uid, tid, T0 + 4 * H, 'WIFUSDT:4h')
            self._book(dbf, uid, tid, T0 + 8 * H, 'WIFUSDT:8h')
        provider = FakeProvider({'WIF/USDT': [
            (T0 + 4 * H, 0.001, 1.0), (T0 + 8 * H, 0.001, 1.0)]})
        rec = dbf.paper_funding_reconciliation(
            uid, 'adaptive', since_ms=0, instrument_lookup=_lookup(),
            funding_schedules={'WIF/USDT': 4 * H},
            funding_service=_service(provider))
        assert rec['duplicate_event_ids'] == 0, rec
        assert rec['conflicting_event_ids'] == [], rec
        assert rec['ok'] is True, rec

    def test_the_same_event_twice_for_one_trade_is_flagged(self, dbf):
        uid = _user(dbf, 'f05b')
        tid = _trade(dbf, uid, pair='WIF/USDT', entry=T0,
                     exit_=T0 + 12 * H)
        self._book(dbf, uid, tid, T0 + 4 * H, 'WIFUSDT:same')
        self._book(dbf, uid, tid, T0 + 8 * H, 'WIFUSDT:same')
        self._book(dbf, uid, tid, T0 + 12 * H, 'WIFUSDT:last')
        provider = FakeProvider({'WIF/USDT': [
            (T0 + 4 * H, 0.001, 1.0), (T0 + 8 * H, 0.001, 1.0),
            (T0 + 12 * H, 0.001, 1.0)]})
        rec = dbf.paper_funding_reconciliation(
            uid, 'adaptive', since_ms=0, instrument_lookup=_lookup(),
            funding_schedules={'WIF/USDT': 4 * H},
            funding_service=_service(provider))
        assert rec['duplicate_event_ids'] >= 1, rec
        assert rec['conflicting_event_ids'], rec
        assert rec['ok'] is False, rec


# ---------------------------------------------------------------- F06 ----
class TestF06FundingObligationsOutliveRuntimes:
    def test_sweep_includes_open_recent_closed_and_non_roster_books(self, dbf):
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        open_uid = _user(dbf, 'f06open')
        _trade(dbf, open_uid, pair='WIF/USDT', entry=T0,
               strategy='gold_oil')
        closed_uid = _user(dbf, 'f06closed')
        _trade(dbf, closed_uid, pair='WIF/USDT', entry=T0 - 2 * 86400_000,
               exit_=now_ms - 86400_000, strategy='adaptive')
        old_uid = _user(dbf, 'f06old')
        _trade(dbf, old_uid, pair='WIF/USDT',
               entry=now_ms - 40 * 86400_000 - 4 * H,
               exit_=now_ms - 40 * 86400_000, strategy='adaptive')
        live_uid = _user(dbf, 'f06live')
        _trade(dbf, live_uid, pair='WIF/USDT', entry=T0, is_paper=False)
        books = {(b['user_id'], b['strategy'])
                 for b in dbf.paper_books_with_funding_work(30)}
        assert (open_uid, 'gold_oil') in books, books
        assert (closed_uid, 'adaptive') in books, books
        assert (old_uid, 'adaptive') not in books, books
        assert (live_uid, 'adaptive') not in books, books


class TestF06bDeferredGroupIsPersisted:
    def test_a_deferred_group_is_not_recorded_as_complete(self, dbf):
        uid = _user(dbf, 'f06b')
        _trade(dbf, uid, pair='WIF/USDT', entry=T0)
        provider = FakeProvider(
            {'WIF/USDT': [(T0 + 4 * H, 0.001, 1.0)]}, delay=0.2)
        out = settle_book(dbf, uid, 'adaptive', now_ms=NOW,
                          service=_service(provider),
                          instrument_lookup=_lookup(), budget_s=0.05)
        assert out['deferred'], out
        rows = dbf.funding_coverage_rows(uid, 'adaptive')
        assert rows and rows[0]['status'] == 'deferred', rows


class TestF06cMalformedClosedAndUnknownVenue:
    def test_closed_without_exit_is_not_charged_as_open_forever(self, dbf):
        uid = _user(dbf, 'f06c')
        tid = _trade(dbf, uid, pair='WIF/USDT', entry=T0)
        s = dbf.get_session()
        try:
            t = s.query(Trade).filter_by(id=tid).one()
            t.status = 'CLOSED'
            t.exit_time = None
            s.commit()
        finally:
            dbf.Session.remove()
        provider = FakeProvider(
            {'WIF/USDT': [(T0 + 4 * H, 0.001, 1.0),
                          (T0 + 8 * H, 0.001, 1.0)]})
        out = settle_book(dbf, uid, 'adaptive', now_ms=NOW,
                          service=_service(provider),
                          instrument_lookup=_lookup())
        assert out['booked'] == 0, out
        assert out['malformed_closed'] == [tid], out
        assert out['ok'] is False

    def test_an_unknown_exchange_is_not_assumed_to_be_binance(self, dbf):
        uid = _user(dbf, 'f06d')
        _trade(dbf, uid, pair='WIF/USDT', entry=T0, exchange=None)
        provider = FakeProvider(
            {'WIF/USDT': [(T0 + 4 * H, 0.001, 1.0)]})
        out = settle_book(dbf, uid, 'adaptive', now_ms=NOW,
                          service=_service(provider),
                          instrument_lookup=_lookup())
        assert provider.calls == [], provider.calls
        assert out['booked'] == 0
        assert out['coverage'] == 'unresolved', out
        assert out['pairs']['WIF/USDT@unknown']['status'] == 'unresolved'


class TestF06dCoverageReadability:
    def test_a_missing_coverage_table_is_unreadable_not_missing(self, dbf):
        uid = _user(dbf, 'f06e')
        _trade(dbf, uid, pair='WIF/USDT', entry=T0)
        from sqlalchemy import text
        with dbf.engine.begin() as con:
            con.execute(text('DROP TABLE funding_coverage'))
        state = dbf.funding_coverage_state(uid, 'adaptive')
        assert state['error'], state
        doc = fsum.book_financials(dbf, uid, 'adaptive', 100.0,
                                   {('binance-usdm', 'WIF/USDT'): 1.0},
                                   instrument_lookup=_lookup())
        assert doc['funding_evidence_state'] == 'unreadable', doc
        assert doc['ok'] is False


# ---------------------------------------------------------------- F07 ----
class TestF07ContinuousMonitorEvidence:
    def test_the_monitor_runs_the_evidence_check_and_names_it(self,
                                                              monkeypatch):
        from tools import stability_monitor as mon
        captured = {}

        def fake_verify(db, dashboard=None, since=None,
                        require_log_evidence=False, funding_kwargs=None):
            captured['funding_kwargs'] = funding_kwargs
            return {'ok': True, 'critical': [], 'checks': {
                'heartbeat': {'age_s': 1},
                'services': {'x': True},
                'writers': [],
                'paper_only': {'ok': True},
                'customer_heartbeat': {'ok': True},
                'strategy_evaluations': {'ok': True},
                'funding_ledger': {'ok': True},
                'funding_coverage': {'ok': True},
                'funding_observability': {'ok': True},
                'funding_evidence': {'ok': True},
            }}
        monkeypatch.setattr(mon.sv, 'verify', fake_verify)
        monkeypatch.setattr(mon, 'process_stats', lambda n: {})
        monkeypatch.setattr(mon, 'disk_usage', lambda: {})
        monkeypatch.delenv('VIZHI_SKIP_EVIDENCE', raising=False)
        sample = mon.sample('unused.db', None, 'since')
        assert captured['funding_kwargs'].get('funding_service') is not None
        assert sample['funding_evidence'] == {'ok': True}
        assert sample['funding_observability'] == {'ok': True}
