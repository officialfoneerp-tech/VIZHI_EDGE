"""Market-condition research: volatility/volume buckets for executed trades.

NOTE (2026-12-06): superseded by `tools/trade_conditioning.py`, which covers
regime, relative volume, funding percentile and prior return in one pass with
block-bootstrap confidence intervals and a Benjamini-Hochberg correction. This
tool is kept unchanged so earlier results remain reproducible; it joins the
ENTRY bar and uses an unshifted 20-bar volume average, so its RVOL buckets are
not identical to the newer definition (that sensitivity is itself reported in
CRYPTO_FEATURE_RESEARCH.md).

Joins the funded trade stream to the entry bar's causal ATR percentile (over
the prior 200 bars) and relative volume (bar / prior 20-bar average). Reports
expectancy per bucket and per chronological half. No filter is adopted unless
it improves both halves, not just the full sample.

    .venv/bin/python tools/regime_research.py --strategies adaptive,supply_demand
"""
import argparse
import json
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone

import pandas as pd
import ta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from strategy_matrix import metrics  # noqa: E402
from strategy_replay import load_cached  # noqa: E402


def enrich(t, raw):
    d = raw.copy()
    d['timestamp'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
    c = d['close'].astype(float)
    atr = ta.volatility.AverageTrueRange(
        d['high'].astype(float), d['low'].astype(float), c, window=14).average_true_range()
    rank = atr.rolling(200).apply(lambda s: float((s[-1] >= s).mean()), raw=True)
    rvol = d['volume'].astype(float) / d['volume'].astype(float).rolling(20).mean()
    ts = pd.to_datetime(t['entry_dt'], utc=True)
    hit = d.index[d['timestamp'] == ts]
    if not len(hit):
        return {**t, 'atr_rank': None, 'rvol_entry': None}
    i = int(hit[-1])
    return {**t, 'atr_rank': float(rank.iloc[i]) if pd.notna(rank.iloc[i]) else None,
            'rvol_entry': float(rvol.iloc[i]) if pd.notna(rvol.iloc[i]) else None}


def bucket(t):
    r = t.get('atr_rank')
    if r is None:
        return 'atr_unknown'
    if r < 1 / 3:
        return 'atr_low'
    if r < 2 / 3:
        return 'atr_mid'
    return 'atr_high'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--trades', default='docs/recovery/backtest_crypto_20pairs_funding.json')
    ap.add_argument('--strategies', default='adaptive,supply_demand,supply_demand_v2')
    ap.add_argument('--json', default='/tmp/ve/regime_research.json')
    args = ap.parse_args()
    d = json.load(open(args.trades))
    raw = {}
    out = {'generated': datetime.now(timezone.utc).isoformat(), 'strategies': {}}
    for name in [s.strip() for s in args.strategies.split(',') if s.strip()]:
        v = (d.get('strategies') or {}).get(name)
        if not v:
            continue
        tr = []
        for t in v['trades']:
            p = t['pair']
            if p not in raw:
                raw[p] = load_cached(p, '1h', 3000, refresh=False)
            tr.append(enrich(t, raw[p]))
        tr.sort(key=lambda t: str(t['entry_dt']))
        groups = defaultdict(list)
        for t in tr:
            groups[bucket(t)].append(t)
        vols = defaultdict(list)
        for t in tr:
            rv = t.get('rvol_entry')
            vols['rvol_low' if rv is not None and rv < 1.0 else
                 ('rvol_high' if rv is not None else 'rvol_unknown')].append(t)
        out['strategies'][name] = {
            'atr': {k: metrics(x) for k, x in groups.items()},
            'rvol': {k: metrics(x) for k, x in vols.items()},
            'trades': tr}
        print(name)
        for k in sorted(groups):
            m = metrics(groups[k]); h = len(groups[k]) // 2
            print(f"  {k:12} n={m['n']:3d} exp={m['exp']:+.3f}R "
                  f"1st={metrics(groups[k][:h])['exp'] if h else 0:+.3f} "
                  f"2nd={metrics(groups[k][h:])['exp'] if h else 0:+.3f}")
        for k in sorted(vols):
            m = metrics(vols[k]); print(f"  {k:12} n={m['n']:3d} exp={m['exp']:+.3f}R")
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    json.dump(out, open(args.json, 'w'), indent=2, default=str)
    print('written', args.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
