#!/usr/bin/env python3
"""V24-T4 statistics, portfolio bootstrap and MTM cross-check (research only)."""
from __future__ import annotations

import math
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / 'tools') not in sys.path:
    sys.path.insert(0, str(ROOT / 'tools'))

from tools import v24_t4_common as c                               # noqa: E402
from tools import v24_t4_engine as eng                             # noqa: E402
from tools.mc_robustness import optimal_block_length, stationary_bootstrap_indices  # noqa: E402
from tools import statistical_validation as sv                     # noqa: E402
from tools import portfolio_bootstrap as pb                        # noqa: E402
from tools import portfolio_mtm as pmt                             # noqa: E402

SEED = c.SEED


def _r_exit_order(trades: list[dict]) -> np.ndarray:
    rows = sorted(trades, key=lambda t: (int(t['exit_ms']), int(t['entry_ms']),
                                         str(t['pair']), str(t['side'])))
    return np.asarray([float(t['r']) for t in rows], dtype=float)


def _maxdd_r(r: np.ndarray) -> float:
    if len(r) == 0:
        return 0.0
    eq = np.cumsum(r)
    peak = np.maximum.accumulate(np.concatenate([[0.0], eq]))[1:]
    return float(np.max(peak - eq))


def bootstrap_ci_mean(rs, reps: int = 2000, seed: int = SEED) -> dict | None:
    r = np.asarray([x for x in rs if x is not None and np.isfinite(x)], dtype=float)
    n = len(r)
    if n < 2:
        return None
    try:
        if n >= 11:
            block = max(1.0, float(optimal_block_length(r)['stationary']))
        else:
            block = float(min(5, n))
    except Exception:
        block = float(min(5, max(1, n)))
    rng = np.random.default_rng(seed)
    idx = stationary_bootstrap_indices(n, block, reps, rng)
    means = r[idx].mean(axis=1)
    return {
        'ci95_low': round(float(np.percentile(means, 2.5)), 6),
        'ci95_high': round(float(np.percentile(means, 97.5)), 6),
        'block': round(float(block), 4),
        'reps': int(reps), 'seed': int(seed),
        'method': 'Politis-Romano stationary bootstrap (geometric)',
    }


def _summary(rs, dates=None, sides=None) -> dict:
    r = np.asarray([x for x in rs if x is not None and np.isfinite(x)], dtype=float)
    out = c.stats_summary(r, dates=dates, sides=sides)
    # Primary max drawdown definition: realised trade sequence ordered by exit.
    rows = list(range(len(r)))
    out['max_drawdown_r_entry_order'] = out.get('max_drawdown_r')
    # Recompute exit ordering only when caller passed already-exit-ordered r.
    out['max_drawdown_r'] = round(_maxdd_r(r), 6) if len(r) else 0.0
    if len(r):
        wins = float(r[r > 0].sum())
        losses = float(-r[r < 0].sum())
        out['profit_factor'] = round(wins / losses, 6) if losses > 0 else None
        out['n'] = int(len(r))
        out['win_pct'] = round(float((r > 0).mean() * 100.0), 4)
        out['expectancy_r'] = round(float(r.mean()), 6)
        out['total_r'] = round(float(r.sum()), 6)
        out['median_r'] = round(float(np.median(r)), 6)
        out['best_r'] = round(float(r.max()), 6)
        out['worst_r'] = round(float(r.min()), 6)
        out['std_r'] = round(float(r.std(ddof=1)), 6) if len(r) > 1 else None
    return out


def _ordered(trades):
    return sorted(trades, key=lambda t: (int(t['exit_ms']), int(t['entry_ms']),
                                          str(t['pair']), str(t['side'])))


def side_metrics(trades, side):
    sub = [t for t in _ordered(trades) if str(t['side']).upper() == side]
    return _summary([t['r'] for t in sub])


