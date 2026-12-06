"""Selection-bias-aware statistics for research trials (PSR / DSR / MinTRL).

Bailey & López de Prado (2014), "The Deflated Sharpe Ratio: Correcting for
Selection Bias, Backtest Overfitting and Non-Normality", Journal of Portfolio
Management 40(5). Implemented in ~70 lines of stdlib maths to avoid adding
`scipy` for two normal quantiles.

Why this belongs in VIZHI: the trial ledger records 25 tested hypotheses. A
reported Sharpe from any one of them is the maximum of a noisy set unless the
search itself is priced in. These statistics say how much of an observed edge
could be selection.

  * PSR  — probability the true (per-trade) Sharpe exceeds a benchmark, given
           the sample's skew and kurtosis.
  * MinTRL — observations needed before PSR reaches a confidence level.
  * DSR  — PSR evaluated against the expected maximum Sharpe of `N` trials.

Units: every Sharpe here is **per observation** (per trade), not annualised.
Mixing annualised values would silently inflate PSR.

    .venv/bin/python tools/trial_statistics.py \
      --trades docs/recovery/backtest_crypto_20pairs_funding.json --batch
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from statistics import NormalDist

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_N = NormalDist()
EULER = 0.5772156649015329


def moments(returns: np.ndarray):
    r = np.asarray(returns, dtype=float)
    r = r[np.isfinite(r)]
    n = r.size
    if n < 3:
        raise ValueError('need at least 3 observations')
    mean = float(r.mean())
    sd = float(r.std(ddof=1))
    if sd == 0:
        raise ValueError('zero variance')
    z = (r - mean) / sd
    return {'n': n, 'mean': mean, 'sd': sd, 'sr': mean / sd,
            'skew': float((z ** 3).mean()),
            'kurt': float((z ** 4).mean())}


def psr(sr: float, n: int, skew: float, kurt: float,
        sr_star: float = 0.0) -> float:
    """P(true SR > sr_star) with the Bailey-López de Prado correction."""
    denom = 1.0 - skew * sr + (kurt - 1.0) / 4.0 * sr ** 2
    if denom <= 0 or n < 2:
        return float('nan')
    z = (sr - sr_star) * math.sqrt(n - 1) / math.sqrt(denom)
    return float(_N.cdf(z))


def min_track_record_length(sr: float, skew: float, kurt: float,
                            sr_star: float = 0.0,
                            alpha: float = 0.05) -> float:
    """Observations required for PSR(sr_star) >= 1 - alpha."""
    if sr <= sr_star:
        return float('inf')
    denom = 1.0 - skew * sr + (kurt - 1.0) / 4.0 * sr ** 2
    z = _N.inv_cdf(1.0 - alpha)
    return float(1.0 + denom * (z / (sr - sr_star)) ** 2)


def expected_max_sharpe(n_trials: int, sr_variance: float) -> float:
    """E[max SR] of N independent trials with the given cross-trial variance."""
    if n_trials < 1 or sr_variance <= 0:
        return 0.0
    if n_trials == 1:
        return 0.0
    a = _N.inv_cdf(1.0 - 1.0 / n_trials)
    b = _N.inv_cdf(1.0 - 1.0 / (n_trials * math.e))
    return float(math.sqrt(sr_variance) * ((1.0 - EULER) * a + EULER * b))


def deflated_sharpe(returns, n_trials: int, sr_variance: float) -> dict:
    m = moments(returns)
    sr0 = expected_max_sharpe(n_trials, sr_variance)
    return {'moments': m, 'n_trials': int(n_trials),
            'sr_variance': float(sr_variance), 'sr_benchmark': sr0,
            'psr_vs_zero': psr(m['sr'], m['n'], m['skew'], m['kurt'], 0.0),
            'dsr_vs_selection': psr(m['sr'], m['n'], m['skew'], m['kurt'], sr0),
            'mintrl_95_vs_zero': min_track_record_length(
                m['sr'], m['skew'], m['kurt'], 0.0, 0.05)}


def _load(path, strategy):
    d = json.load(open(path))
    v = d['strategies'][strategy]['trades']
    v = sorted(v, key=lambda t: (str(t.get('dt')), str(t.get('pair'))))
    return np.array([t['r'] for t in v], dtype=float)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--trades',
                    default='docs/recovery/backtest_crypto_20pairs_funding.json')
    ap.add_argument('--strategy', default='adaptive')
    ap.add_argument('--batch', action='store_true',
                    help='evaluate every strategy and estimate trial variance')
    ap.add_argument('--trials', type=int, default=25,
                    help='number of hypotheses actually tested (ledger rows)')
    ap.add_argument('--trial-sr-sd', type=float, default=None,
                    help='cross-trial Sharpe sd; default: sd of the evaluated streams')
    ap.add_argument('--json', default='/tmp/ve/trial_stats.json')
    args = ap.parse_args(argv)

    data = json.load(open(args.trades))
    names = [args.strategy] if not args.batch else list(data['strategies'])
    streams = {n: _load(args.trades, n) for n in names}
    srs = [moments(r)['sr'] for r in streams.values()]
    sr_var = args.trial_sr_sd ** 2 if args.trial_sr_sd is not None \
        else (float(np.var(srs, ddof=1)) if len(srs) > 1 else 0.0)

    out = {'source': args.trades, 'n_trials': args.trials,
           'trial_sr_variance': sr_var, 'streams': {}}
    for name, r in streams.items():
        res = deflated_sharpe(r, args.trials, sr_var)
        out['streams'][name] = res
        m = res['moments']
        print(f"{name:18} n={m['n']:4d} SR/trade={m['sr']:+.3f} "
              f"skew={m['skew']:+.2f} kurt={m['kurt']:.1f} | "
              f"PSR(>0)={res['psr_vs_zero']:.3f} "
              f"DSR(>{res['sr_benchmark']:.3f})={res['dsr_vs_selection']:.3f} "
              f"MinTRL95={res['mintrl_95_vs_zero']:.0f}")
    out['note'] = ('DSR uses the number of ledger trials and the cross-stream '
                   'Sharpe variance as a proxy for the search variance; it is '
                   'an upper-bound-style correction, not a promotion gate.')
    if args.json:
        os.makedirs(os.path.dirname(args.json), exist_ok=True)
        json.dump(out, open(args.json, 'w'), indent=2, default=float)
        print('written', args.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
