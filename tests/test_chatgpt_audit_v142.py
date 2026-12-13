"""V14.2 second independent-audit remediation (B01–B05) — reproductions first.

Every test in this file was written to FAIL against commit `5ae5f58` before the
corresponding correction. Each class names the audit finding it pins.

Fixtures are offline by contract (conftest sets VIZHI_FUNDING_OFFLINE and
VIZHI_METADATA_OFFLINE); every venue answer is injected.
"""
import time
from datetime import datetime, timezone

import pytest

from core import funding_summary as fsum
from core.funding_worker import FundingWorker
from core.paper_funding import settle_book
from database.db_handler import DBHandler

from tests.test_chatgpt_audit_v14 import (H, NOW, T0, FakeProvider, _lookup,
                                          _rows, _service, _trade, _user)

@pytest.fixture()
def dbf(tmp_path):
    return DBHandler(f"sqlite:///{(tmp_path / 'audit142.db').as_posix()}")


# ===================================================================== B01
class TestB01DeferredRetry:
    def test_deferred_book_is_retried_without_a_new_enqueue(self):
        """A deferral must re-queue itself; V14.1 dropped it for ever.

        `_requeue()` refused because the key was still in `_pending` (it is
        only discarded in `_work`'s `finally`), so the book was never retried
        unless the caller happened to enqueue it again.
        """
        calls = []

        def settle(uid, strategy):
            calls.append(1)
            if len(calls) == 1:
                return {'ok': False, 'coverage': 'partial',
                        'deferred': ['WIF/USDT@binance-usdm']}
            return {'ok': True, 'coverage': 'complete', 'booked': 1}

        worker = FundingWorker(db=None, settle=settle,
                               retry_interval_s=0.05)
        worker.start()
        try:
            assert worker.enqueue(7, 'adaptive') is True
            assert worker.join(timeout=5), worker.status()
            status = worker.status()
            assert len(calls) >= 2, status
            assert status['settled'] >= 2, status
            assert status['pending'] == [], status
        finally:
            worker.stop()

    def test_a_failed_book_is_retried_without_a_new_enqueue(self):
        calls = []

        def settle(uid, strategy):
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError('venue exploded')
            return {'ok': True, 'coverage': 'complete', 'booked': 1}

        worker = FundingWorker(db=None, settle=settle,
                               retry_interval_s=0.05, backoff_s=(0.05, 0.1))
        worker.start()
        try:
            assert worker.enqueue(8, 'adaptive') is True
            assert worker.join(timeout=5), worker.status()
            assert len(calls) >= 2, worker.status()
        finally:
            worker.stop()


# ===================================================================== B02
class TestB02IsolationAndFairness:
    def test_a_dead_venue_does_not_block_a_healthy_book(self):
        """One book's outage must not open the circuit for every other book.

        V14.1 kept a single global `_next_attempt`; when the Binance book
        failed, every other book (including a healthy Gate.io one belonging to
        a different customer) was skipped until that book's backoff expired.
        """
        seen = []

        def settle(uid, strategy):
            if strategy == 'binance_book':
                seen.append('binance')
                raise RuntimeError('binance down')
            seen.append('gate')
            return {'ok': True, 'coverage': 'complete', 'booked': 1}

        worker = FundingWorker(db=None, settle=settle,
                               retry_interval_s=0.05,
                               backoff_s=(30.0, 60.0))
        worker.start()
        try:
            worker.enqueue(1, 'binance_book')
            worker.enqueue(2, 'gate_book')
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                if worker.status()['books'].get('2/gate_book', {}).get('ok'):
                    break
                time.sleep(0.02)
            books = worker.status()['books']
            assert books.get('2/gate_book', {}).get('ok') is True, worker.status()
            assert books.get('1/binance_book', {}).get('failures', 0) >= 1
        finally:
            worker.stop()

    def test_a_slow_book_does_not_starve_the_others(self):
        """Bounded concurrency: a slow book must not monopolise the worker."""
        started, finished, times = [], [], {}

        def settle(uid, strategy):
            started.append(strategy)
            times.setdefault(strategy, [time.monotonic(), None])
            if strategy == 'slow':
                time.sleep(0.3)
            finished.append(strategy)
            times[strategy][1] = time.monotonic()
            return {'ok': True, 'coverage': 'complete', 'booked': 1}

        worker = FundingWorker(db=None, settle=settle,
                               retry_interval_s=0.05, max_workers=2)
        worker.start()
        try:
            worker.enqueue(1, 'slow')
            for i in range(3):
                worker.enqueue(10 + i, 'fast')
            assert worker.join(timeout=10), worker.status()
            assert finished.count('fast') == 3, finished
            # A fast book started while the slow call was still running, not
            # only after it finished.
            assert times['fast'][0] < times['slow'][1], times
        finally:
            worker.stop()

    def test_breakers_are_per_book(self):
        def settle(uid, strategy):
            if strategy == 'sick':
                raise RuntimeError('down')
            return {'ok': True, 'coverage': 'complete', 'booked': 1}

        worker = FundingWorker(db=None, settle=settle,
                               retry_interval_s=0.05, backoff_s=(30.0,))
        worker.start()
        try:
            worker.enqueue(1, 'sick')
            worker.enqueue(2, 'healthy')
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                if worker.status()['books'].get('2/healthy', {}).get('ok'):
                    break
                time.sleep(0.02)
            st = worker.status()
            assert st['books']['2/healthy']['ok'] is True, st
            assert st['books']['1/sick']['failures'] >= 1, st
            assert st['books']['1/sick']['circuit_open'] is True, st
            assert any('1/sick' in k for k in st['breakers']), st
            assert not any('2/healthy' in k for k in st['breakers']), st
        finally:
            worker.stop()


