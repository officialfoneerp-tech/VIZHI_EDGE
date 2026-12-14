#!/usr/bin/env python3
"""Monthly performance tables from committed trade streams.

R-based returns (1R = the trade's own stop distance), which is what every
qualification run in this repository reports. A month with no closed trade is
shown as flat and counted in the denominator, so a low-frequency strategy
cannot look more consistent than it is by hiding empty months.

    .venv/bin/python tools/monthly_report.py \
        --stream adaptive=.../adaptive_variants_365.json:baseline \
        --stream c2=.../c2_variants.json:funding_tailwind \
        --stream gold=.../gold_oil_trades_tp6.json:flat \
        --json .../monthly.json
"""
import argparse
import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd


def _load(spec):
    path, _, key = spec.partition(':')
    doc = json.loads(Path(path).read_text())
    if 'variants' in doc:
        return doc['variants'][key or 'baseline']['trades']
    if 'strategies' in doc:
        return doc['strategies'][key]['trades']
    return doc.get('trades') or []


def monthly(rows, start=None, end=None):
    if not rows:
        return {'months': 0, 'rows': [], 'positive_months': 0,
                'positive_share': None, 'worst': None, 'best': None}
    df = pd.DataFrame(rows)
    df['exit'] = pd.to_datetime(df['dt'], utc=True)
    df['month'] = df['exit'].dt.strftime('%Y-%m')
    first = start or df['exit'].min().strftime('%Y-%m')
    last = end or df['exit'].max().strftime('%Y-%m')
    idx = pd.period_range(first, last, freq='M').strftime('%Y-%m')
    g = df.groupby('month')['r'].agg(['sum', 'count',
                                      lambda s: float((s > 0).mean() * 100)])
    g.columns = ['r', 'n', 'win']
    out = []
    for m in idx:
        if m in g.index:
            row = g.loc[m]
            out.append({'month': m, 'n': int(row['n']),
                        'r': round(float(row['r']), 3),
                        'win': round(float(row['win']), 1)})
        else:
            out.append({'month': m, 'n': 0, 'r': 0.0, 'win': None})
    rs = [x['r'] for x in out]
    return {'months': len(out),
            'rows': out,
            'positive_months': sum(1 for x in rs if x > 0),
            'positive_share': round(sum(1 for x in rs if x > 0) / len(rs), 3),
            'flat_months': sum(1 for x in out if x['n'] == 0),
            'worst': min(rs), 'best': max(rs),
            'total_r': round(sum(rs), 2)}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--stream', action='append', default=[],
                    help='name=path[:key]')
    ap.add_argument('--start', default=None)
    ap.add_argument('--end', default=None)
    ap.add_argument('--gold-executable', action='store_true',
                    help='drop non-executable spot shorts (PAXG) from the '
                         'stream before bucketing')
    ap.add_argument('--json', required=True)
    args = ap.parse_args(argv)
    out = {'generated_utc': datetime.now(timezone.utc).isoformat(),
           'basis': 'R (1R = trade stop distance), all costs included',
           'window': {'start': args.start, 'end': args.end},
           'streams': {}}
    for spec in args.stream:
        name, _, rest = spec.partition('=')
        path, _, key = rest.partition(':')
        rows = _load(rest)
        if args.gold_executable:
            rows = [r for r in rows
                    if not (str(r.get('pair', '')).endswith('PAXG/USDT')
                            and (r.get('side') == -1
                                 or str(r.get('side')).upper() == 'SHORT'))]
        m = monthly(rows, args.start, args.end)
        out['streams'][name] = {'source': path, 'variant': key or None, **m}
        print(f"{name:12} months={m['months']:3d} "
              f"positive={m['positive_share']} worst={m['worst']} "
              f"total={m['total_r']}R")
    path = Path(args.json)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2) + '\n')
    print('written', path)
    return 0


if __name__ == '__main__':
    import sys
    sys.exit(main())
