"""How much of the fold losses is correlated concentration?

The financial audit marks "correlated positions" PARTIAL: the book caps
same-direction COUNT but does not know whether the positions move together.
`portfolio_sim(correlation_limit=...)` now refuses a second same-direction
position whose recent returns correlate at or above the limit (positive
correlation only - an anti-correlated long is a hedge, not extra risk).

Pre-registered for this study, before running it:
    correlation_limit = 0.8, window = 120 bars (5 days of 1h returns)

The question is descriptive: if the guard changes almost nothing, the caps
already contain the concentration and the PARTIAL can be closed as
"measured, immaterial". If it changes the folds a lot, the concentration was
real and the guard belongs in future profiles.

    .venv/bin/python tools/correlation_study.py --exchange binance --bars 12000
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

from adaptive_walkforward import _funding_for, _load, common_fold_bounds  # noqa: E402
from core.risk_profiles import portfolio_kwargs  # noqa: E402
from derisk_study import fold_trades  # noqa: E402
from strategy_replay import DEFAULT_PAIRS  # noqa: E402

FEE = 0.0007
PROFILES = ('adaptive_baseline_v1', 'adaptive_conservative_v1', 'production')
CORRELATION_LIMIT = 0.8
CORRELATION_WINDOW = 120


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--exchange', default='binance')
    ap.add_argument('--bars', type=int, default=12000)
    ap.add_argument('--folds', type=int, default=4)
    ap.add_argument('--warmup', type=int, default=250)
    ap.add_argument('--fee', type=float, default=FEE)
    ap.add_argument('--json', default='/tmp/ve/correlation_study.json')
    args = ap.parse_args()
    cfg = yaml.safe_load(open(os.path.join(ROOT, 'config.yaml')))
    raws = _load(args.exchange, args.bars)
    design = set(DEFAULT_PAIRS[:8])
    unseen = [p for p in raws if p not in design]
    funding = {}
    for pair in unseen:
        try:
            rows, audit = _funding_for(pair, raws[pair], args.exchange)
            if audit.get('complete'):
                funding[pair] = rows
        except Exception:
            continue
    bounds, _lo, _hi, _base = common_fold_bounds(
        {p: raws[p] for p in unseen}, args.folds, args.warmup)
    from portfolio_sim import simulate
    out = {'generated': datetime.now(timezone.utc).isoformat(),
           'exchange': args.exchange, 'bars': args.bars,
           'pre_registered': {'correlation_limit': CORRELATION_LIMIT,
                              'window_bars': CORRELATION_WINDOW},
           'folds': []}
    for k in range(args.folds):
        trades, candles = fold_trades(raws, unseen, funding, cfg,
                                      (bounds[k], bounds[k + 1]),
                                      args.warmup, args.fee)
        row = {'fold': k + 1, 'trades': len(trades), 'profiles': {}}
        for name in PROFILES:
            kw = portfolio_kwargs(name, cfg)
            base = simulate(trades, candles=candles, require_complete_data=True, **kw)
            guard = simulate(trades, candles=candles, require_complete_data=True,
                             correlation_limit=CORRELATION_LIMIT,
                             correlation_window=CORRELATION_WINDOW, **kw)
            row['profiles'][name] = {
                'current': {'return_pct': base['return_pct'],
                            'max_drawdown_pct': base['max_drawdown_pct'],
                            'closed': base['closed']},
                'guarded': {'return_pct': guard['return_pct'],
                            'max_drawdown_pct': guard['max_drawdown_pct'],
                            'closed': guard['closed'],
                            'rejected_correlated': guard['rejected']['correlated']},
            }
        out['folds'].append(row)
        print(f"fold {k+1}: n={len(trades)} " + ' '.join(
            f"{n}: {row['profiles'][n]['current']['return_pct']:+.2f}"
            f"->{row['profiles'][n]['guarded']['return_pct']:+.2f}% "
            f"blocked={row['profiles'][n]['guarded']['rejected_correlated']}"
            for n in PROFILES))
    agg = {}
    for name in PROFILES:
        cur = [f['profiles'][name]['current'] for f in out['folds']]
        gua = [f['profiles'][name]['guarded'] for f in out['folds']]
        agg[name] = {
            'current_mean_return': round(sum(c['return_pct'] for c in cur) / len(cur), 3),
            'guarded_mean_return': round(sum(g['return_pct'] for g in gua) / len(gua), 3),
            'current_worst_dd': round(max(c['max_drawdown_pct'] for c in cur), 3),
            'guarded_worst_dd': round(max(g['max_drawdown_pct'] for g in gua), 3),
            'trades_blocked': sum(g['rejected_correlated'] for g in gua),
        }
    out['aggregate'] = agg
    print(json.dumps(agg, indent=2))
    if args.json:
        os.makedirs(os.path.dirname(args.json), exist_ok=True)
        json.dump(out, open(args.json, 'w'), indent=2, default=str)
        print('written', args.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
