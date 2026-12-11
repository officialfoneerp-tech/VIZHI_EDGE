"""V14 independent-audit remediation (A01–A12) — reproductions first.

Every test in this file was written to FAIL against commit `238f44a` before
the corresponding correction. Each class names the audit finding it pins.

The fixtures are offline by contract (conftest sets VIZHI_FUNDING_OFFLINE and
VIZHI_METADATA_OFFLINE); every venue answer is injected.
"""
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]

import pytest

from core import funding_schedule as fs
from core.funding_provider import FundingEvidenceError, Settlement
from core.paper_funding import settle_book
from database.db_handler import DBHandler
from database.models import PaperFunding, Trade, FundingCoverage

H = 3600 * 1000
T0 = int(datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp() * 1000)
NOW = T0 + 40 * H


class FakeProvider:
    """One venue's settlements, or an explicit failure."""

    endpoint = 'fake://venue'

    def __init__(self, rows=None, error=None, marks=None, delay=0.0,
                 on_call=None):
        self.rows = rows or {}
        self.error = error
        self.marks = marks or {}
        self.delay = delay
        self.calls = []
        self.on_call = on_call

    def settlements(self, symbol, since_ms, until_ms):
        self.calls.append((symbol, since_ms, until_ms))
        if self.on_call:
            self.on_call()
        if self.delay:
            time.sleep(self.delay)
        if self.error:
            raise FundingEvidenceError(self.error)
        rows = self.rows.get(str(symbol).upper()) or self.rows.get(str(symbol))
        if rows is None:
            raise FundingEvidenceError(f'{symbol} not listed')
        return [Settlement(ms, rate, mark) for ms, rate, mark in rows
                if int(since_ms) <= ms <= int(until_ms)]

    def schedule(self, symbol):
        rows = sorted(ms for ms, _, _ in
                      (self.rows.get(str(symbol).upper())
                       or self.rows.get(str(symbol)) or []))
        interval = 4 * H
        if len(rows) >= 2:
            diffs = {b - a for a, b in zip(rows, rows[1:])}
            if len(diffs) == 1:
                observed = next(iter(diffs))
                if observed in (H, 2 * H, 4 * H, 8 * H):
                    interval = observed
        return {'next_boundary_ms': (rows[-1] + interval) if rows else T0,
                'interval_ms': interval, 'interval_updated_ms': None,
                'source': 'fake venue schedule', 'fetched_at': 0.0}

    def mark_close(self, symbol, ms):
        return self.marks.get((str(symbol).upper(), int(ms)))


def _service(provider, now=NOW, **kw):
    kw.setdefault('persist', False)
    return fs.FundingScheduleService(
        provider_factory=lambda venue: provider,
        clock=lambda: now / 1000.0, **kw)


def _lookup(kind='swap'):
    def lookup(exchange, pair):
        k = kind if isinstance(kind, str) else kind.get(pair, 'swap')
        return {'kind': k, 'settle': 'USDT', 'symbol': pair,
                'id': pair.replace('/', ''), 'source': 'test-fixture'}
    return lookup


@pytest.fixture()
def dbf(tmp_path):
    return DBHandler(f"sqlite:///{(tmp_path / 'audit.db').as_posix()}")


_counter = {}


def _user(dbf, tag='audit'):
    _counter[tag] = _counter.get(tag, 0) + 1
    r = dbf.create_user(f'{tag}-{_counter[tag]}@audit.test', 'password-a1', 'A')
    assert r['ok'], r
    return r['user_id']


def _trade(dbf, uid, pair='WIF/USDT', side='SHORT', amount=100.0, entry=T0,
           exit_=None, strategy='adaptive', exchange='binance',
           venue_account=None, is_paper=True):
    row = dbf.log_trade({'user_id': uid, 'pair': pair, 'side': side,
                         'entry_price': 1.0, 'amount': amount,
                         'stop_loss': 0.9, 'take_profit': 1.2,
                         'strategy': strategy, 'is_paper': is_paper,
                         'exchange': exchange, 'status': 'OPEN'})
    tid = int(row['id'])
    s = dbf.get_session()
    try:
        t = s.query(Trade).filter_by(id=tid).one()
        t.entry_time = datetime.fromtimestamp(entry / 1000, tz=timezone.utc)
        t.status = 'CLOSED' if exit_ else 'OPEN'
        if exit_:
            t.exit_time = datetime.fromtimestamp(exit_ / 1000, tz=timezone.utc)
        if venue_account:
            t.venue_account = venue_account
        s.commit()
    finally:
        dbf.Session.remove()
    return tid


