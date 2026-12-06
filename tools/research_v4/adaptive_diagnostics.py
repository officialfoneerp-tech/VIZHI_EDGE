"""Adaptive failure anatomy: validation loss, concentration, frequency.

Reads the frozen replay artifact (no new entries, no rule change) and reports
the evidence behind three questions: why VALIDATION lost, why the full sample
depends on two pairs, and how often the strategy actually signals.

    python -m tools.research_v4.adaptive_diagnostics \
        --json docs/research_v4/evidence/adaptive_failure_v4.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

WINDOWS = {
    'development': ('2022-09-24', '2025-01-01'),
    'validation': ('2025-01-01', '2025-11-01'),
    'holdout': ('2025-11-01', '2027-01-01'),
}


def _metrics(x):
    if not len(x):
        return {'n': 0}
    r = x['r'].astype(float)
    w, l = r[r > 0], -r[r < 0]
    return {
        'n': int(len(x)), 'total_r': round(float(r.sum()), 3),
        'expectancy_r': round(float(r.mean()), 4),
        'pf': round(float(w.sum() / l.sum()), 3) if l.sum() else None,
        'win_pct': round(float((r > 0).mean() * 100), 2),
        'mfe_r_median': round(float(x['mfe_r'].median()), 3),
        'mae_r_median': round(float(x['mae_r'].median()), 3),
        'hit_1r_pct': round(float(x['hit_1r'].mean() * 100), 2),
        'r_after_hit_1r': round(float(x.loc[x['hit_1r'], 'r'].mean()), 3)
        if x['hit_1r'].any() else None,
    }


def analyse(src):
    d = json.load(open(src))
    rows = []
    for pair, res in d['results']['adaptive'].items():
        for t in res['trades']:
            t = dict(t)
            t['entry_dt'] = pd.Timestamp(t['entry_dt'])
            rows.append(t)
    df = pd.DataFrame(rows)
    out = {'source': src, 'trades': int(len(df)), 'by_window': {},
           'pair_contribution': {}, 'regime_side': {}, 'frequency': {}}
    for name, (a, b) in WINDOWS.items():
        x = df[(df.entry_dt >= a) & (df.entry_dt < b)]
        out['by_window'][name] = _metrics(x)
        out['pair_contribution'][name] = {
            p: {'n': int(len(g)), 'total_r': round(float(g.r.sum()), 3)}
            for p, g in x.groupby('pair')}
        out['regime_side'][name] = {
            f'{regime}/{side}': {'n': int(len(g)), 'total_r': round(float(g.r.sum()), 3)}
            for (regime, side), g in x.groupby(['regime', 'side'])}
    full = df.groupby('pair').r.sum().sort_values(ascending=False)
    out['pair_contribution']['full'] = {p: round(float(v), 3) for p, v in full.items()}
    out['top2_total_r'] = round(float(full.nlargest(2).sum()), 3)
    out['total_r'] = round(float(df.r.sum()), 3)
    out['top2_share_pct'] = round(float(full.nlargest(2).sum() / df.r.sum() * 100), 1)
    # Frequency is a property of the sample, not a defect.
    days = (df.entry_dt.max() - df.entry_dt.min()).days + 1
    out['frequency'] = {
        'span_days': days, 'trades_per_pair_month': round(len(df) / 8 / (days / 30.44), 3),
        'expected_trades_5d_8pairs': round(len(df) * 5 / days, 3),
        'prob_no_trade_5d': round(float(np.exp(-len(df) * 5 / days)), 3),
        'expected_trades_1d_8pairs': round(len(df) / days, 3),
    }
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--src', default='docs/research_v4/evidence/binance_adaptive_long.json')
    ap.add_argument('--json', required=True)
    args = ap.parse_args()
    res = analyse(args.src)
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    json.dump(res, open(args.json, 'w'), indent=2, default=str)
    print(json.dumps(res, indent=2, default=str))


if __name__ == '__main__':
    main()