# ===================================================================== B03
class TestB03MarkScope:
    def _short(self, dbf, uid, exchange, amount):
        return _trade(dbf, uid, pair='WIF/USDT', side='SHORT', amount=amount,
                      entry=T0, exchange=exchange)

    def test_each_position_is_valued_at_its_own_venue(self, dbf):
        """Same pair, two venues, different prices: never mix them up."""
        uid = _user(dbf, 'b03a')
        self._short(dbf, uid, 'binance', 10.0)
        self._short(dbf, uid, 'gate', 20.0)
        marks = {('binance-usdm', 'WIF/USDT'): 0.9,
                 ('gate-usdt', 'WIF/USDT'): 1.1}
        doc = fsum.book_financials(dbf, uid, 'adaptive', 1000.0, marks)
        # SHORT 10 @ 1.0 marked 0.9 -> +1.0 ; SHORT 20 @ 1.0 marked 1.1 -> -2.0
        assert doc['unrealised_pnl'] == pytest.approx(-1.0), doc
        assert doc['open_positions'] == 2

    def test_a_mark_declared_for_another_venue_is_refused(self, dbf):
        uid = _user(dbf, 'b03b')
        self._short(dbf, uid, 'binance', 10.0)
        marks = {'WIF/USDT': {'price': 0.5, 'venue': 'gate-usdt'}}
        doc = fsum.book_financials(dbf, uid, 'adaptive', 1000.0, marks)
        assert doc['unrealised_pnl'] is None, doc
        assert doc['equity_mtm'] is None
        assert doc['marks_refused'], doc
        assert 'WIF/USDT' in doc['unpriced_pairs']

    def test_a_trade_identity_mark_wins_over_a_pair_mark(self, dbf):
        uid = _user(dbf, 'b03c')
        tid = self._short(dbf, uid, 'binance', 10.0)
        marks = {'WIF/USDT': 0.5, ('trade', tid): 0.9}
        doc = fsum.book_financials(dbf, uid, 'adaptive', 1000.0, marks)
        assert doc['unrealised_pnl'] == pytest.approx(1.0), doc

    def test_bare_pair_marks_are_ambiguous_once_venues_are_declared(self, dbf):
        """With multi-venue marks present, a bare pair mark cannot be used."""
        uid = _user(dbf, 'b03d')
        self._short(dbf, uid, 'binance', 10.0)
        marks = {('gate-usdt', 'WIF/USDT'): 1.2, 'WIF/USDT': 0.5}
        doc = fsum.book_financials(dbf, uid, 'adaptive', 1000.0, marks)
        assert doc['unrealised_pnl'] is None, doc
        assert doc['marks_refused'], doc

    def test_a_bare_pair_price_has_no_provenance_and_is_refused(self, dbf):
        """Even the only price for a pair is refused without a venue."""
        uid = _user(dbf, 'b03e')
        self._short(dbf, uid, 'binance', 10.0)
        doc = fsum.book_financials(dbf, uid, 'adaptive', 1000.0,
                                   {'WIF/USDT': 0.9})
        assert doc['unrealised_pnl'] is None, doc
        assert doc['equity_mtm'] is None
        assert 'bare pair mark' in doc['marks_refused'][0]['reason'], doc

    def test_a_pair_mapping_with_the_matching_venue_is_accepted(self, dbf):
        uid = _user(dbf, 'b03f')
        self._short(dbf, uid, 'binance', 10.0)
        doc = fsum.book_financials(
            dbf, uid, 'adaptive', 1000.0,
            {'WIF/USDT': {'price': 0.9, 'venue': 'binance-usdm'}})
        assert doc['unrealised_pnl'] == pytest.approx(1.0), doc
        assert doc['marks_used']['WIF/USDT'] == 'pair:binance-usdm'

    def test_an_unknown_trade_venue_cannot_verify_a_pair_mark(self, dbf):
        uid = _user(dbf, 'b03g')
        _trade(dbf, uid, pair='WIF/USDT', side='SHORT', amount=10.0,
               entry=T0, exchange=None)
        doc = fsum.book_financials(dbf, uid, 'adaptive', 1000.0,
                                   {'WIF/USDT': 0.9})
        assert doc['unrealised_pnl'] is None, doc
        assert doc['marks_refused'], doc

    def test_dashboard_scope_helper_refuses_another_venue(self):
        from dashboard.app import position_mark_scope
        assert position_mark_scope('binance', 'binance') == 'own'
        assert position_mark_scope('gate', 'gateio') == 'own'
        assert position_mark_scope('gate', 'binance') == 'other_venue'
        assert position_mark_scope(None, 'binance') == 'unknown'
        assert position_mark_scope('binance', None) == 'unknown'