def _rows(dbf, uid=None):
    s = dbf.get_session()
    try:
        q = s.query(PaperFunding)
        if uid is not None:
            q = q.filter_by(user_id=uid)
        return [{c.name: getattr(r, c.name) for c in r.__table__.columns}
                for r in q.all()]
    finally:
        dbf.Session.remove()


# ===================================================================== A01
class TestA01VenueAndAccountIsolation:
    """Funding must be grouped by user, strategy, venue, venue account and
    instrument — not by pair string alone — and a settlement's venue must
    belong to the trade it is charged to."""

    def test_two_venues_on_one_pair_use_their_own_evidence(self, dbf):
        uid = _user(dbf, 'a01a')
        binance_id = _trade(dbf, uid, exchange='binance')
        gate_id = _trade(dbf, uid, exchange='gateio')
        b = FakeProvider({'WIF/USDT': [(T0 + 4 * H, 0.001, 1.0)]})
        g = FakeProvider({'WIF/USDT': [(T0 + 4 * H, 0.002, 2.0)]})
        svc = fs.FundingScheduleService(
            provider_factory=lambda v: g if v == 'gate-usdt' else b,
            clock=lambda: NOW / 1000.0, persist=False)
        settle_book(dbf, uid, 'adaptive', now_ms=NOW, service=svc,
                    instrument_lookup=_lookup())
        rows = {r['trade_id']: r for r in _rows(dbf, uid)}
        assert set(rows) == {binance_id, gate_id}, rows
        # SHORT receives: binance 0.001 * (100 @ 1.0) = +0.10
        #                  gate    0.002 * (100 @ 2.0) = +0.40
        assert rows[binance_id]['venue'] == 'binance-usdm'
        assert rows[binance_id]['amount'] == pytest.approx(0.10)
        assert rows[binance_id]['notional'] == pytest.approx(100.0)
        assert rows[gate_id]['venue'] == 'gate-usdt'
        assert rows[gate_id]['amount'] == pytest.approx(0.40)
        assert rows[gate_id]['notional'] == pytest.approx(200.0)

    def test_venue_account_is_carried_and_never_shared(self, dbf):
        uid = _user(dbf, 'a01b')
        _trade(dbf, uid, exchange='binance', venue_account='acct-1')
        _trade(dbf, uid, exchange='binance', venue_account='acct-2')
        prov = FakeProvider({'WIF/USDT': [(T0 + 4 * H, 0.001, 1.0)]})
        settle_book(dbf, uid, 'adaptive', now_ms=NOW, service=_service(prov),
                    instrument_lookup=_lookup())
        accounts = sorted(r['venue_account'] for r in _rows(dbf, uid))
        assert accounts == ['acct-1', 'acct-2']

    def test_settlement_venue_must_match_trade_ownership(self, dbf):
        uid = _user(dbf, 'a01c')
        tid = _trade(dbf, uid, exchange='gateio')
        # A caller claims Binance evidence for a Gate position: refused.
        row, applied = dbf.record_paper_funding({
            'user_id': uid, 'trade_id': tid, 'strategy': 'adaptive',
            'pair': 'WIF/USDT', 'side': 'SHORT', 'settlement_ms': T0 + 4 * H,
            'rate': 0.001, 'notional': 100.0, 'amount': 0.1,
            'mark_source': 'venue_mark', 'venue': 'binance-usdm',
            'settlement_id': f'{tid}:{T0 + 4 * H}'})
        assert row is None and applied is False
        assert _rows(dbf, uid) == []

    def test_reconciliation_flags_a_venue_mismatched_row(self, dbf):
        uid = _user(dbf, 'a01d')
        tid = _trade(dbf, uid, exchange='gateio')
        dbf.record_paper_funding({
            'user_id': uid, 'trade_id': tid, 'strategy': 'adaptive',
            'pair': 'WIF/USDT', 'side': 'SHORT', 'settlement_ms': T0 + 4 * H,
            'rate': 0.001, 'notional': 100.0, 'amount': 0.1,
            'mark_source': 'venue_mark', 'venue': 'gate-usdt',
            'settlement_id': f'{tid}:{T0 + 4 * H}'})
        # rewrite the venue to simulate contaminated data written elsewhere
        s = dbf.get_session()
        try:
            r = s.query(PaperFunding).one()
            r.venue = 'binance-usdm'
            s.commit()
        finally:
            dbf.Session.remove()
        rec = dbf.paper_funding_reconciliation(
            uid, 'adaptive', since_ms=0, instrument_lookup=_lookup(),
            funding_service=_service(FakeProvider({'WIF/USDT': [
                (T0 + 4 * H, 0.001, 1.0)]})))
        assert rec['venue_mismatches'], rec
        assert rec['ok'] is False and rec['reconciled'] is False


