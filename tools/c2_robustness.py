#!/usr/bin/env python3
"""C2 robustness cuts and portfolio correlation, with explicit conventions.

Created for the V17 audit follow-up (B1-F1, B6-F1/F2, C14): the folds the
reports quoted were full-history span quarters attributed by exit month, while
the 365-day window has its own quarters — one of which is negative. Both
conventions are computed here, and the portfolio correlation is computed under
two day-attribution conventions so the number is reproducible from a committed
artifact.

    .venv/bin/python tools/c2_robustness.py --json .../c2_robustness.json
"""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
E = ROOT / 'research/external_tech/evidence/strategy'


def _stats(r):
    r = np.asarray(r, dtype=float)
    if len(r) == 0:
        return {'n': 0}
    wins = r[r > 0]
    losses = -r[r < 0]
    return {'n': int(len(r)), 'exp': round(float(r.mean()), 4),
            'pf': round(float(wins.sum() / losses.sum()), 3)
            if losses.sum() > 0 else None,
            'tot': round(float(r.sum()), 2)}


def folds(df, column, span_start=None):
    df = df.sort_values(column)
    start = pd.Timestamp(span_start or df[column].min())
    end = df[column].max()
    edges = [start + (end - start) * i / 4 for i in range(5)]
    out = []
    for i in range(4):
        seg = df[(df[column] >= edges[i]) & (df[column] < edges[i + 1])]
        out.append({'fold': i + 1, 'start': str(edges[i].date()),
                    'end': str(edges[i + 1].date()), **_stats(seg['r'])})
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', required=True)
    args = ap.parse_args(argv)
    c2 = json.loads((E / 'c2_variants.json').read_text())
    short = json.loads((E / 'c2_short_only.json').read_text())
    now = pd.Timestamp('2026-12-14', tz='UTC')
    out = {'tool': 'tools/c2_robustness.py',
           'generated_utc': datetime.now(timezone.utc).isoformat(),
           'conventions': {
               'entry_dt': 'trade entry timestamp (window membership)',
               'dt': 'trade exit timestamp (monthly tables bucket on this)',
               '365d_window': 'entries with entry_dt >= 2025-12-14'},
           'c2_folds': {}, 'portfolio': {}}
    sources = {
        'baseline': c2['variants']['baseline']['trades'],
        'funding_tailwind': c2['variants']['funding_tailwind']['trades'],
        'funding_short_only': short['variants']['funding_short_only']['trades'],
    }
    frames = {}
    for name, rows in sources.items():
        df = pd.DataFrame(rows)
        df['dt'] = pd.to_datetime(df['dt'], utc=True)
        df['entry_dt'] = pd.to_datetime(df['entry_dt'], utc=True)
        frames[name] = df
        sub = df[df['entry_dt'] >= now - pd.Timedelta(days=365)]
        out['c2_folds'][name] = {
            '365d_span_quarters_by_entry': folds(sub, 'entry_dt',
                                                 now - pd.Timedelta(days=365)),
            '365d_span_quarters_by_exit': folds(sub, 'dt',
                                                sub['dt'].min()),
            'full_history_span_quarters_by_exit': folds(df, 'dt'),
            '365d_calendar_months': {
                m: {'n': int(g['r'].size), 'r': round(float(g['r'].sum()), 3)}
                for m, g in sub.groupby(sub['entry_dt'].dt.strftime('%Y-%m'))},
        }
    # Portfolio: Adaptive baseline vs C2 funding tailwind on the 365-day window.
    adp = json.loads((E / 'adaptive_variants_365.json').read_text())
    a = pd.DataFrame(adp['variants']['baseline']['trades'])
    a['dt'] = pd.to_datetime(a['dt'], utc=True)
    a['entry_dt'] = pd.to_datetime(a['entry_dt'], utc=True)
    c = frames['funding_tailwind']
    window = (pd.Timestamp('2025-12-14', tz='UTC'), now)
    res = {}
    for col in ('dt', 'entry_dt'):
        da = a[(a[col] >= window[0]) & (a[col] <= window[1])].groupby(
            a[col].dt.normalize())['r'].sum()
        dc = c[(c[col] >= window[0]) & (c[col] <= window[1])].groupby(
            c[col].dt.normalize())['r'].sum()
        j = pd.concat([da.rename('adaptive'), dc.rename('c2')],
                      axis=1).fillna(0.0)
        active = j[(j['adaptive'] != 0) | (j['c2'] != 0)]
        full = j.reindex(pd.date_range(window[0].normalize(),
                                       window[1].normalize(), freq='D'),
                         fill_value=0.0)
        res[f'by_{col}'] = {
            'active_days': int(len(active)),
            'calendar_days': int(len(full)),
            'corr_active_days': round(float(np.corrcoef(
                active['adaptive'], active['c2'])[0, 1]), 3)
            if len(active) > 2 else None,
            'corr_all_calendar_days': round(float(np.corrcoef(
                full['adaptive'], full['c2'])[0, 1]), 3),
            'both_books_active_days': int(((active['adaptive'] != 0)
                                           & (active['c2'] != 0)).sum()),
            'sum_adaptive': round(float(active['adaptive'].sum()), 2),
            'sum_c2': round(float(active['c2'].sum()), 2),
            'combined': round(float((active['adaptive'] + active['c2']).sum()), 2),
        }
    out['portfolio'] = res
    path = Path(args.json)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2, default=str) + '\n')
    for name in ('funding_tailwind', 'funding_short_only'):
        q = out['c2_folds'][name]['365d_span_quarters_by_entry']
        print(name, '365d quarters:', [(f['fold'], f['n'], f['exp'], f['pf'])
                                       for f in q])
    for k, v in res.items():
        print(k, v)
    print('written', path)
    return 0


if __name__ == '__main__':
    import sys
    sys.exit(main())