# ===================================================================== B04
class TestB04CoverageNeverPasses:
    def test_a_perp_book_with_no_coverage_evidence_is_not_ok(self, dbf):
        """No coverage rows is 'missing evidence', never 'nothing to check'."""
        uid = _user(dbf, 'b04a')
        _trade(dbf, uid, pair='WIF/USDT', entry=T0)
        doc = fsum.book_financials(dbf, uid, 'adaptive', 100.0,
                                   {'WIF/USDT': 1.0},
                                   instrument_lookup=_lookup('swap'))
        assert doc['ok'] is False, doc
        assert doc['funding_evidence_state'] == 'missing', doc
        assert any('coverage' in p for p in doc['problems']), doc

    def test_a_spot_only_book_has_genuinely_no_funding(self, dbf):
        uid = _user(dbf, 'b04b')
        _trade(dbf, uid, pair='PAXG/USDT', entry=T0)
        doc = fsum.book_financials(dbf, uid, 'adaptive', 100.0,
                                   {'PAXG/USDT': 1.0},
                                   instrument_lookup=_lookup('spot'))
        assert doc['funding_evidence_state'] == 'not_applicable', doc
        assert not any('coverage' in p for p in doc['problems']), doc

    def test_stale_coverage_evidence_is_not_ok(self, dbf):
        uid = _user(dbf, 'b04c')
        tid = _trade(dbf, uid, pair='WIF/USDT', entry=T0)
        dbf.upsert_funding_coverage({
            'user_id': uid, 'strategy': 'adaptive', 'venue': 'binance-usdm',
            'pair': 'WIF/USDT', 'status': 'complete', 'reason': None,
            'checked_ms': T0, 'expected': 1, 'booked': 1})
        doc = fsum.book_financials(dbf, uid, 'adaptive', 100.0,
                                   {'WIF/USDT': 1.0},
                                   instrument_lookup=_lookup('swap'))
        assert doc['ok'] is False, doc
        assert doc['funding_evidence_state'] == 'stale', doc
        assert tid

    def test_unreadable_coverage_is_not_ok(self, dbf, monkeypatch):
        uid = _user(dbf, 'b04d')
        _trade(dbf, uid, pair='WIF/USDT', entry=T0)

        def boom(*a, **k):
            raise RuntimeError('table unreadable')

        monkeypatch.setattr(dbf, 'funding_coverage_state', boom)
        doc = fsum.book_financials(dbf, uid, 'adaptive', 100.0,
                                   {'WIF/USDT': 1.0},
                                   instrument_lookup=_lookup('swap'))
        assert doc['ok'] is False, doc
        assert doc['funding_evidence_state'] == 'unreadable', doc

    def test_one_fresh_row_does_not_cover_a_second_obligation(self, dbf):
        """Coverage is per (venue, pair), not "the book has some rows"."""
        uid = _user(dbf, 'b04f')
        _trade(dbf, uid, pair='WIF/USDT', entry=T0)
        _trade(dbf, uid, pair='ETH/USDT', entry=T0)
        dbf.upsert_funding_coverage({
            'user_id': uid, 'strategy': 'adaptive', 'venue': 'binance-usdm',
            'pair': 'WIF/USDT', 'status': 'complete', 'reason': None,
            'checked_ms': int(time.time() * 1000), 'expected': 1, 'booked': 1})
        doc = fsum.book_financials(
            dbf, uid, 'adaptive', 100.0,
            {'WIF/USDT': 1.0, 'ETH/USDT': 1.0},
            instrument_lookup=_lookup('swap'))
        assert doc['ok'] is False, doc
        assert doc['funding_evidence_state'] == 'missing', doc
        assert any('ETH/USDT@binance-usdm' in p
                   for p in doc['problems']), doc['problems']

    def test_a_stale_obligation_is_not_excused_by_a_fresh_one(self, dbf):
        """Freshness is the oldest obligation row, not the newest."""
        uid = _user(dbf, 'b04g')
        _trade(dbf, uid, pair='WIF/USDT', entry=T0)
        _trade(dbf, uid, pair='ETH/USDT', entry=T0)
        for pair, checked in (('WIF/USDT', int(time.time() * 1000)),
                              ('ETH/USDT', T0)):
            dbf.upsert_funding_coverage({
                'user_id': uid, 'strategy': 'adaptive',
                'venue': 'binance-usdm', 'pair': pair, 'status': 'complete',
                'reason': None, 'checked_ms': checked,
                'expected': 1, 'booked': 1})
        doc = fsum.book_financials(
            dbf, uid, 'adaptive', 100.0,
            {'WIF/USDT': 1.0, 'ETH/USDT': 1.0},
            instrument_lookup=_lookup('swap'))
        assert doc['ok'] is False, doc
        assert doc['funding_evidence_state'] == 'stale', doc

    def test_another_venue_row_is_not_evidence_for_this_trade(self, dbf):
        uid = _user(dbf, 'b04h')
        _trade(dbf, uid, pair='WIF/USDT', entry=T0)
        dbf.upsert_funding_coverage({
            'user_id': uid, 'strategy': 'adaptive', 'venue': 'gate-usdt',
            'pair': 'WIF/USDT', 'status': 'complete', 'reason': None,
            'checked_ms': int(time.time() * 1000), 'expected': 1, 'booked': 1})
        doc = fsum.book_financials(dbf, uid, 'adaptive', 100.0,
                                   {'WIF/USDT': 1.0},
                                   instrument_lookup=_lookup('swap'))
        assert doc['ok'] is False, doc
        assert doc['funding_evidence_state'] == 'missing', doc
        assert any('WIF/USDT@binance-usdm' in p
                   for p in doc['problems']), doc['problems']

    def test_verifier_does_not_pass_a_book_without_coverage(self, dbf,
                                                            tmp_path):
        from tools import staging_verify
        uid = _user(dbf, 'b04e')
        _trade(dbf, uid, pair='WIF/USDT', entry=T0)
        db_path = str(tmp_path / 'audit142.db')
        dbf.Session.remove()
        dbf.engine.dispose()
        rep = staging_verify.verify(
            db_path, dashboard=None, funding_kwargs={
                'funding_service': _service(
                    FakeProvider({'WIF/USDT': [(T0 + 4 * H, 0.001, 1.0)]})),
                'instrument_lookup': _lookup('swap')})
        fin = rep['checks']['funding_financial']
        assert fin['ok'] is False, fin
        book = fin['books'][f'{uid}/adaptive']
        assert book['coverage_state'] in ('missing', 'stale', 'unresolved'), book

    def test_verifier_fails_partial_coverage(self, dbf, tmp_path):
        from tools import staging_verify
        uid = _user(dbf, 'b04i')
        _trade(dbf, uid, pair='WIF/USDT', entry=T0)
        _trade(dbf, uid, pair='ETH/USDT', entry=T0)
        dbf.upsert_funding_coverage({
            'user_id': uid, 'strategy': 'adaptive', 'venue': 'binance-usdm',
            'pair': 'WIF/USDT', 'status': 'complete', 'reason': None,
            'checked_ms': int(time.time() * 1000), 'expected': 1, 'booked': 1})
        db_path = str(tmp_path / 'audit142.db')
        dbf.Session.remove()
        dbf.engine.dispose()
        rep = staging_verify.verify(
            db_path, dashboard=None, funding_kwargs={
                'funding_service': _service(FakeProvider({
                    'WIF/USDT': [(T0 + 4 * H, 0.001, 1.0)],
                    'ETH/USDT': [(T0 + 4 * H, 0.001, 1.0)]})),
                'instrument_lookup': _lookup('swap')})
        fin = rep['checks']['funding_financial']
        assert fin['ok'] is False, fin
        book = fin['books'][f'{uid}/adaptive']
        assert book['coverage_state'] == 'missing', book
        assert book['coverage_missing'] == ['ETH/USDT@binance-usdm'], book


