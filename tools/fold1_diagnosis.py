"""Why does the first independent walk-forward fold lose?

This is descriptive, not a search for a filter. It decomposes fold 1 with the
same replay code the walk-forward uses, and asks four questions that can be
answered without touching a parameter:

  1. How much of fold 1 is the equal-warm-up correction, and how much is
     genuinely the period? (reported for both layouts)
  2. Is the loss concentrated in a few trades, a few pairs, or spread out?
  3. What did the market do over that window (buy-and-hold on the same pairs)?
  4. Is fold 1 unusual, or is it the same profile that shows up in every fold?

A finding here may only be used to *describe* the failure. Turning any of it
into an entry filter would be fitting the fold it was found on, which is
exactly what the walk-forward exists to prevent.

    .venv/bin/python tools/fold1_diagnosis.py --exchange binance --bars 12000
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

from adaptive_walkforward import (_fold_trades, _funding_for, _load)  # noqa: E402
from core.adaptive_strategy import AdaptiveStrategy  # noqa: E402
from strategy_matrix import metrics  # noqa: E402
from strategy_replay import DEFAULT_PAIRS, htf_frame  # noqa: E402

FEE = 0.0007


def _benchmark(raws, lo, hi):
    """Equal-weight buy-and-hold over the fold window, in percent."""
    rets = []
    for pair, raw in raws.items():
        seg = raw.iloc[lo:hi]
        if len(seg) < 2:
            continue
        first = float(seg['close'].iloc[0])
        last = float(seg['close'].iloc[-1])
        if first > 0:
            rets.append((last - first) / first * 100.0)
    if not rets:
        return None
    return round(sum(rets) / len(rets), 3)


def _decompose(trades):
    if not trades:
        return {'n': 0}
    df = pd.DataFrame([{'pair': t['pair'], 'side': t['side'], 'r': float(t['r']),
                        'dt': pd.Timestamp(t['entry_dt'])} for t in trades])
    losses = df[df.r < 0].sort_values('r')
    total = float(df.r.sum())
    top5 = float(losses.head(5).r.sum()) if len(losses) else 0.0

    def group(col):
        g = df.groupby(col).agg(n=('r', 'size'), total_r=('r', 'sum'),
                                avg_r=('r', 'mean'))
        return {str(k): {'n': int(v['n']), 'total_r': round(float(v['total_r']), 4),
                         'avg_r': round(float(v['avg_r']), 4)}
                for k, v in g.iterrows()}

    return {
        'n': int(len(df)),
        'total_r': round(total, 4),
        'avg_r': round(float(df.r.mean()), 4),
        'win_pct': round(float((df.r > 0).mean() * 100), 2),
        'worst_trade_r': round(float(losses.r.min()), 4) if len(losses) else None,
        'top5_losses_r': round(top5, 4),
        'top5_share_of_loss': (round(top5 / total, 3)
                               if total < 0 and top5 else None),
        'by_pair': group('pair'),
        'by_side': group('side'),
        'by_month': group(df.dt.dt.to_period('M').astype(str)),
    }


def run_fold(raws, unseen, funding, cfg, lo, hi, fee, fold_label):
    trades, windows = [], {}
    leader = raws.get('BTC/USDT:USDT')
    for pair in unseen:
        if pair not in funding:
            continue
        raw = raws[pair]
        try:
            htf = htf_frame(raw, cfg.get('htf_timeframe', '4h'))
            tr, window = _fold_trades(AdaptiveStrategy(cfg), cfg, pair, raw,
                                      htf, leader, funding[pair], fee, lo, hi)
        except Exception as exc:  # pragma: no cover - reported, not hidden
            trades.append({'pair': pair, 'error': f'{type(exc).__name__}'})
            continue
        trades.extend(tr)
        windows[pair] = window
    clean = [t for t in trades if 'r' in t]
    return {
        'fold': fold_label,
        'window': [str(pd.Timestamp(int(unseen and raws[unseen[0]]['ts'].iloc[lo]),
                                    unit='ms', tz='UTC')),
                   str(pd.Timestamp(int(raws[unseen[0]]['ts'].iloc[hi - 1]),
                                    unit='ms', tz='UTC'))],
        'buy_hold_pct': _benchmark({p: raws[p] for p in unseen}, lo, hi),
        'raw': metrics(clean),
        'decomposition': _decompose(clean),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--exchange', default='binance')
    ap.add_argument('--bars', type=int, default=12000)
    ap.add_argument('--folds', type=int, default=4)
    ap.add_argument('--warmup', type=int, default=250)
    ap.add_argument('--fee', type=float, default=FEE)
    ap.add_argument('--json', default='/tmp/ve/fold1_diagnosis.json')
    args = ap.parse_args()
    cfg = yaml.safe_load(open(os.path.join(ROOT, 'config.yaml')))
    raws = _load(args.exchange, args.bars)
    design = set(DEFAULT_PAIRS[:8])
    unseen = [p for p in raws if p not in design]
    if not unseen:
        print('no unseen pairs available')
        return 2
    funding = {}
    for pair in unseen:
        try:
            rows, audit = _funding_for(pair, raws[pair], args.exchange)
            if audit.get('complete'):
                funding[pair] = rows
        except Exception:
            continue
    n = min(len(df) for df in raws.values())

    def layout(warm):
        start = min(warm, max(0, n // (args.folds + 1)))
        return [start + round(i * (n - start) / args.folds)
                for i in range(args.folds + 1)]

    out = {'generated': datetime.now(timezone.utc).isoformat(),
           'exchange': args.exchange, 'bars': args.bars,
           'unseen_pairs': unseen, 'fee_per_side': args.fee,
           'layouts': {}}
    for label, warm in (('equal_warmup', args.warmup), ('old_no_warmup_fold1', 0)):
        bounds = layout(warm)
        folds = []
        for k in range(args.folds):
            folds.append(run_fold(raws, unseen, funding, cfg,
                                  bounds[k], bounds[k + 1], args.fee, k + 1))
            print(f"{label} fold {k+1}: n={folds[-1]['raw'].get('n')} "
                  f"exp={folds[-1]['raw'].get('exp')} "
                  f"bh={folds[-1]['buy_hold_pct']}%")
        out['layouts'][label] = {'warmup': warm, 'bounds': bounds, 'folds': folds}

    if args.json:
        os.makedirs(os.path.dirname(args.json), exist_ok=True)
        json.dump(out, open(args.json, 'w'), indent=2, default=str)
        print('written', args.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
