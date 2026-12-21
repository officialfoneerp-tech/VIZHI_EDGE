#!/usr/bin/env python3
"""Reusable statistical validation standard (V22 P1-5).

Pure functions, no network/database/strategy imports. Implements:

* trade-stream summary (n, win %, expectancy R, PF, total R, max DD, loss
  streak, monthly distribution, long/short split, 1x/2x/3x cost stress);
* Probabilistic Sharpe Ratio and Deflated Sharpe Ratio (Bailey & Lopez de
  Prado) using trial count and cross-trial Sharpe variance;
* Benjamini-Hochberg FDR control (q default 0.10);
* CSCV Probability of Backtest Overfitting (Bailey et al. 2016).

These are reporting/diagnostic tools. They do not qualify or promote a
strategy and they do not modify any strategy, risk or paper state.
"""
from __future__ import annotations

import math
from itertools import combinations
from statistics import NormalDist

import numpy as np

_NORMAL = NormalDist()
EULER_MASCHERONI = 0.5772156649015329


def _r_array(r):
    a = np.asarray(r, dtype=float)
    a = a[np.isfinite(a)]
    return a


def _pf(r):
    wins = float(r[r > 0].sum())
    losses = float(-r[r < 0].sum())
    if losses <= 0:
        return None if wins > 0 else 0.0
    return wins / losses


def _max_drawdown_r(r):
    if r.size == 0:
        return 0.0
    equity = np.cumsum(r)
    peak = np.maximum.accumulate(np.concatenate([[0.0], equity]))[1:]
    return float(np.max(peak - equity))


def _max_loss_streak(r):
    best = cur = 0
    for x in r:
        if x < 0:
            cur += 1
            best = max(best, cur)
        else:
            cur = 0
    return int(best)


def summarize_r(r, dates=None, sides=None, cost_r=None):
    """Full standard trade-stream report on R multiples.

    `cost_r` is the per-trade cost component at 1x (already included in `r`).
    Stress multiplies that component by 2x/3x: r_stressed = r - (m-1)*cost_r.
    """
    a = _r_array(r)
    n = int(a.size)
    out = {
        'n': n,
        'wins': int((a > 0).sum()),
        'losses': int((a < 0).sum()),
        'win_pct': round(float((a > 0).mean() * 100), 4) if n else None,
        'expectancy_r': round(float(a.mean()), 6) if n else None,
        'profit_factor': (None if _pf(a) is None else
                          round(float(_pf(a)), 6)) if n else None,
        'total_r': round(float(a.sum()), 6),
        'max_drawdown_r': round(_max_drawdown_r(a), 6),
        'max_consecutive_losses': _max_loss_streak(a),
        'best_trade_r': round(float(a.max()), 6) if n else None,
        'worst_trade_r': round(float(a.min()), 6) if n else None,
        'std_r': round(float(a.std(ddof=1)), 6) if n > 1 else None,
    }
    if dates is not None:
        d = np.asarray(dates, dtype=object)
        monthly = {}
        if len(d) == len(np.asarray(r)):
            keep = np.isfinite(np.asarray(r, dtype=float))
            for dt, x in zip(d[keep], a):
                key = str(dt)[:7]
                slot = monthly.setdefault(key, {'n': 0, 'total_r': 0.0})
                slot['n'] += 1
                slot['total_r'] = round(slot['total_r'] + float(x), 6)
        for slot in monthly.values():
            slot['expectancy_r'] = round(
                slot['total_r'] / slot['n'], 6) if slot['n'] else None
        out['monthly'] = monthly
    if sides is not None:
        s = np.asarray(sides, dtype=object)
        if len(s) == len(np.asarray(r)):
            keep = np.isfinite(np.asarray(r, dtype=float))
            split = {}
            for side, x in zip(s[keep], a):
                key = str(side).upper()
                slot = split.setdefault(key, {'n': 0, 'total_r': 0.0})
                slot['n'] += 1
                slot['total_r'] = round(slot['total_r'] + float(x), 6)
            for key, slot in split.items():
                slot['expectancy_r'] = round(
                    slot['total_r'] / slot['n'], 6) if slot['n'] else None
                slot['win_pct'] = round(
                    100.0 * sum(1 for side, x in zip(s[keep], a)
                                if str(side).upper() == key and x > 0)
                    / slot['n'], 4) if slot['n'] else None
            out['long_short'] = split
    if cost_r is not None:
        c = np.asarray(cost_r, dtype=float)
        if c.ndim == 0:
            c = np.full(len(np.asarray(r, dtype=float)), float(c))
        if len(c) == len(np.asarray(r, dtype=float)):
            keep = np.isfinite(np.asarray(r, dtype=float))
            c = c[keep]
            stress = {}
            for mult in (1, 2, 3):
                stressed = a - (mult - 1) * c
                stress[f'{mult}x'] = {
                    'expectancy_r': round(float(stressed.mean()), 6) if n else None,
                    'total_r': round(float(stressed.sum()), 6),
                    'profit_factor': (None if _pf(stressed) is None else
                                      round(float(_pf(stressed)), 6)) if n else None,
                }
            out['cost_stress'] = stress
    return out


