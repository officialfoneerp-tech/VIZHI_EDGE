"""Prove the replay is causal: future bars must not change past trades.

Runs the same pair twice — once on the full cached history and once cut short —
and compares every trade that closed before the cut. If the code peeked at
later candles (look-ahead), the two lists would differ.

    .venv/bin/python tools/replay_causality_check.py --pair BTC/USDT:USDT
"""
import argparse
import json
import os
import sys

import pandas as pd
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from core.adaptive_strategy import AdaptiveStrategy        # noqa: E402
from core.supply_demand import SupplyDemand                # noqa: E402
from core.supply_demand_v2 import SupplyDemandV2           # noqa: E402
from strategy_replay import htf_frame, load_cached         # noqa: E402
from strategy_matrix import replay_pair                    # noqa: E402


def key(t):
    return (str(t['dt']), str(t['side']), round(float(t['entry']), 8),
            round(float(t['exit']), 8), round(float(t['r']), 10))


def run_one(model, name, raw, cfg, leader=None):
    htf = htf_frame(raw, cfg.get('htf_timeframe', '4h'))
    return replay_pair(model, name, raw, htf, leader, cfg, 0.0007, pair='PAIR')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pair', default='BTC/USDT:USDT')
    ap.add_argument('--bars', type=int, default=3000)
    ap.add_argument('--cut', type=int, default=2600)
    ap.add_argument('--json', default='/tmp/ve/causality.json')
    args = ap.parse_args()
    cfg = yaml.safe_load(open(os.path.join(ROOT, 'config.yaml')))
    raw = load_cached(args.pair, '1h', args.bars, refresh=False)
    short = raw.iloc[:args.cut].reset_index(drop=True)
    if args.pair == 'BTC/USDT:USDT':
        leader, leader_short = raw, short
    else:
        leader_full = load_cached('BTC/USDT:USDT', '1h', args.bars, refresh=False)
        leader, leader_short = leader_full, leader_full.iloc[:args.cut].reset_index(drop=True)
    cutoff = pd.to_datetime(short['ts'].iloc[-1], unit='ms', utc=True)

    models = {'supply_demand': SupplyDemand(cfg),
              'supply_demand_v2': SupplyDemandV2(cfg),
              'adaptive': AdaptiveStrategy(cfg)}
    out, ok = {}, True
    for name, model in models.items():
        ld = leader if name == 'adaptive' else None
        lds = leader_short if name == 'adaptive' else None
        full = run_one(model, name, raw, cfg, ld)
        cut = run_one(model, name, short, cfg, lds)
        a = [key(t) for t in cut if pd.to_datetime(t['dt'], utc=True) <= cutoff]
        b = [key(t) for t in full if pd.to_datetime(t['dt'], utc=True) <= cutoff]
        same = a == b
        ok = ok and same
        out[name] = {'prefix_trades': len(a), 'same': same,
                     'prefix': a[:5], 'full_prefix': b[:5]}
        print(f'{name:18} prefix trades={len(a):3d} same={same}')
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    json.dump({'pair': args.pair, 'bars': args.bars, 'cut': args.cut,
               'causal': ok, 'strategies': out}, open(args.json, 'w'), indent=2)
    print('CAUSAL' if ok else 'LOOK-AHEAD DETECTED', '->', args.json)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
