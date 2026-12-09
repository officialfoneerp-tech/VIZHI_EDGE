"""V14 — M1–M5 and L1–L5 corrections, pinned.

Each test is written against the defect the V13 audit recorded, not against
the implementation: a guard that only *documents* C2 is not enough (it must
refuse), a monitor that only *writes* a heartbeat is not enough (it must fail
when stale), a report that only *has* a field is not enough (the field must be
unknown when it cannot be computed).
"""
import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from database.db_handler import DBHandler  # noqa: E402
from database.models import Trade  # noqa: E402
from ops import service_guard as sg  # noqa: E402


# --------------------------------------------------------------- M1 -----
class TestMonitorContinuity:
    def _module(self):
        from tools import stability_monitor as mon
        return mon

    def test_service_unit_runs_continuously_and_restarts(self):
        unit = (ROOT / 'deploy/vizhi-stability-monitor.service').read_text()
        assert '--hours 0' in unit, 'a one-shot monitor is the V13 defect'
        assert 'Restart=always' in unit
        assert 'vizhi-c2-paper' not in unit
        assert 'Environment=STAGING_DB=' in unit

    def test_stale_check_timer_exists(self):
        unit = (ROOT / 'deploy/vizhi-stability-monitor-check.service').read_text()
        timer = (ROOT / 'deploy/vizhi-stability-monitor-check.timer').read_text()
        assert '--self-check' in unit
        assert 'OnUnitActiveSec' in timer and 'Unit=' in timer

    def test_heartbeat_self_check_fresh_stale_missing(self, tmp_path):
        mon = self._module()
        hb = tmp_path / 'monitor_heartbeat.json'
        alerts = tmp_path / 'ALERTS.log'
        assert mon.self_check(str(hb), 3600, str(alerts)) == 1
        assert 'missing' in alerts.read_text()
        hb.write_text(json.dumps({'ts': datetime.now(timezone.utc).isoformat(),
                                  'ok': True, 'samples': 3}))
        assert mon.self_check(str(hb), 3600, str(alerts)) == 0
        old = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
        hb.write_text(json.dumps({'ts': old, 'ok': True, 'samples': 3}))
        assert mon.self_check(str(hb), 3600, str(alerts)) == 1
        assert 'monitor_stale' in alerts.read_text()
        assert 'Traceback' not in alerts.read_text()

    def test_gap_between_samples_is_detected_from_evidence(self, tmp_path):
        mon = self._module()
        jsonl = tmp_path / 'monitor.jsonl'
        first = datetime.now(timezone.utc) - timedelta(hours=2)
        jsonl.write_text(json.dumps({'ts': first.isoformat(), 'ok': True}) + '\n')
        prev = mon.previous_sample(str(jsonl))
        assert prev and prev['ts'] == first.isoformat()

    def test_rotation_bounds_disk_usage(self, tmp_path):
        mon = self._module()
        p = tmp_path / 'monitor.jsonl'
        p.write_text('x' * 5000)
        assert mon.rotate(str(p), 1000, 2) is True
        assert (tmp_path / 'monitor.jsonl.1').exists()
        p.write_text('y' * 5000)
        assert mon.rotate(str(p), 1000, 2) is True
        assert (tmp_path / 'monitor.jsonl.2').exists()
        p.write_text('z' * 5000)
        mon.rotate(str(p), 1000, 2)
        assert not (tmp_path / 'monitor.jsonl.3').exists()

    def test_sample_records_db_sidecar_sizes(self, tmp_path):
        mon = self._module()
        db = tmp_path / 'x.db'
        db.write_bytes(b'a' * 10)
        (tmp_path / 'x.db-wal').write_bytes(b'b' * 20)
        got = mon.db_files(str(db))
        assert got['main'] == 10 and got['-wal'] == 20 and got['-shm'] is None