def _period_metrics(trades):
    rows = _ordered(trades)
    if not rows:
        return {'n': 0, 'expectancy_r': None, 'profit_factor': None,
                'total_r': 0.0, 'max_drawdown_r': 0.0, 'win_pct': None}
    return _summary([t['r'] for t in rows])


def stream_bundle(trades: list[dict]) -> dict:
    rows = _ordered(trades)
    r = np.asarray([float(t['r']) for t in rows], dtype=float)
    dates = [pd.Timestamp(int(t['entry_ms']), unit='ms', tz='UTC') for t in rows]
    sides = [str(t['side']) for t in rows]
    overall = _summary(r, dates=dates, sides=sides)
    if len(r):
        overall['total_fee_r'] = round(float(sum(t['cost_r'] for t in rows)), 6)
        overall['total_funding_r'] = round(float(sum(t['funding_r'] for t in rows)), 6)
        overall['total_gross_r'] = round(float(sum(t['r_gross'] for t in rows)), 6)
        overall['n_end'] = int(sum(1 for t in rows if t['reason'] == 'End'))
        overall['n_stop'] = int(sum(1 for t in rows if t['reason'] == 'Stop Loss'))
        overall['n_take_profit'] = int(sum(1 for t in rows if t['reason'] == 'Take Profit'))
        overall['gap_through_stop_exits'] = int(sum(1 for t in rows if t.get('gap_through_stop')))
        overall['exits_worse_than_minus_1r'] = int(sum(1 for t in rows if t['r'] < -1.0 - 1e-9))
        overall['funding_complete_trades'] = int(sum(1 for t in rows if t.get('funding_complete')))
        overall['funding_complete_pct'] = round(
            100.0 * sum(1 for t in rows if t.get('funding_complete')) / len(rows), 4)
        overall['ci95_expectancy'] = bootstrap_ci_mean(r)
    split_ms = int(pd.Timestamp(c.HALF_SPLIT_UTC).timestamp() * 1000)
    early = [t for t in rows if int(t['entry_ms']) < split_ms]
    late = [t for t in rows if int(t['entry_ms']) >= split_ms]
    years = {}
    for y in ('2024', '2025', '2026'):
        sub = [t for t in rows if pd.Timestamp(int(t['entry_ms']), unit='ms', tz='UTC').year == int(y)]
        if sub:
            m = _period_metrics(sub)
            m['positive'] = bool(m.get('total_r', 0.0) > 0)
            years[y] = m
    sides_out = {}
    for s in ('LONG', 'SHORT'):
        m = side_metrics(rows, s)
        if m.get('n', 0):
            m['ci95_expectancy'] = bootstrap_ci_mean([t['r'] for t in rows if t['side'] == s])
            sides_out[s] = m
        else:
            sides_out[s] = {'n': 0}
    regimes = {}
    for dim in ('btc_vol_at_decision', 'btc_trend', 'btc_reversal', 'pair_trend'):
        groups = {}
        for t in rows:
            key = t.get(dim)
            if key is None:
                key = 'unknown'
            groups.setdefault(str(key), []).append(t)
        gout = {}
        for key, sub in sorted(groups.items()):
            m = _period_metrics(sub)
            if m.get('n', 0):
                m['ci95_expectancy'] = bootstrap_ci_mean([x['r'] for x in sub])
            gout[key] = m
        regimes[dim] = gout
    return {
        'overall': overall,
        'by_side': sides_out,
        'halves': {'early': _period_metrics(early), 'late': _period_metrics(late)},
        'calendar_years': years,
        'regimes': regimes,
    }


def cost_stress(trades: list[dict]) -> dict:
    rows = _ordered(trades)
    out = {}
    for mult in (1, 2, 3):
        rs = eng.recost(rows, mult)
        m = _summary(rs)
        out[f'{mult}x'] = {
            'fee_per_side_bps': c.FEE_PER_SIDE_BPS * mult,
            'n': m.get('n', 0),
            'expectancy_r': m.get('expectancy_r'),
            'profit_factor': m.get('profit_factor'),
            'total_r': m.get('total_r'),
            'max_drawdown_r': m.get('max_drawdown_r'),
            'win_pct': m.get('win_pct'),
        }
    return out


