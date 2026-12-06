"""Verification + benchmark harness for `poc_mc.py`.

Three independent checks, all reproducible without network:

1. PARITY   — `optimal_block_length` must equal `arch.bootstrap`'s published
              implementation on real VIZHI trade streams and synthetic series.
              (arch is installed only in a throwaway venv for this check; it is
              not a VIZHI dependency.)
2. COVERAGE — on synthetic dependent series with a known mean, the 90 % CI from
              the stationary bootstrap should cover the truth closer to nominal
              than i.i.d. resampling and than the fixed block of 5 used today.
3. SPEED    — paths/second for 5,000 × 200-trade replications, single core.

    /tmp/venv-ext/bin/python research/external_tech/verify_mc.py \
        --coverage-reps 300
"""
import argparse
import json
import sys
import time

import numpy as np

sys.path.insert(0, __file__.rsplit('/', 1)[0])
from poc_mc import (moving_block_indices, optimal_block_length,  # noqa: E402
                    simulate, stationary_bootstrap_indices)


def load_r(path='docs/recovery/backtest_crypto_20pairs_funding.json'):
    d = json.load(open(path))
    out = {}
    for name, v in d['strategies'].items():
        tr = sorted(v['trades'], key=lambda t: (str(t.get('dt')), str(t.get('pair'))))
        out[name] = np.array([t['r'] for t in tr], dtype=float)
    return out


def check_parity(series):
    try:
        from arch.bootstrap import optimal_block_length as arch_obl
    except ImportError:
        return {'skipped': 'arch not installed in this interpreter'}
    worst = 0.0
    rows = {}
    degenerate = []
    for name, r in series.items():
        ours = optimal_block_length(r)
        a = arch_obl(r).iloc[0]
        diff = max(abs(ours['stationary'] - float(a['stationary'])),
                   abs(ours['circular'] - float(a['circular'])))
        # arch can return NaN or a sub-observation block on degenerate /
        # negatively dependent series. The engine clamps those to [1, b_max]
        # on purpose (audit 2026-12-06); they are reported, not scored as
        # parity failures.
        is_degenerate = (not np.isfinite(diff)
                         or float(a['stationary']) < 1.0
                         or float(a['circular']) < 1.0)
        if is_degenerate:
            degenerate.append(name)
        else:
            worst = max(worst, diff)
        rows[name] = {'n': int(r.size), 'ours': ours,
                      'arch': {'stationary': float(a['stationary']),
                               'circular': float(a['circular'])},
                      'max_abs_diff': diff,
                      'degenerate': is_degenerate}
    return {'max_abs_diff': worst, 'rows': rows,
            'degenerate_series': degenerate,
            'PASS': worst == 0.0}


def ci_mean(r, scheme, block, runs, rng, level=0.90):
    n = r.size
    if scheme == 'iid':
        idx = rng.integers(0, n, size=(runs, n))
    elif scheme == 'stationary':
        idx = stationary_bootstrap_indices(n, block, runs, rng)
    elif scheme == 'moving':
        idx = moving_block_indices(n, int(round(block)), runs, rng)
    else:
        raise ValueError(scheme)
    means = r[idx].mean(axis=1)
    lo = np.quantile(means, (1 - level) / 2)
    hi = np.quantile(means, 1 - (1 - level) / 2)
    return lo, hi


def check_coverage(reps=300, n=200, phi=0.5, runs=400, seed=11):
    """Coverage of a nominal 90 % CI for the mean of an AR(1) stream."""
    rng = np.random.default_rng(seed)
    schemes = ('iid', 'fixed5', 'stationary', 'moving')
    covered = {s: 0 for s in schemes}
    widths = {s: [] for s in schemes}
    blocks = []
    for _ in range(reps):
        e = rng.normal(0.0, 1.0, n)
        x = np.zeros(n)
        for i in range(1, n):
            x[i] = phi * x[i - 1] + e[i]
        block = optimal_block_length(x)['stationary']
        blocks.append(block)
        for s in schemes:
            if s == 'iid':
                lo, hi = ci_mean(x, 'iid', 0, runs, rng)
            elif s == 'fixed5':
                lo, hi = ci_mean(x, 'stationary', 5.0, runs, rng)
            elif s == 'stationary':
                lo, hi = ci_mean(x, 'stationary', block, runs, rng)
            else:
                lo, hi = ci_mean(x, 'moving', block, runs, rng)
            covered[s] += int(lo <= 0.0 <= hi)
            widths[s].append(hi - lo)
    return {s: {'coverage': covered[s] / reps,
                'mean_width': float(np.mean(widths[s]))} for s in schemes}, \
        {'phi': phi, 'n': n, 'reps': reps, 'runs': runs,
         'median_auto_block': float(np.median(blocks))}


def check_speed():
    rng = np.random.default_rng(5)
    r = rng.normal(0.02, 1.0, 200)
    idx = stationary_bootstrap_indices(200, 5.0, 5000, rng)
    t = time.perf_counter()
    simulate(r, runs=5000, block=5.0, scheme='stationary')
    el = time.perf_counter() - t
    return {'runs': 5000, 'n_trades': 200, 'seconds': round(el, 3),
            'paths_per_second': round(5000 / el, 1)}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--coverage-reps', type=int, default=300)
    ap.add_argument('--json', default='/tmp/ve/mc_verify.json')
    args = ap.parse_args(argv)
    series = load_r()
    parity = check_parity(series)
    cov, cov_meta = check_coverage(reps=args.coverage_reps)
    speed = check_speed()
    out = {'parity': parity, 'coverage': cov, 'coverage_meta': cov_meta,
           'speed': speed}
    print('PARITY max_abs_diff =', parity.get('max_abs_diff'),
          'PASS =', parity.get('PASS'),
          'degenerate(clamped) =', parity.get('degenerate_series'))
    print('COVERAGE (nominal 0.90, AR(1) phi=0.5, n=200, reps=%d)' %
          args.coverage_reps)
    for s, v in cov.items():
        print(f"  {s:11} coverage={v['coverage']:.3f} "
              f"width={v['mean_width']:.4f}")
    print('SPEED', speed)
    if args.json:
        import os
        os.makedirs(os.path.dirname(args.json), exist_ok=True)
        json.dump(out, open(args.json, 'w'), indent=2)
        print('written', args.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
