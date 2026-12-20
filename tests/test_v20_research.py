"""Regression tests for the V20 research tooling (pure helper functions)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

import v20_c2_drawdown as dd  # noqa: E402
import v20_c2_unseen as vu  # noqa: E402


def test_streak_stats_counts_losing_runs():
    s = dd.streak_stats([1.0, -1.0, -0.5, 2.0, -1.0, -1.0, -1.0, -1.0])
    assert s['max_losing_streak'] == 4
    assert s['runs_ge_6'] == 0
    assert s['n_losses'] == 6
    assert s['n_wins'] == 2


def test_max_drawdown_and_rolling_worst():
    assert dd.max_drawdown_r([1.0, -2.0, 0.5]) == -2.0
    rows = [
        {'r': -1.0, 'exit_available_dt': '2026-01-01T00:00:00+00:00'},
        {'r': -1.0, 'exit_available_dt': '2026-01-02T00:00:00+00:00'},
        {'r': 2.0, 'exit_available_dt': '2026-01-10T00:00:00+00:00'},
    ]
    worst = dd.rolling_worst(rows, 7)
    assert worst['worst_sum_r'] == -2.0


def test_v20_gates_and_verdicts():
    good = {'n': 100, 'exp': 0.1, 'pf': 1.2, 'positive_year_share': 0.75}
    assert all(vu.gate_e1(good).values())
    assert vu.verdict(vu.gate_e1(good), 100) == 'PASS'
    assert vu.verdict(vu.gate_e1(good), 39) == 'INSUFFICIENT'
    bad = {'n': 100, 'exp': -0.1, 'pf': 0.9, 'positive_year_share': 0.2}
    assert vu.verdict(vu.gate_e1(bad), 100) == 'FAIL'
    # filter must beat the unseen baseline expectancy
    g = vu.gate_filter({'n': 100, 'exp': 0.05, 'pf': 1.2,
                        'positive_year_share': 0.8}, 0.0724)
    assert g['beats_unseen_baseline_expectancy'] is False
    assert vu.verdict(g, 100) == 'FAIL'


def test_stats_and_year_buckets():
    rows = [
        {'r': 1.0, 'entry_dt': '2021-01-01T00:00:00+00:00'},
        {'r': -1.0, 'entry_dt': '2021-02-01T00:00:00+00:00'},
        {'r': 2.0, 'entry_dt': '2022-01-01T00:00:00+00:00'},
    ]
    s = vu.stats(rows)
    assert s['n'] == 3
    assert s['pf'] == 3.0
    ys = vu.year_stats(rows)
    # no synthetic year has >= 5 trades
    assert ys['year_buckets_n_ge_5'] == 0
    assert ys['positive_year_share'] is None