def bootstrap_portfolio(trades: list[dict], runs: int = 5000,
                        risk_frac: float = 0.01, seed: int = SEED) -> dict:
    rows = _ordered(trades)
    if not rows:
        return {'n': 0, 'runs': runs, 'risk_frac': risk_frac, 'seed': seed}
    df = pd.DataFrame({
        'exit_dt': pd.to_datetime([t['exit_available_dt'] for t in rows], utc=True),
        'entry_dt': pd.to_datetime([t['entry_dt'] for t in rows], utc=True),
        'r': [float(t['r']) for t in rows],
        'pair': [t['pair'] for t in rows],
        'side': [t['side'] for t in rows],
    })
    daily = pb.daily_r(df, bucket_hours=24)
    arr = daily.to_numpy(dtype=float)
    nonzero = int((np.abs(arr) > 0).sum())
    if nonzero < 10:
        block = 5.0
        block_source = 'fallback_fixed_5_day_nonzero_lt_10'
    else:
        try:
            block = max(1.0, float(optimal_block_length(arr)['stationary']))
            block_source = 'politiss_white_optimal_block_length'
        except Exception:
            block = 5.0
            block_source = 'fallback_fixed_5_day_estimator_error'
    p15 = pb.compound_stats(arr, risk_frac, runs, block, 0.15, seed=seed)
    p10 = pb.compound_stats(arr, risk_frac, runs, block, 0.10, seed=seed)
    return {
        'n_trades': int(len(rows)),
        'runs': int(runs), 'risk_frac': float(risk_frac), 'seed': int(seed),
        'bucket_hours': 24,
        'buckets': int(len(daily)),
        'nonzero_days': nonzero,
        'mean_daily_r': round(float(arr.mean()), 6),
        'sd_daily_r': round(float(arr.std(ddof=1)), 6) if len(arr) > 1 else None,
        'block_buckets': round(float(block), 6),
        'block_source': block_source,
        'prob_dd_ge_0p15': float(p15['prob_dd_ge_limit']),
        'prob_dd_ge_0p10': float(p10['prob_dd_ge_limit']),
        'dd_p50': float(p15['dd_p50']),
        'dd_p95': float(p15['dd_p95']),
        'ruin': float(p15['ruin']),
        'term_p05': float(p15['term_p05']),
        'term_p50': float(p15['term_p50']),
    }


