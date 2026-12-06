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
    manifest = d.get('dataset_manifest')
    if manifest is not None:
        if (manifest.get('semantics') != 'next-open-v4'
                or manifest.get('crossing_policy') != 'both_entry_and_exit_inside'
                or not manifest.get('source_sha256')):
            ap.error('unsupported or incomplete replay manifest')
        start = pd.to_datetime(manifest['holdout_start'], utc=True)
        end = pd.to_datetime(manifest['holdout_end'], utc=True)
        if not start < end:
            ap.error('invalid holdout bounds')
    else:
        # Legacy attribution is kept available for diagnosis only.
        start = (pd.to_datetime(d['generated'], utc=True) - pd.Timedelta(hours=int(d['bars']))
                 if d.get('generated') and d.get('bars') else None)
        end = None
    for name, v in (d.get('strategies') or {}).items():
        tr = v.get('trades') or []
        if not tr:
            continue
        book_start = start if start is not None else min(
            pd.to_datetime(t['entry_dt'], utc=True) for t in tr)
        book_end = end if end is not None else book_start + pd.Timedelta(hours=args.holdout_hours)
        hold, post = [], []
        boundary_excluded = 0
        for t in tr:
            entry = pd.to_datetime(t['entry_dt'], utc=True)
            if entry < book_start:
                boundary_excluded += 1
            elif entry >= book_end:
                post.append(t)
            elif manifest is not None and (not t.get('exit_available_dt') or not
                    entry <= pd.to_datetime(t['exit_available_dt'], utc=True) < book_end):
                boundary_excluded += 1
            else:
                hold.append(t)
        per[name] = {'window': f'{book_start.isoformat()} -> {book_end.isoformat()}',
                     'holdout': metrics(hold), 'after': metrics(post),
                     'boundary_excluded': boundary_excluded}
        m = per[name]['holdout']; a = per[name]['after']
        if m:
            print(f"{name:18} holdout n={m['n']:3d} exp={m['exp']:+.4f}R "
                  f"pf={m['pf']:5.2f} tot={m['tot']:+7.1f}R | after n={a['n'] if a else 0:3d} "
                  f"exp={(a['exp'] if a else 0):+.4f}R")
        else:
            print(f'{name:18} no trades in holdout')
    out = {'input': args.input, 'holdout_hours': args.holdout_hours,
           'manifest_validated': bool(manifest and d.get('validation_ok')),
           'strategies': per}
    json.dump(out, open(args.json, 'w'), indent=2)
    print('written', args.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