# --------------------------------------------------------------- M2 -----
class TestC2Protection:
    def test_protected_units_are_never_restartable(self):
        for unit in ('vizhi-c2-paper', 'vizhi-c2-paper.service'):
            with pytest.raises(sg.ServiceGuardError):
                sg.guard('restart', unit)

    def test_allowlisted_staging_units_are_allowed(self):
        assert sg.guard('restart', 'vizhi-staging-engine')
        assert sg.guard('stop', ['vizhi-staging-web.service'])

    def test_unknown_and_pattern_units_are_refused(self):
        with pytest.raises(sg.ServiceGuardError):
            sg.guard('restart', 'nginx')
        with pytest.raises(sg.ServiceGuardError):
            sg.guard('restart', 'vizhi-*')
        with pytest.raises(sg.ServiceGuardError):
            sg.guard('restart', '')
        with pytest.raises(sg.ServiceGuardError):
            sg.guard('rm', 'vizhi-staging-engine')

    def test_read_only_queries_are_allowed_for_any_unit(self):
        assert sg.guard('is-active', 'vizhi-c2-paper')
        assert sg.guard('show', 'vizhi-c2-paper')

    def test_deploy_refuses_c2_even_if_asked(self):
        sys.path.insert(0, str(ROOT / 'tools'))
        import staging_deploy
        proc = staging_deploy.sudo('restart', 'vizhi-c2-paper.service')
        assert proc.returncode != 0
        assert 'REFUSED' in (proc.stderr or '')
        assert 'vizhi-c2-paper' not in staging_deploy.SERVICES

    def test_deploy_allowlist_is_exactly_the_staging_pair(self):
        sys.path.insert(0, str(ROOT / 'tools'))
        import staging_deploy
        assert set(staging_deploy.SERVICES) == {'vizhi-staging-engine',
                                                'vizhi-staging-web'}


# --------------------------------------------------------------- M3 -----
class TestFinancialPublishing:
    @pytest.fixture()
    def db(self, tmp_path):
        return DBHandler(f"sqlite:///{(tmp_path / 'fin.db').as_posix()}")

    def _book(self, db):
        uid = db.create_user('fin-v14@test.local', 'password-a1', 'F')['user_id']
        row = db.log_trade({'user_id': uid, 'pair': 'WIF/USDT', 'side': 'SHORT',
                            'entry_price': 1.0, 'amount': 100.0,
                            'stop_loss': 1.1, 'take_profit': 0.8,
                            'strategy': 'adaptive', 'is_paper': True,
                            'exchange': 'binance',
                            'status': 'OPEN'})
        tid = int(row['id'])
        db.record_paper_funding({
            'user_id': uid, 'trade_id': tid, 'strategy': 'adaptive',
            'pair': 'WIF/USDT', 'side': 'SHORT', 'settlement_ms': 1,
            'rate': 0.001, 'notional': 100.0, 'amount': 0.1,
            'mark_source': 'venue_settlement_mark',
            'settlement_id': f'{tid}:1'})
        db.upsert_funding_coverage({
            'user_id': uid, 'strategy': 'adaptive', 'venue': 'binance-usdm',
            'pair': 'WIF/USDT', 'status': 'complete', 'reason': None,
            'checked_ms': int(datetime.now(timezone.utc).timestamp() * 1000),
            'expected': 1, 'booked': 1})
        return uid, tid

    def test_unrealised_is_unknown_when_no_mark(self, db):
        uid, _ = self._book(db)
        from core.funding_summary import book_financials
        doc = book_financials(db, uid, 'adaptive', 1000.0, marks={})
        assert doc['unrealised_pnl'] is None
        assert doc['equity_mtm'] is None
        assert doc['equity_realised'] == pytest.approx(1000.1)
        assert doc['ok'] is False
        assert any('no mark' in p for p in doc['problems'])

    def test_every_component_is_named_and_conserved(self, db):
        uid, _ = self._book(db)
        from core.funding_summary import book_financials
        doc = book_financials(db, uid, 'adaptive', 1000.0,
                              marks={('binance-usdm', 'WIF/USDT'): 0.99})
        assert doc['funding'] == pytest.approx(0.1)
        assert doc['unrealised_pnl'] == pytest.approx(1.0)   # short 100 @1 -> .99
        assert doc['equity_realised'] == pytest.approx(1000.1)
        assert doc['equity_mtm'] == pytest.approx(1001.1)
        assert doc['ok'] is True

    def test_dashboard_paper_view_names_realised_and_mtm(self):
        src = (ROOT / 'dashboard/app.py').read_text()
        for field in ('equity_realised', 'equity_mtm', 'fees', 'funding',
                      'funding_coverage'):
            assert f"'{field}'" in src

    def test_lab_report_uses_the_engine_stake_not_a_constant(self):
        src = (ROOT / 'dashboard/app.py').read_text()
        assert 'start = paper_start_equity(mode)' in src
        assert "'equity_realised': round(equity, 4)" in src

    def test_daily_report_uses_per_strategy_stakes(self, tmp_path):
        from tools import daily_paper_report as rep
        # 1. the shipped config is what the report uses
        mapping = rep.start_equity_map()
        assert mapping['adaptive'] == pytest.approx(100.0)
        assert mapping['gold_oil'] == pytest.approx(100.0)
        # 2. with no config at all, the defaults are the engine classes' own
        from core.adaptive_strategy import AdaptiveStrategy
        from core.gold_oil import GoldOil
        bare = rep.start_equity_map(root=str(tmp_path))
        assert bare['adaptive'] == pytest.approx(
            AdaptiveStrategy({}).paper_start_equity)
        assert bare['gold_oil'] == pytest.approx(
            GoldOil({}).paper_start_equity)
        # 3. a config change moves the report, per strategy only
        (tmp_path / 'config.yaml').write_text(
            'gold_oil:\n  paper_start_equity: 250.0\n'
            'adaptive:\n  paper_start_equity: 500.0\n')
        changed = rep.start_equity_map(root=str(tmp_path))
        assert changed['gold_oil'] == pytest.approx(250.0)
        assert changed['adaptive'] == pytest.approx(500.0)


