"""Conditional edge of existing trade streams: regime, volume, funding.

Answers "does the edge depend on the market state we recorded?" without
inventing a new strategy. It joins the funded trade rows produced by
`tools/strategy_replay.py` to the cached candles and funding, computes causal
conditioning variables at the SIGNAL close (the bar before the entry bar), and
reports expectancy / PF / win rate per bucket with block-bootstrap confidence
intervals and a Benjamini-Hochberg correction.

Exploratory by design: it does not pre-register a filter, does not change a
strategy and cannot promote anything. A bucket that looks strong here is a
*candidate hypothesis* for `STRATEGY_TRIAL_LEDGER.md`, nothing more.

    .venv/bin/python tools/trade_conditioning.py \
      --trades docs/recovery/backtest_8x9000_all.json --strategy supply_demand
"""
from __future__ import annotations

import argparse
import glob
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

CACHE = '/tmp/ve-replay'
MIN_BUCKET = 20


def load_candles(pair: str, bars: int):
    tag = pair.replace('/', '_').replace(':', '-')
    candidates = [os.path.join(CACHE, f'{tag}_1h_{bars}.csv'),
                  os.path.join(CACHE, f'{tag}_1h_3000.csv')]
    for path in candidates:
        if os.path.exists(path):
            d = pd.read_csv(path)
            d['open_dt'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
            d = d.sort_values('open_dt').reset_index(drop=True)
            vol = d['volume'].astype(float)
            d['rvol'] = vol / vol.rolling(20).mean().shift(1)
            d['ret_1'] = d['close'].pct_change()
            return d
    return pd.DataFrame()


def load_funding(pair: str):
    tag = pair.replace('/', '_').replace(':', '-')
    path = os.path.join(CACHE, f'funding_binance_{tag}.csv')
    if not os.path.exists(path):
        return pd.DataFrame()
    f = pd.read_csv(path)
    f['dt'] = pd.to_datetime(f['ts'], unit='ms', utc=True)
    return f.sort_values('dt').reset_index(drop=True)


def funding_percentile(f: pd.DataFrame, when) -> float:
    if f.empty:
        return float('nan')
    i = f['dt'].searchsorted(when, side='right') - 1
    if i < 30:
        return float('nan')
    w = f['rate'].to_numpy(float)[i - 30:i + 1]
    return float((w <= w[-1]).mean())


def attach(trades, bars):
    """One row per trade with the signal-bar conditioning variables."""
    cache_s, cache_f = {}, {}
    out = []
    for t in trades:
        pair = t.get('pair')
        if pair not in cache_s:
            cache_s[pair] = load_candles(pair, bars)
            cache_f[pair] = load_funding(pair)
        d = cache_s[pair]
        if d.empty:
            continue
        entry = pd.to_datetime(t['entry_dt'], utc=True)
        # signal bar = the last bar CLOSED when the signal was taken: entry
        # happens at the open of the bar that starts at entry_dt.
        i = d['open_dt'].searchsorted(entry) - 1
        if i < 40:
            continue
        row = {'pair': pair, 'r': float(t['r']),
               'regime': t.get('regime') or 'unknown',
               'reason': t.get('reason'), 'dt': str(t['entry_dt']),
               'rvol': float(d['rvol'].iloc[i]),
               'atr_pct': float((d['high'].iloc[i] - d['low'].iloc[i])
                                / d['close'].iloc[i]),
               'ret_1h': float(d['ret_1'].iloc[i]),
               'funding_pct': funding_percentile(cache_f[pair], entry)}
        out.append(row)
    return pd.DataFrame(out)


def pf(r):
    wins = r[r > 0].sum()
    losses = -r[r < 0].sum()
    return float(wins / losses) if losses > 0 else float('inf')


def exp_ci(r, runs=2000, seed=7):
    r = np.asarray(r, float)
    if r.size < 12:
        return (float('nan'), float('nan'))
    try:
        block = optimal_block_length(r)['stationary']
    except ValueError:
        block = 1.0
    rng = np.random.default_rng(seed)
    idx = stationary_bootstrap_indices(r.size, block, runs, rng)
    means = r[idx].mean(axis=1)
    return (float(np.quantile(means, .025)), float(np.quantile(means, .975)))


def bucket_stats(d, name, values):
    r = d['r'].to_numpy(float)
    lo, hi = exp_ci(r)
    return {'bucket': name, 'n': int(r.size), 'expectancy': float(r.mean()),
            'ci_lo': lo, 'ci_hi': hi,
            'win_rate': float((r > 0).mean()), 'pf': pf(r),
            'total_r': float(r.sum()),
            'sufficient': bool(r.size >= MIN_BUCKET)}


def bh_fdr(pvals):
    p = np.asarray(pvals, float)
    order = np.argsort(p)
    m = p.size
    q = np.empty(m)
    prev = 1.0
    for k in range(m - 1, -1, -1):
        i = order[k]
        prev = min(prev, p[i] * m / (k + 1))
        q[i] = prev
    return q


def difference_test(a, b, runs=2000, seed=11):
    """Block-bootstrap CI of mean(a) - mean(b), stationary resampling."""
    a = np.asarray(a, float)
    b = np.asarray(b, float)
    if a.size < 12 or b.size < 12:
        return {'diff': float('nan'), 'ci_lo': float('nan'),
                'ci_hi': float('nan'), 'significant': False}
    rng = np.random.default_rng(seed)
    out = np.empty(runs)
    for k in range(runs):
        ia = stationary_bootstrap_indices(a.size, max(1.0, min(10.0, a.size / 10)),
                                         1, rng)[0]
        ib = stationary_bootstrap_indices(b.size, max(1.0, min(10.0, b.size / 10)),
                                         1, rng)[0]
        out[k] = a[ia].mean() - b[ib].mean()
    lo, hi = np.quantile(out, [.025, .975])
    return {'diff': float(a.mean() - b.mean()), 'ci_lo': float(lo),
            'ci_hi': float(hi), 'significant': bool(lo > 0 or hi < 0)}


def analyse(d, dimension):
    """Buckets on one dimension plus an FDR-corrected difference test each."""
    r = d['r'].to_numpy(float)
    rows = []
    if dimension == 'regime':
        groups = [(str(k), d[d['regime'] == k]) for k in
                  sorted(d['regime'].dropna().unique())]
    elif dimension in ('rvol', 'funding_pct', 'ret_1h'):
        v = d[dimension]
        if v.notna().sum() < 30:
            return []
        q = v.quantile([1 / 3, 2 / 3]).to_numpy()
        groups = [('low', d[v <= q[0]]), ('mid', d[(v > q[0]) & (v <= q[1])]),
                  ('high', d[v > q[1]])]
    else:
        raise ValueError(dimension)
    pvals, labels = [], []
    for name, g in groups:
        st = bucket_stats(g, name, dimension)
        rest = d.loc[~d.index.isin(g.index), 'r'].to_numpy(float)
        diff = difference_test(g['r'].to_numpy(float), rest)
        st.update({'vs_rest': diff})
        rows.append(st)
        pv = 1.0
        if np.isfinite(diff['diff']):
            # two-sided bootstrap tail approximated from the CI half-width
            se = max(1e-9, (diff['ci_hi'] - diff['ci_lo']) / 3.92)
            from math import erfc, sqrt
            pv = erfc(abs(diff['diff']) / (se * sqrt(2)))
        pvals.append(pv)
        labels.append(name)
    qs = bh_fdr(pvals)
    for st, q in zip(rows, qs):
        st['q_value'] = float(q)
        st['survives_fdr'] = bool(st['vs_rest']['significant'] and q < 0.10
                                  and st['sufficient'])
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--trades',
                    default='docs/recovery/backtest_8x9000_all.json')
    ap.add_argument('--strategy', default='supply_demand')
    ap.add_argument('--json', default='/tmp/ve/conditioning.json')
    args = ap.parse_args(argv)

    data = json.load(open(args.trades))
    trades = data['strategies'][args.strategy]['trades']
    bars = int(data.get('bars') or 3000)
    trades = sorted(trades, key=lambda t: (str(t.get('dt')), str(t.get('pair'))))
    d = attach(trades, bars)
    if d.empty:
        print('no trade could be joined to cached candles'); return 2
    out = {'generated': datetime.now(timezone.utc).isoformat(),
           'source': args.trades, 'strategy': args.strategy, 'bars': bars,
           'n': int(len(d)), 'overall': {
               'expectancy': float(d['r'].mean()), 'win_rate': float((d['r'] > 0).mean()),
               'pf': pf(d['r'].to_numpy(float)),
               'total_r': float(d['r'].sum())}, 'dimensions': {}}
    for dim in ('regime', 'rvol', 'funding_pct', 'ret_1h'):
        rows = analyse(d, dim)
        out['dimensions'][dim] = rows
        print(f'--- {dim} ---')
        for st in rows:
            dv = st['vs_rest']
            print(f"{st['bucket']:8} n={st['n']:3d} exp={st['expectancy']:+.3f}R "
                  f"CI=[{st['ci_lo']:+.3f},{st['ci_hi']:+.3f}] "
                  f"win={st['win_rate']:.2f} PF={st['pf']:.2f} "
                  f"diff={dv['diff']:+.3f} q={st['q_value']:.3f} "
                  f"{'SURVIVES' if st['survives_fdr'] else ''}")
    if args.json:
        os.makedirs(os.path.dirname(args.json), exist_ok=True)
        json.dump(out, open(args.json, 'w'), indent=2, default=float)
        print('written', args.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
