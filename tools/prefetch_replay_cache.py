#!/usr/bin/env python3
"""Prefetch Gate.io 1h candles + funding into the replay cache.

One network fetch per pair, sliced into the 30/90/365-day cache tags the
existing labs expect (/tmp/ve-replay). Read-only, no keys, no orders.
"""
import os
import sys
import time

import ccxt
import pandas as pd

sys.path.insert(0, '/home/ubuntu/edge-v16-4')
sys.path.insert(0, '/home/ubuntu/edge-v16-4/tools')

from strategy_replay import DEFAULT_PAIRS, CACHE, TIMEFRAMES, load_funding  # noqa: E402

BAR_MS = TIMEFRAMES['1h'] * 1000
MAX_BARS = 8760
TAGS = (720, 2160, 8760)


def fetch(ex, symbol, bars):
    now = ex.milliseconds()
    since = now - (bars + 10) * BAR_MS
    rows = {}
    while since < now:
        batch = ex.fetch_ohlcv(symbol, '1h', since=since, limit=1000)
        if not batch:
            break
        for b in batch:
            rows[b[0]] = b
        nxt = batch[-1][0] + BAR_MS
        if nxt <= since:
            break
        since = nxt
        time.sleep(ex.rateLimit / 1000.0)
    df = pd.DataFrame(sorted(rows.values()),
                      columns=['ts', 'open', 'high', 'low', 'close', 'volume'])
    return df.tail(bars).reset_index(drop=True)


def main():
    pairs = DEFAULT_PAIRS if len(sys.argv) < 2 else sys.argv[1:]
    os.makedirs(CACHE, exist_ok=True)
    Gate = getattr(ccxt, 'gateio', None) or ccxt.gate
    ex = Gate({'enableRateLimit': True, 'timeout': 30000})
    ex.load_markets()
    now_ms = ex.milliseconds()
    for pair in pairs:
        tag = f"{pair.replace('/', '_').replace(':', '-')}_1h_{MAX_BARS}.csv"
        path = os.path.join(CACHE, tag)
        if os.path.exists(path):
            print(f'skip {pair} (cached)', flush=True)
            continue
        try:
            df = fetch(ex, pair, MAX_BARS)
        except Exception as exc:                      # noqa: BLE001
            print(f'FAIL {pair}: {type(exc).__name__}: {str(exc)[:120]}', flush=True)
            continue
        if len(df) < 500:
            print(f'SHORT {pair}: {len(df)} bars', flush=True)
            continue
        df.to_csv(path, index=False)
        for n in TAGS:
            df.tail(n).to_csv(
                os.path.join(CACHE,
                             f"{pair.replace('/', '_').replace(':', '-')}_1h_{n}.csv"),
                index=False)
        try:
            fund = load_funding(pair, now_ms - (MAX_BARS + 30) * BAR_MS, now_ms)
            fcount = len(fund)
        except Exception as exc:                      # noqa: BLE001
            fcount = f'ERR {type(exc).__name__}'
        print(f'OK {pair}: bars={len(df)} '
              f'from={pd.to_datetime(df.ts.iloc[0], unit="ms", utc=True)} '
              f'funding={fcount}', flush=True)
    print('DONE', flush=True)


if __name__ == '__main__':
    main()