# ===================================================================== A02
class TestA02VerifierHonesty:
    """`staging_verify` must separate migration readiness from financial
    integrity and must never turn a reconciliation ERROR into a PASS."""

    def _verify(self, db_path, **kw):
        from tools import staging_verify as sv
        return sv.verify(str(db_path), dashboard=None, since=None, **kw)

    def test_reconciliation_error_is_not_a_financial_pass(self, tmp_path,
                                                          monkeypatch):
        path = tmp_path / 'sv.db'
        db = DBHandler(f'sqlite:///{path}')
        uid = _user(db, 'a02a')
        _trade(db, uid)
        db.Session.remove()

        from database.db_handler import DBHandler as RealHandler

        def boom(self, *a, **k):
            return {'user_id': 1, 'strategy': 'adaptive', 'ok': False,
                    'coverage': 'unresolved', 'error': 'simulated failure'}

        monkeypatch.setattr(RealHandler, 'paper_funding_reconciliation', boom)
        v = self._verify(path)
        fin = v['checks']['funding_financial']
        assert fin['ok'] is False, fin
        assert 'simulated failure' in json.dumps(fin)
        assert v['checks']['funding_ledger']['ok'] is False

    def test_missing_and_unexpected_settlements_are_financial_failures(self,
                                                                     tmp_path):
        path = tmp_path / 'sv2.db'
        db = DBHandler(f'sqlite:///{path}')
        uid = _user(db, 'a02b')
        _trade(db, uid, entry=T0, exit_=T0 + 12 * H)
        db.Session.remove()
        # no settlement rows at all -> missing
        from tools import staging_verify as sv
        import database.db_handler as dh
        rec = DHWrapper(path).reconcile(uid)
        assert rec['missing_count'] > 0
        v = sv.verify(str(path), dashboard=None, since=None,
                      funding_kwargs={'instrument_lookup': _lookup(),
                                      'funding_service': _service(FakeProvider(
                                          {'WIF/USDT': [
                                              (T0 + 4 * H, 0.001, 1.0),
                                              (T0 + 8 * H, 0.001, 1.0)]}))})
        fin = v['checks']['funding_financial']
        assert fin['ok'] is False
        assert fin['books']['1/adaptive']['missing'] > 0

    def test_migration_readiness_is_reported_separately(self, tmp_path):
        path = tmp_path / 'sv3.db'
        db = DBHandler(f'sqlite:///{path}')
        uid = _user(db, 'a02c')
        _trade(db, uid, entry=T0, exit_=T0 + 4 * H)
        db.Session.remove()
        from tools import staging_verify as sv
        v = sv.verify(str(path), dashboard=None, since=None)
        assert 'funding_migration' in v['checks']
        # schema is present even though no evidence exists: migration READY,
        # financial integrity NOT proven.
        assert v['checks']['funding_migration']['ok'] is True
        assert v['checks']['funding_financial']['ok'] is False