# --------------------------------------------------------------- M4 -----
class TestGoldOilAvailability:
    def test_unavailable_instrument_is_reported_not_silently_dropped(self):
        from core.gold_oil import GoldOil

        class Ex:
            exchange_id = 'binance'
            user_id = 2
            markets = {'XAU/USDT': {'symbol': 'XAU/USDT', 'swap': True}}

            def supports_symbol(self, symbol):
                return symbol in self.markets

        eng = GoldOil({'gold_oil': {'pairs': ['XAU/USDT', 'CL/USDT']}})
        report = eng.instrument_report(Ex())
        by_pair = {r['pair']: r for r in report}
        assert by_pair['XAU/USDT']['available'] is True
        assert by_pair['CL/USDT']['available'] is False
        # the strategy's own universe is unchanged: nothing was silently removed
        assert eng.pairs == ['XAU/USDT', 'CL/USDT']

    def test_customer_description_no_longer_promises_oil_everywhere(self):
        src = (ROOT / 'dashboard/app.py').read_text()
        assert 'Only instruments your account' in src
        assert 'never routed to another venue' in src


# --------------------------------------------------------------- L1 -----
class TestPaperModeLogging:
    def test_missing_env_key_is_public_only_not_an_auth_failure(self,
                                                                monkeypatch,
                                                                tmp_path):
        from core.exchange_handler import ExchangeHandler

        class FakeClient:
            def __init__(self, params):
                self.apiKey = params.get('apiKey')
                self.secret = params.get('secret')
                self.options = params.get('options')

            def check_required_credentials(self):
                raise AssertionError('must not be called without credentials')

        monkeypatch.delenv('BINANCE_API_KEY', raising=False)
        monkeypatch.delenv('BINANCE_API_SECRET', raising=False)
        h = ExchangeHandler(config={'dry_run': False, 'exchange': 'binance',
                                    'market_type': 'futures'},
                            user_id=1, client_class=FakeClient,
                            allow_env_fallback=True)
        assert h.public_only is True


# --------------------------------------------------------------- L2 -----
class TestEvaluationCounting:
    def test_cache_hit_still_counts_as_an_evaluation(self):
        from core.gold_oil import GoldOil
        eng = GoldOil({'gold_oil': {'pairs': ['XAU/USDT'], 'cache_seconds': 600}})
        import pandas as pd

        class Ex:
            user_id = 2
            exchange_id = 'binance'

            def supports_symbol(self, symbol):
                return True

            def fetch_ohlcv(self, *a, **k):
                raise AssertionError('a fresh cache hit must not fetch')

        df = pd.DataFrame({'timestamp': [pd.Timestamp('2026-12-01', tz='UTC')],
                           'open': [1.0], 'high': [1.0], 'low': [1.0],
                           'close': [1.0], 'volume': [1.0]})
        eng._cache[eng._cache_key(Ex(), 'XAU/USDT')] = (1e18, df)
        out = eng.candles(Ex(), 'XAU/USDT')
        assert out is df
        assert (2, 'XAU/USDT') in eng._cycle_seen


# --------------------------------------------------------------- L3/L4 -----
class TestInfrastructureFindings:
    def test_wal_size_is_reported_not_silently_growing(self):
        mon = (ROOT / 'tools/stability_monitor.py').read_text()
        assert 'db_files' in mon and "'-wal'" in mon

    def test_closure_doc_records_the_subscription_correction(self):
        text = (ROOT / 'STABILITY_DEFECT_CLOSURE.md').read_text()
        assert 'subscriptions' in text.lower()