# ===================================================================== B05
class TestB05MonotonicDeadline:
    """The settlement budget must be measured on a monotonic clock.

    `settle_book()` gained a `monotonic` parameter in V14.1, but
    `FundingWorker` handed it `self._clock`, which defaults to `time.time`, and
    `main.py` builds the worker without a clock. Every real settlement budget
    was therefore wall-clock based: a step of the system clock (NTP, VM
    suspend/resume) either expired the budget instantly or suspended it for as
    long as the step.
    """

    def test_worker_default_clock_is_monotonic(self):
        assert FundingWorker(db=None)._clock is time.monotonic

    def test_worker_hands_settle_book_a_monotonic_deadline(self, monkeypatch):
        seen = {}

        def fake_settle(db, uid, strategy, **kw):
            seen.update(kw)
            return {'ok': True, 'coverage': 'complete', 'booked': 0,
                    'deferred': []}

        import core.paper_funding as pf
        monkeypatch.setattr(pf, 'settle_book', fake_settle)
        worker = FundingWorker(db=object())
        worker._settle_one(1, 'adaptive')
        assert seen.get('monotonic') is time.monotonic, seen
        assert seen.get('clock') is None, seen

    def test_a_backward_wall_step_does_not_suspend_the_budget(self, dbf):
        """Six 0.4 s scopes against a 0.3 s budget, wall clock stepped back.

        A wall-clock deadline started before a -1 h step is an hour away and
        never fires, so all six provider calls run (2.4 s).
        """
        pairs = [f'{c}AA/USDT' for c in 'ABCDEF']
        uid = _user(dbf, 'b05c')
        for pair in pairs:
            _trade(dbf, uid, pair=pair, entry=T0)
        prov = FakeProvider({p: [(T0 + 4 * H, 0.001, 1.0)] for p in pairs},
                            delay=0.4)
        real = time.time()
        state = {'stepped': False}

        def wall():
            if state['stepped']:
                return real - 3600
            state['stepped'] = True
            return real

        started = time.monotonic()
        out = settle_book(dbf, uid, 'adaptive', now_ms=NOW,
                          service=_service(prov), instrument_lookup=_lookup(),
                          budget_s=0.3, clock=wall)
        elapsed = time.monotonic() - started
        assert elapsed < 1.6, elapsed
        assert out['deferred'], out
        assert out['booked'] < len(pairs), out

    def test_a_deferred_scope_is_booked_on_the_retry(self, dbf):
        """Bounded work + B01 together: the retry actually completes the book."""
        uid = _user(dbf, 'b05f')
        _trade(dbf, uid, pair='ABB/USDT', entry=T0, exit_=T0 + 5 * H)
        slow_once = {'n': 0}

        def on_call():
            slow_once['n'] += 1
            if slow_once['n'] == 1:
                time.sleep(0.5)                  # exceeds the 0.3 s budget

        prov = FakeProvider({'ABB/USDT': [(T0 + 4 * H, 0.001, 1.0)]},
                            on_call=on_call)
        worker = FundingWorker(db=dbf, service=_service(prov),
                               instrument_lookup=_lookup(),
                               budget_s=0.3, warmup_budget_s=0.3,
                               retry_interval_s=0.05)
        worker.start()
        try:
            assert worker.enqueue(uid, 'adaptive') is True
            assert worker.join(timeout=10), worker.status()
            st = worker.status()
            assert st['deferred'] >= 1, st        # first attempt was bounded
            assert st['books'][f'{uid}/adaptive']['ok'] is True, st
        finally:
            worker.stop()
        assert len(_rows(dbf, uid)) == 1

    def test_settlement_deadline_ignores_a_forward_wall_jump(self, dbf):
        """A +1 h wall-clock jump must not expire the budget early either."""
        uid = _user(dbf, 'b05a')
        for pair in ('AAA/USDT', 'BBB/USDT', 'CCC/USDT'):
            _trade(dbf, uid, pair=pair, entry=T0)
        prov = FakeProvider({p: [(T0 + 4 * H, 0.001, 1.0)]
                             for p in ('AAA/USDT', 'BBB/USDT', 'CCC/USDT')},
                            delay=0.2)
        jump = {'n': 0}

        def wall():
            jump['n'] += 1
            return time.time() + 3600 * jump['n']

        started = time.monotonic()
        out = settle_book(dbf, uid, 'adaptive', now_ms=NOW,
                          service=_service(prov), instrument_lookup=_lookup(),
                          budget_s=2.0, clock=wall)
        elapsed = time.monotonic() - started
        assert out['booked'] == 3, out
        assert elapsed < 2.0, elapsed


