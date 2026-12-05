"""Capture Adaptive entry signals once, then test exit hypotheses cheaply.

The expensive part of a replay is the 250-bar decision frame per bar. Capturing
the signal stream once per (venue, pair) means every pre-registered exit policy
(H3 trailing, H4 hybrid, H5 break-even, time exits) is evaluated on IDENTICAL
entries, so a difference between variants is attributable to the exit rule
alone.

Usage:
    python -m tools.research_v4.capture --venue binance --pairs 8 \
        --out /tmp/ve-v4/signals/adaptive_binance.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed

import pandas as pd
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from tools.research_v4 import dataset  # noqa: E402
from tools.research_v4.signals import capture_signals  # noqa: E402


def _one(job):
    venue, pair, leader_pair = job
    cfg = yaml.safe_load(open(os.path.join(ROOT, 'config.yaml')))
    from core.adaptive_strategy import AdaptiveStrategy
    raw = dataset.load_candles(venue, pair)
    leader = raw if pair == leader_pair else dataset.load_candles(venue, leader_pair)
    sigs, checks = capture_signals(AdaptiveStrategy(cfg), 'adaptive', raw, cfg,
                                    venue=venue, leader=leader, pair=pair,
                                    record_diagnostics=True)
    from tools.research_v4.replay import assert_leader_causality
    assert_leader_causality(checks)
    return {'pair': pair, 'venue': venue, 'bars': len(raw),
            'leader_checks': len(checks), 'signals': sigs}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--venue', choices=('binance', 'gate'), default='binance')
    ap.add_argument('--pairs', type=int, default=8)
    ap.add_argument('--workers', type=int, default=2)
    ap.add_argument('--leader', default='BTC/USDT:USDT')
    ap.add_argument('--out', required=True)
    args = ap.parse_args()
    from strategy_replay import DEFAULT_PAIRS
    plist = DEFAULT_PAIRS[:args.pairs]
    out = {'venue': args.venue, 'pairs': {}, 'complete': False}
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(_one, (args.venue, p, args.leader)): p for p in plist}
        for f in as_completed(futs):
            r = f.result()
            out['pairs'][r['pair']] = r
            print(f"{r['pair']:18} signals={len(r['signals']):4d} "
                  f"leader_checks={r['leader_checks']}")
            os.makedirs(os.path.dirname(args.out), exist_ok=True)
            json.dump(out, open(args.out + '.tmp', 'w'), default=str)
            os.replace(args.out + '.tmp', args.out)
    out['complete'] = len(out['pairs']) == len(plist)
    json.dump(out, open(args.out, 'w'), default=str)
    print('written', args.out)


if __name__ == '__main__':
    main()
