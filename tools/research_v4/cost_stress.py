"""One uniform cost-stress definition for every V4 family.

The first V4 report used the phrase "2x cost" for two different things (doubled
*expectancy* gate on gold, and a PF-after-stress gate elsewhere), and the stress
multiplier was applied to spread+impact only. This module fixes that ambiguity
by declaring one definition and computing it identically everywhere:

    stressed_r(k) = r_gross - fees - k * spread_impact - funding

`fees` and `funding` are NOT multiplied (they are venue-set and already
measured); `k` scales the modelled half-spread + market impact, the only cost
components that are estimates rather than published numbers. This is the
conservative reading: if the estimate is wrong, it is wrong low.

Every table states PF and expectancy at k = 1, 2, 3 plus the change per trade,
so a reader can see whether a family is cost-marginal or payoff-marginal.
"""
from __future__ import annotations

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from tools.research_v4 import analyze  # noqa: E402

LEVELS = (1.0, 2.0, 3.0)


def stressed_trades(trades, k):
    """Apply the declared stress to stored cost components."""
    out = []
    for t in trades:
        if 'r_gross' not in t:
            continue
        r = (float(t['r_gross']) - float(t.get('fee_r', 0))
             - float(t.get('slippage_r', 0)) * float(k)
             - float(t.get('funding_r', 0)))
        out.append({**t, 'r': r})
    return out


def table(trades, label=''):
    rows = {}
    for k in LEVELS:
        m = analyze.metrics(stressed_trades(trades, k))
        rows[f'{k:g}x'] = {'n': m['n'], 'expectancy_r': m['expectancy_r'],
                           'pf': m['pf'], 'total_r': m['total_r']}
    base = rows['1x']
    for k in LEVELS:
        rows[f'{k:g}x']['delta_expectancy_vs_1x'] = round(
            (rows[f'{k:g}x']['expectancy_r'] or 0) - (base['expectancy_r'] or 0), 4)
        rows[f'{k:g}x']['pf_delta_vs_1x'] = round(
            (rows[f'{k:g}x']['pf'] or 0) - (base['pf'] or 0), 4)
    return {'label': label, 'n': base['n'], 'levels': rows,
            'definition': ('stressed_r = r_gross - fees - k*(half_spread+impact) '
                           '- funding; fees and funding are not multiplied'),
            'cost_fraction_of_gross': round(
                float(sum(abs(t.get('cost_r', 0) + t.get('funding_r', 0))
                          for t in trades)) /
                max(1e-9, sum(abs(float(t.get('r_gross', 0))) for t in trades)), 4)}


def load(path):
    doc = json.load(open(path))
    if 'trades' in doc:
        return doc['trades']
    out = []
    for pairs in doc['results'].values():
        for res in pairs.values():
            out.extend(res.get('trades') or [])
    return out


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--evidence', action='append', required=True,
                    help='path=label pairs')
    ap.add_argument('--json', required=True)
    args = ap.parse_args()
    report = {'definition': 'see tools/research_v4/cost_stress.py', 'families': {}}
    for item in args.evidence:
        path, _, label = item.partition('=')
        label = label or os.path.basename(path)
        trades = load(path)
        report['families'][label] = table(trades, label)
        f = report['families'][label]['levels']
        print(f"{label:38} n={report['families'][label]['n']:4d} "
              f"PF 1x/2x/3x = {f['1x']['pf']}/{f['2x']['pf']}/{f['3x']['pf']}  "
              f"dExp/trade 2x = {f['2x']['delta_expectancy_vs_1x']:+.4f}")
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    json.dump(report, open(args.json, 'w'), indent=2, default=str)
    print('written', args.json)


if __name__ == '__main__':
    main()
