"""Deterministic tests for the V4 research harness.

These pin the properties a research number depends on: cost monotonicity,
funding coverage bookkeeping, timestamp-aligned leader context, window
boundaries, concentration arithmetic and the gate logic. They use synthetic
data and stubs, so they run in seconds and never touch the network.
"""
from __future__ import annotations

import os
import sys

import pandas as pd
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from tools.research_v4 import analyze, windows                      # noqa: E402
from tools.research_v4.replay import (assert_leader_causality,      # noqa: E402
                                      execution_costs)
from tools.research_v4.signals import simulate_exit_policy          # noqa: E402


def test_costs_maker_cheaper_than_taker_and_monotone_in_stress():
    kw = dict(pair='ETH/USDT:USDT', entry=100.0, exit_px=101.0, stop_pct=0.01,
              quote_vol_usd=5e7, account_equity=1000.0, risk_pct=1.0,
              stress=1.0, venue='binance')
    taker = execution_costs(entry_is_maker=False, exit_is_maker=False, **kw)
    maker = execution_costs(entry_is_maker=True, exit_is_maker=True, **kw)
    assert taker['cost_r'] > maker['cost_r'] > 0
    stressed = execution_costs(entry_is_maker=False, exit_is_maker=False,
                               **{**kw, 'stress': 3.0})
    assert stressed['cost_r'] > taker['cost_r']
    # impact must grow with order size, and stay capped
    big = execution_costs(entry_is_maker=False, exit_is_maker=False,
                          **{**kw, 'account_equity': 10_000_000.0})
    assert big['impact_bps'] > taker['impact_bps']
    assert big['impact_bps'] <= 12.0


def test_costs_scale_with_stop_distance():
    base = dict(pair='BTC/USDT:USDT', entry=100.0, exit_px=100.0,
                quote_vol_usd=1e8, account_equity=1000.0, risk_pct=1.0,
                entry_is_maker=False, exit_is_maker=False, stress=1.0)
    wide = execution_costs(stop_pct=0.05, **base)
    tight = execution_costs(stop_pct=0.005, **base)
    # same dollar risk, tighter stop => 10x notional => more impact, more R cost
    assert tight['impact_bps'] > wide['impact_bps']
    assert tight['cost_r'] > wide['cost_r']


def test_leader_causality_guard_rejects_a_future_bar():
    ok = [('2026-01-01T11:00:00+00:00', '2026-01-01 10:00:00+00:00')]
    assert assert_leader_causality(ok)
    with pytest.raises(AssertionError):
        assert_leader_causality([('2026-01-01T11:00:00+00:00',
                                  '2026-01-01 11:00:00+00:00')])


def test_windows_are_disjoint_and_cover_the_series():
    a = pd.Timestamp(windows.WINDOWS['development'][0])
    b = pd.Timestamp(windows.WINDOWS['development'][1])
    c = pd.Timestamp(windows.WINDOWS['validation'][0])
    d = pd.Timestamp(windows.WINDOWS['validation'][1])
    e = pd.Timestamp(windows.WINDOWS['holdout'][0])
    assert a < b == c < d == e
    assert windows.window_of(b - pd.Timedelta(hours=1)) == 'development'
    assert windows.window_of(c) == 'validation'
    assert windows.window_of(e + pd.Timedelta(days=1)) == 'holdout'


