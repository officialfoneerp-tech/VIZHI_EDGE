"""End-to-end equivalence + speed test for the numpy `zones_for` POC.

Runs the SHIPPED replay path twice on the same cached candles: once with
`SupplyDemand.zones_for` as shipped, once monkey-patched to the numpy version.
The trade lists must match exactly (same pairs, sides, entry/exit prices,
reasons, funding) or the POC is rejected regardless of speed.

    .venv/bin/python research/external_tech/bench_zones_e2e.py --pairs 4
"""
import argparse
import glob
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))), 'tools'))

import pandas as pd  # noqa: E402
import yaml  # noqa: E402

import strategy_replay as sr  # noqa: E402
from core.supply_demand import SupplyDemand  # noqa: E402

from poc_zones import fast_zones_for  # noqa: E402


def run_once(pairs, bars, cfg, fast):
    original = SupplyDemand.zones_for
    if fast:
        SupplyDemand.zones_for = fast_zones_for
    try:
        out = {}
        t = time.perf_counter()
        for pair in pairs:
            try:
                df = sr.load_cached(pair, '1h', bars, refresh=False)
            except Exception as e:
                out[pair] = {'skipped': str(e)[:80]}
                continue
            df = sr.prepare(df, cfg)
            htf = sr.htf_frame(df, '4h')
            sd = SupplyDemand(cfg)
            trades, opened = sr.simulate_pair(
                sd, df, htf, cfg, 0.0007, funding=None)
            out[pair] = {'n': len(trades), 'open': opened,
                         'trades': trades}
        elapsed = time.perf_counter() - t
        return out, elapsed
    finally:
        SupplyDemand.zones_for = original


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--pairs', type=int, default=4)
    ap.add_argument('--bars', type=int, default=3000)
    ap.add_argument('--json', default='/tmp/ve/zones_e2e.json')
    args = ap.parse_args(argv)
    cfg = yaml.safe_load(open('config.yaml'))
    files = sorted(glob.glob('/tmp/ve-replay/*_1h_3000.csv'))[:args.pairs]
    pairs = []
    for f in files:
        stem = os.path.basename(f).replace('_1h_3000.csv', '')
        # ADA_USDT-USDT -> ADA/USDT:USDT
        base, quote = stem.split('_', 1)
        pairs.append(f'{base}/{quote.replace("-", ":")}')

    shipped, t_ship = run_once(pairs, args.bars, cfg, fast=False)
    fast, t_fast = run_once(pairs, args.bars, cfg, fast=True)

    identical = True
    diffs = []
    for p in pairs:
        a, b = shipped.get(p, {}), fast.get(p, {})
        if a.get('skipped') or b.get('skipped'):
            continue
        if a['n'] != b['n'] or a['open'] != b['open']:
            identical = False
            diffs.append((p, 'count', a['n'], b['n']))
            continue
        for x, y in zip(a['trades'], b['trades']):
            for k in ('side', 'reason', 'entry', 'exit', 'stop0', 'tp',
                      'r', 'funding_r', 'entry_dt', 'dt', 'regime'):
                if x.get(k) != y.get(k):
                    identical = False
                    diffs.append((p, k, x.get(k), y.get(k)))
                    break
    out = {'pairs': pairs, 'bars': args.bars,
           'shipped_seconds': round(t_ship, 2),
           'fast_seconds': round(t_fast, 2),
           'speedup': round(t_ship / t_fast, 2) if t_fast else None,
           'trades': sum(v.get('n', 0) for v in shipped.values()),
           'identical': identical, 'diffs': diffs[:10],
           'PASS': identical}
    print(json.dumps(out, indent=2)[:2000])
    if args.json:
        json.dump(out, open(args.json, 'w'), indent=2, default=str)
        print('written', args.json)
    return 0 if identical else 1


if __name__ == '__main__':
    sys.exit(main())
