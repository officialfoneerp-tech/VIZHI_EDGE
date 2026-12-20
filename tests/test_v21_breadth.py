"""Regression tests for the V21 research tooling (pure helper functions)."""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

import portfolio_sim as ps  # noqa: E402
import v21_breadth as vb  # noqa: E402
import v21_portfolio as vp  # noqa: E402


def _frame(n=100, start=0, slope=1.0):
    ts = [start + i * vb.TF_MS for i in range(n)]
    c = [100.0 + slope * i for i in range(n)]
    return pd.DataFrame({'ts': ts, 'c': c})


def test_breadth_causal_no_future_leak():
    frames = {p: _frame(100) for p in vb.CORE}
    base = vb.build_breadth_map(frames)
    last_ts = 99 * vb.TF_MS
    # 100 bars exactly -> first eligible bar is the 100th (index 99)
    assert (99 - 1) * vb.TF_MS not in base
    assert base[last_ts] == {'eligible': 8, 'above': 8, 'breadth': 1.0}

    # Append a crash after the signal bar: earlier breadth must be identical
    future = {p: _frame(150, slope=1.0) for p in vb.CORE}
    for p in vb.CORE:
        f = future[p]
        f.loc[100:, 'c'] = 1.0
    leaked = vb.build_breadth_map(future)
    for ts, row in base.items():
        assert leaked[ts] == row
    assert leaked[last_ts] == base[last_ts]


def test_breadth_gate_thresholds_and_fail_closed():
    ts = 12345
    assert vb.breadth_allows({ts: {'eligible': 8, 'above': 5, 'breadth': 0.625}},
                             ts, 'LONG') is True
    assert vb.breadth_allows({ts: {'eligible': 8, 'above': 5, 'breadth': 0.625}},
                             ts, 'SHORT') is False
    assert vb.breadth_allows({ts: {'eligible': 8, 'above': 3, 'breadth': 0.375}},
                             ts, 'SHORT') is True
    # exact 0.50 rejects both sides
    half = {ts: {'eligible': 8, 'above': 4, 'breadth': 0.50}}
    assert vb.breadth_allows(half, ts, 1) is False
    assert vb.breadth_allows(half, ts, -1) is False
    # fewer than 6 eligible rejects even with full breadth
    assert vb.breadth_allows(
        {ts: {'eligible': 5, 'above': 5, 'breadth': 1.0}}, ts, 'LONG') is False
    # missing bar rejects
    assert vb.breadth_allows({}, ts, 'LONG') is False


def test_holding_settlements_fail_closed():
    f8 = vb.FUNDING_MS
    rows = [(i * f8, 0.0001) for i in range(10)]
    # entry 1ms after t=0, exit exactly t=8h -> settlement at 8h required
    assert vb.holding_settlements_complete(rows, 1, f8) is True
    # exit 1ms before 8h -> no settlement in (entry, exit]
    assert vb.holding_settlements_complete(rows, 1, f8 - 1) is True
    # missing interior settlement fails closed
    hole = [r for r in rows if r[0] != f8]
    assert vb.holding_settlements_complete(hole, 1, 2 * f8) is False
    # boundary settlement missing fails closed
    assert vb.holding_settlements_complete(hole, 1, f8) is False
    # funding history must span entry and exit
    assert vb.holding_settlements_complete(rows, -1, f8) is False
    assert vb.holding_settlements_complete(rows, 1, 20 * f8) is False


def test_grid_audit_detects_gap_and_tail():
    f8 = vb.FUNDING_MS
    rows = [(i * f8, 0.0) for i in range(5)]
    ok = vb.grid_audit(rows, bar_first_ms=0, bar_last_end_ms=4 * f8)
    assert ok['ok'] is True and ok['grid_missing'] == 0
    gap = [r for r in rows if r[0] != 2 * f8]
    bad = vb.grid_audit(gap, bar_first_ms=0, bar_last_end_ms=4 * f8)
    assert bad['ok'] is False and bad['grid_missing'] == 1
    short = vb.grid_audit(rows, bar_first_ms=0, bar_last_end_ms=6 * f8)
    assert short['ok'] is False


