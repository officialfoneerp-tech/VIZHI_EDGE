#!/usr/bin/env python3
"""V24-T2 statistics: metrics, stability tables, cost stress, bootstrap,
multiple-testing diagnostics, portfolio bootstrap and MTM cross-check.

All conventions are the pre-registered ones (T2_PREREGISTRATION.md §4.3-4.4).
Research-only; pure functions plus read-only frozen tool imports.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
for _p in (str(ROOT), str(ROOT / 'tools'), '/home/ubuntu/edge-research-v4',
           '/home/ubuntu/edge-research-v4/tools'):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from tools import mc_robustness as mc  # noqa: E402
from tools import portfolio_bootstrap as pb  # noqa: E402
from tools import statistical_validation as sv  # noqa: E402

SEED = 20261221
FEE_PRIMARY = 0.0007
RISK_GRID = (0.0025, 0.005, 0.01)
PORT_RUNS = 5000
CI_RUNS = 2000
PERM_RUNS = 10000


def sort_trades(trades: list) -> list:
    """Pre-registered ordering: exit_ms ASC, then pair ASC, entry_ms ASC."""
    return sorted(trades, key=lambda t: (int(t['exit_ms']), str(t['pair']),
                                         int(t['entry_ms'])))


def _pf(r: np.ndarray):
    pos = float(r[r > 0].sum())
    neg = float(-r[r < 0].sum())
    if neg > 0:
        return pos / neg
    return None if pos > 0 else 0.0


def max_drawdown_signed(r: np.ndarray) -> float:
    """Signed max drawdown R = min(run - running_max), <= 0 (prereg §4.3)."""
    if r.size == 0:
        return 0.0
    eq = np.cumsum(r)
    peak = np.maximum.accumulate(np.maximum(0.0, eq))
    return float(np.min(eq - peak))


def summary(trades: list, r_key: str = 'r') -> dict:
    tr = sort_trades(trades)
    r = np.array([float(t[r_key]) for t in tr], dtype=float)
    n = int(r.size)
    if n == 0:
        return {'n': 0, 'wins': 0, 'losses': 0, 'win_pct': None,
                'expectancy_r': None, 'profit_factor': None, 'total_r': 0.0,
                'max_drawdown_r': 0.0}
    return {
        'n': n,
        'wins': int((r > 0).sum()),
        'losses': int((r < 0).sum()),
        'win_pct': round(float((r > 0).mean() * 100.0), 4),
        'expectancy_r': float(r.mean()),
        'profit_factor': _pf(r),
        'total_r': float(r.sum()),
        'max_drawdown_r': max_drawdown_signed(r),
        'std_r': float(r.std(ddof=1)) if n > 1 else None,
        'median_r': float(np.median(r)),
    }


def by_side(trades: list) -> dict:
    out = {}
    tr = sort_trades(trades)
    tot_pos = sum(float(t['r']) for t in tr if float(t['r']) > 0)
    tot_neg = sum(-float(t['r']) for t in tr if float(t['r']) < 0)
    for side in ('LONG', 'SHORT'):
        sub = [t for t in tr if t['side'] == side]
        s = summary(sub)
        pos = sum(float(t['r']) for t in sub if float(t['r']) > 0)
        neg = sum(-float(t['r']) for t in sub if float(t['r']) < 0)
        s['gross_profit_share'] = (pos / tot_pos) if tot_pos > 0 else None
        s['gross_loss_share'] = (neg / tot_neg) if tot_neg > 0 else None
        out[side] = s
    return out


def by_year(trades: list) -> dict:
    out = {}
    for t in sort_trades(trades):
        y = str(pd.Timestamp(int(t['entry_ms']), unit='ms', tz='UTC').year)
        out.setdefault(y, []).append(t)
    return {y: summary(v) for y, v in sorted(out.items())}


def year_stability_gate(cand_pooled: list) -> dict:
    table = by_year(cand_pooled)
    buckets = {y: v for y, v in table.items() if v['n'] >= 5}
    if len(buckets) < 2:
        return {'applicable': False, 'passed': True,
                'note': 'fewer than 2 calendar-year buckets with n>=5',
                'n_buckets_n_ge_5': len(buckets),
                'positive_buckets': None, 'positive_share': None,
                'buckets': table}
    pos = sum(1 for v in buckets.values() if v['total_r'] > 0)
    share = pos / len(buckets)
    return {'applicable': True, 'passed': bool(share >= 0.60),
            'n_buckets_n_ge_5': len(buckets), 'positive_buckets': pos,
            'positive_share': share, 'buckets': table}


def halves(trades: list, split_ms=None) -> dict:
    tr = sort_trades(trades)
    if not tr:
        return {'median_entry_ms': None, 'first': {'n': 0},
                'second': {'n': 0}}
    if split_ms is None:
        split_ms = float(np.median([int(t['entry_ms']) for t in tr]))
    first = [t for t in tr if int(t['entry_ms']) <= split_ms]
    second = [t for t in tr if int(t['entry_ms']) > split_ms]
    return {'median_entry_ms': split_ms,
            'first': summary(first), 'second': summary(second)}


def halves_gate(streams: dict) -> dict:
    """streams: dict with keys 'base_a','cand_a','base_b','cand_b',
    'base_pool','cand_pool'."""
    own = {}
    for name, tr in streams.items():
        own[name] = halves(tr)
    cand_positive = all(
        own[k]['first']['n'] > 0 and own[k]['second']['n'] > 0
        and own[k]['first']['expectancy_r'] > 0
        and own[k]['second']['expectancy_r'] > 0
        for k in ('cand_pool', 'cand_a', 'cand_b'))
    pooled_cmp = (
        own['cand_pool']['first']['expectancy_r'] is not None
        and own['base_pool']['first']['expectancy_r'] is not None
        and own['cand_pool']['second']['expectancy_r'] is not None
        and own['base_pool']['second']['expectancy_r'] is not None
        and own['cand_pool']['first']['expectancy_r']
        >= own['base_pool']['first']['expectancy_r']
        and own['cand_pool']['second']['expectancy_r']
        >= own['base_pool']['second']['expectancy_r'])
    # common pooled median (reported; not gated)
    all_entry = [int(t['entry_ms']) for k in ('base_pool', 'cand_pool')
                 for t in streams[k]]
    common_ms = float(np.median(all_entry)) if all_entry else None
    common = {}
    for k in ('base_pool', 'cand_pool'):
        common[k] = halves(streams[k], split_ms=common_ms)
    return {'passed': bool(cand_positive and pooled_cmp),
            'candidate_positive_both_halves_all_streams': bool(cand_positive),
            'pooled_candidate_ge_baseline_both_halves': bool(pooled_cmp),
            'own_median_splits': own,
            'common_pooled_median_ms': common_ms,
            'common_pooled_median_table': common}


def regime_tables(trades: list, label: str) -> dict:
    out = {}
    for key in ('btc_trend', 'btc_vol', 'btc_reversal'):
        groups = {}
        for t in sort_trades(trades):
            v = t.get(key) or 'unknown'
            groups.setdefault(str(v), []).append(t)
        out[key] = {k: summary(v) for k, v in sorted(groups.items())}
    return out


def regime_gate(cand_pool: list, base_pool: list) -> dict:
    c = regime_tables(cand_pool, 'candidate')
    b = regime_tables(base_pool, 'baseline')
    buckets = {}
    ok_a = True
    ok_b = True
    for bucket, s in c['btc_trend'].items():
        if s['n'] < 20:
            buckets[bucket] = {'candidate': s, 'baseline': b['btc_trend'].get(bucket),
                               'gated': False}
            continue
        base_exp = (b['btc_trend'].get(bucket) or {}).get('expectancy_r')
        a = bool(s['expectancy_r'] is not None and s['expectancy_r'] > 0)
        bb = True if base_exp is None else bool(
            s['expectancy_r'] >= base_exp - 0.05)
        ok_a = ok_a and a
        ok_b = ok_b and bb
        buckets[bucket] = {'candidate': s, 'baseline': b['btc_trend'].get(bucket),
                           'gated': True, 'expectancy_positive': a,
                           'not_worse_than_baseline_0p05': bb}
    return {'passed': bool(ok_a and ok_b),
            'all_gated_buckets_positive': bool(ok_a),
            'no_gated_bucket_worse_by_0p05': bool(ok_b),
            'btc_trend_buckets': buckets,
            'table_candidate': c, 'table_baseline': b}


def short_share(trades: list):
    if not trades:
        return None
    n_short = sum(1 for t in trades if t['side'] == 'SHORT')
    return n_short / len(trades)


def mechanism_gate(base_a, base_b, base_pool, cand_a, cand_b, cand_pool) -> dict:
    sa_b, sb_b, sp_b = short_share(base_a), short_share(base_b), short_share(base_pool)
    sa_c, sb_c, sp_c = short_share(cand_a), short_share(cand_b), short_share(cand_pool)
    ok_arm = (None not in (sa_b, sa_c, sb_b, sb_c)
              and sa_c < sa_b and sb_c < sb_b)
    ok_pool = (sp_b is not None and sp_c is not None
               and (sp_b - sp_c) >= 0.05 - 1e-12)
    return {
        'passed': bool(ok_arm and ok_pool),
        'arm_a_short_share_baseline': sa_b, 'arm_a_short_share_candidate': sa_c,
        'arm_b_short_share_baseline': sb_b, 'arm_b_short_share_candidate': sb_c,
        'pooled_short_share_baseline': sp_b, 'pooled_short_share_candidate': sp_c,
        'pooled_short_share_reduction_pp': (None if None in (sp_b, sp_c)
                                            else (sp_b - sp_c) * 100.0),
        'arm_a_lower': bool(sa_b is not None and sa_c is not None and sa_c < sa_b),
        'arm_b_lower': bool(sb_b is not None and sb_c is not None and sb_c < sb_b),
        'pooled_lower_by_ge_5pp': bool(ok_pool),
    }


def cost_stress(trades: list):
    """Re-cost identical trade lists at fee multipliers 1x/2x/3x."""
    out = {}
    for scale in (1.0, 2.0, 3.0):
        key = f'{int(scale)}x'
        rows = [{**t, 'r_stress': float(t['r_gross']) - scale * float(t['fee_r'])
                 - float(t['funding_r'])} for t in trades]
        out[key] = summary(rows, r_key='r_stress')
    return out


def cost_stress_gate(cand_a, cand_b, cand_pool, base_a, base_b, base_pool) -> dict:
    stress = {
        'cand_a': cost_stress(cand_a), 'cand_b': cost_stress(cand_b),
        'cand_pool': cost_stress(cand_pool),
        'base_a': cost_stress(base_a), 'base_b': cost_stress(base_b),
        'base_pool': cost_stress(base_pool),
    }
    ok = True
    checks = {}
    for k in ('cand_a', 'cand_b', 'cand_pool'):
        for scale in ('2x', '3x'):
            s = stress[k][scale]
            cond = bool(s['n'] > 0 and s['expectancy_r'] is not None
                        and s['expectancy_r'] > 0
                        and s['profit_factor'] is not None
                        and s['profit_factor'] > 1.0)
            checks[f'{k}_{scale}'] = {
                'expectancy_r': s['expectancy_r'],
                'profit_factor': s['profit_factor'], 'ok': cond}
            ok = ok and cond
    deltas = {}
    for scale in ('1x', '2x', '3x'):
        deltas[scale] = {
            arm: {
                'expectancy_delta':
                    (stress[f'cand_{arm}'][scale]['expectancy_r']
                     - stress[f'base_{arm}'][scale]['expectancy_r']),
                'pf_delta':
                    (None if stress[f'cand_{arm}'][scale]['profit_factor'] is None
                     or stress[f'base_{arm}'][scale]['profit_factor'] is None
                     else stress[f'cand_{arm}'][scale]['profit_factor']
                     - stress[f'base_{arm}'][scale]['profit_factor']),
            } for arm in ('a', 'b', 'pool')}
    return {'passed': bool(ok), 'checks': checks, 'stress': stress,
            'candidate_minus_baseline': deltas}


def block_len(r: np.ndarray) -> float:
    return float(mc.optimal_block_length(np.asarray(r, float))['stationary'])


def stationary_bootstrap_mean_ci(r: np.ndarray, runs: int = CI_RUNS,
                                 seed: int = SEED) -> dict:
    r = np.asarray(r, dtype=float)
    n = int(r.size)
    if n < 11:
        return {'n': n, 'skipped': 'n<11 for optimal_block_length'}
    block = block_len(r)
    rng = np.random.default_rng(seed)
    idx = mc.stationary_bootstrap_indices(n, block, runs, rng)
    means = r[idx].mean(axis=1)
    return {'n': n, 'block_stationary': block, 'runs': runs, 'seed': seed,
            'ci95_low': float(np.percentile(means, 2.5)),
            'ci95_high': float(np.percentile(means, 97.5)),
            'mean': float(r.mean())}


def daily_r_series(trades: list) -> pd.Series:
    """UTC-calendar-day realised R sums (exit day), full gap-filled range."""
    if not trades:
        return pd.Series(dtype=float)
    df = pd.DataFrame({
        'exit_dt': [pd.Timestamp(int(t['exit_ms']), unit='ms', tz='UTC')
                    for t in trades],
        'r': [float(t['r']) for t in trades],
    })
    return pb.daily_r(df, bucket_hours=24)


def paired_daily_diff_ci(cand_trades: list, base_trades: list,
                         runs: int = CI_RUNS, seed: int = SEED) -> dict:
    c = daily_r_series(cand_trades)
    b = daily_r_series(base_trades)
    if c.empty and b.empty:
        return {'skipped': 'no trades'}
    idx = c.index.union(b.index)
    full = pd.date_range(idx.min(), idx.max(), freq='24h', tz='UTC')
    diff = (c.reindex(full, fill_value=0.0)
            - b.reindex(full, fill_value=0.0)).to_numpy(float)
    block = block_len(diff)
    rng = np.random.default_rng(seed)
    bi = mc.stationary_bootstrap_indices(diff.size, block, runs, rng)
    means = diff[bi].mean(axis=1)
    return {'days': int(diff.size), 'block_stationary': block,
            'runs': runs, 'seed': seed,
            'mean_daily_diff_r': float(diff.mean()),
            'ci95_low': float(np.percentile(means, 2.5)),
            'ci95_high': float(np.percentile(means, 97.5))}


def ci_gate(cand_a, cand_b, cand_pool, base_pool) -> dict:
    ci = {
        'pooled_candidate': stationary_bootstrap_mean_ci(
            np.array([float(t['r']) for t in sort_trades(cand_pool)])),
        'arm_a_candidate': stationary_bootstrap_mean_ci(
            np.array([float(t['r']) for t in sort_trades(cand_a)])),
        'arm_b_candidate': stationary_bootstrap_mean_ci(
            np.array([float(t['r']) for t in sort_trades(cand_b)])),
    }
    paired = paired_daily_diff_ci(cand_pool, base_pool)
    ok = (all(ci[k].get('ci95_low') is not None and ci[k]['ci95_low'] > 0
              for k in ci)
          and paired.get('ci95_low') is not None and paired['ci95_low'] > 0)
    return {'passed': bool(ok), 'trade_level': ci,
            'paired_daily_difference': paired}


def permutation_diff_p(cand_r: np.ndarray, base_r: np.ndarray,
                       n_perm: int = PERM_RUNS, seed: int = SEED) -> dict:
    c = np.asarray(cand_r, float)
    b = np.asarray(base_r, float)
    n_c = c.size
    obs = float(c.mean() - b.mean())
    pool = np.concatenate([c, b])
    rng = np.random.default_rng(seed)
    ge = 0
    for _ in range(int(n_perm)):
        perm = rng.permutation(pool)
        d = perm[:n_c].mean() - perm[n_c:].mean()
        if d >= obs - 1e-12:
            ge += 1
    return {'n_candidate': int(n_c), 'n_baseline': int(b.size),
            'obs_diff_mean_r': obs, 'n_perm': int(n_perm), 'seed': seed,
            'p_one_sided': (ge + 1) / (n_perm + 1.0)}


def multiple_testing(base_a, base_b, base_pool, cand_a, cand_b,
                     cand_pool) -> dict:
    tests = {
        'arm_a': permutation_diff_p([t['r'] for t in sort_trades(cand_a)],
                                    [t['r'] for t in sort_trades(base_a)]),
        'arm_b': permutation_diff_p([t['r'] for t in sort_trades(cand_b)],
                                    [t['r'] for t in sort_trades(base_b)]),
        'pooled': permutation_diff_p([t['r'] for t in sort_trades(cand_pool)],
                                     [t['r'] for t in sort_trades(base_pool)]),
    }
    pvals = [tests['arm_a']['p_one_sided'], tests['arm_b']['p_one_sided'],
             tests['pooled']['p_one_sided']]
    bh = sv.benjamini_hochberg(pvals, q=0.10)
    adj = {'arm_a': bh['adjusted_pvalues'][0],
           'arm_b': bh['adjusted_pvalues'][1],
           'pooled': bh['adjusted_pvalues'][2]}
    sharpes = []
    for tr in (base_a, base_b, cand_a, cand_b):
        r = np.array([float(t['r']) for t in sort_trades(tr)], float)
        sd = float(r.std(ddof=1)) if r.size > 1 else 0.0
        sharpes.append(float(r.mean() / sd) if sd > 1e-15 else 0.0)
    cand_r = np.array([float(t['r']) for t in sort_trades(cand_pool)], float)
    dsr = sv.deflated_sharpe_ratio(cand_r, n_trials=105, trial_sharpes=sharpes)
    dsr_default = sv.deflated_sharpe_ratio(cand_r, n_trials=105,
                                           trial_sr_variance=1.0)
    ok = bool(bh['adjusted_pvalues'][2] <= 0.10 and dsr['dsr'] > 0.50)
    return {
        'passed': ok,
        'bh_q': 0.10, 'bh_m': bh['m'], 'bh_rejected': bh['rejected'],
        'bh_adjusted_pvalues': adj, 'p_raw': {
            k: tests[k]['p_one_sided'] for k in tests},
        'permutation_tests': tests,
        'dsr_n_trials': 105,
        'trial_sharpes_order': ['base_a', 'base_b', 'cand_a', 'cand_b'],
        'trial_sharpes': sharpes,
        'dsr': dsr, 'dsr_conservative_default_variance': dsr_default,
        'gates': {'pooled_bh_adjusted_p_le_0p10':
                  bool(bh['adjusted_pvalues'][2] <= 0.10),
                  'dsr_gt_0p50': bool(dsr['dsr'] > 0.50)},
    }


def monthly_matrix(base_a, base_b, cand_a, cand_b) -> tuple:
    def monthly(tr):
        out = {}
        for t in sort_trades(tr):
            m = pd.Timestamp(int(t['entry_ms']), unit='ms', tz='UTC').strftime('%Y-%m')
            out[m] = out.get(m, 0.0) + float(t['r'])
        return out
    streams = [monthly(x) for x in (base_a, base_b, cand_a, cand_b)]
    months = sorted(set().union(*[set(s) for s in streams]))
    mat = np.zeros((len(months), 4), dtype=float)
    for j, s in enumerate(streams):
        for i, m in enumerate(months):
            mat[i, j] = s.get(m, 0.0)
    return mat, months, ['base_a', 'base_b', 'cand_a', 'cand_b']


def pbo_gate(base_a, base_b, cand_a, cand_b) -> dict:
    mat, months, cols = monthly_matrix(base_a, base_b, cand_a, cand_b)
    if mat.shape[0] < 8:
        return {'passed': False, 'note': 'fewer than 8 months; PBO undefined',
                'pbo': None, 'months': months, 'columns': cols}
    res = sv.probability_of_backtest_overfitting(mat, n_splits=8)
    res.update({'passed': bool(res['pbo'] is not None and res['pbo'] <= 0.50),
                'months': months, 'columns': cols,
                'matrix_shape': list(mat.shape),
                'date_convention': 'calendar month of UTC entry'})
    return res


def portfolio_risk(cand_pool: list, base_pool: list, data_dir,
                   mtm_cache_dir) -> dict:
    out = {'bootstrap': {}, 'mtm': {}}
    for label, trades in (('baseline', base_pool), ('candidate', cand_pool)):
        df = pd.DataFrame(trades).copy()
        df['exit_dt'] = pd.to_datetime(df['exit_ms'], unit='ms', utc=True)
        df['entry_dt'] = pd.to_datetime(df['entry_ms'], unit='ms', utc=True)
        daily = pb.daily_r(df, bucket_hours=24)
        blk = block_len(daily.to_numpy())
        levels = {}
        for risk in RISK_GRID:
            s15 = pb.compound_stats(daily.to_numpy(), risk, PORT_RUNS, blk,
                                    dd_limit=0.15, seed=SEED)
            s10 = pb.compound_stats(daily.to_numpy(), risk, PORT_RUNS, blk,
                                    dd_limit=0.10, seed=SEED)
            levels[f'{risk:.4f}'] = {
                'prob_dd_ge_15': s15['prob_dd_ge_limit'],
                'prob_dd_ge_10': s10['prob_dd_ge_limit'],
                'dd_p50': s15['dd_p50'], 'dd_p95': s15['dd_p95'],
                'ruin': s15['ruin'],
                'prob_terminal_below_start': s15['prob_terminal_below_start'],
                'runs': PORT_RUNS, 'block_buckets': blk, 'seed': SEED,
                'n_daily_buckets': int(daily.size),
            }
        r = np.array([float(t['r']) for t in sort_trades(trades)], float)
        tl = mc.simulate(r, runs=PORT_RUNS, block=block_len(r),
                         scheme='stationary', risk_frac=0.005,
                         dd_limit=0.15, seed=SEED)
        out['bootstrap'][label] = {
            'levels': levels,
            'daily': {'buckets': int(daily.size),
                      'mean_r': float(daily.mean()),
                      'sd_r': float(daily.std()),
                      'block_stationary': blk},
            'trade_level_0p005': tl.as_dict(),
        }
    cand_l = out['bootstrap']['candidate']['levels']['0.0050']
    base_l = out['bootstrap']['baseline']['levels']['0.0050']
    out['headline'] = {
        'risk_frac': 0.005,
        'prob_dd_ge_15_candidate': cand_l['prob_dd_ge_15'],
        'prob_dd_ge_15_baseline': base_l['prob_dd_ge_15'],
        'prob_dd_ge_10_candidate': cand_l['prob_dd_ge_10'],
        'prob_dd_ge_10_baseline': base_l['prob_dd_ge_10'],
        'bootstrap_gate': bool(cand_l['prob_dd_ge_15']
                               <= base_l['prob_dd_ge_15']),
    }
    # ---- MTM cross-check (tools/portfolio_mtm.py conventions) ----
    mtm_cache_dir = Path(mtm_cache_dir)
    binance_dir = mtm_cache_dir / 'binance'
    binance_dir.mkdir(parents=True, exist_ok=True)
    for pair in sorted({t['pair'] for t in cand_pool + base_pool}):
        src = Path(data_dir) / f"{pair.replace('/', '_').replace(':', '-')}_1h.csv.gz"
        dst = binance_dir / src.name
        if not dst.exists():
            dst.symlink_to(src)
    from tools import portfolio_mtm as pmt
    pmt.CACHE = str(mtm_cache_dir)
    pmt.BINANCE_DIR = str(binance_dir)
    for label, trades in (('baseline', base_pool), ('candidate', cand_pool)):
        df = pd.DataFrame(trades).copy()
        df['entry_dt'] = pd.to_datetime(df['entry_ms'], unit='ms', utc=True)
        df['exit_dt'] = pd.to_datetime(df['exit_ms'], unit='ms', utc=True)
        df['side'] = df['side_sign'].astype(int)
        df['cost_r'] = df['fee_r'].astype(float) + df['funding_r'].astype(float)
        df['funding_r'] = df['funding_r'].astype(float)
        df['r'] = df['r'].astype(float)
        sim = pmt.simulate_book(
            df[['pair', 'side', 'entry', 'risk0', 'entry_dt', 'exit_dt',
                'cost_r', 'funding_r', 'r']],
            [0.005], risk_mode='per_trade', risk_budget=0.02, leverage=3.0,
            util=0.95, max_positions=0, sizing='equity')
        lvl = sim['levels']['0.0050']
        lvl.pop('_ledger', None)
        wr = int(sum(1 for t in trades if float(t['r']) < -1.0))
        ratio = (lvl['max_dd_mtm'] / lvl['max_dd_realized']
                 if lvl['max_dd_realized'] else None)
        out['mtm'][label] = {
            'max_dd_mtm': lvl['max_dd_mtm'],
            'max_dd_realized': lvl['max_dd_realized'],
            'mtm_over_realised': ratio,
            'exits_worse_than_minus_1R': wr,
            'admitted': lvl['admitted'],
            'final_equity': lvl['final_equity'],
            'peak_open_positions': lvl['peak_open_positions'],
            'skipped': lvl['skipped'], 'gap_losses': lvl['gap_losses'],
            'liquidated': lvl['liquidated'],
            'worst_unrealized_fraction': lvl['worst_unrealized_fraction'],
            'oracle_replay_error': lvl['oracle']['replay_error'],
            'oracle_identity_holds': lvl['oracle']['identity_holds'],
            'n_trades': sim['n_trades'], 'pairs': sim['pairs'],
            'bars': sim['bars'], 'missing_candle_pairs':
                sim['missing_candle_pairs'],
            'candle_quality': sim['candle_quality'],
            'conventions': {'risk_frac': 0.005, 'leverage': 3.0,
                            'sizing': 'equity', 'risk_mode': 'per_trade',
                            'max_positions': 0},
        }
    mc_ = out['mtm']['candidate']['max_dd_mtm']
    mb_ = out['mtm']['baseline']['max_dd_mtm']
    out['mtm_gate'] = bool(mc_ <= mb_)
    out['mtm_headline'] = {'candidate_max_dd_mtm': mc_,
                           'baseline_max_dd_mtm': mb_}
    out['passed'] = bool(out['headline']['bootstrap_gate']
                         and out['mtm_gate'])
    return out