class DHWrapper:
    def __init__(self, path):
        self.db = DBHandler(f'sqlite:///{path}')

    def reconcile(self, uid):
        return self.db.paper_funding_reconciliation(
            uid, 'adaptive', since_ms=0, instrument_lookup=_lookup(),
            funding_service=_service(FakeProvider({'WIF/USDT': []})))


# ===================================================================== A03
class TestA03DynamicEvidencePrecedence:
    """Live, timestamped venue evidence must not be overridden by a stale
    static file, and an interval change must be honoured."""

    def test_fresh_dynamic_evidence_beats_a_stale_static_file(self, dbf):
        uid = _user(dbf, 'a03a')
        _trade(dbf, uid, pair='AVAX/USDT', entry=T0, exit_=T0 + 16 * H)
        # Static file says 8h (stale capture); the venue's own history says 4h.
        static = {'AVAX/USDT': 8 * 3600 * 1000}
        provider = FakeProvider({'AVAX/USDT': [
            (T0 + 4 * H, 0.0, 1.0), (T0 + 8 * H, 0.0, 1.0),
            (T0 + 12 * H, 0.0, 1.0), (T0 + 16 * H, 0.0, 1.0),
            (T0 + 20 * H, 0.0, 1.0)]})
        rec = dbf.paper_funding_reconciliation(
            uid, 'adaptive', since_ms=0, instrument_lookup=_lookup(),
            funding_schedules=static, funding_service=_service(provider))
        assert rec['schedule'][0]['interval_h'] == 4.0, rec['schedule']
        assert rec['missing_count'] == 4        # 4h,8h,12h,16h all unrecorded
        # With 8h precedence only 8h and 16h would be expected.
        assert rec['schedule'][0]['source'].startswith('venue') or \
            'dynamic' in rec['schedule'][0]['source']

    def test_interval_change_is_taken_from_the_venue(self, dbf):
        uid = _user(dbf, 'a03b')
        _trade(dbf, uid, pair='ETH/USDT', entry=T0, exit_=T0 + 12 * H)
        change = T0 + 8 * H
        rows = [(T0 + i * 8 * H, 0.0, 1.0) for i in range(1, 2)]
        rows += [(change + i * 4 * H, 0.0, 1.0) for i in range(1, 5)]
        rec = dbf.paper_funding_reconciliation(
            uid, 'adaptive', since_ms=0, instrument_lookup=_lookup(),
            funding_schedules={'ETH/USDT': 8 * 3600 * 1000},
            funding_service=_service(FakeProvider({'ETH/USDT': rows})))
        # after the change the grid is 4h: 8h,12h and 16h... 12h is the exit
        assert 4 * H in {round(m['settlement_ms'] - T0) for m in
                         rec['missing_settlements']}, rec['missing_settlements']


# ===================================================================== A04
class TestA04SummaryConservation:
    def test_coverage_gaps_make_the_book_not_ok(self, dbf):
        uid = _user(dbf, 'a04a')
        _trade(dbf, uid, entry=T0, exit_=T0 + 4 * H)
        dbf.upsert_funding_coverage({
            'user_id': uid, 'strategy': 'adaptive', 'venue': 'binance-usdm',
            'pair': 'WIF/USDT', 'status': 'unresolved',
            'reason': 'no settlement evidence', 'checked_ms': NOW,
            'expected': 0, 'booked': 0})
        from core.funding_summary import book_financials
        doc = book_financials(dbf, uid, 'adaptive', 100.0)
        assert doc['ok'] is False
        assert any('coverage' in p for p in doc['problems']), doc['problems']

    def test_ledger_conservation_is_independent_of_the_equity_helper(self,
                                                                   dbf,
                                                                   monkeypatch):
        uid = _user(dbf, 'a04b')
        tid = _trade(dbf, uid, entry=T0, exit_=T0 + 4 * H)
        dbf.record_paper_funding({
            'user_id': uid, 'trade_id': tid, 'strategy': 'adaptive',
            'pair': 'WIF/USDT', 'side': 'SHORT', 'settlement_ms': T0 + 4 * H,
            'rate': 0.001, 'notional': 100.0, 'amount': 0.1,
            'mark_source': 'venue_mark', 'venue': 'binance-usdm',
            'settlement_id': f'{tid}:{T0 + 4 * H}'})
        from core.funding_summary import book_financials
        bad = lambda *a, **k: 999.0        # noqa: E731 - corrupted reading
        monkeypatch.setattr(dbf, 'paper_funding_total', bad)
        doc = book_financials(dbf, uid, 'adaptive', 100.0)
        assert doc['ok'] is False
        assert any('conservation' in p.lower() for p in doc['problems']), doc


