#!/usr/bin/env python3
"""V24-T3 statistics: metrics, bootstrap, DSR/PBO/BH, portfolio risk, MTM.

All functions are deterministic given SEED=20261221. Frozen tool conventions
are used: tools.mc_robustness.optimal_block_length / stationary bootstrap,
tools.portfolio_bootstrap.compound_stats (calendar-day buckets),
tools.portfolio_mtm._run_one via simulate_book, tools.statistical_validation.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

from tools import mc_robustness as mc  # noqa: E402
from tools import portfolio_bootstrap as pb  # noqa: E402
from tools import portfolio_mtm as pm  # noqa: E402
from tools import statistical_validation as sv  # noqa: E402
from tools.v24_t3_core import (  # noqa: E402
    DD_LIMITS, HEADLINE_RISK, PARTIAL_FRAC, PORTFOLIO_RUNS, RISK_GRID,
    SEED, TRADE_BOOT_RUNS, pair_tag,
)


def _clean_scalar(x):
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (np.floating, float)):
        x = float(x)
        if not math.isfinite(x):
            return None
        return x
    return x


def clean_json(obj):
    if isinstance(obj, dict):
        return {str(k): clean_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [clean_json(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return [clean_json(v) for v in obj.tolist()]
    if isinstance(obj, (np.bool_, bool)):
        return bool(obj)
    return _clean_scalar(obj)


def sort_for_drawdown(trades):
    """Headline order: (exit_available_dt, pair, side)."""
    return sorted(trades, key=lambda t: (int(t['exit_ms']), t['pair'], t['side']))


def signed_max_drawdown(r):
    r = np.asarray(r, float)
    if r.size == 0:
        return 0.0
    eq = np.cumsum(r)
    peak = np.maximum.accumulate(np.concatenate([[0.0], eq]))[1:]
    return -float(np.max(peak - eq))


def arm_metrics(trades):
    """n, win%, expectancy R, PF, total R, signed max drawdown R."""
    if not trades:
        return {'n': 0, 'wins': 0, 'losses': 0, 'win_pct': None,
                'expectancy_r': None, 'profit_factor': None,
                'total_r': 0.0, 'max_drawdown_r': 0.0, 'std_r': None,
                'median_r': None, 'best_r': None, 'worst_r': None,
                'avg_bars': None}
    ordered = sort_for_drawdown(trades)
    r = np.array([float(t['r']) for t in ordered], float)
    wins = float(r[r > 0].sum())
    losses = float(-r[r < 0].sum())
    pf = (wins / losses) if losses > 0 else (float('inf') if wins > 0 else 0.0)
    return {
        'n': int(r.size),
        'wins': int((r > 0).sum()),
        'losses': int((r < 0).sum()),
        'win_pct': float((r > 0).mean() * 100.0),
        'expectancy_r': float(r.mean()),
        'profit_factor': float(pf),
        'total_r': float(r.sum()),
        'max_drawdown_r': signed_max_drawdown(r),
        'std_r': float(r.std(ddof=1)) if r.size > 1 else None,
        'median_r': float(np.median(r)),
        'best_r': float(r.max()),
        'worst_r': float(r.min()),
        'avg_bars': float(np.mean([t['bars'] for t in ordered])),
    }


def group_metrics(trades, key_fn):
    out = {}
    buckets = {}
    for t in trades:
        buckets.setdefault(key_fn(t), []).append(t)
    for k in sorted(buckets):
        m = arm_metrics(buckets[k])
        if key_fn.__name__ == 'side_key':
            m['sufficient_n_ge_20'] = bool(m['n'] >= 20)
        out[str(k)] = m
    return out


def side_key(t):
    return t['side']


def year_key(t):
    return int(pd.Timestamp(int(t['entry_ms']), unit='ms', tz='UTC').year)


def stress_metrics(trades, mult):
    rows = []
    for t in trades:
        x = dict(t)
        x['r'] = (float(t['r_gross']) - float(t['funding_r'])
                  - mult * float(t['fee_r']))
        rows.append(x)
    return arm_metrics(rows)


def cost_stress_all(trades_by_arm):
    out = {}
    for arm, trades in trades_by_arm.items():
        out[arm] = {f'{m}x': stress_metrics(trades, m) for m in (1, 2, 3)}
    return out


# ---------------------------------------------------------------------------
# Bootstrap / permutation / multiple testing
# ---------------------------------------------------------------------------

def trade_level_ci(r, reps=TRADE_BOOT_RUNS, seed=SEED):
    r = np.asarray([float(x) for x in r], float)
    r = r[np.isfinite(r)]
    if r.size < 11:
        return {'n': int(r.size), 'error': 'fewer than 11 finite values'}
    block = max(1.0, float(mc.optimal_block_length(r)['stationary']))
    rng = np.random.default_rng(seed)
    idx = mc.stationary_bootstrap_indices(r.size, block, reps, rng)
    means = r[idx].mean(axis=1)
    return {
        'n': int(r.size), 'mean': float(r.mean()), 'block_stationary': block,
        'runs': int(reps), 'seed': int(seed),
        'ci95_low': float(np.quantile(means, 0.025)),
        'ci95_high': float(np.quantile(means, 0.975)),
        'ci95_low_2p5pct': float(np.percentile(means, 2.5)),
        'ci95_high_97p5pct': float(np.percentile(means, 97.5)),
    }


def paired_signflip_permutation(diffs, n_perm=10000, seed=SEED, chunk=2000):
    """One-sided sign-flip permutation test H1: mean paired diff > 0."""
    d = np.asarray([float(x) for x in diffs], float)
    d = d[np.isfinite(d)]
    n = int(d.size)
    if n == 0:
        return {'n': 0, 'error': 'no paired differences'}
    obs = float(d.mean())
    rng = np.random.default_rng(seed)
    ge = 0
    done = 0
    while done < n_perm:
        size = min(chunk, n_perm - done)
        signs = rng.integers(0, 2, size=(size, n), dtype=np.int8) * 2 - 1
        means = (signs.astype(np.float64) * d[None, :]).mean(axis=1)
        ge += int((means >= obs - 1e-12).sum())
        done += size
    return {
        'n': n, 'obs_diff_mean_r': obs, 'n_perm': int(n_perm),
        'seed': int(seed), 'n_ge_obs': int(ge),
        'p_one_sided': float((ge + 1) / (n_perm + 1)),
    }


def multiple_testing(cand_r, base_r, cand_trades, base_trades):
    """DSR (n_trials=106), BH-FDR over the single primary contrast, PBO."""
    cr = np.asarray([float(x) for x in cand_r], float)
    br = np.asarray([float(x) for x in base_r], float)
    sr_c = float(cr.mean() / cr.std(ddof=1)) if cr.size > 1 and cr.std(ddof=1) > 0 else 0.0
    sr_b = float(br.mean() / br.std(ddof=1)) if br.size > 1 and br.std(ddof=1) > 0 else 0.0
    dsr_decision = sv.deflated_sharpe_ratio(
        cr, n_trials=106, trial_sharpes=[sr_b, sr_c])
    dsr_default = sv.deflated_sharpe_ratio(
        cr, n_trials=106, trial_sr_variance=1.0)
    dsr_zero = sv.probabilistic_sharpe_ratio(cr, sr_benchmark=0.0)

    # Paired trade-level contrast (entries identical across arms)
    def key(t):
        return (t['pair'], t['side'], int(t['entry_ms']))
    cb = {key(t): t for t in base_trades}
    paired = []
    for t in cand_trades:
        b = cb[key(t)]
        paired.append((t, b))
    diffs = [float(a['r']) - float(b['r']) for a, b in paired]
    perm = paired_signflip_permutation(diffs, n_perm=10000, seed=SEED)
    bh = sv.benjamini_hochberg([perm['p_one_sided']], q=0.10)
    adj_p = float(bh['adjusted_pvalues'][0])
    bh_rejected = bool(bh['rejected'][0])

    # PBO diagnostic: calendar-month net-R matrix of the two arms (UTC entry)
    months = sorted(set(
        [pd.Timestamp(int(t['entry_ms']), unit='ms', tz='UTC').strftime('%Y-%m')
         for t in list(cand_trades) + list(base_trades)]))
    if months:
        all_months = pd.period_range(months[0], months[-1], freq='M').astype(str).tolist()
    else:
        all_months = []
    def monthly(trades):
        s = {m: 0.0 for m in all_months}
        for t in trades:
            m = pd.Timestamp(int(t['entry_ms']), unit='ms', tz='UTC').strftime('%Y-%m')
            s[m] = s.get(m, 0.0) + float(t['r'])
        return [s[m] for m in all_months]
    pbo = None
    try:
        mat = np.column_stack([monthly(base_trades), monthly(cand_trades)])
        pbo = sv.probability_of_backtest_overfitting(mat, n_splits=8)
        pbo['columns'] = ['base', 'cand']
        pbo['n_periods'] = int(mat.shape[0])
        pbo['months'] = all_months
        pbo['date_convention'] = 'calendar month of UTC entry'
        pbo['note'] = ('diagnostic only (two columns; degenerate weakly '
                       'informative CSCV); no standalone gate')
    except Exception as exc:                     # noqa: BLE001
        pbo = {'error': f'{type(exc).__name__}: {exc}', 'diagnostic_only': True}

    return {
        'n_trials': 106,
        'trial_sharpes_order': ['base', 'cand'],
        'trial_sharpes': [sr_b, sr_c],
        'dsr': {
            'dsr': float(dsr_decision['dsr']),
            'psr_vs_zero': float(dsr_decision['psr_vs_zero']),
            'sr': float(dsr_decision['sr']),
            'expected_max_sr': float(dsr_decision['expected_max_sr']),
            'n_trials': 106,
            'trial_sr_variance': float(dsr_decision['trial_sr_variance']),
            'trial_sr_variance_source': dsr_decision['trial_sr_variance_source'],
            'n': int(dsr_decision['n']),
            'skew': float(dsr_decision['skew']),
            'kurtosis': float(dsr_decision['kurtosis']),
        },
        'dsr_conservative_default_variance': {
            'dsr': float(dsr_default['dsr']),
            'psr_vs_zero': float(dsr_default['psr_vs_zero']),
            'expected_max_sr': float(dsr_default['expected_max_sr']),
            'trial_sr_variance': 1.0,
            'trial_sr_variance_source': dsr_default['trial_sr_variance_source'],
            'diagnostic_only': True,
        },
        'psr_vs_zero_informational': {
            'psr': float(dsr_zero['psr']),
            'note': 'skill-floor 0.10 figure is informational only, never a gate',
        },
        'paired_permutation': perm,
        'bh': {
            'm': 1, 'q': 0.10, 'p_values': [perm['p_one_sided']],
            'adjusted_pvalues': [adj_p], 'rejected': [bh_rejected],
            'adj_p_le_0p10': bool(adj_p <= 0.10),
        },
        'pbo_diagnostic': pbo,
        'dsr_gt_0p50': bool(float(dsr_decision['dsr']) > 0.50),
    }


# ---------------------------------------------------------------------------
# Leg-level calendar-day portfolio bootstrap
# ---------------------------------------------------------------------------

def build_leg_rows(trades):
    rows = []
    for t in trades:
        rows.append({
            'pair': t['pair'], 'side': t['side'], 'trade_key':
                (t['pair'], t['side'], int(t['entry_ms'])),
            'leg': 1, 'entry_dt': t['entry_dt'],
            'realized_dt': t['partial_exit_available_dt'],
            'realized_ms': int(t['partial_exit_ms']),
            'r': float(t['leg1_r']),
        })
        rows.append({
            'pair': t['pair'], 'side': t['side'], 'trade_key':
                (t['pair'], t['side'], int(t['entry_ms'])),
            'leg': 2, 'entry_dt': t['entry_dt'],
            'realized_dt': t['exit_available_dt'],
            'realized_ms': int(t['exit_ms']),
            'r': float(t['leg2_r']),
        })
    return rows


def daily_realized_r(leg_rows, bucket_hours=24):
    d = pd.DataFrame(leg_rows)
    if d.empty:
        return pd.Series(dtype=float)
    dt = pd.to_datetime(d['realized_dt'], utc=True)
    bucket = dt.dt.floor(f'{int(bucket_hours)}h')
    s = d.groupby(bucket)['r'].sum().sort_index()
    full = pd.date_range(s.index.min(), s.index.max(),
                         freq=f'{int(bucket_hours)}h', tz='UTC')
    return s.reindex(full, fill_value=0.0)


def portfolio_bootstrap(leg_rows, risk_grid=RISK_GRID, runs=PORTFOLIO_RUNS,
                        dd_limits=DD_LIMITS, seed=SEED):
    daily = daily_realized_r(leg_rows, 24)
    arr = daily.to_numpy(float)
    block = max(1.0, float(mc.optimal_block_length(arr)['stationary']))
    levels = {}
    for risk in risk_grid:
        base_stats = None
        for limit in dd_limits:
            cs = pb.compound_stats(arr, float(risk), int(runs), block,
                                   float(limit), seed=seed)
            if base_stats is None:
                base_stats = {
                    'runs': int(cs['runs']), 'risk_frac': float(cs['risk_frac']),
                    'block_buckets': float(cs['block_buckets']),
                    'dd_p50': float(cs['dd_p50']), 'dd_p95': float(cs['dd_p95']),
                    'ruin': float(cs['ruin']),
                    'prob_terminal_below_start': float(cs['prob_terminal_below_start']),
                    'seed': int(seed), 'n_daily_buckets': int(arr.size),
                }
            base_stats[f'prob_dd_ge_{int(round(limit * 100))}'] = float(
                cs['prob_dd_ge_limit'])
        levels[f'{risk:.4f}'] = base_stats
    return {
        'levels': levels,
        'daily': {
            'bucket_hours': 24, 'buckets': int(arr.size),
            'mean_r': float(arr.mean()), 'sd_r': float(arr.std()),
            'block_stationary': block,
            'first_bucket': str(daily.index.min()) if arr.size else None,
            'last_bucket': str(daily.index.max()) if arr.size else None,
            'realisation': ('calendar-day UTC buckets by leg realisation '
                            '(partial leg at t1, residual at t2)'),
        },
    }


def trade_level_bootstrap_compare(trades, risk_grid=RISK_GRID, runs=PORTFOLIO_RUNS,
                                  dd_limits=DD_LIMITS, seed=SEED):
    ordered = sort_for_drawdown(trades)
    r = np.array([float(t['r']) for t in ordered], float)
    if r.size < 11:
        return {'error': 'fewer than 11 trades', 'n_trades': int(r.size)}
    block = max(1.0, float(mc.optimal_block_length(r)['stationary']))
    out = {'n_trades': int(r.size), 'block': block, 'scheme': 'stationary',
           'runs': int(runs), 'seed': int(seed), 'levels': {}}
    for risk in risk_grid:
        lv = None
        for limit in dd_limits:
            res = mc.simulate(r, runs=int(runs), block=block, scheme='stationary',
                              risk_frac=float(risk), dd_limit=float(limit),
                              seed=seed)
            if lv is None:
                lv = {
                    'expectancy': float(res.expectancy),
                    'p05': float(res.p05), 'p50': float(res.p50),
                    'p95': float(res.p95), 'dd_p50': float(res.dd_p50),
                    'dd_p95': float(res.dd_p95),
                    'prob_ruin': float(res.prob_ruin),
                    'prob_terminal_below_start': float(res.prob_terminal_below_start),
                    'prob_exp_le_0': float(res.prob_exp_le_0),
                }
            lv[f'prob_dd_ge_{int(round(limit * 100))}'] = float(res.prob_dd_ge_limit)
        out['levels'][f'{risk:.4f}'] = lv
    return out


# ---------------------------------------------------------------------------
# MTM cross-check using tools/portfolio_mtm.py conventions
# ---------------------------------------------------------------------------

def _mtm_frame(trades, arm):
    rows = []
    if arm == 'baseline':
        for t in trades:
            rows.append({
                'pair': t['pair'], 'side': t['side'], 'entry': t['entry'],
                'risk0': t['risk0'], 'entry_dt': t['entry_dt'],
                'exit_dt': t['exit_available_dt'], 'r': t['r'],
                'r_gross': t['r_gross'],
                'cost_r': float(t['fee_r']) + float(t['funding_r']),
                'funding_r': float(t['funding_r']),
            })
    else:
        for t in trades:
            const = float(t['fee_r_1']) + float(t['funding_r_1'])
            rows.append({
                'pair': t['pair'], 'side': t['side'], 'entry': t['entry'],
                'risk0': t['risk0'], 'entry_dt': t['entry_dt'],
                'exit_dt': t['partial_exit_available_dt'],
                'r': float(t['leg1_r']), 'r_gross': float(t['r_gross_1']),
                'cost_r': const, 'funding_r': float(t['funding_r_1']),
            })
            const2 = float(t['fee_r_2']) + float(t['funding_r_2'])
            rows.append({
                'pair': t['pair'], 'side': t['side'], 'entry': t['entry'],
                'risk0': t['risk0'], 'entry_dt': t['entry_dt'],
                'exit_dt': t['exit_available_dt'],
                'r': float(t['leg2_r']), 'r_gross': float(t['r_gross_2']),
                'cost_r': const2, 'funding_r': float(t['funding_r_2']),
            })
    return pd.DataFrame(rows)


def _peak_open_trades(trades):
    ev = []
    for t in trades:
        ev.append((int(t['entry_ms']), 1))
        ev.append((int(t['exit_ms']), -1))
    ev.sort(key=lambda x: (x[0], -x[1]))
    cur = peak = 0
    for _, d in ev:
        cur += d
        peak = max(peak, cur)
    return int(peak)


def run_mtm(trades, data_dir, arm):
    """Mark-to-market portfolio replay with frozen portfolio_mtm conventions.

    Baseline: one full-size position per trade at 0.5% risk.
    Candidate: two half-size legs (0.25% risk each; total 0.5% per entry),
    the partial leg closing at t1 and the residual at t2.
    """
    risk_row = HEADLINE_RISK if arm == 'baseline' else HEADLINE_RISK * PARTIAL_FRAC
    df = _mtm_frame(trades, arm)
    data_dir = Path(data_dir)
    orig_paths = pm.candle_paths
    pm.candle_paths = lambda pair: [str(data_dir / f'{pair_tag(pair)}_1h.csv.gz')]
    try:
        sim = pm.simulate_book(
            df, [risk_row], risk_mode='per_trade', risk_budget=0.02,
            leverage=3.0, max_positions=0, sizing='equity',
            max_stale_hours=6.0)
    finally:
        pm.candle_paths = orig_paths
    lvl = sim['levels'][f'{risk_row:.4f}']
    dd = float(lvl['max_dd_mtm'])
    ddr = float(lvl['max_dd_realized'])
    ledger = lvl.get('_ledger') or []
    ledger_gap = sum(1 for x in ledger if float(x.get('r_gross', 0.0)) < -1.005)
    return {
        'risk_row_frac': float(risk_row),
        'risk_per_trade_total_frac': float(
            risk_row if arm == 'baseline' else risk_row * 2.0),
        'leverage': 3.0, 'sizing': 'equity', 'risk_mode': 'per_trade',
        'max_positions': 0, 'max_stale_hours': 6.0,
        'max_dd_mtm': dd, 'max_dd_realized': ddr,
        'mtm_over_realised': (float(dd / ddr) if ddr > 0 else None),
        'exits_worse_than_minus_1R': int(
            sum(1 for t in trades if float(t['r']) < -1.0)),
        'ledger_gap_losses_r_gross_lt_minus_1p005': int(ledger_gap),
        'gap_losses': int(lvl['gap_losses']),
        'admitted': int(lvl['admitted']),
        'final_equity': float(lvl['final_equity']),
        'realized_cash': float(lvl['realized_cash']),
        'peak_open_positions': int(lvl['peak_open_positions']),
        'peak_open_trades_unique': _peak_open_trades(trades),
        'skipped': lvl['skipped'],
        'skipped_lifecycle': lvl['skipped_lifecycle'],
        'worst_unrealized_fraction': float(lvl['worst_unrealized_fraction']),
        'stale_marks': int(lvl['stale_marks']),
        'late_exits': int(lvl['late_exits']),
        'stale_entries': int(lvl['stale_entries']),
        'liquidated': bool(lvl['liquidated']),
        'oracle_identity_holds': bool(lvl['oracle']['identity_holds']),
        'oracle_replay_error': float(lvl['oracle']['replay_error']),
        'oracle_ledger_identity_error': float(lvl['oracle']['ledger_identity_error']),
        'n_rows': int(len(df)),
        'n_trades': int(len(trades)),
        'pairs': int(sim['pairs']),
        'bars': int(sim['bars']),
        'candle_quality': sim['candle_quality'],
        'missing_candle_pairs': sim['missing_candle_pairs'],
        'conventions_note': (
            'tools/portfolio_mtm.py simulate_book (_run_one); 1h candles '
            'mark-to-market at each bar close; leverage 3.0; equity sizing; '
            'max_positions 0; max_stale_hours 6.0; funding accrual on the '
            "tool's 8h grid approximation; realised trade P&L uses recorded "
            'fee+dynamic funding.'),
    }