# ------------------------------------------------- related-module variant -----
class TestLiveCloseFundingVariant:
    """The Gate adapter's funding signature dropped every close's funding.

    `supply_demand` called `fetch_funding_history()` with no arguments. The
    ccxt client accepts that, but `core.gateio_handler.fetch_funding_history`
    requires (symbol, since, limit) - so every Gate book closed without its
    funding, and the only trace was a generic "funding history unreadable"
    line. Same defect family as H1, different module.
    """

    def _settle(self, db, exchange):
        sys.path.insert(0, str(ROOT / 'tests'))
        from test_independent_audit_cases import (PAIR, FlatVenue,  # noqa: F401
                                                  PaperSD, resting_sig, settle,
                                                  trade)
        tid = trade(db)
        settle(db, exchange)
        return tid

    def _fills(self, now):
        return [
            {'id': 'entry-a', 'order': 'entry-order', 'side': 'buy',
             'timestamp': now - 5000, 'price': '100', 'amount': 1,
             'fee': {'cost': '0', 'currency': 'USDT'}},
            {'id': 'exit-a', 'order': 'stop-order', 'side': 'sell',
             'timestamp': now, 'price': '100', 'amount': 1,
             'fee': {'cost': '0', 'currency': 'USDT'}},
        ]

    def _pnl_with(self, tmp_path, funder, name):
        sys.path.insert(0, str(ROOT / 'tests'))
        from test_independent_audit_cases import FlatVenue, settle, trade
        from database.db_handler import DBHandler

        db = DBHandler(f"sqlite:///{(tmp_path / name).as_posix()}")
        db.create_user(f'{name}@test.local', 'password-a1', 'G',
                       role='admin', trial_days=0)
        trade(db)                       # entry_time is set by the row
        now = int(datetime.now(timezone.utc).timestamp() * 1000)
        ex = FlatVenue(self._fills(now))
        ex.exchange.fetch_funding_history = funder(now)
        settle(db, ex)
        row = db.strategy_trades(1, 'supply_demand', False)[0]
        db.Session.remove()
        return row['pnl']

    def test_three_argument_adapter_is_called_with_its_own_signature(self, tmp_path):
        sys.path.insert(0, str(ROOT / 'tests'))
        from test_independent_audit_cases import PAIR
        seen = {}

        def gate_style(now):
            def fn(symbol, since, limit):
                seen['args'] = (symbol, since, limit)
                return [{'id': 'fund-gate-1', 'timestamp': now,
                         'currency': 'USDT',
                         'symbol': f'{PAIR}:USDT', 'amount': '-2.5'}]
            return fn

        base = self._pnl_with(tmp_path, lambda now: (lambda *a, **k: []), 'base.db')
        with_funding = self._pnl_with(tmp_path, gate_style, 'gate.db')
        assert seen.get('args'), 'the adapter must be called, not skipped'
        assert with_funding - base == pytest.approx(-2.5)

    def test_settlement_after_the_close_is_not_charged(self, tmp_path):
        sys.path.insert(0, str(ROOT / 'tests'))
        from test_independent_audit_cases import PAIR

        def late(now):
            return lambda *a, **k: [
                {'id': 'after-close', 'timestamp': now + 60000,
                 'currency': 'USDT', 'symbol': f'{PAIR}:USDT',
                 'amount': '-9'}]

        empty = self._pnl_with(tmp_path, lambda now: (lambda *a, **k: []), 'e.db')
        late_pnl = self._pnl_with(tmp_path, late, 'l.db')
        assert late_pnl == pytest.approx(empty)


# --------------------------------------------------------------- M3 (UI) -----
class TestDashboardMoneySurfaces:
    """Measured on a real browser at 390 px and 1440 px.

    The full breakdown never fits the KPI sub-line (154-171 px at every
    breakpoint, six cards in one grid): with it there, the phone clipped the
    line to "Realised $101.49 · fees $0…". These assertions pin the layout
    that replaced it and the strip that shows the breakdown in full.
    """

    @pytest.fixture(scope='class')
    def js(self):
        return (ROOT / 'dashboard/static/js/dashboard.js').read_text()

    def test_kpi_sublines_are_short_enough_not_to_clip(self, js):
        assert "eqBits[0];" in js
        assert "narrow ? eqBits[0]" not in js, 'no width-dependent layout'
        assert "openBits[0];" in js

    def test_fees_and_funding_are_published_in_the_summary_strip(self, js):
        assert "summary.push('Fees ' + fmt.money(S.pap.fees))" in js
        assert "summary.push('Funding " in js
        assert "Open P&L " in js

    def test_drawdown_subline_cannot_clip(self, js):
        assert "Max ' + fmt.pct(p.max_drawdown, 1, false);" in js
        assert "· peak ' + fmt.money(p.peak_equity)" not in js