# ===================================================================== A05
class TestA05LatencyBudget:
    def test_settlement_work_is_bounded_by_a_deadline(self, dbf):
        uid = _user(dbf, 'a05a')
        for pair in ('AAA/USDT', 'BBB/USDT', 'CCC/USDT', 'DDD/USDT'):
            _trade(dbf, uid, pair=pair, entry=T0)
        slow = FakeProvider({p: [(T0 + 4 * H, 0.001, 1.0)]
                             for p in ('AAA/USDT', 'BBB/USDT', 'CCC/USDT',
                                       'DDD/USDT')}, delay=0.25)
        started = time.monotonic()
        out = settle_book(dbf, uid, 'adaptive', now_ms=NOW,
                          service=_service(slow), instrument_lookup=_lookup(),
                          budget_s=0.4)
        elapsed = time.monotonic() - started
        assert elapsed < 1.5, elapsed
        assert out['coverage'] in ('partial', 'unresolved')
        assert out['deferred'], out
        assert out['ok'] is False

    def test_the_trading_loop_can_enqueue_without_waiting(self, dbf):
        from core import funding_worker
        worker = funding_worker.FundingWorker(db=dbf, retry_interval_s=3600)
        started = time.monotonic()
        accepted = worker.enqueue(1, 'adaptive')
        assert time.monotonic() - started < 0.2
        assert accepted in (True, False)
        worker.stop()


class TestA05FaultInjection:
    """Cold cache, outage, 429, timeout and multiple books."""

    def test_cold_cache_is_one_bounded_pass(self, dbf):
        uid = _user(dbf, 'a05c')
        for pair in ('AAA/USDT', 'BBB/USDT'):
            _trade(dbf, uid, pair=pair, entry=T0, exit_=T0 + 5 * H)
        prov = FakeProvider({p: [(T0 + 4 * H, 0.001, 1.0)]
                             for p in ('AAA/USDT', 'BBB/USDT')}, delay=0.05)
        started = time.monotonic()
        out = settle_book(dbf, uid, 'adaptive', now_ms=NOW,
                          service=_service(prov), instrument_lookup=_lookup(),
                          budget_s=2.0)
        assert time.monotonic() - started < 2.5
        assert out['ok'] is True and out['booked'] == 2

    def test_network_outage_fails_closed_quickly(self, dbf):
        uid = _user(dbf, 'a05d')
        _trade(dbf, uid, pair='AAA/USDT', entry=T0)
        prov = FakeProvider(error='HTTP 503 service unavailable')
        started = time.monotonic()
        out = settle_book(dbf, uid, 'adaptive', now_ms=NOW,
                          service=_service(prov), instrument_lookup=_lookup(),
                          budget_s=2.0)
        assert time.monotonic() - started < 2.5
        assert out['coverage'] == 'unresolved' and out['ok'] is False

    def test_http_429_retries_are_bounded(self):
        from core.funding_provider import BinanceUsdmFunding
        calls = {'n': 0}

        def transport(url, params):
            calls['n'] += 1
            raise OSError('429 too many requests')

        prov = BinanceUsdmFunding(transport=transport, sleep=lambda s: None,
                                  clock=lambda: 0.0, retries=3)
        with pytest.raises(FundingEvidenceError):
            prov.settlements('BTC/USDT', T0, T0 + H)
        assert calls['n'] == 3

    def test_timeout_does_not_exceed_the_deadline(self, dbf):
        uid = _user(dbf, 'a05e')
        for pair in ('AAA/USDT', 'BBB/USDT', 'CCC/USDT'):
            _trade(dbf, uid, pair=pair, entry=T0)
        prov = FakeProvider({p: [(T0 + 4 * H, 0.001, 1.0)]
                             for p in ('AAA/USDT', 'BBB/USDT', 'CCC/USDT')},
                            delay=0.5)
        started = time.monotonic()
        out = settle_book(dbf, uid, 'adaptive', now_ms=NOW,
                          service=_service(prov), instrument_lookup=_lookup(),
                          budget_s=0.2)
        # Bounded by the budget plus at most the call already in flight; it
        # must not run three 0.5 s calls to completion (1.5 s+).
        assert time.monotonic() - started < 2.0
        assert out['deferred'] and out['coverage'] != 'complete'

    def test_many_customers_are_isolated_and_bounded(self, dbf):
        from core import funding_worker
        users = [_user(dbf, f'a05f{i}') for i in range(4)]
        for uid in users:
            _trade(dbf, uid, pair='AAA/USDT', entry=T0, exit_=T0 + 5 * H)
        prov = FakeProvider({'AAA/USDT': [(T0 + 4 * H, 0.001, 1.0)]},
                            delay=0.05)
        worker = funding_worker.FundingWorker(
            db=dbf, service=_service(prov), instrument_lookup=_lookup(),
            budget_s=1.0)
        worker.start()
        for uid in users:
            assert worker.enqueue(uid, 'adaptive') is True
        assert worker.join(timeout=15)
        worker.stop()
        # Each customer's rows stay in that customer's own scope.
        for uid in users:
            assert len(_rows(dbf, uid)) == 1


