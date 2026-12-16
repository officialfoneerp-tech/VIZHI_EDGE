"""V19 Volatility Expansion 4H + Funding Tailwind paper engine (no network)."""
from __future__ import annotations

import ast
import json
import os
import sys
import time as _time

import pandas as pd
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from tools.research_v4 import vol_funding_paper_engine as eng


def _isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(eng, 'STATE_DIR', str(tmp_path))
    monkeypatch.setattr(eng, 'STATE_PATH', str(tmp_path / 'state.json'))
    monkeypatch.setattr(eng, 'HEALTH_PATH', str(tmp_path / 'health.json'))
    monkeypatch.setattr(eng, 'EVENTS_PATH', str(tmp_path / 'events.jsonl'))
    monkeypatch.setattr(eng, 'LOCK_PATH', str(tmp_path / 'engine.lock'))


def _rates(*pairs):
    return ([(int(ts), float(rate)) for ts, rate in pairs], None)


class TestStateAndSafety:
    def test_fresh_state_identity_and_cost_model(self, tmp_path, monkeypatch):
        _isolate(tmp_path, monkeypatch)
        s = eng._load_state()
        assert s['strategy'] == eng.STRATEGY == 'VOL_EXPANSION_FUNDING_TAILWIND'
        assert s['variant'] == 'vol_funding'
        assert s['start_equity'] == 1000.0
        assert s['filter']['threshold'] == 0.00005
        assert s['costs']['fee_per_side'] == 0.0007
        assert 'Volatility Expansion' in s['rule']
        assert s['positions'] == [] and s['closed'] == []

    def test_state_atomic_roundtrip_and_mode_600(self, tmp_path, monkeypatch):
        _isolate(tmp_path, monkeypatch)
        s = eng._load_state()
        s['cash'] = 987.5
        s['processed'] = ['BTC/USDT:USDT:2026-01-01T00:00:00+00:00']
        eng._save_state(s)
        again = eng._load_state()
        assert again['cash'] == 987.5
        assert again['processed'] == s['processed']
        assert oct(os.stat(eng.STATE_PATH).st_mode & 0o777) == '0o600'
        assert not os.path.exists(eng.STATE_PATH + '.tmp')

    def test_only_public_ccxt_reads_no_order_or_private_methods(self):
        src = open(eng.__file__).read()
        forbidden = ('create_order', 'create_market_order', 'create_limit_order',
                     'cancel_order', 'fetch_balance', 'apiKey', 'secret',
                     'privateKey', 'buy-credits')
        for item in forbidden:
            assert item not in src, item
        tree = ast.parse(src)
        calls = {n.func.attr for n in ast.walk(tree)
                 if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
        assert 'fetch_ohlcv' in calls
        assert 'fetch_funding_rate_history' in calls
        assert 'fetch_ticker' in calls


class TestIndicatorsAndSignal:
    def _frame(self, rows=230):
        ts = [i * eng.TF_MS for i in range(rows)]
        return pd.DataFrame({
            'ts': ts, 'dt': pd.to_datetime(ts, unit='ms', utc=True),
            'o': [100.0] * rows, 'h': [101.0] * rows,
            'l': [99.0] * rows, 'c': [100.0] * rows, 'v': [1000.0] * rows,
        })

    def test_indicators_are_causal(self):
        d = eng.add_indicators(self._frame(240))
        d2 = d.copy()
        d2.loc[d2.index[-1], ['h', 'c']] = [500.0, 400.0]
        for col in ('ema200', 'atr', 'atr_pct_rank'):
            a = d[col].iloc[:-1].to_numpy()
            b = d2[col].iloc[:-1].to_numpy()
            assert ((pd.isna(a) & pd.isna(b)) |
                    (abs(a - b) < 1e-12)).all()

    def _signal_frame(self, prev_rank, rank, o, c, e200=100.0, atr=2.0):
        d = pd.DataFrame({
            'ts': [i * eng.TF_MS for i in range(210)],
            'o': [100.0] * 210, 'h': [101.0] * 210,
            'l': [99.0] * 210, 'c': [100.0] * 210,
            'ema200': [e200] * 210, 'atr': [atr] * 210,
            'atr_pct_rank': [0.5] * 210,
        })
        d.loc[208, 'atr_pct_rank'] = prev_rank
        d.loc[209, 'atr_pct_rank'] = rank
        d.loc[209, 'o'] = o
        d.loc[209, 'c'] = c
        return d, 209

    @pytest.mark.parametrize('prev,rank,o,c,e200,side', [
        (0.69, 0.70, 99.0, 101.0, 100.0, 'LONG'),
        (0.69, 0.70, 101.0, 99.0, 100.0, 'SHORT'),
        (0.70, 0.71, 99.0, 101.0, 100.0, None),   # already above; must cross
        (0.69, 0.70, 99.0, 101.0, 102.0, None),   # below EMA200 long
        (0.69, 0.70, 101.0, 99.0, 98.0, None),    # above EMA200 short
        (0.69, 0.70, 100.0, 100.0, 100.0, None),  # doji
    ])
    def test_cross_and_direction_rules(self, prev, rank, o, c, e200, side):
        d, i = self._signal_frame(prev, rank, o, c, e200)
        sig = eng.signal_at(d, i)
        if side is None:
            assert sig is None
        else:
            assert sig == (side, 1.5 * 2.0, 3.0, 20)

    def test_no_signal_before_warmup(self):
        d, i = self._signal_frame(0.69, 0.70, 99.0, 101.0)
        assert eng.signal_at(d, 205) is None


class _Entry:
    def __init__(self):
        self.ms = 1_800_000_000_000


def _entry():
    return 1_800_000_000_000


class TestFundingGate:
    @pytest.mark.parametrize('rate,side,allowed', [
        (0.00005, 'SHORT', True),
        (0.000049, 'SHORT', False),
        (0.0002, 'SHORT', True),
        (-0.00005, 'LONG', True),
        (-0.00001, 'LONG', False),
        (0.0001, 'LONG', False),
        (0.0, 'SHORT', False),
    ])
    def test_tailwind_boundary_and_sign(self, rate, side, allowed):
        fetch = lambda p, s: _rates((_entry() - eng.FUNDING_MS, rate))
        got, reason, detail = eng.funding_gate(
            'BTC/USDT:USDT', side, _entry(), fetch=fetch)
        assert got is allowed, (rate, side, reason)
        assert detail['carry'] == pytest.approx(-rate if side == 'LONG' else rate)
        assert detail['threshold'] == 0.00005

    def test_last_settled_not_future(self):
        entry = _entry()
        fetch = lambda p, s: _rates((entry - 3 * eng.FUNDING_MS, 0.0001),
                                    (entry - eng.FUNDING_MS, 0.000001),
                                    (entry + eng.FUNDING_MS, 0.01))
        got, reason, detail = eng.funding_gate(
            'BTC/USDT:USDT', 'SHORT', entry, fetch=fetch)
        assert got is False and detail['rate'] == pytest.approx(0.000001)

    def test_settlement_at_entry_timestamp_is_known(self):
        fetch = lambda p, s: _rates((_entry(), 0.0001))
        got, _, detail = eng.funding_gate(
            'BTC/USDT:USDT', 'SHORT', _entry(), fetch=fetch)
        assert got is True and detail['rate'] == pytest.approx(0.0001)

    def test_fails_closed_on_read_error_empty_or_no_prior(self):
        for fetch in (lambda p, s: ([], 'network down'),
                      lambda p, s: ([], None),
                      lambda p, s: _rates((_entry() + eng.FUNDING_MS, 0.001))):
            got, reason, _ = eng.funding_gate(
                'BTC/USDT:USDT', 'SHORT', _entry(), fetch=fetch)
            assert got is False and 'unavailable' in reason

    def test_threshold_override_only_by_argument(self):
        fetch = lambda p, s: _rates((_entry() - eng.FUNDING_MS, 0.00008))
        assert eng.funding_gate('BTC/USDT:USDT', 'SHORT', _entry(),
                                threshold=0.0001, fetch=fetch)[0] is False
        assert eng.funding_gate('BTC/USDT:USDT', 'SHORT', _entry(),
                                threshold=0.00005, fetch=fetch)[0] is True


def _bars(n=225, at_ms=None):
    now_ms = int(_time.time() * 1000) if at_ms is None else int(at_ms)
    last = (now_ms // eng.TF_MS) * eng.TF_MS - eng.TF_MS
    ts = [last - (n - 1 - i) * eng.TF_MS for i in range(n)]
    return pd.DataFrame({
        'ts': ts, 'dt': pd.to_datetime(ts, unit='ms', utc=True),
        'o': [100.0] * n, 'h': [101.0] * n, 'l': [99.0] * n,
        'c': [100.0] * n, 'v': [1000.0] * n,
        'atr': [2.0] * n, 'atr_pct_rank': [0.5] * n,
        'ema200': [100.0] * n,
    })


FIXED_BOUNDARY = (1_800_000_000_000 // eng.TF_MS) * eng.TF_MS


def _cycle_env(tmp_path, monkeypatch, side, funding_result, offset_ms=5000):
    _isolate(tmp_path, monkeypatch)
    frozen = FIXED_BOUNDARY + offset_ms
    import types as _types
    monkeypatch.setattr(eng, 'time', _types.SimpleNamespace(
        time=lambda: frozen / 1000.0, sleep=lambda s: None,
        monotonic=lambda: frozen / 1000.0))
    monkeypatch.setattr(eng, 'PAIRS', ['BTC/USDT:USDT'])
    monkeypatch.setattr(eng, 'fetch_bars',
                        lambda pair, limit=320: _bars(at_ms=frozen))
    monkeypatch.setattr(eng, 'signal_at', lambda d, i: (
        side, 2.0, 3.0, 20))
    monkeypatch.setattr(eng, 'fetch_last_price', lambda pair: 100.0)
    monkeypatch.setattr(eng, 'fetch_funding', lambda *a, **k: funding_result)
    monkeypatch.setattr(eng, '_apply_funding', lambda *a, **k: (True, None))
    monkeypatch.setattr(eng, '_reconcile_closed_funding', lambda s: 0)
    monkeypatch.setattr(eng, 'now', lambda: pd.Timestamp(
        frozen, unit='ms', tz='UTC').to_pydatetime())


def _events(tmp_path):
    p = tmp_path / 'events.jsonl'
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]


class TestCycleAndExecution:
    def test_rejected_headwind_consumes_bar_and_logs_filtered(self, tmp_path,
                                                             monkeypatch):
        entry_ms = FIXED_BOUNDARY
        _cycle_env(tmp_path, monkeypatch, 'SHORT',
                   _rates((entry_ms - eng.FUNDING_MS, -0.0001)))
        eng.cycle()
        s = eng._load_state()
        assert s['positions'] == []
        assert len(s['processed']) == 1
        ev = [e for e in _events(tmp_path) if e['kind'] == 'filtered']
        assert len(ev) == 1
        assert ev[0]['reason'].startswith('funding headwind')
        assert ev[0]['side'] == 'SHORT'
        assert ev[0]['variant'] == 'vol_funding'
        assert ev[0]['threshold'] == 0.00005

    def test_accepted_tailwind_enters_short_with_risk_geometry(self, tmp_path,
                                                              monkeypatch):
        entry_ms = FIXED_BOUNDARY
        _cycle_env(tmp_path, monkeypatch, 'SHORT',
                   _rates((entry_ms - eng.FUNDING_MS, 0.0001)))
        eng.cycle()
        s = eng._load_state()
        assert len(s['positions']) == 1
        p = s['positions'][0]
        assert p['side'] == 'SHORT'
        assert p['entry'] == 100.0
        assert p['stop'] == pytest.approx(102.0)
        assert p['target'] == pytest.approx(94.0)
        assert p['entry_bar_ms'] == entry_ms
        assert p['entry_at_open'] is False
        assert p['max_bars'] == 20
        assert p['risk_dollars'] == pytest.approx(5.0)
        assert p['qty'] == pytest.approx(2.5)
        open_ev = [e for e in _events(tmp_path) if e['kind'] == 'open']
        assert len(open_ev) == 1
        assert open_ev[0]['carry_entry'] == pytest.approx(0.0001)

    def test_entry_window_missed_is_logged_not_entered(self, tmp_path,
                                                        monkeypatch):
        entry_ms = FIXED_BOUNDARY
        _cycle_env(tmp_path, monkeypatch, 'SHORT',
                   _rates((entry_ms - eng.FUNDING_MS, 0.0001)),
                   offset_ms=20 * 60 * 1000)
        eng.cycle()
        s = eng._load_state()
        assert s['positions'] == []
        ev = [e for e in _events(tmp_path) if e['kind'] == 'missed']
        assert len(ev) == 1 and ev[0]['reason'] == 'entry window missed'

    def test_max_open_blocks_new_entry(self, tmp_path, monkeypatch):
        entry_ms = FIXED_BOUNDARY
        _cycle_env(tmp_path, monkeypatch, 'SHORT',
                   _rates((entry_ms - eng.FUNDING_MS, 0.0001)))
        s = eng._load_state()
        s['positions'] = [{'id': f'X{i}', 'pair': f'X{i}/USDT:USDT',
                           'side': 'LONG', 'entry': 1.0, 'qty': 1.0}
                          for i in range(eng.MAX_OPEN)]
        eng._save_state(s)
        eng.cycle()
        s2 = eng._load_state()
        assert len(s2['positions']) == eng.MAX_OPEN
        ev = [e for e in _events(tmp_path) if e['kind'] == 'missed']
        assert len(ev) == 1 and ev[0]['reason'] == 'max_open'

    def test_time_exit_is_on_20th_holding_bar(self, tmp_path, monkeypatch):
        _isolate(tmp_path, monkeypatch)
        monkeypatch.setattr(eng, '_apply_funding', lambda *a, **k: (True, None))
        d = _bars(25)
        # Make all bars close to entry so neither stop nor target is touched;
        # 25 sequential bars exist but entry is at bar 1, time exit at bar 20.
        d = d.reset_index(drop=True)
        d['ts'] = [i * eng.TF_MS for i in range(len(d))]
        d['dt'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
        s = eng._load_state()
        s['equity'] = 1000.0
        pos = eng._enter('BTC/USDT:USDT', d, 0, ('LONG', 10.0, 3.0, 20),
                         s, entry_at_open=True)
        eng._process_position(pos, d, s)
        t = s['closed'][0]
        assert t['reason'] == 'Time' and t['bars'] == 20
        assert t['exit_ms'] == int(d['ts'].iloc[20]) + eng.TF_MS

    def test_gap_and_ambiguous_bar_use_stop_at_open_or_stop_priority(self,
                                                                     tmp_path,
                                                                     monkeypatch):
        _isolate(tmp_path, monkeypatch)
        monkeypatch.setattr(eng, '_apply_funding', lambda *a, **k: (True, None))
        d = _bars(4).reset_index(drop=True)
        d['ts'] = [i * eng.TF_MS for i in range(4)]
        d.loc[2, ['o', 'h', 'l', 'c']] = [70.0, 75.0, 69.0, 72.0]
        s = eng._load_state(); s['equity'] = 1000.0
        pos = eng._enter('BTC/USDT:USDT', d, 0, ('LONG', 20.0, 3.0, 20),
                         s, entry_at_open=True)
        # stop is 80; bar 2 gaps below and is a stop at the open (70), not 80
        eng._process_position(pos, d, s, fetch=None)
        t = s['closed'][0]
        assert t['reason'] == 'Stop Loss' and t['exit'] == pytest.approx(70.0)
        # ambiguous intrabar bar touching both stop and target -> stop wins
        d2 = _bars(3).reset_index(drop=True)
        d2['ts'] = [i * eng.TF_MS for i in range(3)]
        d2.loc[1, ['o', 'h', 'l', 'c']] = [100.0, 200.0, 1.0, 100.0]
        s2 = eng._load_state(); s2['equity'] = 1000.0
        p2 = eng._enter('BTC/USDT:USDT', d2, 0, ('LONG', 2.0, 3.0, 20),
                        s2, entry_at_open=True)
        eng._process_position(p2, d2, s2)
        assert s2['closed'][0]['reason'] == 'Stop Loss'
        assert s2['closed'][0]['exit'] == pytest.approx(98.0)

    def test_fee_and_funding_r_formula_match_research(self, tmp_path, monkeypatch):
        _isolate(tmp_path, monkeypatch)
        s = eng._load_state()
        pos = {
            'id': 'T', 'pair': 'BTC/USDT:USDT', 'side': 'LONG', 'entry': 100.0,
            'stop': 95.0, 'target': 115.0, 'risk0': 5.0, 'qty': 1.0,
            'notional': 100.0, 'risk_dollars': 5.0, 'entry_time': 'x',
            'entry_ms': 0, 'signal_bar_ms': -eng.TF_MS, 'entry_bar_ms': 0,
            'bars_held': 1, 'funding': -0.01,
        }
        bars = pd.DataFrame([{'ts': 0, 'dt': pd.Timestamp('2026-01-01', tz='UTC'),
                              'o': 100, 'h': 110, 'l': 99, 'c': 110, 'v': 1000.0}])
        t = eng._close(pos, 110.0, 'Take Profit', bars, s)
        exp_gross_r = (110 - 100) / 5.0
        exp_fee_r = (100 + 110) * 0.0007 / 5.0
        exp_funding_r = 0.01 / 5.0
        assert t['gross_r'] == pytest.approx(exp_gross_r, abs=1e-8)
        assert t['fee_r'] == pytest.approx(exp_fee_r, abs=1e-8)
        assert t['funding_r'] == pytest.approx(exp_funding_r, abs=1e-8)
        assert t['r'] == pytest.approx(exp_gross_r - exp_fee_r - exp_funding_r,
                                       abs=1e-8)
        assert t['net_pnl'] == pytest.approx(5.0 * t['r'], abs=1e-6)

    def test_ltf_pre_entry_movement_ignored_and_post_fill_stop_seen(
            self, tmp_path, monkeypatch):
        _isolate(tmp_path, monkeypatch)
        monkeypatch.setattr(eng, '_apply_funding', lambda *a, **k: (True, None))
        d = _bars(10).reset_index(drop=True)
        d['ts'] = [i * eng.TF_MS for i in range(10)]
        s = eng._load_state(); s['equity'] = 1000.0
        fill_ms = int(d.ts.iloc[1]) + 60_000
        pos = eng._enter('BTC/USDT:USDT', d, 0, ('LONG', 20.0, 3.0, 20),
                         s, entry_at_open=False, entry_fill_ms=fill_ms)
        assert pos is not None
        calls = []

        def fake_ltf(pair, since, until):
            calls.append((since, until))
            rows = pd.DataFrame([
                # opens after actual fill -> after-fill bar hits stop
                {'ts': fill_ms, 'o': 50.0, 'h': 50.0, 'l': 49.0,
                 'c': 49.0, 'v': 1.0},
            ])
            return rows, None
        monkeypatch.setattr(eng, 'fetch_entry_ltf', fake_ltf)
        pos['ltf_last_ms'] = fill_ms - eng.LTF_MS
        eng._process_entry_ltf(pos, s, now_ms=fill_ms + 2 * eng.LTF_MS)
        assert calls and calls[0][0] == fill_ms
        assert s['positions'] == []
        assert s['closed'][0]['reason'] == 'Stop Loss'
        assert s['closed'][0]['exit'] == pytest.approx(50.0)

    def test_restart_after_open_position_and_time_exit(self, tmp_path,
                                                        monkeypatch):
        _isolate(tmp_path, monkeypatch)
        monkeypatch.setattr(eng, '_apply_funding', lambda *a, **k: (True, None))
        d = _bars(25).reset_index(drop=True)
        d['ts'] = [i * eng.TF_MS for i in range(25)]
        s = eng._load_state(); s['equity'] = 1000.0
        pos = eng._enter('BTC/USDT:USDT', d, 0, ('LONG', 10.0, 3.0, 20),
                         s, entry_at_open=True)
        assert pos is not None
        eng._process_position(pos, d.iloc[:5].copy(), s)
        assert len(s['positions']) == 1
        assert s['positions'][0]['last_bar_ms'] == int(d.ts.iloc[4])
        eng._save_state(s)
        s2 = eng._load_state()
        assert len(s2['positions']) == 1
        eng._process_position(s2['positions'][0], d.iloc[2:].copy(), s2)
        assert s2['positions'] == []
        assert len(s2['closed']) == 1
        assert s2['closed'][0]['reason'] == 'Time'
        assert s2['closed'][0]['bars'] == 20

    def test_funding_sign_and_missing_gap_fail_closed(self, tmp_path, monkeypatch):
        _isolate(tmp_path, monkeypatch)
        # positive rate: long pays, short receives; strictly after entry_ms
        bars = pd.DataFrame([{'ts': eng.FUNDING_MS, 'o': 100, 'h': 100,
                              'l': 100, 'c': 100, 'v': 1}])
        for side, sign in (('LONG', -1), ('SHORT', 1)):
            s = eng._load_state()
            p = {'pair': 'BTC/USDT:USDT', 'entry': 100.0,
                 'entry_ms': 0, 'funding_ms': 0, 'qty': 1.0,
                 'side': side, 'funding': 0.0, 'funding_missing': False}
            ok, err = eng._apply_funding(
                p, bars, s,
                fetch=lambda *a, **k: ([(eng.FUNDING_MS, 0.001)], None))
            assert ok and err is None
            assert p['funding'] == pytest.approx(sign * 0.1)
            assert s['cash'] == pytest.approx(1000.0 + p['funding'])
        # settlement exactly at entry is not charged (strictly after entry)
        s = eng._load_state()
        bars2 = pd.DataFrame([{'ts': 3 * eng.FUNDING_MS, 'o': 100, 'h': 100,
                               'l': 100, 'c': 100, 'v': 1}])
        p = {'pair': 'BTC/USDT:USDT', 'entry': 100.0,
             'entry_ms': eng.FUNDING_MS, 'funding_ms': eng.FUNDING_MS,
             'qty': 1.0, 'side': 'LONG', 'funding': 0.0,
             'funding_missing': False}
        ok, err = eng._apply_funding(
            p, bars2, s,
            end_ms=2 * eng.FUNDING_MS,
            fetch=lambda *a, **k: ([(eng.FUNDING_MS, 0.01),
                                    (2 * eng.FUNDING_MS, 0.002)], None))
        assert ok and p['funding'] == pytest.approx(-0.2)
        # missing settlement is flagged, never zero
        s = eng._load_state()
        p = {'pair': 'BTC/USDT:USDT', 'entry': 100.0,
             'entry_ms': 0, 'funding_ms': 0, 'qty': 1.0,
             'side': 'LONG', 'funding': 0.0, 'funding_missing': False}
        ok, err = eng._apply_funding(
            p, bars, s,
            fetch=lambda *a, **k: ([(eng.FUNDING_MS, 0.001)], None))
        # bar end is 8h -> expected grid has only 8h -> complete; now test gap
        assert ok
        bars_gap = pd.DataFrame([{'ts': 0, 'o': 100, 'h': 100,
                                  'l': 100, 'c': 100, 'v': 1}])
        p2 = {'pair': 'BTC/USDT:USDT', 'entry': 100.0,
              'entry_ms': 0, 'funding_ms': 0, 'qty': 1.0,
              'side': 'LONG', 'funding': 0.0, 'funding_missing': False}
        ok2, err2 = eng._apply_funding(
            p2, bars_gap, s, end_ms=2 * eng.FUNDING_MS,
            fetch=lambda *a, **k: ([(eng.FUNDING_MS, 0.001)], None))
        assert ok2 is False and 'missing settlement' in err2
        assert p2['funding_missing'] is True

    def test_reconcile_closed_funding_adjusts_once(self, tmp_path, monkeypatch):
        _isolate(tmp_path, monkeypatch)
        s = eng._load_state()
        s['closed'] = [{
            'pair': 'BTC/USDT:USDT', 'side': 'LONG', 'entry': 100.0,
            'entry_ms': 0, 'exit_ms': 2 * eng.FUNDING_MS, 'qty': 1.0,
            'risk_dollars': 5.0, 'funding': 0.0, 'net_pnl': 10.0,
            'r': 2.0, 'gross_r': 2.2, 'fee_r': 0.2, 'funding_r': 0.0,
            'funding_complete': False,
        }]
        fetch = lambda *a, **k: ([(eng.FUNDING_MS, 0.001),
                                  (2 * eng.FUNDING_MS, 0.002)], None)
        assert eng._reconcile_closed_funding(s, fetch=fetch) == 0
        assert s['closed'][0]['funding_complete'] is True
        assert s['closed'][0]['funding'] == pytest.approx(-0.3)
        assert s['closed'][0]['funding_r'] == pytest.approx(0.06)
        assert s['closed'][0]['net_pnl'] == pytest.approx(9.7)
        assert s['closed'][0]['r'] == pytest.approx(
            s['closed'][0]['gross_r'] - s['closed'][0]['fee_r']
            - s['closed'][0]['funding_r'], abs=1e-8)
        assert s['cash'] == pytest.approx(1000.0 - 0.3)
        assert eng._reconcile_closed_funding(s, fetch=fetch) == 0
        assert s['cash'] == pytest.approx(1000.0 - 0.3)


    def test_entry_bar_completion_after_last_1m_bar_no_repeated_error(
            self, tmp_path, monkeypatch):
        """A position surviving its entry bar must mark entry_bar_done once
        the final 1m bar is consumed, not log an empty-fetch error each cycle."""
        _isolate(tmp_path, monkeypatch)
        entry_ms = 10 * eng.TF_MS
        entry_end = entry_ms + eng.TF_MS
        bars = pd.DataFrame([{'ts': entry_ms + k * eng.LTF_MS,
                              'o': 100.0, 'h': 100.5, 'l': 99.5,
                              'c': 100.0, 'v': 1.0} for k in range(240)])

        def fake_ltf(pair, since, until):
            rows = bars[(bars['ts'] >= since) &
                        (bars['ts'] + eng.LTF_MS <= until)]
            if not len(rows):
                return None, 'no closed entry lower-timeframe bars'
            return rows.reset_index(drop=True), None

        monkeypatch.setattr(eng, 'fetch_entry_ltf', fake_ltf)
        monkeypatch.setattr(eng, '_apply_funding',
                            lambda *a, **k: (True, None))
        s = eng._load_state()
        pos = {
            'id': 'E', 'pair': 'BTC/USDT:USDT', 'side': 'LONG',
            'entry': 100.0, 'stop': 90.0, 'target': 130.0,
            'risk0': 10.0, 'qty': 0.5, 'notional': 50.0,
            'risk_dollars': 5.0, 'entry_ms': entry_ms,
            'entry_bar_ms': entry_ms, 'entry_bar_done': False,
            'entry_at_open': False, 'entry_fill_ms': entry_ms,
            'ltf_last_ms': entry_ms - eng.LTF_MS,
            'bars_held': 0, 'funding': 0.0, 'funding_missing': False,
        }
        s['positions'] = [pos]
        errors = []
        # 5-minute cycles across the entry candle and 5 minutes past its end
        now_ms = entry_ms + 300_000
        while now_ms <= entry_end + 300_000:
            err = eng._process_entry_ltf(pos, s, now_ms)
            if err:
                errors.append((now_ms, err))
            now_ms += 300_000
        assert errors == [], errors
        assert pos['entry_bar_done'] is True
        assert pos['ltf_last_ms'] == entry_end - eng.LTF_MS
        assert s['positions'] == [pos]

    def test_metrics_ledger_reconciles_open_position_funding(
            self, tmp_path, monkeypatch):
        _isolate(tmp_path, monkeypatch)
        s = eng._empty_state()
        s['cash'] = 1000.4
        s['equity'] = 1000.0
        s['positions'] = [{'id': 'O', 'pair': 'BTC/USDT:USDT',
                           'side': 'SHORT', 'funding': 0.4}]
        eng._save_state(s)
        m = eng.metrics()
        assert m['ledger_reconciled'] == pytest.approx(0.0, abs=1e-9), m


class TestReplay:
    def test_replay_pair_gate_first_smoke_and_events_suppressed(
            self, tmp_path, monkeypatch):
        _isolate(tmp_path, monkeypatch)
        rows = []
        # Construct bars where indicators are already present; replay_pair
        # expects the frozen columns and uses vm-free engine functions.
        n = 230
        d = pd.DataFrame({
            'ts': [i * eng.TF_MS for i in range(n)],
            'o': [100.0] * n, 'h': [101.0] * n, 'l': [99.0] * n,
            'c': [100.0] * n, 'v': [1000.0] * n,
            'ema200': [100.0] * n, 'atr': [2.0] * n,
            'atr_pct_rank': [0.5] * n,
        })
        # one LONG cross at i=210, entry bar 211=100, target 3R=109
        d.loc[209, 'atr_pct_rank'] = 0.69
        d.loc[210, 'atr_pct_rank'] = 0.70
        d.loc[210, 'c'] = 101.0
        d.loc[212, ['h', 'c']] = [120.0, 119.0]
        funding = [(int(d.ts.iloc[211]) - eng.FUNDING_MS, -0.0001),
                   (int(d.ts.iloc[212]), -0.0001)]
        got, op = eng.replay_pair('BTC/USDT:USDT', d, funding)
        assert len(got) == 1 and op == []
        assert got[0]['reason'] == 'Take Profit'
        assert got[0]['side'] == 'LONG'
        assert not os.path.exists(str(tmp_path / 'events.jsonl'))
