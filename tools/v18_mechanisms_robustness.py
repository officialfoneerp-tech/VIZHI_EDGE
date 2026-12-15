#!/usr/bin/env python3
"""V18 reproducibility pack for VOL_EXPANSION_4H robustness statistics.

Reads the committed `mechanisms_4h.json` trade list and writes
`mechanism_robustness.json`: 4 equal-span folds (all trades included, the last
fold bounded above only by the data), per-pair and per-side expectancy, the
stationary-bootstrap Monte Carlo (seed 7, 2000 runs, 1 % risk, 15 % DD limit),
and the doubled-fee stress (subtract one more round-trip fee per trade).
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path('/home/ubuntu/edge-v18')
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
from mc_robustness import optimal_block_length, simulate  # noqa: E402

V = ROOT / 'research/external_tech/evidence/v18'


def stats(r):
    r = np.asarray(r, float)
    wins, losses = r[r > 0], -r[r < 0]
    return {'n': int(len(r)), 'exp': round(float(r.mean()), 4),
            'pf': round(float(wins.sum() / losses.sum()), 3)
            if losses.sum() else None,
            'tot': round(float(r.sum()), 2)}


def main():
    src = json.loads((V / 'mechanisms_4h.json').read_text())
    mech = src['mechanisms']['VOL_EXPANSION_4H']
    df = pd.DataFrame(mech['trades'])
    df['entry'] = pd.to_datetime(df['entry_dt'], utc=True)
    df = df.sort_values('entry').reset_index(drop=True)
    r = df['r'].to_numpy(float)
    block = optimal_block_length(r)
    mc = simulate(r, runs=2000, block=block['stationary'], scheme='stationary',
                  risk_frac=0.01, dd_limit=0.15)
    span = df['entry'].max() - df['entry'].min()
    edges = [df['entry'].min() + span * i / 4 for i in range(4)]
    folds = []
    for k in range(4):
        if k < 3:
            seg = df[(df['entry'] >= edges[k]) & (df['entry'] < edges[k + 1])]
        else:
            seg = df[df['entry'] >= edges[k]]
        st = stats(seg['r'])
        folds.append({'fold': k + 1, 'n': st['n'], 'exp': st['exp'],
                      'pf': st['pf']})
    pairs = {p: {'count': int(len(g)), 'mean': round(float(g['r'].mean()), 3)}
             for p, g in df.groupby('pair')}
    sides = {s: {'count': int(len(g)), 'mean': round(float(g['r'].mean()), 3)}
             for s, g in df.groupby('side')}
    fee_r = df['fee_r'].to_numpy(float)
    dbl = stats(r - fee_r)          # 2x total transaction cost
    tri = stats(r - 2 * fee_r)      # 3x total transaction cost
    out = {'tool': 'tools/v18_mechanisms_robustness.py',
           'source': str(V / 'mechanisms_4h.json'),
           'VOL_EXPANSION_4H': {
               'n': int(len(r)), 'exp': round(float(r.mean()), 4),
               'PF': round(float(r[r > 0].sum() / abs(r[r < 0].sum())), 3),
               'MC': {
                   'n_trades': mc.n_trades, 'block': round(mc.block, 4),
                   'scheme': mc.scheme, 'runs': mc.runs,
                   'risk_frac': mc.risk_frac, 'expectancy': round(mc.expectancy, 4),
                   'p05': round(mc.p05, 4), 'p50': round(mc.p50, 4),
                   'p95': round(mc.p95, 4), 'dd_p50': round(mc.dd_p50, 4),
                   'dd_p95': round(mc.dd_p95, 4),
                   'prob_dd_ge_limit': mc.prob_dd_ge_limit,
                   'prob_exp_le_0': mc.prob_exp_le_0,
                   'prob_ruin': mc.prob_ruin,
                   'prob_terminal_below_start': mc.prob_terminal_below_start},
               'folds': folds,
               'pairs': pairs,
               'sides': sides,
               'doubled_cost_exp': dbl['exp'], 'doubled_cost_PF': dbl['pf'],
               'tripled_cost_exp': tri['exp'], 'tripled_cost_PF': tri['pf'],
               'monthly_share': mech.get('positive_months_365'),
               'months': mech.get('months_365'),
               'holdout': mech.get('holdout'),
               'development': mech.get('development'),
               'windows': mech.get('windows'),
           }}
    (V / 'mechanism_robustness.json').write_text(
        json.dumps(out, indent=1, default=str) + '\n')
    print(json.dumps(out['VOL_EXPANSION_4H'], indent=1)[:1800])
    return 0


if __name__ == '__main__':
    sys.exit(main())