def mtm_stream(trades: list[dict], prices: dict, risk_frac: float = 0.01) -> dict:
    rows = _ordered(trades)
    if not rows:
        return {'n_trades': 0, 'risk_frac': risk_frac}
    t = pd.DataFrame([
        {
            'pair': x['pair'],
            'side': 1 if str(x['side']).upper() == 'LONG' else -1,
            'entry': float(x['entry']),
            'risk0': float(x['risk0']),
            'entry_dt': pd.Timestamp(x['entry_dt']).tz_convert('UTC')
            if pd.Timestamp(x['entry_dt']).tzinfo else pd.Timestamp(x['entry_dt'], tz='UTC'),
            'exit_dt': pd.Timestamp(x['exit_available_dt']).tz_convert('UTC')
            if pd.Timestamp(x['exit_available_dt']).tzinfo else pd.Timestamp(x['exit_available_dt'], tz='UTC'),
            'cost_r': float(x['cost_r']),
            'funding_r': float(x['funding_r']),
            'r': float(x['r']),
        } for x in rows
    ])
    entries = {i: r for i, r in zip(t.index, t[['pair', 'side', 'entry', 'risk0',
                                               'entry_dt', 'exit_dt', 'cost_r',
                                               'funding_r', 'r']].to_dict('records'))}
    use_prices = {p: prices[p] for p in sorted(t['pair'].unique()) if p in prices}
    lo = t['entry_dt'].min()
    hi = t['exit_dt'].max()
    grid = pd.DatetimeIndex(sorted(set().union(
        *[s.loc[lo:hi].index for s in use_prices.values()])))
    if len(grid) == 0 or hi > grid[-1]:
        grid = grid.append(pd.DatetimeIndex([hi]))
    state = pmt._run_one(
        entries, use_prices, grid, float(risk_frac), 'per_trade', 0.02,
        3.0, 0.95, 0, 'equity', 6.0)
    state = dict(state)
    state.pop('_ledger', None)
    conc = pb.concurrency(t)
    n_worse = int(sum(1 for x in rows if float(x['r']) < -1.0 - 1e-9))
    gap = int(sum(1 for x in rows if x.get('gap_through_stop')))
    mtm_dd = float(state.get('max_dd_mtm', 0.0))
    real_dd = float(state.get('max_dd_realized', 0.0))
    return {
        'n_trades': int(len(rows)),
        'risk_frac': float(risk_frac),
        'sizing': 'equity (portfolio_mtm._run_one, per_trade 1%)',
        'margin_model': {'leverage': 3.0, 'util_limit': 0.95,
                         'risk_mode': 'per_trade', 'max_positions': 0,
                         'margin': 'cross-notional capacity check in portfolio_mtm._run_one'},
        'max_dd_mtm': mtm_dd,
        'max_dd_realized': real_dd,
        'mtm_over_realised': (mtm_dd / real_dd) if real_dd > 0 else None,
        'final_equity': state.get('final_equity'),
        'realized_cash': state.get('realized_cash'),
        'worst_unrealized_fraction': state.get('worst_unrealized_fraction'),
        'admitted': state.get('admitted'),
        'skipped': state.get('skipped'),
        'skipped_lifecycle': state.get('skipped_lifecycle'),
        'stale_marks': state.get('stale_marks'),
        'late_exits': state.get('late_exits'),
        'stale_entries': state.get('stale_entries'),
        'gap_losses': state.get('gap_losses'),
        'liquidated': state.get('liquidated'),
        'peak_open_positions': state.get('peak_open_positions'),
        'max_r_drawdown': state.get('max_r_drawdown'),
        'oracle': state.get('oracle'),
        'concurrency': conc,
        'exits_worse_than_minus_1r': n_worse,
        'gap_through_stop_exits': gap,
        'funding_r_total': round(float(sum(float(x['funding_r']) for x in rows)), 6),
        'cost_r_total': round(float(sum(float(x['cost_r']) for x in rows)), 6),
        'funding_model_note': ('portfolio_mtm accrues funding on the fixed 8h grid; '
                               'realised P&L reconciles to the trade r which uses '
                               'all settled dynamic-interval funding events'),
    }


def permutation_gate_test(baseline_trades: list[dict], n_perm: int = 10000,
                          seed: int = SEED) -> dict:
    rows = [t for t in baseline_trades if t.get('btc_vol_at_decision') is not None]
    r = np.asarray([float(t['r']) for t in rows], dtype=float)
    labels = np.asarray([str(t['btc_vol_at_decision']) for t in rows], dtype=object)
    high = labels == 'high'
    if len(r) < 4 or high.sum() == 0 or (~high).sum() == 0:
        return {'n': int(len(r)), 'n_high': int(high.sum()), 'p_value': None,
                'note': 'insufficient high/non-high trades for permutation test',
                'per_perm': int(n_perm), 'seed': int(seed)}
    obs = abs(float(r[high].mean() - r[~high].mean()))
    rng = np.random.default_rng(seed)
    ge = 0
    n_high = int(high.sum())
    for _ in range(int(n_perm)):
        idx = rng.permutation(len(r))[:n_high]
        mask = np.zeros(len(r), dtype=bool)
        mask[idx] = True
        stat = abs(float(r[mask].mean() - r[~mask].mean()))
        if stat >= obs - 1e-12:
            ge += 1
    return {
        'test': 'two-sided permutation of btc_vol high label across baseline decision trades, exact gate re-applied',
        'n': int(len(r)), 'n_high': int(high.sum()),
        'mean_high_r': round(float(r[high].mean()), 6),
        'mean_not_high_r': round(float(r[~high].mean()), 6),
        'diff_high_minus_not_high_r': round(float(r[high].mean() - r[~high].mean()), 6),
        'observed_abs_diff': round(float(obs), 6),
        'p_value': round((ge + 1) / (n_perm + 1), 6),
        'per_perm': int(n_perm), 'seed': int(seed),
    }


