"""Isolated research candidate: trend continuation after an EMA pullback.

Hypothesis (pre-registered before looking at the result): in a confirmed
trend, a pullback that closes back through the fast EMA continues. Long only
when EMA20 > EMA50 > EMA200 and close > EMA200; short mirror. Entry at the
close, stop 1.5 ATR, target 3.0 ATR (2R), ADX(14) >= 20, volume >= 20-bar
average. Stop is checked before target in the same bar. Fees and funding are
charged exactly as in the S&D/Adaptive replay.

This is research only. It is not registered, routed or enabled.

    .venv/bin/python tools/trend_candidate.py --pairs 20 --bars 3000
"""
import argparse
import json
import math
import os
import sys
from datetime import datetime, timezone

import pandas as pd
import ta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from strategy_replay import DEFAULT_PAIRS, funding_cost_r, load_cached, load_funding
from strategy_matrix import metrics, regime_series


def prepare(df):
    d = df.copy()
    d['timestamp'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
    c = d['close'].astype(float)
    d['ema20'] = c.ewm(span=20, adjust=False).mean()
    d['ema50'] = c.ewm(span=50, adjust=False).mean()
    d['ema200'] = c.ewm(span=200, adjust=False).mean()
    d['atr'] = ta.volatility.AverageTrueRange(
        d['high'].astype(float), d['low'].astype(float), c, window=14).average_true_range()
    d['adx'] = ta.trend.ADXIndicator(
        d['high'].astype(float), d['low'].astype(float), c, window=14).adx()
    d['volma'] = d['volume'].astype(float).rolling(20).mean()
    return d


def replay(df, funding, fee=0.0007, warm=250, max_risk=0.05):
    d = prepare(df)
    d['regime'] = regime_series(d)
    trades = []
    pos = None
    cool = -1
    for i in range(warm, len(d)):
        b = d.iloc[i]
        close, hi, lo, atr = float(b['close']), float(b['high']), float(b['low']), float(b['atr'])
        if pos is not None:
            p = pos
            side = p['side']
            ex = why = None
            if (side == 'LONG' and lo <= p['stop']) or (side == 'SHORT' and hi >= p['stop']):
                ex, why = p['stop'], 'Stop Loss'
            elif (side == 'LONG' and hi >= p['tp']) or (side == 'SHORT' and lo <= p['tp']):
                ex, why = p['tp'], 'Take Profit'
            if ex is not None:
                dirn = 1.0 if side == 'LONG' else -1.0
                gross = (ex - p['entry']) * dirn
                fees = (p['entry'] + ex) * fee
                fr = funding_cost_r(side, p['entry'], p['risk0'],
                                    int(p['entry_dt'].timestamp() * 1000),
                                    int(b['timestamp'].timestamp() * 1000), funding)
                trades.append({'pair': p['pair'], 'side': side,
                               'entry_dt': p['entry_dt'], 'dt': b['timestamp'],
                               'entry': p['entry'], 'exit': ex, 'reason': why,
                               'risk0': p['risk0'], 'funding_r': fr,
                               'r': (gross - fees) / p['risk0'] - fr,
                               'bars': i - p['entry_i'], 'regime': p['regime']})
                pos, cool = None, i + 3
            continue
        if i <= cool or not all(math.isfinite(float(x)) for x in (atr, b['ema20'], b['adx'], b['volma'])):
            continue
        if atr <= 0 or float(b['adx']) < 20 or float(b['volume']) < float(b['volma']):
            continue
        up = float(b['ema20']) > float(b['ema50']) > float(b['ema200']) and close > float(b['ema200'])
        dn = float(b['ema20']) < float(b['ema50']) < float(b['ema200']) and close < float(b['ema200'])
        side = None
        if up and float(b['ema20']) <= close and lo <= float(b['ema20']) and close > float(b['ema20']):
            side = 'LONG'
        elif dn and float(b['ema20']) >= close and hi >= float(b['ema20']) and close < float(b['ema20']):
            side = 'SHORT'
        if side is None:
            continue
        stop = close - 1.5 * atr if side == 'LONG' else close + 1.5 * atr
        tp = close + 3.0 * atr if side == 'LONG' else close - 3.0 * atr
        risk = abs(close - stop)
        if risk <= 0 or risk / close > max_risk:
            continue
        # A bar that already ran the stop cannot have been entered at its close.
        if (side == 'LONG' and lo <= stop) or (side == 'SHORT' and hi >= stop):
            continue
        pos = {'pair': 'CAND', 'side': side, 'entry': close, 'stop': stop,
               'tp': tp, 'risk0': risk, 'entry_i': i,
               'entry_dt': b['timestamp'], 'regime': b['regime']}
    return trades


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pairs', type=int, default=20)
    ap.add_argument('--bars', type=int, default=3000)
    ap.add_argument('--fee', type=float, default=0.0007)
    ap.add_argument('--json', default='/tmp/ve/trend_candidate.json')
    args = ap.parse_args()
    pairs = DEFAULT_PAIRS[:args.pairs]
    all_tr = []
    for p in pairs:
        try:
            raw = load_cached(p, '1h', args.bars, refresh=False)
            funding = load_funding(
                p, int(pd.Timestamp(raw['ts'].iloc[0], unit='ms', tz='UTC').timestamp() * 1000),
                int(pd.Timestamp(raw['ts'].iloc[-1], unit='ms', tz='UTC').timestamp() * 1000))
            tr = replay(raw, funding, args.fee)
            tr.sort(key=lambda t: str(t['dt']))
            all_tr += tr
            m = metrics(tr)
            if m:
                print(f"{p:20} n={m['n']:3d} win={m['win']:5.1f}% exp={m['exp']:+.3f}R pf={m['pf']:4.2f}")
        except Exception as e:
            print(f'{p:20} failed {type(e).__name__}: {str(e)[:100]}')
    all_tr.sort(key=lambda t: (str(t['dt']), str(t.get('pair'))))
    h = len(all_tr) // 2
    out = {'generated': datetime.now(timezone.utc).isoformat(),
           'pairs': pairs, 'bars': args.bars, 'fee': args.fee, 'funding': True,
           'pooled': metrics(all_tr), 'first': metrics(all_tr[:h]),
           'second': metrics(all_tr[h:]), 'trades': all_tr}
    print('\nPOOLED', out['pooled'])
    print('HALVES', out['first']['exp'] if out['first'] else None,
          out['second']['exp'] if out['second'] else None)
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    json.dump(out, open(args.json, 'w'), indent=2, default=str)
    return 0


if __name__ == '__main__':
    sys.exit(main())