def _sharpe_moments(returns):
    r = _r_array(returns)
    n = int(r.size)
    if n < 2:
        raise ValueError('need at least 2 finite returns')
    mu = float(r.mean())
    sd = float(r.std(ddof=1))
    if sd <= 0:
        raise ValueError('returns have zero variance')
    sr = mu / sd
    centered = r - mu
    m2 = float(np.mean(centered ** 2))
    m3 = float(np.mean(centered ** 3))
    m4 = float(np.mean(centered ** 4))
    skew = m3 / (m2 ** 1.5) if m2 > 0 else 0.0
    kurt = m4 / (m2 ** 2) if m2 > 0 else 3.0
    return {'n': n, 'mean': mu, 'std': sd, 'sr': sr,
            'skew': float(skew), 'kurtosis': float(kurt)}


def probabilistic_sharpe_ratio(returns, sr_benchmark=0.0):
    """PSR: probability that true per-period Sharpe exceeds benchmark."""
    m = _sharpe_moments(returns)
    sr = m['sr']
    denom = 1.0 - m['skew'] * sr + (m['kurtosis'] - 1.0) / 4.0 * sr ** 2
    if denom <= 0:
        raise ValueError('PSR denominator non-positive (degenerate moments)')
    z = (sr - float(sr_benchmark)) * math.sqrt(m['n'] - 1) / math.sqrt(denom)
    return {
        'psr': float(_NORMAL.cdf(z)),
        'z': float(z),
        'sr_benchmark': float(sr_benchmark),
        'sr': float(sr),
        'n': m['n'],
        'skew': m['skew'],
        'kurtosis': m['kurtosis'],
    }


def expected_max_sharpe(n_trials, trial_sr_variance=1.0):
    """Expected maximum per-period Sharpe under N independent null trials."""
    n = max(1, int(n_trials))
    var = max(0.0, float(trial_sr_variance))
    if n == 1 or var == 0:
        return 0.0
    a = _NORMAL.inv_cdf(1.0 - 1.0 / n)
    b = _NORMAL.inv_cdf(1.0 - 1.0 / (n * math.e))
    return math.sqrt(var) * (
        (1.0 - EULER_MASCHERONI) * a + EULER_MASCHERONI * b)


def deflated_sharpe_ratio(returns, n_trials, trial_sr_variance=None,
                          trial_sharpes=None):
    """Deflated Sharpe Ratio: PSR against the expected max of N null trials.

    Supply either `trial_sharpes` (Sharpe ratios of the tested configurations,
    per-period units) or `trial_sr_variance` in the same per-period units.
    When neither is supplied, variance 1.0 is used as a documented conservative
    fallback and reported as `trial_sr_variance_source='default_conservative'`.
    """
    m = _sharpe_moments(returns)
    source = 'supplied_variance'
    if trial_sharpes is not None:
        ts = np.asarray(trial_sharpes, dtype=float)
        ts = ts[np.isfinite(ts)]
        if ts.size < 2:
            raise ValueError('trial_sharpes needs at least 2 finite values')
        variance = float(np.var(ts, ddof=1))
        source = 'trial_sharpes'
    elif trial_sr_variance is not None:
        variance = float(trial_sr_variance)
    else:
        variance = 1.0
        source = 'default_conservative'
    sr0 = expected_max_sharpe(n_trials, variance)
    psr = probabilistic_sharpe_ratio(returns, sr_benchmark=sr0)
    psr_zero = probabilistic_sharpe_ratio(returns, sr_benchmark=0.0)
    return {
        'dsr': psr['psr'],
        'psr_vs_zero': psr_zero['psr'],
        'sr': m['sr'],
        'expected_max_sr': float(sr0),
        'sr_benchmark': float(sr0),
        'n_trials': int(n_trials),
        'trial_sr_variance': variance,
        'trial_sr_variance_source': source,
        'n': m['n'],
        'skew': m['skew'],
        'kurtosis': m['kurtosis'],
    }


def benjamini_hochberg(pvals, q=0.10):
    """Benjamini-Hochberg FDR control; returns rejections and adjusted p."""
    p = np.asarray(pvals, dtype=float)
    if p.ndim != 1:
        raise ValueError('pvals must be 1-D')
    m = int(p.size)
    if m == 0:
        return {'m': 0, 'q': float(q), 'rejected': [],
                'adjusted_pvalues': [], 'k': 0}
    if np.any(~np.isfinite(p)) or np.any(p < 0) or np.any(p > 1):
        raise ValueError('p-values must be finite in [0, 1]')
    order = np.argsort(p, kind='mergesort')
    ranked = p[order]
    ranks = np.arange(1, m + 1, dtype=float)
    raw_adj = ranked * m / ranks
    # Enforce monotonicity from the largest rank down.
    adj_sorted = np.minimum.accumulate(raw_adj[::-1])[::-1]
    adj_sorted = np.clip(adj_sorted, 0.0, 1.0)
    thresholds = float(q) * ranks / m
    passed = ranked <= thresholds
    k = int(np.max(np.where(passed)[0]) + 1) if np.any(passed) else 0
    reject = np.zeros(m, dtype=bool)
    if k:
        reject[order[:k]] = True
    adj = np.empty(m, dtype=float)
    adj[order] = adj_sorted
    return {
        'm': m, 'q': float(q),
        'rejected': [bool(x) for x in reject],
        'adjusted_pvalues': [float(x) for x in adj],
        'k': k,
        'threshold_at_k': (float(thresholds[k - 1]) if k else None),
    }