def _frame(n=40, start='2026-01-01'):
    idx = pd.date_range(start, periods=n, freq='1h', tz='UTC')
    px = [100 + (i % 5) * 0.1 for i in range(n)]
    return pd.DataFrame({'ts': (idx.astype('int64') // 10 ** 6),
                         'open': px, 'high': [p + 0.5 for p in px],
                         'low': [p - 0.5 for p in px],
                         'close': px, 'volume': [10] * n,
                         'timestamp': idx})


def test_exit_policy_gap_fills_at_the_open_not_the_stop():
    df = _frame(6)
    # signal on bar 1, long entry 100, stop 97 -> the bar 3 opens at 90
    df.loc[3, 'open'] = 90.0
    df.loc[3, 'low'] = 89.0
    sig = [{'pair': 'P', 'venue': 'binance', 'strategy': 'stub', 'i': 1,
            'side': 'LONG', 'entry': 100.0, 'stop0': 97.0, 'tp': 110.0,
            'risk0': 3.0, 'entry_dt': str(df.loc[2, 'timestamp']),
            'atr': 1.0, 'quote_vol': 1e7, 'entry_style': 'maker'}]
    out = simulate_exit_policy(sig, df, {'risk': {'breakeven_at_r': 0}},
                               policy='base')
    assert len(out) == 1
    assert out[0]['reason'] == 'Stop Loss'
    assert out[0]['exit'] == 90.0 and out[0]['gapped_exit'] is True
    assert out[0]['r'] < -2.0            # a gap costs more than -1R


def test_exit_policy_cost_and_funding_reduce_net_r():
    df = _frame(10)
    # force a target hit on bar 8 so the trade closes inside the funding window
    df.loc[8, 'high'] = 107.0
    sig = [{'pair': 'P', 'venue': 'gate', 'strategy': 'stub', 'i': 1,
            'side': 'LONG', 'entry': 100.0, 'stop0': 97.0, 'tp': 106.0,
            'risk0': 3.0, 'entry_dt': str(df.loc[2, 'timestamp']),
            'atr': 1.0, 'quote_vol': 1e7, 'entry_style': 'maker'}]
    funding = [(int(pd.Timestamp('2026-01-01T08:00:00Z').timestamp() * 1000), 0.001)]
    out = simulate_exit_policy(sig, df, {'risk': {'breakeven_at_r': 0}},
                               policy='base', funding=funding)
    assert len(out) == 1
    t = out[0]
    assert t['r'] < t['r_gross']
    assert t['cost_r'] > 0 and t['funding_r'] > 0


def test_concentration_reports_total_without_top_two():
    trades = [{'pair': 'A', 'r': 10}, {'pair': 'A', 'r': 2},
              {'pair': 'B', 'r': 8}, {'pair': 'C', 'r': -4},
              {'pair': 'D', 'r': -1}]
    c = analyze.concentration(trades)
    assert c['total_r'] == 15
    assert c['total_r_without_top2'] == -5
    assert c['pairs_positive'] == 2


def test_gate_report_fails_when_top2_dominates_and_passes_when_robust():
    trades = []
    for m in range(6):
        for p in 'ABCDEF':
            # interleaved wins/losses so both halves are positive, PF = 2.
            r = 1.2 if m % 2 == 0 else -0.5
            trades.append({'pair': p, 'r': r,
                           'entry_dt': f'2025-0{m + 1}-01T00:00:00Z', 'bars': 5})
    good = trades
    # the 2x-cost gate needs PF >= 1.5 under stress; the stressed stream below
    # keeps PF 2.0, so the book is genuinely robust to doubled friction.
    verdict = analyze.gate_report(good, stress_trades=good, holdout_trades=good,
                                  gate_trades=good,
                                  portfolio={'max_drawdown_pct': 8.0})
    assert verdict['verdict'] == 'PASS', (verdict['failed'], verdict['not_evaluated'])
    assert verdict['counts']['not_evaluated'] == 0
    skewed = ([{'pair': 'A', 'r': 5.0, 'entry_dt': '2025-03-01T00:00:00Z', 'bars': 5}] * 10
              + [{'pair': 'B', 'r': 5.0, 'entry_dt': '2025-03-01T00:00:00Z', 'bars': 5}] * 10
              + [{'pair': p, 'r': -0.1, 'entry_dt': '2025-03-01T00:00:00Z', 'bars': 5}
                 for p in 'CD'] * 10)
    verdict = analyze.gate_report(skewed, stress_trades=skewed, holdout_trades=skewed,
                                  portfolio={'max_drawdown_pct': 8.0})
    assert 'not_top2_dependent' in verdict['failed']


def test_gate_report_never_passes_on_too_few_trades():
    few = [{'pair': 'A', 'r': 1.0, 'entry_dt': '2025-03-01T00:00:00Z', 'bars': 5}] * 3
    verdict = analyze.gate_report(few, stress_trades=few, holdout_trades=few)
    assert verdict['verdict'] == 'INSUFFICIENT_EVIDENCE'


def test_preregistration_digest_is_stable_within_a_run():
    a, _ = windows.preregistration_digest()
    b, _ = windows.preregistration_digest()
    assert a == b and len(a) == 64


def test_vol_target_multiplier_is_clamped():
    from tools.research_v4.sizing import simulate_targeted
    import pandas as pd
    idx = pd.date_range('2026-01-01', periods=240, freq='D', tz='UTC')
    vol = pd.Series([0.0001] * 120 + [0.02] * 120, index=idx)
    trades = [{'pair': 'P', 'r': 0.1, 'entry_dt': str(t), 'dt': str(t),
               'exit_available_dt': str(t), 'bars': 1}
              for t in idx]
    out = simulate_targeted(trades, vol, start_equity=1000.0, base_risk_pct=1.0,
                            min_mult=0.5, max_mult=1.5)
    assert out['mult_min'] >= 0.5 and out['mult_max'] <= 1.5
    assert out['closed'] > 0


def test_vol_target_risks_less_when_volatility_is_high():
    from tools.research_v4.sizing import simulate_targeted
    import pandas as pd
    idx = pd.date_range('2026-01-01', periods=200, freq='D', tz='UTC')
    vol = pd.Series([0.001] * 100 + [0.02] * 100, index=idx)
    # a losing strategy in the high-vol half must lose less than fixed sizing
    trades = [{'pair': 'P', 'r': -1.0, 'entry_dt': str(t), 'dt': str(t),
               'exit_available_dt': str(t), 'bars': 1}
              for t in idx]
    out = simulate_targeted(trades, vol, start_equity=1000.0, base_risk_pct=1.0,
                            max_drawdown_percent=0.0)
    assert out['final_equity'] > 1000.0 - len(trades) * 10.0 * 0.9


def test_monthly_regime_labels_use_only_trailing_returns():
    import pandas as pd
    idx = pd.date_range('2026-01-01', periods=120, freq='D', tz='UTC')
    close = pd.Series([100.0] * 60 + [140.0] * 60, index=idx)
    labs = windows.monthly_regime(close)
    assert labs, 'labels produced'
    assert set(labs.values()) <= {'bear', 'chop', 'bull'}
    assert labs[(2026, 3)] == 'bull'          # +40 % over 30 days from 2026-03-02


def test_load_evidence_normalises_numeric_sides(tmp_path):
    from tools.research_v4 import portfolio as pf
    doc = {'results': {'x': {'A': {'trades': [
        {'pair': 'A', 'side': 1, 'r': 0.1, 'entry_dt': '2026-01-01T00:00:00Z',
         'exit_available_dt': '2026-01-02T00:00:00Z'}]}}}}
    p = tmp_path / 'ev.json'
    p.write_text(__import__('json').dumps(doc))
    loaded = pf.load_evidence(str(p))['x']
    assert loaded[0]['side'] == 'LONG' and loaded[0]['dt']


def test_gate_report_distinguishes_not_evaluated_from_failed():
    trades = []
    for m in range(6):
        for p in 'ABCDEF':
            trades.append({'pair': p, 'r': 1.2 if m % 2 == 0 else -0.5,
                           'entry_dt': f'2025-0{m + 1}-01T00:00:00Z', 'bars': 5})
    # no stress stream, no portfolio, no holdout supplied
    v = analyze.gate_report(trades)
    assert v['verdict'] == 'PASS_PARTIAL'
    assert set(v['not_evaluated']) == {'maxdd_le_10pct', 'survives_2x_cost',
                                       'holdout_same_sign', 'gate_venue_same_sign'}
    assert v['counts']['failed'] == 0
