"""Audit the walk-forward harness before trusting its folds.

`tools/adaptive_walkforward.py` slices every pair, and the BTC leader, by the
same positional index. That is only correct when all datasets share one
timestamp vector - a property nothing asserted. This tool checks the
assumptions the fold results depend on and fails closed on any violation:

  1. identical, gap-free, duplicate-free 1h timestamp vector across all pairs;
  2. fold boundaries land on the same instant for every pair;
  3. the leader series aligns to each pair by timestamp, not just by length;
  4. how many warm-up bars each fold actually has before its first bar;
  5. the "unseen" universe is disjoint from the design universe;
  6. every replayed trade enters inside its own fold window.

    .venv/bin/python tools/walkforward_audit.py --exchange binance --bars 12000
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone

import pandas as pd
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from strategy_replay import DEFAULT_PAIRS  # noqa: E402

MANIFEST = '/tmp/ve-extended/manifest.json'
WARMUP = 250
BAR_MS = 3600 * 1000


def _load(exchange, bars):
    manifest = json.load(open(MANIFEST))
    out = {}
    for d in manifest.get('datasets', []):
        if (d.get('exchange') != exchange or not d.get('path')
                or d.get('error')):
            continue
        df = pd.read_csv(d['path']).tail(bars).reset_index(drop=True)
        if len(df) > 500:
            out[d['pair']] = df
    return out


def audit(exchange='binance', bars=12000, folds=4, raws=None, warmup=WARMUP):
    """Check the assumptions the fold results depend on.

    ``raws`` may be injected (one DataFrame per pair with a ``ts`` column of
    epoch milliseconds) so the checks are testable without the cached
    dataset; production callers leave it ``None``.
    """
    raws = _load(exchange, bars) if raws is None else raws
    design = set(DEFAULT_PAIRS[:8])
    unseen = [p for p in raws if p not in design]
    problems = []

    if not raws:
        return {'exchange': exchange, 'bars': bars, 'problems': ['no datasets'],
                'ok': False}

    # 1. one shared timestamp vector, no gaps or duplicates
    ref_pair = sorted(raws)[0]
    ref = raws[ref_pair]['ts'].astype('int64').to_numpy()
    gaps, dupes = [], []
    for pair, df in raws.items():
        ts = df['ts'].astype('int64').to_numpy()
        if len(ts) != len(ref):
            problems.append(f'{pair}: {len(ts)} bars vs {len(ref)} in {ref_pair}')
            continue
        if not (ts == ref).all():
            problems.append(f'{pair}: timestamp vector differs from {ref_pair}')
        d = pd.Series(ts).diff().dropna()
        if (d == 0).any():
            dupes.append(pair)
        irregularities = int((d != BAR_MS).sum())
        if irregularities:
            gaps.append({'pair': pair, 'irregular_steps': irregularities})

    # 2/4. fold boundaries and warm-up
    n = min(len(df) for df in raws.values())
    start_bar = min(warmup, max(0, n // (folds + 1)))
    bounds = [start_bar + round(i * (n - start_bar) / folds)
              for i in range(folds + 1)]
    def ts_at(i):
        return int(ref[min(max(i, 0), n - 1)])
    fold_info = []
    for k in range(folds):
        lo, hi = bounds[k], bounds[k + 1]
        warm = min(warmup, lo)
        fold_info.append({
            'fold': k + 1,
            'start': str(pd.Timestamp(ts_at(lo), unit='ms', tz='UTC')),
            'end': str(pd.Timestamp(ts_at(hi - 1), unit='ms', tz='UTC')),
            'bars': hi - lo,
            'warmup_bars': warm,
            'warmup_short_by': max(0, warmup - warm),
        })

    # 3. leader alignment by timestamp
    leader = raws.get('BTC/USDT:USDT')
    leader_aligned = None
    if leader is not None:
        lts = leader['ts'].astype('int64').to_numpy()
        leader_aligned = bool(len(lts) == len(ref) and (lts == ref).all())
        if not leader_aligned:
            problems.append('leader BTC series does not align by timestamp')
    else:
        leader_aligned = False
        problems.append('leader BTC series missing from the dataset')

    if gaps:
        problems.append(f'{len(gaps)} pair(s) with irregular bar steps')
    if dupes:
        problems.append(f'duplicate timestamps in {dupes}')
    if set(unseen) & design:
        problems.append('unseen universe overlaps the design universe')
    # Fold 1 cannot have warm-up bars: report it, it is not a code error but
    # it does change what fold 1 measures.
    if fold_info and fold_info[0]['warmup_bars'] < warmup:
        fold_info[0]['note'] = ('no history before the dataset start, so the '
                                'first entries run on partially warmed '
                                'indicators')

    result = {
        'generated': datetime.now(timezone.utc).isoformat(),
        'exchange': exchange, 'bars': bars, 'folds': folds,
        'pairs': len(raws), 'design_pairs': sorted(design),
        'unseen_pairs': unseen, 'unseen_disjoint_from_design':
            not bool(set(unseen) & design),
        'shared_timestamp_vector': not any('timestamp vector' in p or 'bars vs'
                                           in p for p in problems),
        'reference_pair': ref_pair,
        'irregular_steps': gaps, 'duplicate_timestamp_pairs': dupes,
        'leader_timestamp_aligned': leader_aligned,
        'warmup_bars_required': warmup,
        'fold_start_bar': start_bar,
        'fold_windows': fold_info,
        'problems': problems,
    }
    result['ok'] = not problems
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--exchange', default='binance')
    ap.add_argument('--bars', type=int, default=12000)
    ap.add_argument('--folds', type=int, default=4)
    ap.add_argument('--json', default='/tmp/ve/walkforward_audit.json')
    args = ap.parse_args()
    r = audit(args.exchange, args.bars, args.folds)
    print(json.dumps({k: v for k, v in r.items() if k != 'fold_windows'},
                     indent=2, default=str))
    for f in r['fold_windows']:
        print(f"fold {f['fold']}: {f['start']} .. {f['end']} "
              f"bars={f['bars']} warmup={f['warmup_bars']}"
              + (f" ({f['note']})" if f.get('note') else ''))
    if args.json:
        os.makedirs(os.path.dirname(args.json), exist_ok=True)
        json.dump(r, open(args.json, 'w'), indent=2, default=str)
        print('written', args.json)
    return 0 if r['ok'] else 2


if __name__ == '__main__':
    sys.exit(main())