# ------------------------------------------------- dashboard payload (B03) --
class TestB03DashboardPayload:
    """The /api/my/paper payload must not price across venues."""

    def _setup(self, env, user_id, exchange, strategy='adaptive'):
        from database.models import Trade
        env.db.set_meta(f'paper_mode:{user_id}', '1')
        s = env.db.get_session()
        try:
            s.add(Trade(user_id=user_id, pair='WIF/USDT', side='SHORT',
                        entry_price=1.0, amount=10.0, stop_loss=0.9,
                        take_profit=1.2, strategy=strategy, is_paper=True,
                        exchange=exchange, status='OPEN',
                        entry_time=datetime.now(timezone.utc)))
            s.commit()
        finally:
            env.db.Session.remove()

    def test_a_position_on_another_venue_is_unpriced_not_mispriced(
            self, env, client_for, monkeypatch):
        from dashboard import app as appmod
        self._setup(env, env.alice_id, 'gate')
        monkeypatch.setattr(appmod, '_viewer_paper_track',
                            lambda uid: (True, 'adaptive'))
        monkeypatch.setattr(appmod, '_account_venue',
                            lambda uid: 'binance')
        monkeypatch.setattr(appmod, 'cached_price',
                            lambda symbol, uid=None: 1.5)  # a Binance price
        c = client_for(env.alice_id)
        rep = c.get('/api/my_paper')
        assert rep.status_code == 200
        doc = rep.get_json()
        assert doc['open_positions'] if 'open_positions' in doc else True
        assert doc['unrealised'] is None, doc
        assert doc['equity_mtm'] is None, doc
        assert doc['valuation'] == 'unavailable', doc
        assert doc['unpriced'] and doc['unpriced'][0]['trade_id'], doc
        assert doc['open'][0]['price'] is None, doc['open']

    def test_a_same_venue_position_is_priced(self, env, client_for,
                                             monkeypatch):
        from dashboard import app as appmod
        self._setup(env, env.bob_id, 'binance')
        monkeypatch.setattr(appmod, '_viewer_paper_track',
                            lambda uid: (True, 'adaptive'))
        monkeypatch.setattr(appmod, '_account_venue',
                            lambda uid: 'binance')
        monkeypatch.setattr(appmod, 'cached_price',
                            lambda symbol, uid=None: 0.9)
        c = client_for(env.bob_id)
        doc = c.get('/api/my_paper').get_json()
        # SHORT 10 @ 1.0 marked 0.9 -> +1.0
        assert doc['unrealised'] == pytest.approx(1.0), doc
        assert doc['unpriced'] == []
        assert doc['open'][0]['price'] == pytest.approx(0.9)
