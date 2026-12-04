"""Screening sweep for Supply & Demand V1/V2 — evidence, not tuning theatre.

Every variant runs the REAL `check_entry()` on the same cached candles, costs
and exits. Results are reported for the full window and both chronological
halves; a variant that only wins in one half is not an improvement. Nothing is
adopted automatically and the shipped config is not changed.

    .venv/bin/python tools/sd_sweep.py --strategy supply_demand --pairs 8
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

from core.supply_demand import SupplyDemand              # noqa: E402
from core.supply_demand_v2 import SupplyDemandV2         # noqa: E402
from strategy_replay import DEFAULT_PAIRS, htf_frame, load_cached  # noqa: E402
from strategy_matrix import metrics, replay_pair  # noqa: E402

VARIANTS = {
    'baseline': {},
    'entry_near': {'entry_at': 'near'},
    'tp_1.5': {'tp_atr_mult': 1.5},
    'tp_3.0': {'tp_atr_mult': 3.0},
    'stop_wider': {'stop_buffer_atr': 1.0},
    'adx_20': {'min_adx': 20.0},
    'zone_score_65': {'min_zone_score': 65},
    'trend_ema_100': {'trend_ema': 100},
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--strategy', choices=('supply_demand', 'supply_demand_v2'),
                    default='supply_demand')
    ap.add_argument('--pairs', type=int, default=8)
    ap.add_argument('--bars', type=int, default=3000)
    ap.add_argument('--fee', type=float, default=0.0007)
    ap.add_argument('--json', default=None)
    args = ap.parse_args()
    base = yaml.safe_load(open(os.path.join(ROOT, 'config.yaml')))
    pairs = DEFAULT_PAIRS[:args.pairs]
    data = {}
    for p in pairs:
        raw = load_cached(p, '1h', args.bars, refresh=False)
        data[p] = (raw, htf_frame(raw, base.get('htf_timeframe', '4h')))
    out = {'generated': datetime.now(timezone.utc).isoformat(),
           'strategy': args.strategy, 'pairs': pairs, 'bars': args.bars,
           'fee_per_side': args.fee, 'variants': {}}
    for label, over in VARIANTS.items():
        if args.strategy == 'supply_demand_v2' and label == 'entry_near':
            pass
        c = copy.deepcopy(base)
        c.setdefault(args.strategy, {}).update(over)
        model = (SupplyDemandV2(c) if args.strategy == 'supply_demand_v2'
                 else SupplyDemand(c))
        # V1's U2 gate/ADX are its own keys; V2 has its own defaults. Nothing
        # else is changed, so the controls stay comparable.
        all_tr = []
        for p, (raw, htf) in data.items():
            all_tr += replay_pair(model, args.strategy, raw, htf, None, c,
                                  args.fee, pair=p)
        all_tr.sort(key=lambda t: (str(t['dt']), str(t.get('pair'))))
        m = metrics(all_tr)
        half = len(all_tr) // 2
        first = metrics(all_tr[:half])
        second = metrics(all_tr[half:])
        out['variants'][label] = {'overrides': over, 'pooled': m,
                                  'first': first, 'second': second,
                                  'trades': all_tr}
        if m:
            print(f"{label:15} n={m['n']:3d} win={m['win']:5.1f}% "
                  f"exp={m['exp']:+.3f}R pf={m['pf']:4.2f} dd={m['maxdd']:7.1f}R "
                  f"| 1st {first['exp']:+.3f}R / 2nd {second['exp']:+.3f}R")
        else:
            print(f'{label:15} no trades')
    if args.json:
        os.makedirs(os.path.dirname(args.json), exist_ok=True)
        json.dump(out, open(args.json, 'w'), indent=2, default=str)
        print('written', args.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
