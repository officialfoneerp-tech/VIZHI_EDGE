"""POC: dependency-free Monte Carlo / bootstrap engine for VIZHI trade streams.

Why this file exists
--------------------
`tools/stress_validation.py` resamples a funded trade-R stream with a FIXED
block size (5) and reports five quantiles. That is a reasonable smoke test but
it has three known statistical defects:

1. the block length is a constant, not estimated from the data's dependence;
2. fixed blocks at every join are not stationary, so the resampled series has
   an artificially small variance at the block boundaries;
3. it resamples trade multiples and never compounds them, so it cannot answer
   "what is P(peak drawdown > 15 %) at 1 % risk per trade?".

This module implements the pre-registered literature defaults instead:

* Politis & White (2004), Econometric Reviews 23(1):53-70, with the Patton,
  Politis & White (2009) correction -> `optimal_block_length`.
* Politis & Romano (1994) stationary bootstrap (geometric block length).
* Künsch (1989) moving-block bootstrap, as a robustness cross-check.

The optimal-block-length routine is a re-implementation of the published
algorithm (the same one `arch.bootstrap.optimal_block_length` ships, NCSA
licence) in ~70 lines of numpy. It is verified numerically against arch in
`verify_mc.py`; no scipy/arch dependency is added to VIZHI.

No network, no database, no strategy code. Pure function of a 1-D array.

    .venv/bin/python research/external_tech/poc_mc.py --trades \
        docs/recovery/backtest_crypto_20pairs_funding.json --runs 5000
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass

import numpy as np

# --------------------------------------------------------------------------
# Optimal block length — Politis & White (2004) + Patton et al. (2009)
# --------------------------------------------------------------------------


def optimal_block_length(x: np.ndarray) -> dict:
    """Estimated optimal block sizes for one 1-D series.

    Returns {'stationary': b_sb, 'circular': b_cb}. Follows the published
    estimator: flat-top lag window, automatic bandwidth from the correlogram,
    b_opt = ((2 g^2) / d * n) ** (1/3), with c = 2 (stationary) and 4/3
    (circular), capped at min(3 sqrt(n), n/3).
    """
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    n = x.size
    if n < 11:
        raise ValueError('optimal_block_length needs at least 11 finite values')

    # Scale by a power of two before centring (ratio-based, so the result is
    # invariant, but this keeps the fourth powers representable).
    _, exponent = np.frexp(np.max(np.abs(x)) or 1.0)
    eps = np.ldexp(x, -int(exponent)) - np.ldexp(x, -int(exponent)).mean()
    b_max = float(np.ceil(min(3 * np.sqrt(n), n / 3)))
    kn = max(5, int(np.log10(n)))
    m_max = int(np.ceil(np.sqrt(n))) + kn
    cv = 2 * np.sqrt(np.log10(n) / n)

    acv = np.zeros(m_max + 1)
    abs_acorr = np.zeros(m_max + 1)
    opt_m = None
    for i in range(m_max + 1):
        v1 = float(eps[i + 1:] @ eps[i + 1:])
        v2 = float(eps[: -(i + 1)] @ eps[: -(i + 1)])
        cross = float(eps[i:] @ eps[: n - i])
        acv[i] = cross / n
        abs_acorr[i] = abs(cross) / np.sqrt(v1 * v2) if v1 * v2 > 0 else 0.0
        if i >= kn and opt_m is None and np.all(abs_acorr[i - kn:i] < cv):
            opt_m = i - kn
    m = 2 * max(opt_m, 1) if opt_m is not None else m_max
    m = min(m, m_max)

    g = 0.0
    lr_acv = acv[0]
    for k in range(1, m + 1):
        lam = 1.0 if k / m <= 0.5 else 2.0 * (1.0 - k / m)
        g += 2.0 * lam * k * acv[k]
        lr_acv += 2.0 * lam * acv[k]
    d_sb = 2.0 * lr_acv ** 2
    d_cb = (4.0 / 3.0) * lr_acv ** 2
    # Degenerate inputs (near-constant series) make g and d both ~0 and the
    # ratio meaningless: arch returns 0.008 or NaN there. A block shorter than
    # one observation has no meaning, and a near-constant series carries no
    # dependence to preserve, so clamp to [1, b_max]. Real trade streams never
    # hit the clamp; this is an audit hardening, not a change to the method.
    b_sb = ((2.0 * g ** 2) / d_sb) ** (1.0 / 3.0) * n ** (1.0 / 3.0) \
        if d_sb > 0 else 1.0
    b_cb = ((2.0 * g ** 2) / d_cb) ** (1.0 / 3.0) * n ** (1.0 / 3.0) \
        if d_cb > 0 else 1.0
    if not np.isfinite(b_sb) or b_sb < 1.0:
        b_sb = 1.0
    if not np.isfinite(b_cb) or b_cb < 1.0:
        b_cb = 1.0
    return {'stationary': float(min(b_sb, b_max)), 'circular': float(min(b_cb, b_max))}


# --------------------------------------------------------------------------
# Resampling schemes (circular, i.e. the last element wraps to the first)
# --------------------------------------------------------------------------


def stationary_bootstrap_indices(n: int, block: float, runs: int,
                                 rng: np.random.Generator) -> np.ndarray:
    """Politis & Romano stationary bootstrap: geometric block lengths."""
    p = 1.0 / max(1.0, float(block))
    out = np.empty((runs, n), dtype=np.intp)
    pos = rng.integers(0, n, size=runs)
    for j in range(n):
        if j > 0:
            new = rng.random(runs) < p
            pos = np.where(new, rng.integers(0, n, size=runs), pos)
        out[:, j] = pos % n
        pos = (pos + 1) % n
    return out


def moving_block_indices(n: int, block: int, runs: int,
                         rng: np.random.Generator) -> np.ndarray:
    """Künsch (1989) moving-block bootstrap with contiguous blocks."""
    b = max(1, int(block))
    nblocks = int(np.ceil(n / b))
    starts = rng.integers(0, n, size=(runs, nblocks))
    offsets = np.arange(b)
    idx = (starts[:, :, None] + offsets[None, None, :]) % n
    return idx.reshape(runs, nblocks * b)[:, :n]


# --------------------------------------------------------------------------
# Path simulation: compound R multiples at a fixed fraction of equity
# --------------------------------------------------------------------------


def compound_paths(r: np.ndarray, idx: np.ndarray, risk_frac: float) -> np.ndarray:
    """Equity multiplier per path after each trade: prod(1 + f * r_i).

    Accepts either the trade array plus index matrix, or the already-sampled
    matrix when the caller keeps it (`simulate` does, to avoid a second copy).
    """
    sampled = r if r.shape == idx.shape else r[idx]
    return np.cumprod(1.0 + risk_frac * sampled, axis=1)


def max_drawdown(equity: np.ndarray, start: float = 1.0) -> np.ndarray:
    """Worst peak-to-trough decline per row, as a positive fraction.

    The starting equity is part of the path: a first trade that loses 10 %
    is a 10 % drawdown, not a 0 % one. Pass the post-trade equity matrix;
    `start` (default 1.0, a unit account) is prepended before the running
    peak is taken. (Defect D1, 2026-12-06: the old code started the peak at
    the first post-trade value and understated every early drawdown.)

    A path whose equity reaches or crosses zero has lost everything: the
    running peak can itself be zero, so the ratio is undefined. Those paths
    are reported as a full (1.0) drawdown instead of NaN.
    """
    equity = np.atleast_2d(np.asarray(equity, float))
    if not start > 0:
        raise ValueError('starting equity must be positive')
    equity = np.concatenate([np.full((equity.shape[0], 1), float(start)),
                             equity], axis=1)
    peak = np.maximum.accumulate(equity, axis=1)
    safe = np.where(peak > 0, peak, 1.0)
    dd = np.where(peak > 0, (peak - equity) / safe, equity <= 0)
    return dd.max(axis=1)


@dataclass
class MCResult:
    n_trades: int
    block: float
    scheme: str
    runs: int
    risk_frac: float
    expectancy: float
    p05: float
    p50: float
    p95: float
    dd_p50: float
    dd_p95: float
    prob_dd_ge_limit: float
    prob_exp_le_0: float
    prob_ruin: float
    prob_terminal_below_start: float

    def as_dict(self) -> dict:
        return self.__dict__.copy()


# Paths are processed in chunks so a large `runs` cannot allocate the whole
# (runs, n) index/return matrix. The chunk size is a fixed constant, so a given
# (runs, n, seed) still reproduces exactly.
_CHUNK_ELEMENTS = 2_000_000


def simulate(r: np.ndarray, runs: int = 5000, block: float | None = None,
             scheme: str = 'stationary', risk_frac: float = 0.01,
             dd_limit: float = 0.15, seed: int = 7) -> MCResult:
    r = np.asarray(r, dtype=float)
    r = r[np.isfinite(r)]
    if r.size < 2:
        raise ValueError('simulate needs at least 2 finite trade values')
    if runs < 1:
        raise ValueError('runs must be >= 1')
    if risk_frac < 0:
        raise ValueError('risk_frac must be >= 0')
    if block is None:
        block = optimal_block_length(r)['stationary']
    rng = np.random.default_rng(seed)
    chunk = max(1, min(runs, _CHUNK_ELEMENTS // max(1, r.size)))
    exp = np.empty(runs, dtype=float)
    dd = np.empty(runs, dtype=float)
    terminal = np.empty(runs, dtype=float)
    done = 0
    while done < runs:
        size = min(chunk, runs - done)
        if scheme == 'stationary':
            idx = stationary_bootstrap_indices(r.size, block, size, rng)
        elif scheme == 'moving':
            idx = moving_block_indices(r.size, int(round(block)), size, rng)
        else:
            raise ValueError(f'unknown scheme {scheme!r}')
        sampled = r[idx]
        exp[done:done + size] = sampled.mean(axis=1)
        equity = compound_paths(sampled, idx, risk_frac)
        dd[done:done + size] = max_drawdown(equity)
        terminal[done:done + size] = equity[:, -1]
        done += size

    def q(a, p):
        return float(np.quantile(a, p))

    return MCResult(
        n_trades=int(r.size), block=float(block), scheme=scheme, runs=runs,
        risk_frac=risk_frac, expectancy=float(r.mean()),
        p05=q(exp, .05), p50=q(exp, .50), p95=q(exp, .95),
        dd_p50=q(dd, .50), dd_p95=q(dd, .95),
        prob_dd_ge_limit=float((dd >= dd_limit).mean()),
        prob_exp_le_0=float((exp <= 0).mean()),
        prob_ruin=float((terminal <= 0).mean()),
        prob_terminal_below_start=float((terminal < 1.0).mean()),
    )


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--trades',
                    default='docs/recovery/backtest_crypto_20pairs_funding.json')
    ap.add_argument('--strategy', default='adaptive')
    ap.add_argument('--runs', type=int, default=5000)
    ap.add_argument('--risk', type=float, default=0.01)
    ap.add_argument('--dd-limit', type=float, default=0.15)
    ap.add_argument('--json', default='/tmp/ve/mc_poc.json')
    args = ap.parse_args(argv)

    data = json.load(open(args.trades))
    trades = sorted((data['strategies'][args.strategy]['trades']),
                    key=lambda t: (str(t.get('dt')), str(t.get('pair'))))
    r = np.array([t['r'] for t in trades], dtype=float)
    out = {'source': args.trades, 'strategy': args.strategy,
           'n': int(r.size), 'mean_r': float(r.mean()),
           'optimal_block': optimal_block_length(r), 'results': {}}
    for scheme in ('stationary', 'moving', 'fixed5'):
        block = None
        if scheme == 'fixed5':
            block = 5.0
            scheme_ = 'stationary'
        else:
            scheme_ = scheme
            b = optimal_block_length(r)
            block = b['stationary'] if scheme == 'stationary' else b['circular']
        res = simulate(r, runs=args.runs, block=block, scheme=scheme_,
                       risk_frac=args.risk, dd_limit=args.dd_limit)
        key = scheme
        out['results'][key] = res.as_dict()
        print(f"{key:11} b={res.block:6.2f} exp p05..p95 "
              f"{res.p05:+.4f}..{res.p95:+.4f} | DD50 {res.dd_p50:.3f} "
              f"DD95 {res.dd_p95:.3f} | P(DD>={args.dd_limit:.0%}) "
              f"{res.prob_dd_ge_limit:.3f} | P(exp<=0) {res.prob_exp_le_0:.3f} "
              f"| P(ruin) {res.prob_ruin:.3f}")
    if args.json:
        import os
        os.makedirs(os.path.dirname(args.json), exist_ok=True)
        json.dump(out, open(args.json, 'w'), indent=2)
        print('written', args.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
