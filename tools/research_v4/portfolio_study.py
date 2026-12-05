"""Portfolio study (task 7): allocation, drawdown budget, correlation, small accounts.

Three questions, each answered with the shipped simulator (never a private
re-implementation):

1. **What is the book's natural risk?** The shipped drawdown brake stops taking
   entries once peak-to-trough equity loss reaches the configured limit - and
   because a halted book cannot recover its peak, it never resumes. Measuring
   with the brake ON therefore reports the drawdown that killed the book, not
   the strategy's risk. The study first measures drawdown with the brake OFF,
   then scales per-trade risk so that the natural drawdown fits the owner's
   10 % budget, and only then re-runs with the brake on.
2. **Does a correlation guard help?** Same trades, correlation_limit 0.8.
3. **What does a small account actually get?** $100/$250/$1000/$5000 with the
   venue's $5 minimum, 10x leverage and the 30 % per-trade margin cap.
"""
from __future__ import annotations

import copy
import json
import math
import os
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from tools.portfolio_sim import simulate          # noqa: E402
from tools.research_v4 import dataset, portfolio  # noqa: E402
from tools.research_v4.sizing import realised_vol_series, simulate_targeted  # noqa: E402


def _trades(doc, strategy=None):
    if isinstance(doc, dict) and 'trades' in doc and 'results' not in doc:
        trades = doc['trades']
    else:
        trades = []
        for s, pairs in doc['results'].items():
            if strategy and s != strategy:
                continue
            for res in pairs.values():
                trades.extend(res.get('trades') or [])
    for t in trades:
        t.setdefault('dt', t.get('exit_available_dt'))
        if t.get('side') in (1, -1, '1', '-1'):
            t['side'] = 'LONG' if int(t['side']) == 1 else 'SHORT'
    return sorted(trades, key=lambda t: str(t['entry_dt']))


def natural_book(trades, candles, risk_pct=1.0, correlation_limit=None,
                 equity=1000.0):
    """Brake-off measurement of the book's own drawdown."""
    return simulate(trades, start_equity=equity, candles=candles,
                    risk_pct=risk_pct, max_open=5, max_total_stop_risk_pct=10.0,
                    max_drawdown_percent=0.0, daily_loss_limit_percent=0.0,
                    leverage=10.0, max_margin_per_trade_pct=30.0,
                    min_notional=5.0, block_same_pair=True,
                    correlation_limit=correlation_limit,
                    require_complete_data=True)


def drawdown_budget(trades, candles, target_dd=10.0, correlation_limit=None,
                    equity=1000.0, iters=6, lo=0.05, hi=5.0):
    """Per-trade risk % whose natural drawdown fits `target_dd`.

    Bisection on risk, because drawdown is monotone in risk but not linear
    (clusters, slot caps and margin caps all shift the path).
    """
    rows = []
    for _ in range(int(iters)):
        mid = (lo + hi) / 2
        res = natural_book(trades, candles, risk_pct=mid, equity=equity,
                           correlation_limit=correlation_limit)
        rows.append({'risk_pct': round(mid, 4),
                     'max_drawdown_pct': res['max_drawdown_pct'],
                     'return_pct': res['return_pct'],
                     'pf': res['dollar_metrics']['pf'],
                     'closed': res['closed']})
        if res['max_drawdown_pct'] > target_dd:
            hi = mid
        else:
            lo = mid
    best = min(rows, key=lambda r: abs(r['max_drawdown_pct'] - target_dd))
    return best, rows


def final_book(trades, candles, risk_pct, correlation_limit=None, equity=1000.0,
               dd_limit=10.0):
    return simulate(trades, start_equity=equity, candles=candles,
                    risk_pct=risk_pct, max_open=5, max_total_stop_risk_pct=10.0,
                    max_drawdown_percent=dd_limit, daily_loss_limit_percent=10.0,
                    leverage=10.0, max_margin_per_trade_pct=30.0,
                    min_notional=5.0, block_same_pair=True,
                    correlation_limit=correlation_limit,
                    require_complete_data=True)


def small_accounts(trades, candles, risk_pct, equities=(100.0, 250.0, 1000.0, 5000.0),
                   correlation_limit=None, equity=None):
    out = {}
    for eq in equities:
        res = final_book(trades, candles, risk_pct, correlation_limit=correlation_limit,
                         equity=eq)
        out[str(int(eq))] = {
            'closed': res['closed'], 'return_pct': res['return_pct'],
            'max_drawdown_pct': res['max_drawdown_pct'],
            'pf': res['dollar_metrics']['pf'],
            'final_equity': res['final_equity'],
            'rejected': {k: v for k, v in res['rejected'].items() if v},
        }
    return out