def test_entry_gates_and_verdicts():
    base = {'n': 100, 'exp': 0.10, 'pf': 1.20, 'maxdd_r': -10.0}
    good = {'n': 60, 'exp': 0.11, 'pf': 1.20, 'maxdd_r': -10.0}
    assert all(vb.entry_comparison_gate(good, base).values())
    weak = {'n': 49, 'exp': 0.12, 'pf': 1.21, 'maxdd_r': -11.0}
    g = vb.entry_comparison_gate(weak, base)
    assert g['n_ge_half_baseline'] is False
    assert g['maxdd_r_no_worse_than_baseline'] is False
    # equal expectancy does not beat baseline
    tie = {'n': 100, 'exp': 0.10, 'pf': 1.25, 'maxdd_r': -9.0}
    assert vb.entry_comparison_gate(tie, base)['expectancy_gt_baseline'] is False

    years_ok = {'year_buckets_n_ge_5': 2, 'positive_year_share': 0.60}
    cand = {'n': 40, 'exp': 0.01, 'pf': 1.10, 'maxdd_r': -5.0,
            'years': years_ok}
    assert all(vb.unseen_absolute_gate(cand).values())
    cand_bad = dict(cand, n=39)
    assert vb.unseen_absolute_gate(cand_bad)['n_ge_40'] is False

    gates = {'dev_passed': False, 'holdout_passed': True, 'unseen_passed': True}
    assert vb.entry_trial_verdict({}, gates) == 'REJECTED_AT_DEV'
    gates = {'dev_passed': True, 'holdout_passed': False, 'unseen_passed': True}
    assert vb.entry_trial_verdict({}, gates) == 'REJECTED_AT_HOLDOUT'
    gates = {'dev_passed': True, 'holdout_passed': True, 'unseen_passed': False}
    stages = {'unseen': {'candidate': {'n': 40}}}
    assert vb.entry_trial_verdict(stages, gates) == 'REJECTED_AT_UNSEEN'
    stages = {'unseen': {'candidate': {'n': 39}}}
    assert vb.entry_trial_verdict(stages, gates) == 'INSUFFICIENT'
    gates['unseen_passed'] = True
    stages = {'unseen': {'candidate': {'n': 40}}}
    assert vb.entry_trial_verdict(stages, gates) == 'PASS_CANDIDATE'


def test_portfolio_gate_thresholds():
    base = {'validation_ok': True, 'return_pct': 10.0, 'max_drawdown_pct': 10.0}
    cand = {'validation_ok': True, 'return_pct': 9.0, 'max_drawdown_pct': 9.9}
    g = vp.portfolio_gate(base, cand)
    assert g == {'validation_ok': True,
                 'maxdd_reduction_ge_0_10pp': True,
                 'return_retention': True,
                 'return_over_dd_improves': False}
    # 10% return retention boundary is inclusive; ratio must strictly improve
    cand = {'validation_ok': True, 'return_pct': 9.5, 'max_drawdown_pct': 9.0}
    g = vp.portfolio_gate(base, cand)
    assert g['return_retention'] is True
    assert g['return_over_dd_improves'] is True
    # equal return/drawdown ratio does not improve
    cand = {'validation_ok': True, 'return_pct': 9.0, 'max_drawdown_pct': 9.0}
    assert vp.portfolio_gate(base, cand)['return_over_dd_improves'] is False
    # less than 0.10pp drawdown reduction fails
    cand = {'validation_ok': True, 'return_pct': 12.0, 'max_drawdown_pct': 9.95}
    assert vp.portfolio_gate(base, cand)['maxdd_reduction_ge_0_10pp'] is False
    # 89.9% return retention fails
    cand = {'validation_ok': True, 'return_pct': 8.99, 'max_drawdown_pct': 5.0}
    assert vp.portfolio_gate(base, cand)['return_retention'] is False
    # non-positive baseline return must be beaten strictly
    base_neg = {'validation_ok': True, 'return_pct': -2.0,
                'max_drawdown_pct': 10.0}
    assert vp.portfolio_gate(base_neg, {'validation_ok': True,
                                        'return_pct': -1.0,
                                        'max_drawdown_pct': 9.0})[
        'return_retention'] is True
    assert vp.portfolio_gate(base_neg, {'validation_ok': True,
                                        'return_pct': -2.0,
                                        'max_drawdown_pct': 9.0})[
        'return_retention'] is False


def test_portfolio_correlation_causal_and_insufficient():
    times = list(range(30))
    a = [(t, float((i % 3) - 1)) for i, t in enumerate(times)]
    b = [(t, float(((i * 2) % 3) - 1)) for i, t in enumerate(times)]
    now = 29
    rho = ps._correlation(a, b, 30, now)
    assert rho is not None and -1.0 <= rho <= 1.0
    # Values whose availability is after `now` must not affect the result
    a_future = a + [(t, 999.0) for t in range(30, 60)]
    b_future = b + [(t, -999.0) for t in range(30, 60)]
    assert ps._correlation(a_future, b_future, 30, now) == rho
    # Not enough closed overlap -> None (no silent rejection)
    assert ps._correlation(a[:10], b[:10], 30, 9) is None
