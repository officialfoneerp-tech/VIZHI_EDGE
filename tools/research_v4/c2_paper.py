"""Isolated prospective C2 observation book. No orders, no database, no staging.

Fetches the latest closed 4h bars from Binance USD-M, applies the frozen C2
trend-pullback rule, and appends one observation per pair/bar to
docs/research_v4/paper/c2_paper_observations.jsonl. This is a forward record,
not a backtest and not a qualification.

    python -m tools.research_v4.c2_paper --once
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone

import ccxt
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from gold_oil_lab import indicators                       # noqa: E402
from tools.research_v4.crypto_trend import _atr             # noqa: E402
from tools.research_v4.regime_framework import _signal, classify  # noqa: E402
from tools.strategy_replay import DEFAULT_PAIRS             # noqa: E402

PATH = os.path.join(ROOT, 'docs/research_v4/paper/c2_paper_observations.jsonl')
STATE = os.path.join(ROOT, 'docs/research_v4/paper/c2_paper_state.json')


def _latest(pair, limit=320):
    ex = ccxt.binanceusdm({'enableRateLimit': True, 'timeout': 30000})
    ex.load_markets()
    rows = ex.fetch_ohlcv(pair, '4h', limit=limit)
    d = pd.DataFrame(rows, columns=['ts', 'o', 'h', 'l', 'c', 'v'])
    d['dt'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
    d['dc20h'] = d['h'].rolling(20).max().shift(1)
    d['dc20l'] = d['l'].rolling(20).min().shift(1)
    d['ema20'] = d['c'].ewm(span=20, adjust=False).mean()
    d['ema50'] = d['c'].ewm(span=50, adjust=False).mean()
    d['ema200'] = d['c'].ewm(span=200, adjust=False).mean()
    import ta
    d['rsi'] = ta.momentum.RSIIndicator(d['c'], window=14).rsi()
    d['adx'] = ta.trend.ADXIndicator(d['h'], d['l'], d['c'], window=14).adx()
    d['atr'] = _atr(d)
    d['vol_ratio'] = d['v'] / d['v'].rolling(20).mean()
    d['sma20'] = d['c'].rolling(20).mean()
    d['std20'] = d['c'].rolling(20).std()
    return d


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--once', action='store_true')
    args = ap.parse_args()
    state = json.load(open(STATE)) if os.path.exists(STATE) else {'last': {}}
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    n = 0
    for pair in DEFAULT_PAIRS[:8]:
        try:
            d = _latest(pair)
        except Exception as e:
            print(f'{pair}: fetch failed {type(e).__name__}')
            continue
        if len(d) < 220:
            continue
        i = len(d) - 2                      # last CLOSED bar
        bar_ts = str(d['dt'].iloc[i])
        if state['last'].get(pair) == bar_ts:
            continue
        regime, conf = classify(d, i)
        sig = _signal('trend_pullback', d, i, regime)
        event = {'observed_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
                 'bar': bar_ts, 'pair': pair, 'regime': regime,
                 'regime_conf': conf, 'signal': None if not sig else sig[0],
                 'rule': 'C2 trend_pullback frozen'}
        with open(PATH, 'a') as fh:
            fh.write(json.dumps(event, default=str) + '\n')
        state['last'][pair] = bar_ts
        n += 1
        print(json.dumps(event, default=str))
    json.dump(state, open(STATE, 'w'), indent=2)
    print(f'observed {n} new closed bars')


if __name__ == '__main__':
    main()