def vol_target(trades, btc_raw, target_dd=10.0, equity=1000.0):
    """H1: volatility-targeted sizing on the same trades (brakes mirrored)."""
    close = btc_raw['close'].astype(float)
    idx = pd.to_datetime(btc_raw['ts'], unit='ms', utc=True)
    vol = pd.Series(realised_vol_series(close).to_numpy(), index=idx)
    base = simulate_targeted(trades, vol, start_equity=equity, base_risk_pct=1.0,
                             max_drawdown_percent=0.0)
    scale = target_dd / max(base['max_drawdown_pct'], 1e-9)
    tuned = simulate_targeted(trades, vol, start_equity=equity,
                              base_risk_pct=max(0.01, scale), max_drawdown_percent=0.0)
    fixed = natural_book(trades, {}, risk_pct=max(0.01, scale), equity=equity)
    return {'vol_target_at_1pct': {k: base[k] for k in
                                   ('return_pct', 'max_drawdown_pct', 'pf', 'closed')},
            'vol_target_scaled_to_10dd': {k: tuned[k] for k in
                                          ('return_pct', 'max_drawdown_pct', 'pf', 'closed')},
            'fixed_size_at_same_risk': {'return_pct': fixed['return_pct'],
                                        'max_drawdown_pct': fixed['max_drawdown_pct'],
                                        'pf': fixed['dollar_metrics']['pf']}}


def study(trades, candles, tag, btc_raw=None, target_dd=10.0, equity=1000.0,
          correlation_limit=0.8):
    res = {'tag': tag, 'n_trades': len(trades), 'target_dd': target_dd}
    res['at_1pct'] = {k: v for k, v in natural_book(trades, candles).items()
                      if k in ('closed', 'return_pct', 'max_drawdown_pct',
                               'final_equity', 'validation_ok')}
    res['at_1pct']['pf'] = natural_book(trades, candles)['dollar_metrics']['pf']
    best, grid = drawdown_budget(trades, candles, target_dd=target_dd, equity=equity)
    res['drawdown_budget'] = best
    res['risk_grid'] = grid
    res['final_with_brake'] = {
        'risk_pct': best['risk_pct'],
        **{k: v for k, v in final_book(trades, candles, best['risk_pct'],
                                       equity=equity).items()
           if k in ('closed', 'return_pct', 'max_drawdown_pct', 'final_equity')},
    }
    fb = final_book(trades, candles, best['risk_pct'], equity=equity)
    res['final_with_brake']['pf'] = fb['dollar_metrics']['pf']
    res['final_with_brake']['rejected'] = {k: v for k, v in fb['rejected'].items() if v}
    res['with_correlation_guard_0.8'] = {
        'risk_pct': best['risk_pct'],
        **{k: v for k, v in final_book(trades, candles, best['risk_pct'],
                                       correlation_limit=correlation_limit,
                                       equity=equity).items()
           if k in ('closed', 'return_pct', 'max_drawdown_pct')},
    }
    cg = final_book(trades, candles, best['risk_pct'],
                    correlation_limit=correlation_limit, equity=equity)
    res['with_correlation_guard_0.8']['pf'] = cg['dollar_metrics']['pf']
    res['small_accounts'] = small_accounts(trades, candles, best['risk_pct'],
                                           correlation_limit=correlation_limit)
    if btc_raw is not None:
        try:
            res['vol_target'] = vol_target(trades, btc_raw, target_dd=target_dd)
        except Exception as e:
            res['vol_target'] = {'error': f'{type(e).__name__}: {str(e)[:160]}'}
    return res


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--evidence', required=True)
    ap.add_argument('--strategy', default=None)
    ap.add_argument('--venue', default='binance')
    ap.add_argument('--json', required=True)
    ap.add_argument('--equity', type=float, default=1000.0)
    ap.add_argument('--btc', default='/tmp/ve-v4/binance/BTC_USDT-USDT_1h.csv.gz')
    args = ap.parse_args()
    doc = json.load(open(args.evidence))
    trades = _trades(doc, args.strategy)
    pairs = sorted({t['pair'] for t in trades})
    candles = portfolio.candles_for(args.venue, pairs)
    btc = dataset.load_candles(args.venue, 'BTC/USDT:USDT') if args.btc else None
    res = study(trades, candles, os.path.basename(args.evidence), btc_raw=btc,
                equity=args.equity)
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    json.dump(res, open(args.json, 'w'), indent=2, default=str)
    print(json.dumps(res, indent=2, default=str)[:4000])


if __name__ == '__main__':
    main()