# ===================================================================== A06
class TestA06ExecutableDeployment:
    def test_runbook_has_no_placeholder_paths(self):
        text = (ROOT_DIR / 'V14_DEPLOYMENT_RUNBOOK.md').read_text()
        for needle in ('/path/to', '<commit>', '<sha>', 'TODO', 'CHANGEME'):
            assert needle not in text, f'placeholder {needle!r} in runbook'

    def test_unit_templates_render_with_real_values(self):
        from tools import v14_deploy_check
        rendered = v14_deploy_check.render_units(
            app_dir='/home/ubuntu/edge', user='ubuntu')
        assert rendered, 'no units rendered'
        for name, text in rendered.items():
            assert '__APP_DIR__' not in text and '__USER__' not in text, name
            assert '__ENV_FILE__' not in text, name
        # Units that reference the checkout must now reference the real one.
        for name in ('vizhi-stability-monitor.service',
                     'vizhi-stability-monitor-check.service'):
            assert '/home/ubuntu/edge' in rendered[name], name

    def test_deploy_check_runs_end_to_end_on_a_copy(self, tmp_path):
        from tools import v14_deploy_check
        db = tmp_path / 'copy.db'
        src = DBHandler(f'sqlite:///{db}')
        _user(src, 'a06')
        src.Session.remove()
        rep = v14_deploy_check.check(database=str(db), workdir=str(tmp_path),
                                     app_dir='/home/ubuntu/edge',
                                     user='ubuntu')
        assert rep['ok'] is True, rep
        for key in ('units', 'venv', 'backup', 'restore', 'rollback',
                    'monitor_lifecycle'):
            assert key in rep['checks'], key


# ===================================================================== A07
class TestA07MetadataFreshness:
    def test_stale_disk_metadata_is_not_served_as_current(self, tmp_path,
                                                          monkeypatch):
        from core import instrument_metadata as im
        path = tmp_path / 'meta.json'
        monkeypatch.setattr(im, 'DATA_PATH', str(path))
        monkeypatch.setenv('VIZHI_METADATA_OFFLINE', '1')
        im.reset_cache()
        im.seed('binance', 'WIF/USDT', {'symbol': 'WIF/USDT', 'swap': True})
        # Age the *persisted* cache beyond any usable limit.
        payload = json.loads(path.read_text())
        for block in payload['venues'].values():
            for rec in block.values():
                if isinstance(rec, dict):
                    rec['fetched_at'] = time.time() - 400 * 24 * 3600
        path.write_text(json.dumps(payload))
        im.reset_cache()
        im._load_disk(force=True)
        out = im.lookup('binance', 'WIF/USDT')
        assert out.get('error'), out
        im.reset_cache()

    def test_unknown_kind_is_not_a_classification(self):
        from core import instrument_metadata as im
        assert im.is_derivative('binance', 'NOPE/USDT') is None


