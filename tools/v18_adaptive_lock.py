#!/usr/bin/env python3
"""V18: concentration-reducing risk rules for Adaptive Pro (pre-registered).

Rule under test — **monthly profit lock**: once the book's realised R in the
current calendar month reaches +T, the risk of any new position in that month
is halved (0.5×); it resets at the first entry of the next month. This is a
risk-layer rule, not a change to the strategy: entries, exits and the trade
stream are identical.

Pre-registered thresholds T ∈ {+5, +10, +15} R (the median positive month is
about +5 R; June is +54 R). Evaluated with the live-like portfolio constraints
(max 3 open, same-side cap 2, one position per pair, chronological entry/exit)
in R units on the committed 365-day Adaptive trade stream. Realised R is booked
only when a trade's exit event is processed; an entry reads the realised total
available at its own timestamp (no look-ahead).

Gates for "supported": total R is not lower than the no-lock baseline's
out-of-sample (last 30 % by entry time) total and June's share of the year
falls materially without turning the year negative.
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path('/home/ubuntu/edge-v18')
E = ROOT / 'research/external_tech/evidence/strategy'


def load():
    d = json.loads((E / 'adaptive_variants_365.json').read_text())['variants']['baseline']['trades']
    rows = []
    for t in d:
        rows.append({'pair': t['pair'], 'side': t['side'],
                     'entry_dt': t['entry_dt'], 'exit_dt': t['dt'],
                     'r': float(t['r']), 'reason': t.get('reason')})
    rows.sort(key=lambda x: (pd.Timestamp(x['entry_dt']), x['pair']))
    return rows


def simulate(rows, max_open=3, side_cap=2, lock_threshold=None):
    """Chronological slot simulation; returns per-trade records and stats.

    Causality: a trade's R is added to the *realised* month-to-date total only
    when its exit event is processed (attributed to the exit calendar month);
    an entry's risk multiplier is read from the realised total available at
    that entry timestamp. The triggering trade is never itself halved.
    Events follow the original chronological convention (entries before
    exits at the same timestamp); a same-timestamp round trip therefore opens
    and closes in that order without accruing look-ahead P&L.
    """
    events = []
    for i, t in enumerate(rows):
        events.append((pd.Timestamp(t['entry_dt']), 0, i, 'entry'))
        events.append((pd.Timestamp(t['exit_dt']), 1, i, 'exit'))
    events.sort()
    open_pos = {}
    accepted = []
    month_r = {}      # realised R by exit calendar month
    month_mult = {}   # risk multiplier by entry calendar month

    def month_of(ts):
        return ts.strftime('%Y-%m')

    for ts, kind, i, _ in events:
        if kind == 1:
            rec = open_pos.pop(i, None)
            if rec is not None:
                month_r[rec['exit_month']] = (
                    month_r.get(rec['exit_month'], 0.0) + rec['r'])
            continue
        t = rows[i]
        if len(open_pos) >= max_open:
            continue
        sides = sum(1 for p in open_pos.values() if p['side'] == t['side'])
        if sides >= side_cap:
            continue
        if any(p['pair'] == t['pair'] for p in open_pos.values()):
            continue
        m = month_of(ts)
        mult = month_mult.get(m, 1.0)
        if (lock_threshold is not None and mult == 1.0
                and month_r.get(m, 0.0) >= lock_threshold):
            mult = 0.5
        month_mult[m] = mult
        rec = {'i': i, 'pair': t['pair'], 'side': t['side'],
               'entry_dt': t['entry_dt'], 'exit_dt': t['exit_dt'],
               'r_raw': t['r'], 'r': t['r'] * mult, 'mult': mult,
               'month': m, 'exit_month': month_of(pd.Timestamp(t['exit_dt'])),
               'reason': t.get('reason')}
        open_pos[i] = rec
        accepted.append(rec)
    df = pd.DataFrame(accepted)
    if not len(df):
        return {'n': 0}
    df['exit'] = pd.to_datetime(df['exit_dt'], utc=True)
    df['month_exit'] = df['exit'].dt.strftime('%Y-%m')
    by_month = df.groupby('month_exit')['r'].sum()
    tot = float(df['r'].sum())
    eq = np.cumsum(df['r'].to_numpy())
    dd = float((eq - np.maximum.accumulate(eq)).min())
    june = float(by_month.get('2026-06', 0.0))
    cut = pd.Timestamp(df['entry_dt'].min()) + (
        pd.Timestamp(df['entry_dt'].max()) - pd.Timestamp(df['entry_dt'].min())) * 0.7
    oos = df[pd.to_datetime(df['entry_dt']) >= cut]
    return {
        'n': int(len(df)), 'total_r': round(tot, 2),
        'exp_r': round(float(df['r'].mean()), 3),
        'positive_months': int((by_month > 0).sum()),
        'months': int(len(by_month)),
        'june_r': round(june, 2),
        'june_share': round(june / tot, 3) if tot else None,
        'top_month_share': round(float(by_month.max() / tot), 3) if tot else None,
        'monthly_hhi': round(float(((by_month / tot) ** 2).sum()), 3) if tot else None,
        'maxdd_r': round(dd, 2),
        'oos_n': int(len(oos)), 'oos_total_r': round(float(oos['r'].sum()), 2),
        'oos_exp_r': round(float(oos['r'].mean()), 4) if len(oos) else None,
        'monthly_r': {m: round(float(v), 2) for m, v in by_month.items()},
        'trades': df.to_dict('records'),
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', required=True)
    args = ap.parse_args(argv)
    rows = load()
    out = {'tool': 'tools/v18_adaptive_lock.py',
           'generated_utc': datetime.now(timezone.utc).isoformat(),
           'source': str(E / 'adaptive_variants_365.json'),
           'pre_registered': 'monthly profit lock: risk x0.5 after month-to-date '
                             'realised R >= T (R booked on exit only), reset each '
                             'month; T in 5/10/15',
           'baseline_unconstrained_r': round(float(sum(t['r'] for t in rows)), 2),
           'cases': {}}
    for name, kw in (
            ('live_like_no_lock', dict(lock_threshold=None)),
            ('lock_after_5R', dict(lock_threshold=5.0)),
            ('lock_after_10R', dict(lock_threshold=10.0)),
            ('lock_after_15R', dict(lock_threshold=15.0))):
        res = simulate(rows, **kw)
        out['cases'][name] = {k: v for k, v in res.items() if k != 'trades'}
        print(f"{name:20} n={res['n']:3d} total={res['total_r']:7.2f} "
              f"June={res['june_r']:6.2f} share={res['june_share']} "
              f"DD={res['maxdd_r']:6.2f} OOS={res['oos_total_r']:6.2f} "
              f"months+={res['positive_months']}/{res['months']}")
    Path(args.json).write_text(json.dumps(out, indent=2, default=str) + '\n')
    print('written', args.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