def multiple_testing(candidate_trades: list[dict], baseline_trades: list[dict],
                     p_primary: float | None, q: float = 0.10,
                     n_trials: int = 107) -> dict:
    r_c = np.asarray([float(t['r']) for t in _ordered(candidate_trades)], dtype=float)
    r_b = np.asarray([float(t['r']) for t in _ordered(baseline_trades)], dtype=float)
    out = {'n_trials_accounting': int(n_trials),
           'trial_count_note': '103 ledger trials at P23 + V24 T1-T4 (4) = 107'}
    if len(r_c) >= 2:
        try:
            out['dsr_candidate'] = sv.deflated_sharpe_ratio(r_c, n_trials=n_trials)
        except Exception as exc:
            out['dsr_candidate'] = {'error': str(exc)}
    if len(r_b) >= 2:
        try:
            out['dsr_baseline'] = sv.deflated_sharpe_ratio(r_b, n_trials=n_trials)
        except Exception as exc:
            out['dsr_baseline'] = {'error': str(exc)}
    # BH-FDR over the reported primary V24-T4 test family (single test here;
    # T1-T3 are separate worktrees / not present in this evidence directory).
    p_list = [float(p_primary)] if p_primary is not None and np.isfinite(p_primary) else []
    if p_list:
        bh = sv.benjamini_hochberg(p_list, q=q)
        bh['names'] = ['V24-T4_primary_high_btc_vol_gate']
        bh['family_note'] = ('single reported V24-T4 primary test; the V24 T1-T4 '
                             'four-test BH adjustment can only be completed when '
                             'T1-T3 primary p-values are combined in review')
        out['bh_fdr'] = bh
    else:
        out['bh_fdr'] = {'m': 0, 'q': q, 'rejected': [], 'adjusted_pvalues': [],
                         'k': 0, 'note': 'no primary p-value available'}
    # CSCV PBO over the two pre-registered streams' monthly R series
    if len(r_c) >= 2 and len(r_b) >= 2:
        rows = list(candidate_trades) + list(baseline_trades)
        months = pd.period_range(
            pd.Timestamp(int(min(t['entry_ms'] for t in rows)), unit='ms').to_period('M'),
            pd.Timestamp(int(max(t['entry_ms'] for t in rows)), unit='ms').to_period('M'),
            freq='M')
        mat = []
        for m in months:
            vals = []
            for stream in (candidate_trades, baseline_trades):
                vals.append(sum(float(t['r']) for t in stream
                                if pd.Timestamp(int(t['entry_ms']), unit='ms').to_period('M') == m))
            mat.append(vals)
        arr = np.asarray(mat, dtype=float)
        if arr.shape[0] >= 2 and np.any(arr.std(axis=0) > 0):
            try:
                pbo = sv.probability_of_backtest_overfitting(arr, n_splits=min(8, 2 * (arr.shape[0] // 2)))
                pbo['periods'] = int(arr.shape[0])
                pbo['columns'] = ['T4-C1', 'T4-BASE']
                pbo['note'] = ('CSCV PBO diagnostics computed on the two pre-registered '
                               'T4 streams (monthly R); the full 107-trial return matrix '
                               'is not present in this isolated worktree')
                out['pbo'] = pbo
            except Exception as exc:
                out['pbo'] = {'error': str(exc)}
        else:
            out['pbo'] = {'error': 'degenerate monthly returns matrix for PBO'}
    return out