# ===================================================================== A08
class TestA08NoSilentOmission:
    def test_trade_cap_reports_what_it_omitted(self, dbf):
        uid = _user(dbf, 'a08a')
        for i in range(3):
            _trade(dbf, uid, pair=f'P{i}/USDT', entry=T0 + i * H)
        prov = FakeProvider({f'P{i}/USDT': [(T0 + 4 * H, 0.001, 1.0)]
                             for i in range(3)})
        out = settle_book(dbf, uid, 'adaptive', now_ms=NOW,
                          service=_service(prov), instrument_lookup=_lookup(),
                          max_trades=1)
        assert out['trades_total'] == 3
        assert out['trades_processed'] == 1
        assert out['omitted'] == 2
        assert out['coverage'] == 'partial'
        assert out['ok'] is False

    def test_evidence_window_truncation_is_reported(self, dbf):
        uid = _user(dbf, 'a08b')
        _trade(dbf, uid, pair='MANY/USDT', entry=T0)
        rows = [(T0 + i * H, 0.0001, 1.0) for i in range(1, 60)]
        svc = _service(FakeProvider({'MANY/USDT': rows}),
                       max_settlements_per_symbol=10)
        ev, err = svc.evidence('binance-usdm', 'MANY/USDT', T0, NOW)
        # The retained window cannot answer this request: fail closed.
        assert ev == [] and 'truncated' in err, (ev, err)
        cov = svc.coverage('binance-usdm', 'MANY/USDT', NOW)
        assert cov['truncated'] is True, cov


# ===================================================================== A09
class TestA09SettlementMarkExactness:
    def test_gate_candle_close_is_flagged_as_an_estimate(self, dbf):
        uid = _user(dbf, 'a09a')
        _trade(dbf, uid, exchange='gateio', entry=T0)
        prov = FakeProvider({'WIF/USDT': [(T0 + 4 * H, 0.001, None)]},
                            marks={('WIF/USDT', T0 + 4 * H): 2.0})
        out = settle_book(dbf, uid, 'adaptive', now_ms=NOW,
                          service=_service(prov), instrument_lookup=_lookup())
        rows = _rows(dbf, uid)
        assert len(rows) == 1, out
        assert rows[0]['mark_source'] == 'venue_close'
        assert out['exact_marks'] == 0
        assert out['estimated_marks'] == 1
        assert out['mark_exact'] is False

    def test_binance_settlement_mark_is_exact(self, dbf):
        uid = _user(dbf, 'a09b')
        _trade(dbf, uid, exchange='binance', entry=T0)
        prov = FakeProvider({'WIF/USDT': [(T0 + 4 * H, 0.001, 2.0)]})
        out = settle_book(dbf, uid, 'adaptive', now_ms=NOW,
                          service=_service(prov), instrument_lookup=_lookup())
        assert out['exact_marks'] == 1 and out['mark_exact'] is True
        assert _rows(dbf, uid)[0]['mark_source'] == 'venue_mark'


