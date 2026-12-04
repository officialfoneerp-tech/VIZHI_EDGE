"""Validate the Adaptive / Adaptive-Pro engine family on independent candles.

There is no separate executable AdaptivePro class in this branch; the product
label is the same engine/config family as `adaptive`. This tool therefore runs
the REAL AdaptiveStrategy against the extended Binance and Gate.io datasets,
with the same costs, funding, next-bar fills and portfolio constraints.

    .venv/bin/python tools/adaptive_validate.py --exchange binance --bars 12000
    .venv/bin/python tools/adaptive_validate.py --exchange gate --bars 3000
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

from core.adaptive_strategy import AdaptiveStrategy  # noqa: E402
from strategy_replay import DEFAULT_PAIRS, funding_cost_r, htf_frame, load_funding  # noqa: E402
from strategy_matrix import metrics, replay_pair  # noqa: E402

MANIFEST = '/tmp/ve-extended/manifest.json'
FEE = 0.0007


def _raws(exchange, bars, pairs):
    manifest = json.load(open(MANIFEST))
    avail = {d['pair']: d for d in manifest.get('datasets', [])
             if d.get('exchange') == exchange and d.get('path') and not d.get('error')}
    out = {}
    for pair in DEFAULT_PAIRS[:pairs]:
        d = avail.get(pair)
        if not d:
            print(pair, 'not in manifest')
            continue
        raw = pd.read_csv(d['path']).tail(bars).reset_index(drop=True)
        if len(raw) > 250:
            out[pair] = raw
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--exchange', choices=('binance', 'gate'), required=True)
    ap.add_argument('--bars', type=int, default=12000)
    ap.add_argument('--pairs', type=int, default=8)
    ap.add_argument('--fee', type=float, default=FEE)
    ap.add_argument('--json', default=None)
    args = ap.parse_args()
    cfg = yaml.safe_load(open(os.path.join(ROOT, 'config.yaml')))
    raws = _raws(args.exchange, args.bars, args.pairs)
    if not raws:
        print('no usable raw data')
        return 2
    funding, errors = {}, []
    for p, raw in raws.items():
        try:
            start = int(pd.Timestamp(int(raw['ts'].iloc[0]), unit='ms', tz='UTC').timestamp() * 1000)
            end = int(pd.Timestamp(int(raw['ts'].iloc[-1]), unit='ms', tz='UTC').timestamp() * 1000)
            rows = load_funding(p, start, end, venue=args.exchange)
            if not rows:
                raise ValueError('empty funding')
            funding[p] = rows
        except Exception as e:
            errors.append(f'{p}: {type(e).__name__}: {str(e)[:100]}')
            print(p, 'funding unavailable', type(e).__name__)
    trades = []
    model = AdaptiveStrategy(cfg)
    leader = raws.get('BTC/USDT:USDT')
    for pair, raw in raws.items():
        if pair not in funding:
            continue
        try:
            htf = htf_frame(raw, cfg.get('htf_timeframe', '4h'))
            tr = replay_pair(model, 'adaptive', raw, htf, leader, cfg,
                             args.fee, pair=pair)
        except Exception as e:
            print(pair, 'replay failed', type(e).__name__)
            continue
        for t in tr:
            ent = int(pd.Timestamp(t['entry_dt']).timestamp() * 1000)
            ext = int(pd.Timestamp(t.get('exit_available_dt', t['dt'])).timestamp() * 1000)
            fr = funding_cost_r(t['side'], float(t['entry']), float(t['risk0']),
                                ent, ext, funding[pair])
            t['funding_r'] = fr
            t['r'] = float(t['r']) - fr
            trades.append(t)
    from portfolio_sim import simulate
    candles = {}
    for p, raw in raws.items():
        d = raw.copy()
        d['timestamp'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
        candles[p] = d
    port = simulate(trades, candles=candles, require_complete_data=True,
                    max_drawdown_percent=15.0, daily_loss_limit_percent=10.0)
    result = {'generated': datetime.now(timezone.utc).isoformat(),
              'engine': 'adaptive', 'product_label': 'Adaptive / Adaptive Pro family',
              'exchange': args.exchange, 'bars': args.bars,
              'pairs': list(raws), 'fee_per_side': args.fee,
              'funding_errors': errors, 'funding_valid': not errors,
              'raw': metrics(trades), 'portfolio': {
                  k: v for k, v in port.items() if k not in ('trades', 'equity_curve')},
              'trades': port['trades'],
              'validation_ok': bool(not errors and port.get('validation_ok'))}
    print(json.dumps({k: result[k] for k in
                      ('engine', 'exchange', 'bars', 'funding_valid', 'raw',
                       'validation_ok')}, indent=2, default=str))
    print('portfolio:', result['portfolio'])
    if args.json:
        os.makedirs(os.path.dirname(args.json), exist_ok=True)
        json.dump(result, open(args.json, 'w'), indent=2, default=str)
        print('written', args.json)
    return 0 if result['validation_ok'] else 2


if __name__ == '__main__':
    sys.exit(main())
