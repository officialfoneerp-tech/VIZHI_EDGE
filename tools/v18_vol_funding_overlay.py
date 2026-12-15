#!/usr/bin/env python3
"""V18 continuation — pre-registered funding-tailwind overlay on VOL_EXPANSION_4H.

Trial ID: V18-CONT-1 (registered before this run in STRATEGY_EXPERIMENT_LEDGER).
Hypothesis: the V17 C2 result showed settled-funding tailwind selects better
trades; test the same fixed carry filter on the V18 volatility-expansion
mechanism without changing its entries/exits or tuning a threshold.

Rule (fixed before running):
  * take the committed VOL_EXPANSION_4H trade stream;
  * look up the last settled Binance funding rate with timestamp <= entry_ms
    (causal); carry = -side_sign * rate;
  * keep a trade only when carry >= +0.00005 (5 bp), the V17 C2 threshold;
  * a trade missing funding history is an error (fail closed, validation false).

Candidate gate (fixed): full expectancy > 0, holdout expectancy > 0,
profit factor >= 1.20, stationary bootstrap P(E<=0) <= 0.10, and at least
60% of the four equal-span folds positive. Otherwise REJECTED/INSUFFICIENT.
No parameter sweep, no holdout tuning, no live change.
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
from v18_mechanisms import load_funding  # noqa: E402

V = ROOT / 'research/external_tech/evidence/v18'
THRESHOLD = 0.00005


def stats(rows):
    if not rows:
        return {'n': 0}
    r = np.array([x['r'] for x in rows], float)
    wins, losses = r[r > 0], -r[r < 0]
    eq = np.cumsum(r)
    return {'n': int(len(r)), 'win': round(float((r > 0).mean() * 100), 1),
            'exp': round(float(r.mean()), 4),
            'pf': round(float(wins.sum() / losses.sum()), 3)
            if losses.sum() > 0 else None,
            'tot': round(float(r.sum()), 2),
            'maxdd_r': round(float((eq - np.maximum.accumulate(eq)).min()), 2)}


def main():
    src = json.loads((V / 'mechanisms_4h.json').read_text())
    trades = [dict(t) for t in src['mechanisms']['VOL_EXPANSION_4H']['trades']]
    fund_cache = {}
    kept = []
    missing = 0
    for t in trades:
        p = t['pair']
        if p not in fund_cache:
            fund_cache[p] = load_funding(p)['rows']
        rows = fund_cache[p]
        ts = t['entry_ms']
        rate = None
        for fts, fr in rows:
            if fts <= ts:
                rate = float(fr)
            else:
                break
        if rate is None:
            missing += 1
            continue
        side = 1 if str(t['side']).upper() in ('LONG', '1') else -1
        carry = -side * rate
        item = dict(t)
        item['carry_entry'] = round(carry, 8)
        item['funding_rate_entry'] = rate
        if carry >= THRESHOLD:
            kept.append(item)
    if missing:
        raise SystemExit(f'funding lookup missing for {missing} trades; '
                         'validation_ok false (fail closed)')
    df = pd.DataFrame(kept)
    df['entry'] = pd.to_datetime(df['entry_dt'], utc=True)
    df = df.sort_values('entry').reset_index(drop=True)
    hold_start = pd.Timestamp(src['holdout_start'], tz='UTC')
    base = src['mechanisms']['VOL_EXPANSION_4H']
    out = {
        'tool': 'tools/v18_vol_funding_overlay.py',
        'trial_id': 'V18-CONT-1',
        'rule': {'source': 'VOL_EXPANSION_4H trades',
                 'funding_lookup': 'last settled rate with ts <= entry_ms',
                 'carry': '-side*rate', 'threshold': THRESHOLD},
        'validation_ok': True,
        'baseline': {'all': base['all'], 'dev': base['development'],
                     'holdout': base['holdout']},
        'filtered': {
            'all': stats(kept),
            'development': stats(df[df['entry'] < hold_start].to_dict('records')),
            'holdout': stats(df[df['entry'] >= hold_start].to_dict('records')),
            'pairs': {p: stats(g.to_dict('records'))
                      for p, g in df.groupby('pair')},
        },
    }
    r = df['r'].to_numpy(float)
    if len(r) >= 11:
        mc = simulate(r, runs=2000,
                      block=optimal_block_length(r)['stationary'],
                      scheme='stationary', risk_frac=0.01, dd_limit=0.15)
        out['filtered']['monte_carlo'] = {
            'runs': mc.runs, 'block': round(mc.block, 4),
            'prob_exp_le_0': mc.prob_exp_le_0,
            'dd_p95': round(mc.dd_p95, 4)}
    span = df['entry'].max() - df['entry'].min() if len(df) else None
    edges = [df['entry'].min() + span * i / 4 for i in range(4)] if len(df) else []
    folds = []
    for k in range(4):
        if not len(df):
            break
        seg = df[(df['entry'] >= edges[k]) & (df['entry'] < edges[k + 1])] if k < 3 else df[df['entry'] >= edges[k]]
        st = stats(seg.to_dict('records'))
        folds.append({'fold': k + 1, 'n': st['n'], 'exp': st.get('exp'),
                      'pf': st.get('pf')})
    out['filtered']['folds'] = folds
    out['filtered']['doubled_cost'] = stats(
        [{**t, 'r': t['r'] - t.get('fee_r', 0.0)} for t in kept])
    # gates
    a = out['filtered']['all']; h = out['filtered']['holdout']
    f = folds
    gate = {
        'positive_full': (a.get('exp') or 0) > 0,
        'positive_holdout': (h.get('exp') or 0) > 0,
        'pf_ge_1_20': (a.get('pf') or 0) >= 1.20,
        'mc_probe': out['filtered'].get('monte_carlo', {}).get('prob_exp_le_0') is not None
                    and out['filtered']['monte_carlo']['prob_exp_le_0'] <= 0.10,
        'folds_60pct': sum(1 for x in f if (x.get('exp') or 0) > 0) >= 0.6 * max(1, len(f)),
    }
    out['gate'] = gate
    out['verdict'] = ('CANDIDATE' if all(gate.values()) else
                      ('INSUFFICIENT' if not f or a.get('n', 0) < 30 else 'REJECTED'))
    out['trades'] = kept
    (V / 'vol_funding_overlay.json').write_text(json.dumps(out, indent=2, default=str) + '\n')
    print(json.dumps({k: out[k] for k in ('validation_ok', 'baseline', 'filtered', 'gate', 'verdict')}, indent=1)[:4000])
    return 0


if __name__ == '__main__':
    sys.exit(main())