# ===================================================================== A10
class TestA10FailClosed:
    def test_empty_evidence_is_unresolved_never_complete(self, dbf):
        uid = _user(dbf, 'a10a')
        _trade(dbf, uid, pair='EMPTY/USDT', entry=T0)
        svc = _service(FakeProvider({'EMPTY/USDT': []}))
        out = settle_book(dbf, uid, 'adaptive', now_ms=NOW, service=svc,
                          instrument_lookup=_lookup())
        assert out['coverage'] == 'unresolved'
        assert out['ok'] is False

    def test_monitor_marks_stale_evidence_not_ok(self, tmp_path, monkeypatch):
        from tools import staging_verify as sv
        path = tmp_path / 'sv10.db'
        db = DBHandler(f'sqlite:///{path}')
        uid = _user(db, 'a10b')
        _trade(db, uid, entry=T0, exit_=T0 + 4 * H)
        db.Session.remove()

        class DownProvider(FakeProvider):
            def settlements(self, *args, **kwargs):
                raise FundingEvidenceError('venue unavailable')

            def schedule(self, *args, **kwargs):
                raise FundingEvidenceError('schedule unavailable')

        svc = fs.FundingScheduleService(provider_factory=lambda v: DownProvider(),
                                        clock=lambda: NOW / 1000.0,
                                        persist=False, ttl_s=1, max_age_s=60)
        # Aged evidence for exactly the observed symbol: the venue is down, so
        # it cannot be refreshed, and the monitor must not call it fresh.
        svc._cache[('binance-usdm', 'WIF/USDT')] = {
            'segments': [{'from_ms': 0, 'interval_ms': 4 * H}],
            'samples': 8, 'first_ms': T0, 'last_ms': NOW - 8 * H,
            'source': 'aged evidence', 'fetched_at': NOW / 1000.0 - 3600,
            'settlements': [], 'truncated': False, 'evidence_loaded': True,
            'error': None, 'failures': 0, 'next_retry_at': 0.0,
            'window_since_ms': NOW - 9 * H, 'window_until_ms': NOW}
        v = sv.verify(str(path), dashboard=None, since=None,
                      funding_kwargs={'instrument_lookup': _lookup(),
                                      'funding_service': svc})
        ev = v['checks']['funding_evidence']
        assert ev['ok'] is False, ev
        assert any(p.get('evidence_status') not in ('fresh', 'stale')
                   for b in (ev.get('books') or {}).values()
                   for p in (b.get('pairs') or []))

    def test_equity_mtm_is_the_raw_mark_not_the_bracket_exit(self, dbf):
        uid = _user(dbf, 'a11')
        _trade(dbf, uid, pair='WIF/USDT', side='LONG', amount=100.0,
               entry=T0, exit_=None)
        from core.funding_summary import book_financials
        # mark far above the target: true MTM is 2.0, bracket exit is 1.2
        doc = book_financials(dbf, uid, 'adaptive', 1000.0,
                              marks={('binance-usdm', 'WIF/USDT'): 2.0})
        assert doc['equity_mtm'] == pytest.approx(1100.0), doc
        assert doc['equity_bracket'] == pytest.approx(1020.0), doc
        assert doc['unrealised_pnl'] == pytest.approx(100.0)
        assert doc['unrealised_bracket'] == pytest.approx(20.0)


# ===================================================================== A12
class TestA12InactiveAndClosedBooks:
    def test_closed_only_book_gets_a_financial_summary(self, dbf, tmp_path):
        uid = _user(dbf, 'a12a')
        tid = _trade(dbf, uid, entry=T0)
        res = dbf.close_trade(tid, 0.99, -0.03, 'Stop Loss', fees=0.01)
        assert not res.get('already_closed'), res
        # B04: a closed perpetual book still owes evidence; supply it so this
        # test stays about A12 (a summary EXISTS) rather than about coverage.
        dbf.upsert_funding_coverage({
            'user_id': uid, 'strategy': 'adaptive', 'venue': 'binance-usdm',
            'pair': 'WIF/USDT', 'status': 'complete', 'reason': None,
            'checked_ms': int(time.time() * 1000), 'expected': 1, 'booked': 1})
        from core import funding_summary as fsum
        doc = fsum.book_financials(dbf, uid, 'adaptive', 100.0,
                                   instrument_lookup=_lookup('swap'))
        assert doc['open_positions'] == 0 and doc['ok'] is True, doc
        assert doc['equity_realised'] == pytest.approx(99.97)

    def test_inactive_strategy_with_open_obligations_is_published(self,
                                                                 dbf):
        uid = _user(dbf, 'a12b')
        _trade(dbf, uid, strategy='supply_demand', entry=T0)
        # bot disabled / strategy no longer selected: the book still owes
        # funding, so it must still be published.
        dbf.update_user_settings(uid, bot_enabled=False,
                                 strategy_mode='adaptive', paper_mode=True)
        from core import funding_summary as fsum
        books = fsum.books_needing_financials(dbf, uid)
        assert any(b['strategy'] == 'supply_demand' for b in books), books
