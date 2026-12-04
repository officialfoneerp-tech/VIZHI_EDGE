"""Evaluate the frozen strategies on a chronological holdout slice.

The slice is the OLDEST `--holdout` hours of a `strategy_matrix.py --bars N`
run, i.e. data no earlier tuning run had seen. The rules are not re-optimized
here; this is a read-only report of already-executed trades.
"""
import argparse
import json
import os
import sys
from datetime import timezone

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from strategy_matrix import metrics  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--input', default='docs/recovery/backtest_8x9000_all.json')
    ap.add_argument('--holdout-hours', type=int, default=2000)
    ap.add_argument('--json', default='/tmp/ve/holdout.json')
    args = ap.parse_args()
    d = json.load(open(args.input))
    per = {}
    # The dataset start, not the first trade: generated-at minus the number of
    # 1h bars fetched. Falls back to the first trade if the metadata is absent.
    start = None
    if d.get('generated') and d.get('bars'):
        start = pd.Timestamp(d['generated']) - pd.Timedelta(hours=int(d['bars']))
        if start.tzinfo is None:
            start = start.tz_localize('UTC')
        start = start.tz_convert(timezone.utc)
    for name, v in (d.get('strategies') or {}).items():
        tr = v.get('trades') or []
        if not tr:
            continue
        if start is None:
            starts = [pd.Timestamp(t['entry_dt']) for t in tr]
            start = min(starts).tz_convert(timezone.utc) if min(starts).tzinfo else min(starts).tz_localize('UTC')
        end = start + pd.Timedelta(hours=args.holdout_hours)

        def _naive(ts):
            ts = pd.Timestamp(ts)
            return ts.tz_localize(None) if ts.tzinfo is not None else ts
        start_n, end_n = _naive(start), _naive(end)
        # Both ends bound the holdout: a start-only filter pulled trades
        # from BEFORE the window into the holdout slice, so the "frozen
        # strategy" evidence included data the freeze had not seen.
        hold, post = [], []
        for t in tr:
            e = _naive(t['entry_dt'])
            (hold if start_n <= e < end_n else post).append(t)
        per[name] = {'window': f'{start.date()} -> {end.date()}',
                     'holdout': metrics(hold), 'after': metrics(post)}
        m = per[name]['holdout']; a = per[name]['after']
        if m:
            print(f"{name:18} holdout n={m['n']:3d} exp={m['exp']:+.4f}R "
                  f"pf={m['pf']:5.2f} tot={m['tot']:+7.1f}R | after n={a['n'] if a else 0:3d} "
                  f"exp={(a['exp'] if a else 0):+.4f}R")
        else:
            print(f'{name:18} no trades in holdout')
    out = {'input': args.input, 'holdout_hours': args.holdout_hours,
           'strategies': per}
    json.dump(out, open(args.json, 'w'), indent=2)
    print('written', args.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