def _perf_sharpe(block):
    # block: (T, N) -> per-column mean/std, degenerate std falls back to mean.
    mu = block.mean(axis=0)
    sd = block.std(axis=0, ddof=1)
    out = np.where(sd > 1e-12, mu / np.where(sd > 1e-12, sd, 1.0), mu)
    return out


def probability_of_backtest_overfitting(returns_matrix, n_splits=8):
    """CSCV PBO (Bailey et al. 2016) on a (periods x trials) matrix.

    `returns_matrix[t, j]` is trial j's return in period t. Splits time into
    `n_splits` contiguous blocks (even), evaluates all balanced IS/OOS splits,
    picks the IS-best trial and records its OOS relative rank. PBO is the share
    of splits where the IS-best trial ranks in the bottom half OOS.
    """
    arr = np.asarray(returns_matrix, dtype=float)
    if arr.ndim != 2:
        raise ValueError('returns_matrix must be 2-D (periods x trials)')
    t, n = arr.shape
    if n < 2:
        raise ValueError('need at least 2 trials')
    s = min(int(n_splits), t)
    if s % 2:
        s -= 1
    if s < 2:
        raise ValueError('need at least 2 time blocks')
    blocks = [np.asarray(b) for b in np.array_split(np.arange(t), s)]
    logits, ranks = [], []
    for combo in combinations(range(s), s // 2):
        is_idx = np.concatenate([blocks[i] for i in combo])
        oos_idx = np.concatenate([blocks[i] for i in range(s)
                                  if i not in combo])
        is_perf = _perf_sharpe(arr[is_idx, :])
        oos_perf = _perf_sharpe(arr[oos_idx, :])
        best = int(np.argmax(is_perf))
        best_oos = oos_perf[best]
        less = int(np.sum(oos_perf < best_oos))
        equal = int(np.sum(oos_perf == best_oos))
        # average relative rank in (0, 1)
        rel = (less + 0.5 * equal + 0.5) / (n + 1.0)
        rel = min(max(rel, 1e-9), 1.0 - 1e-9)
        logit = math.log(rel / (1.0 - rel))
        logits.append(logit)
        ranks.append(rel)
    return {
        'pbo': float(np.mean([x <= 0.0 for x in logits])) if logits else None,
        'splits': len(logits),
        'n_trials': n,
        'n_periods': t,
        'median_relative_rank': float(np.median(ranks)) if ranks else None,
        'mean_logit': float(np.mean(logits)) if logits else None,
    }


def multiple_testing_report(returns_by_trial, pvalues, q=0.10,
                            n_trials=None):
    """Convenience report combining BH-FDR and DSR across named trials."""
    names = list(returns_by_trial)
    p = list(pvalues)
    if len(names) != len(p):
        raise ValueError('returns_by_trial and pvalues must align')
    bh = benjamini_hochberg(p, q=q)
    sharpes = []
    for name in names:
        try:
            sharpes.append(_sharpe_moments(returns_by_trial[name])['sr'])
        except ValueError:
            sharpes.append(0.0)
    n = int(n_trials if n_trials is not None else len(names))
    dsr = {}
    for name in names:
        try:
            dsr[name] = deflated_sharpe_ratio(
                returns_by_trial[name], n, trial_sharpes=sharpes)
        except ValueError as exc:
            dsr[name] = {'error': str(exc)}
    return {
        'benjamini_hochberg': {**bh, 'names': names},
        'deflated_sharpe': dsr,
        'n_trials': n,
        'q': float(q),
    }


if __name__ == '__main__':
    import argparse
    import json
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', default=None)
    args = ap.parse_args()
    demo = summarize_r([1.0, -1.0, 2.0, -1.0, 0.5],
                       dates=['2026-01-01', '2026-01-02', '2026-02-01',
                              '2026-02-02', '2026-02-03'],
                       sides=['LONG', 'SHORT', 'LONG', 'SHORT', 'LONG'],
                       cost_r=0.1)
    out = {'summary': demo,
           'bh': benjamini_hochberg([0.001, 0.04, 0.2, 0.8], q=0.10),
           'dsr': deflated_sharpe_ratio(
               [0.1, -0.05, 0.12, 0.03, -0.02, 0.08, 0.11, 0.04, -0.01,
                0.09, 0.06, 0.02], n_trials=20, trial_sr_variance=0.01)}
    if args.json:
        with open(args.json, 'w') as fh:
            json.dump(out, fh, indent=2)
    print(json.dumps(out, indent=2))
