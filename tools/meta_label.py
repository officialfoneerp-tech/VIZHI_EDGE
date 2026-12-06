"""Meta-labeling POC on corrected V4 signals (pre-registered).

Trains a linear model on PRE-TRADE features to predict whether a signal will be
a winner, then measures whether acting only on high-probability signals improves
out-of-sample expectancy. Purging is by time: the training set contains only
trades whose EXIT is before the split date, the test set only trades whose
ENTRY is at or after it, so no test trade can overlap a training trade.

No new dependency: standardisation + IRLS logistic regression in numpy. Labels
come from the realised R; features never include anything known only after
entry. This is a filter study, not a strategy: it changes no code path in the
engine and registers nothing.

    .venv/bin/python tools/meta_label.py --family h8
    .venv/bin/python tools/meta_label.py --family c2
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from mc_robustness import optimal_block_length, stationary_bootstrap_indices  # noqa: E402
from portfolio_bootstrap import V4  # noqa: E402

H8_FEATURES = ['adx', 'atr_pct', 'vol_ratio', 'ema_dist_atr', 'range_atr',
               'close_pos', 'gap_r']
C2_FEATURES = ['adx', 'atr_pct', 'vol_ratio', 'rsi', 'regime_conf']


def _num(df, cols, medians=None):
    """Numeric features with missing values filled from the TRAIN medians.

    Filling with the frame's own median leaks test-set distribution into the
    test features (defect D3); the train medians are returned so the test
    frame can reuse them.
    """
    out = df[cols].apply(pd.to_numeric, errors='coerce')
    if medians is None:
        medians = out.median()
        medians = medians.where(medians.notna(), 0.0)
    return out.fillna(medians), medians


def load(family):
    if family == 'h8':
        d = json.load(open(os.path.join(V4, 'h8_diagnostics_v4.json')))
        d['trades'] = d['trades']
        rows = pd.DataFrame(d['trades'])
        rows['entry_dt'] = pd.to_datetime(rows['entry_dt'], utc=True)
        # exit is not stored: entry + bars * 4h (H8 timeframe)
        rows['exit_dt'] = rows['entry_dt'] + pd.to_timedelta(
            rows['bars'].astype(float) * 4, unit='h')
        feats = H8_FEATURES
    elif family == 'c2':
        parts = []
        for f in ('regime_dev_v4.json', 'regime_unseen_v4.json'):
            d = json.load(open(os.path.join(V4, f)))
            rows = pd.DataFrame(d['results']['trend_pullback']['trades'])
            rows['entry_dt'] = pd.to_datetime(rows['entry_dt'], utc=True)
            rows['exit_dt'] = pd.to_datetime(rows['exit_available_dt'], utc=True)
            parts.append(rows)
        rows = pd.concat(parts, ignore_index=True)
        feats = C2_FEATURES
    else:
        raise SystemExit(f'unknown family {family}')
    rows = rows.sort_values('entry_dt').reset_index(drop=True)
    rows['side_num'] = (rows['side'].astype(str).str.upper() == 'LONG').astype(float)
    feats = feats + ['side_num']
    return rows, feats


def fit_logistic(X, y, l2=1.0, iters=60):
    """IRLS logistic regression with an intercept and L2 penalty."""
    n, k = X.shape
    Xb = np.column_stack([np.ones(n), X])
    w = np.zeros(k + 1)
    for _ in range(iters):
        z = Xb @ w
        p = 1.0 / (1.0 + np.exp(-np.clip(z, -30, 30)))
        W = p * (1 - p) + 1e-9
        reg = np.eye(k + 1) * l2
        reg[0, 0] = 0.0
        H = Xb.T @ (Xb * W[:, None]) + reg
        g = Xb.T @ (p - y) + reg @ w
        step = np.linalg.solve(H, g)
        w -= step
        if np.max(np.abs(step)) < 1e-8:
            break
    return w


def predict(w, X):
    Xb = np.column_stack([np.ones(X.shape[0]), X])
    z = Xb @ w
    return 1.0 / (1.0 + np.exp(-np.clip(z, -30, 30)))


def summary(r):
    r = np.asarray(r, float)
    if r.size == 0:
        return {'n': 0}
    w = r[r > 0].sum()
    l = -r[r < 0].sum()
    return {'n': int(r.size), 'expectancy_r': float(r.mean()),
            'win_pct': float((r > 0).mean() * 100),
            'pf': float(w / l) if l > 0 else float('inf'),
            'total_r': float(r.sum())}


def boot_diff(a, b, runs=2000, seed=9):
    """95 % CI of mean(a) - mean(b), stationary block bootstrap."""
    if a.size < 12 or b.size < 12:
        return {'diff': float(a.mean() - b.mean()) if a.size and b.size else None,
                'ci_lo': None, 'ci_hi': None, 'significant': False}
    rng = np.random.default_rng(seed)
    out = np.empty(runs)
    ba = max(1.0, min(10.0, a.size / 10))
    bb = max(1.0, min(10.0, b.size / 10))
    for k in range(runs):
        ia = stationary_bootstrap_indices(a.size, ba, 1, rng)[0]
        ib = stationary_bootstrap_indices(b.size, bb, 1, rng)[0]
        out[k] = a[ia].mean() - b[ib].mean()
    lo, hi = np.quantile(out, [.025, .975])
    return {'diff': float(a.mean() - b.mean()), 'ci_lo': float(lo),
            'ci_hi': float(hi), 'significant': bool(lo > 0 or hi < 0)}


def run(family, train_frac=0.7, threshold=0.5):
    rows, feats = load(family)
    rows['y'] = (rows['r'] > 0).astype(float)
    n = len(rows)
    cut = rows.iloc[int(n * train_frac)]['entry_dt']
    # purge: train exits before cut, test entries at/after cut
    train = rows[rows['exit_dt'] < cut]
    test = rows[rows['entry_dt'] >= cut].reset_index(drop=True)
    Xtr, medians = _num(train, feats)
    Xtr = Xtr.to_numpy(float)
    Xte = _num(test, feats, medians)[0].to_numpy(float)
    mu, sd = Xtr.mean(axis=0), Xtr.std(axis=0)
    sd[sd == 0] = 1.0
    Xtr = (Xtr - mu) / sd
    Xte = (Xte - mu) / sd
    w = fit_logistic(Xtr, train['y'].to_numpy(float))
    p = predict(w, Xte)
    test['p'] = p
    all_s = summary(test['r'])
    keep = test[test['p'] >= threshold]
    flt = summary(keep['r'])
    diff = boot_diff(keep['r'].to_numpy(float), test['r'].to_numpy(float))
    # Pre-registered rule uses 0.5. With a 26-30 % win rate no trade may reach
    # it; the top-30 % quantile is reported as a SECONDARY, clearly exploratory
    # diagnostic and never used for the pass/fail decision.
    qcut = float(test['p'].quantile(0.70))
    keep_q = test[test['p'] >= qcut]
    q = {'threshold': qcut, 'n': int(len(keep_q)),
         'summary': summary(keep_q['r']),
         'difference': boot_diff(keep_q['r'].to_numpy(float),
                                 test['r'].to_numpy(float))}
    # halves of the test segment
    half = len(test) // 2
    halves = []
    for part in (test.iloc[:half], test.iloc[half:]):
        k = part[part['p'] >= threshold]
        halves.append({'n': int(len(part)), 'kept': int(len(k)),
                       'diff': float(k['r'].mean() - part['r'].mean())
                       if len(k) and len(part) else None})
    # permutation check: shuffle labels, refit, measure the same improvement
    rng = np.random.default_rng(3)
    perm = []
    for _ in range(50):
        yp = rng.permutation(train['y'].to_numpy(float))
        wp = fit_logistic(Xtr, yp)
        pp = predict(wp, Xte)
        kk = test['r'].to_numpy(float)[pp >= threshold]
        perm.append(float(kk.mean() - test['r'].mean()) if kk.size else 0.0)
    pval = (float((np.array(perm) >= diff['diff']).mean())
            if diff.get('diff') is not None else None)
    passed = bool(flt.get('n', 0) >= 100
                  and flt.get('expectancy_r', -9) > all_s['expectancy_r']
                  and diff.get('significant')
                  and all((h['diff'] or 0) >= 0 for h in halves))
    return {'family': family, 'features': feats, 'n': n,
            'train_n': int(len(train)), 'test_n': int(len(test)),
            'split': str(cut), 'threshold': threshold,
            'all_oos': all_s, 'filtered_oos': flt,
            'difference': diff, 'halves': halves, 'secondary_top30': q,
            'permutation_p': pval, 'pass': passed,
            'weights': {k: float(v) for k, v in zip(['intercept'] + feats, w)},
            'impute_medians': {k: float(v) for k, v in medians.items()}}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--family', default='h8', choices=['h8', 'c2'])
    ap.add_argument('--json', default='/tmp/ve/meta_label.json')
    args = ap.parse_args(argv)
    out = run(args.family)
    print(f"{args.family}: train {out['train_n']} test {out['test_n']} split {out['split']}")
    print(f"  all OOS    n={out['all_oos']['n']:4d} exp={out['all_oos']['expectancy_r']:+.4f}R "
          f"PF={out['all_oos']['pf']:.3f} win={out['all_oos']['win_pct']:.1f}%")
    fo = out['filtered_oos']
    print(f"  filtered@0.5 n={fo.get('n', 0):4d} "
          + (f"exp={fo['expectancy_r']:+.4f}R PF={fo['pf']:.3f}"
             if fo.get('n') else 'exp=n/a'))
    if out['difference'].get('diff') is not None:
        print(f"  difference {out['difference']['diff']:+.4f}R "
              f"CI=[{out['difference']['ci_lo']:+.4f},{out['difference']['ci_hi']:+.4f}] "
              f"perm_p={out['permutation_p']} PASS={out['pass']}")
    q = out['secondary_top30']
    print(f"  top30% (exploratory) n={q['n']} exp="
          f"{q['summary'].get('expectancy_r', float('nan')):+.4f}R "
          f"diff={q['difference'].get('diff')}")
    print('  halves', out['halves'])
    if args.json:
        os.makedirs(os.path.dirname(args.json), exist_ok=True)
        json.dump({'generated': datetime.now(timezone.utc).isoformat(),
                   'result': out}, open(args.json, 'w'), indent=2, default=float)
        print('written', args.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
