"""Existing strategies by causal market regime (diagnostic, not qualification).

Adaptive and H8 trade streams are re-labelled with `regime_framework.classify`
at the last closed 4h bar before entry. No trade is changed or filtered.
"""
from __future__ import annotations

import json
import os
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from tools.research_v4 import dataset                       # noqa: E402
from tools.research_v4.crypto_trend import resample_4h       # noqa: E402
from tools.research_v4.regime_framework import _state, classify  # noqa: E402


def _label(pair, entry_dt, cache):
    if pair not in cache:
        cache[pair] = _state(pair)[1]
    d = cache[pair]
    t = pd.Timestamp(entry_dt)
    idx = d.index[d['dt'] < t]
    if not len(idx):
        return 'uncertain', 0.0
    i = int(idx[-1])
    return classify(d, i)


def _book(path, key='adaptive'):
    doc = json.load(open(path))
    rows = []
    if 'results' in doc:
        for _p, res in doc['results'][key].items():
            rows.extend(res['trades'])
    else:
        rows = doc.get('trades', [])
    return rows


def main():
    cache = {}
    out = {'source': 'existing strategies re-labelled by regime', 'books': {}}
    for name, path in (('adaptive', 'docs/research_v4/evidence/binance_adaptive_long.json'),
                       ('h8', 'docs/research_v4/evidence/crypto_trend_v4_fixed.json')):
        rows = _book(path, 'adaptive')
        grouped = {}
        for r in rows:
            lab, conf = _label(r['pair'], r['entry_dt'], cache)
            g = grouped.setdefault(lab, {'n': 0, 'r': 0.0, 'wins': 0})
            g['n'] += 1; g['r'] += float(r['r']); g['wins'] += int(float(r['r']) > 0)
        out['books'][name] = {
            k: {'n': v['n'], 'total_r': round(v['r'], 2),
                'expectancy_r': round(v['r'] / v['n'], 4),
                'win_pct': round(v['wins'] / v['n'] * 100, 1)}
            for k, v in sorted(grouped.items())}
    json.dump(out, open('docs/research_v4/evidence/existing_regime_v4.json', 'w'), indent=2)
    print(json.dumps(out, indent=2))


if __name__ == '__main__':
    main()
