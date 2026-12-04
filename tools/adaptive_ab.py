"""A/B the Adaptive entry-mode filter on identical candles and exits.

Baseline is the shipped config: Adaptive's default `disabled_modes` drops
LIQUIDITY_REVERSAL and RANGE_SWEEP_REVERSAL. Variant turns every mode back
on. Same pairs, bars, fill rule, stop-first exits, break-even and costs — the
only difference is whether the two losing modes may trade.

Run:
    .venv/bin/python tools/adaptive_ab.py --pairs 8 --bars 3000 --cached
"""
import argparse
import copy
import json
import os
import sys
from datetime import datetime, timezone

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from core.adaptive_strategy import AdaptiveStrategy       # noqa: E402
from strategy_replay import DEFAULT_PAIRS, htf_frame, load_cached  # noqa: E402
from strategy_matrix import metrics, replay_pair           # noqa: E402


def run(cfg, pairs, bars, cached):
    data = {}
    for p in pairs:
        try:
            data[p] = load_cached(p, '1h', bars, refresh=not cached)
        except Exception as e:
            print(f'{p:20} data unavailable: {type(e).__name__}: {str(e)[:80]}')
    leader = data.get('BTC/USDT:USDT')
    books = {}
    variants = (
        ('baseline', {}),
        ('all_modes', {'disabled_modes': []}),
        ('adx_30', {'market_filter': {'min_leader_adx': 30}}),
        ('adx_25', {'market_filter': {'min_leader_adx': 25}}),
    )
    for label, kwargs in variants:
        c = copy.deepcopy(cfg)
        for k, v in kwargs.items():
            if isinstance(v, dict) and isinstance(c.setdefault('adaptive', {}).get(k), dict):
                c['adaptive'][k].update(v)
            else:
                c.setdefault('adaptive', {})[k] = v
        model = AdaptiveStrategy(c)
        trades = []
        for p, raw in data.items():
            htf = htf_frame(raw, c.get('htf_timeframe', '4h'))
            trades += replay_pair(model, 'adaptive', raw, htf, leader, c, 0.0007, pair=p)
        trades.sort(key=lambda t: (str(t['dt']), str(t.get('pair'))))
        books[label] = metrics(trades)
        print(f'{label:12} {books[label]}')
    return books


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pairs', type=int, default=8)
    ap.add_argument('--bars', type=int, default=3000)
    ap.add_argument('--cached', action='store_true')
    ap.add_argument('--json', default='/tmp/ve/adaptive_ab.json')
    args = ap.parse_args()
    cfg = yaml.safe_load(open(os.path.join(ROOT, 'config.yaml')))
    pairs = DEFAULT_PAIRS[:args.pairs]
    books = run(cfg, pairs, args.bars, args.cached)
    out = {'generated': datetime.now(timezone.utc).isoformat(),
           'pairs': pairs, 'bars': args.bars, 'fee_per_side': 0.0007,
           'books': books}
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    json.dump(out, open(args.json, 'w'), indent=2)
    print('wrote', args.json)


if __name__ == '__main__':
    main()
