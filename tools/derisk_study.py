"""Drawdown control: de-risk progressively instead of hard-stopping at 15 %.

The root cause of the negative walk-forward fold is documented: an early loss
cluster pushed the book to the 15 % drawdown brake, the brake then held every
later signal for the rest of that window, and those held signals averaged
+0.29 R. The brake protects the account but locks in the loss.

Hypothesis (fixed before the run): scaling risk down with the drawdown, rather
than stopping trades outright, keeps the book participating in a recovery while
still capping the loss.

    at >= 8 % drawdown  -> risk x 0.50
    at >= 12 % drawdown -> risk x 0.25
    the 15 % hard hold stays in place in BOTH arms

This changes only HOW MUCH is risked, never WHICH trades are taken, and the
same schedule is applied to every profile and every fold. All folds are
reported; a fold that gets worse is not dropped.

    .venv/bin/python tools/derisk_study.py --exchange binance --bars 12000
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

from adaptive_walkforward import (_fold_trades, _funding_for, _load,  # noqa: E402
                                  common_fold_bounds)
from core.adaptive_strategy import AdaptiveStrategy  # noqa: E402
from core.risk_profiles import portfolio_kwargs  # noqa: E402
from strategy_replay import DEFAULT_PAIRS, htf_frame  # noqa: E402

FEE = 0.0007
PROFILES = ('adaptive_baseline_v1', 'adaptive_conservative_v1', 'production')
# Pre-registered schedule. Not tuned after seeing any fold.
DERISK = [(8.0, 0.5), (12.0, 0.25)]


def fold_trades(raws, unseen, funding, cfg, bounds, warm, fee):
    """All trades for one fold, using the walk-forward's own construction."""
    lo_ts, hi_ts = bounds
    trades, candles = [], {}
    leader = raws.get('BTC/USDT:USDT')
    for pair in unseen:
        if pair not in funding:
            continue
        raw = raws[pair]
        ts = raw['ts'].astype('int64').to_numpy()
        lo = int(ts.searchsorted(lo_ts, 'left'))
        hi = int(ts.searchsorted(hi_ts, 'left'))
        if hi - lo < 50:
            continue
        htf = htf_frame(raw, cfg.get('htf_timeframe', '4h'))
        tr, window = _fold_trades(AdaptiveStrategy(cfg), cfg, pair, raw, htf,
                                  leader, funding[pair], fee, lo, hi, warm=warm)
        trades.extend(tr)
        d = window.copy()
        d['timestamp'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
        candles[pair] = d
    return trades, candles


def summarise(out):
    return {'return_pct': out.get('return_pct'),
            'max_drawdown_pct': out.get('max_drawdown_pct'),
            'closed': out.get('closed'),
            'validation_ok': out.get('validation_ok')}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--exchange', default='binance')
    ap.add_argument('--bars', type=int, default=12000)
    ap.add_argument('--folds', type=int, default=4)
    ap.add_argument('--warmup', type=int, default=250)
    ap.add_argument('--fee', type=float, default=FEE)
    ap.add_argument('--json', default='/tmp/ve/derisk_study.json')
    args = ap.parse_args()
    cfg = yaml.safe_load(open(os.path.join(ROOT, 'config.yaml')))
    raws = _load(args.exchange, args.bars)
    design = set(DEFAULT_PAIRS[:8])
    unseen = [p for p in raws if p not in design]
    funding = {}
    audits = {}
    for pair in unseen:
        try:
            rows, audit = _funding_for(pair, raws[pair], args.exchange)
            audits[pair] = audit
            if audit.get('complete'):
                funding[pair] = rows
        except Exception:
            continue
    bounds, lo0, hi0, base = common_fold_bounds(
        {p: raws[p] for p in unseen}, args.folds, args.warmup)
    from portfolio_sim import simulate
    result = {'generated': datetime.now(timezone.utc).isoformat(),
              'exchange': args.exchange, 'bars': args.bars,
              'unseen_pairs': unseen, 'fee_per_side': args.fee,
              'warmup': args.warmup,
              'pre_registered_derisk': DERISK,
              'hard_hold_in_both_arms': True,
              'folds': []}
    for k in range(args.folds):
        trades, candles = fold_trades(raws, unseen, funding, cfg,
                                      (bounds[k], bounds[k + 1]),
                                      args.warmup, args.fee)
        row = {'fold': k + 1,
               'start': str(pd.Timestamp(bounds[k], unit='ms', tz='UTC')),
               'end': str(pd.Timestamp(bounds[k + 1] - 1, unit='ms', tz='UTC')),
               'trades': len(trades), 'profiles': {}}
        for name in PROFILES:
            kw = portfolio_kwargs(name, cfg)
            cur = simulate(trades, candles=candles, require_complete_data=True, **kw)
            der = simulate(trades, candles=candles, require_complete_data=True,
                           derisk_schedule=DERISK, **kw)
            row['profiles'][name] = {'current': summarise(cur),
                                     'derisk': summarise(der)}
        result['folds'].append(row)
        print(f"fold {k+1}: n={len(trades)} " + ' '.join(
            f"{n}: {row['profiles'][n]['current']['return_pct']:+.2f}%"
            f"/DD{row['profiles'][n]['current']['max_drawdown_pct']:.2f}"
            f" -> {row['profiles'][n]['derisk']['return_pct']:+.2f}%"
            f"/DD{row['profiles'][n]['derisk']['max_drawdown_pct']:.2f}"
            for n in PROFILES))
    # Aggregate, reported for every profile and both arms.
    agg = {}
    for name in PROFILES:
        cur = [f['profiles'][name]['current'] for f in result['folds']]
        der = [f['profiles'][name]['derisk'] for f in result['folds']]
        agg[name] = {
            'current_mean_return': round(sum(c['return_pct'] for c in cur) / len(cur), 3),
            'derisk_mean_return': round(sum(d['return_pct'] for d in der) / len(der), 3),
            'current_worst_dd': round(max(c['max_drawdown_pct'] for c in cur), 3),
            'derisk_worst_dd': round(max(d['max_drawdown_pct'] for d in der), 3),
            'folds_improved': sum(1 for c, d in zip(cur, der)
                                  if d['return_pct'] > c['return_pct']),
        }
    result['aggregate'] = agg
    result['verdict'] = _verdict(agg)
    print(json.dumps(agg, indent=2))
    print('verdict:', result['verdict'])
    if args.json:
        os.makedirs(os.path.dirname(args.json), exist_ok=True)
        json.dump(result, open(args.json, 'w'), indent=2, default=str)
        print('written', args.json)
    return 0


def _verdict(agg):
    """Mechanical: derisk must help every profile and never worsen the DD."""
    ok = True
    for name, a in agg.items():
        if a['derisk_mean_return'] <= a['current_mean_return']:
            ok = False
        if a['derisk_worst_dd'] > a['current_worst_dd'] + 1e-9:
            ok = False
        if a['folds_improved'] < 3:
            ok = False
    return 'DERISK_SUPPORTED' if ok else 'DERISK_NOT_SUPPORTED'


if __name__ == '__main__':
    sys.exit(main())
