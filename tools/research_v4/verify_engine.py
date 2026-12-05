"""Engine equivalence evidence: V4 replay vs the shipped strategy_matrix replay.

The V4 engine must reproduce the shipped replay exactly when costs are zero.
Any difference would mean the research drifted into a different strategy, which
would invalidate every comparison to the committed baseline.

Writes a small JSON with per-pair trade counts and mismatch counts.

    python -m tools.research_v4.verify_engine --pairs 3 --bars 3000
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import pandas as pd
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from core.adaptive_strategy import AdaptiveStrategy          # noqa: E402
from core.supply_demand import SupplyDemand                  # noqa: E402
from strategy_matrix import replay_pair as legacy            # noqa: E402
from strategy_replay import htf_frame                        # noqa: E402
from tools.research_v4 import dataset                        # noqa: E402
from tools.research_v4.replay import replay_pair as v4       # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--venue', default='binance')
    ap.add_argument('--pairs', type=int, default=3)
    ap.add_argument('--bars', type=int, default=3000)
    ap.add_argument('--json', default='docs/research_v4/evidence/engine_equivalence.json')
    args = ap.parse_args()
    from strategy_replay import DEFAULT_PAIRS
    cfg = yaml.safe_load(open(os.path.join(ROOT, 'config.yaml')))
    out = {'venue': args.venue, 'bars': args.bars, 'checks': []}
    for pair in DEFAULT_PAIRS[:args.pairs]:
        raw = dataset.load_candles(args.venue, pair).tail(args.bars).reset_index(drop=True)
        htf = htf_frame(raw, '4h')
        funding, _ = dataset.fetch_funding(args.venue, pair, int(raw.ts.iloc[0]),
                                           int(raw.ts.iloc[-1]) + 3600000)
        row = {'pair': pair}
        for name, model, style, leader in (
                ('supply_demand', SupplyDemand, 'taker', None),
                ('adaptive', AdaptiveStrategy, 'maker', raw)):
            a = legacy(model(cfg), name, raw, htf, leader, cfg, fee=0.0, pair=pair)
            b = v4(model(cfg), name, raw, cfg, venue=args.venue, leader=leader,
                   pair=pair, entry_style=style, funding=funding)
            mism = sum(1 for x, y in zip(a, b)
                       if abs(float(x['entry']) - float(y['entry'])) > 1e-9
                       or abs(float(x['exit']) - float(y['exit'])) > 1e-9
                       or str(x['reason']) != str(y['reason']))
            row[name] = {'legacy_n': len(a), 'v4_n': len(b), 'mismatches': mism,
                         'legacy_total_r_fee0': round(sum(float(x['r']) for x in a), 4),
                         'v4_total_gross_r': round(sum(float(x['r_gross']) for x in b), 4),
                         'v4_total_net_r': round(sum(float(x['r']) for x in b), 4)}
            print(pair, name, row[name])
        out['checks'].append(row)
    out['all_equivalent'] = all(
        c[s]['legacy_n'] == c[s]['v4_n'] and c[s]['mismatches'] == 0
        for c in out['checks'] for s in ('supply_demand', 'adaptive'))
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    json.dump(out, open(args.json, 'w'), indent=2, default=str)
    print('all_equivalent:', out['all_equivalent'], '->', args.json)
    return 0 if out['all_equivalent'] else 1


if __name__ == '__main__':
    sys.exit(main())
