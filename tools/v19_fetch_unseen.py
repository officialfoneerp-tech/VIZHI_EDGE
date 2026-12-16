#!/usr/bin/env python3
"""Fetch public keyless Binance USD-M 1h candles + settled funding for the
genuinely unseen pre-V18 era ending 2024-12-14 00:00Z.

Cache goes to /tmp/ve-v19/ (never into git). No keys, no signed requests,
no orders. Records hashes, counts, gaps and funding coverage in a manifest.

    /home/ubuntu/edge/.venv/bin/python tools/v19_fetch_unseen.py \
      --manifest research/external_tech/evidence/v19/unseen_data_manifest.json
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import time
from datetime import datetime, timezone

import ccxt
import pandas as pd

STARTS = {
    'BTC/USDT:USDT': '2019-09-08',
    'ETH/USDT:USDT': '2019-11-27',
    'BNB/USDT:USDT': '2020-02-10',
    'XRP/USDT:USDT': '2020-01-06',
    'LTC/USDT:USDT': '2020-01-08',
    'ADA/USDT:USDT': '2020-01-31',
    'DOGE/USDT:USDT': '2020-07-10',
    'SOL/USDT:USDT': '2020-09-14',
}
END_MS = int(pd.Timestamp('2024-12-14 00:00', tz='UTC').timestamp() * 1000)
BAR_MS = 3600_000
FUNDING_MS = 8 * BAR_MS
OUT = '/tmp/ve-v19'


def _sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def fetch_pair(ex, pair, start_iso, end_ms):
    start_ms = int(pd.Timestamp(start_iso, tz='UTC').timestamp() * 1000)
    cdir = os.path.join(OUT, 'binance')
    fdir = os.path.join(OUT, 'funding')
    os.makedirs(cdir, exist_ok=True)
    os.makedirs(fdir, exist_ok=True)
    tag = pair.replace('/', '_').replace(':', '-')
    cpath = os.path.join(cdir, f'{tag}_1h.csv.gz')
    fpath = os.path.join(fdir, f'binance_{tag}.csv')
    if os.path.exists(cpath) and os.path.exists(fpath):
        cdf = pd.read_csv(cpath)
        fdf = pd.read_csv(fpath)
        if len(cdf) > 500 and len(fdf) > 100:
            return cdf, fdf, 'cache'
    candles = {}
    since = start_ms
    pages = 0
    while since < end_ms and pages < 90:
        batch = ex.fetch_ohlcv(pair, '1h', since=since, limit=1000)
        if not batch:
            break
        for b in batch:
            if int(start_ms) <= int(b[0]) < end_ms:
                candles[int(b[0])] = b
        nxt = int(batch[-1][0]) + BAR_MS
        if nxt <= since:
            break
        since = nxt
        pages += 1
        time.sleep(ex.rateLimit / 1000.0)
    cdf = pd.DataFrame([candles[k] for k in sorted(candles)],
                       columns=['ts', 'open', 'high', 'low', 'close', 'volume'])
    cdf.to_csv(cpath, index=False, compression='gzip')
    funding = {}
    since = start_ms
    pages = 0
    while since < end_ms and pages < 30:
        batch = ex.fetch_funding_rate_history(pair, since=since, limit=1000)
        if not batch:
            break
        for r in batch:
            ts = int(r['timestamp'])
            rate = r.get('fundingRate')
            if start_ms <= ts <= end_ms and rate is not None:
                funding[ts] = float(rate)
        nxt = int(batch[-1]['timestamp']) + 1
        if nxt <= since:
            break
        since = nxt
        pages += 1
        time.sleep(ex.rateLimit / 1000.0)
    fdf = pd.DataFrame([(k, funding[k]) for k in sorted(funding)],
                       columns=['ts', 'rate'])
    fdf.to_csv(fpath, index=False)
    return cdf, fdf, 'fetched'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--manifest', required=True)
    args = ap.parse_args()
    ex = ccxt.binanceusdm({'enableRateLimit': True, 'timeout': 30000})
    ex.load_markets()
    entries = []
    for pair, start in STARTS.items():
        t0 = time.time()
        cdf, fdf, how = fetch_pair(ex, pair, start, END_MS)
        ts = cdf['ts'].astype('int64').tolist()
        gaps = sum(1 for a, b in zip(ts, ts[1:]) if b - a > BAR_MS * 1.5)
        tag = pair.replace('/', '_').replace(':', '-')
        cpath = os.path.join(OUT, 'binance', f'{tag}_1h.csv.gz')
        fpath = os.path.join(OUT, 'funding', f'binance_{tag}.csv')
        first_ms, last_ms = int(fdf['ts'].iloc[0]), int(fdf['ts'].iloc[-1])
        bar_first, bar_last_end = ts[0], ts[-1] + BAR_MS
        # Grid completeness from the first available settlement through the
        # last: Binance futures candles can predate the first funding print
        # by a few hours. Every settlement grid point must be present.
        g_first = (first_ms // FUNDING_MS) * FUNDING_MS
        g_last = (last_ms // FUNDING_MS) * FUNDING_MS
        grid = list(range(g_first, g_last + 1, FUNDING_MS))
        seen_grid = {int(round(int(t) / FUNDING_MS)) * FUNDING_MS
                     for t in fdf['ts'].astype('int64')}
        grid_missing = [t for t in grid if t not in seen_grid]
        coverage = len(seen_grid) / max(1, len(grid))
        entries.append({
            'pair': pair, 'source': how, 'candles': len(cdf),
            'candle_first': str(pd.Timestamp(ts[0], unit='ms', tz='UTC')),
            'candle_last': str(pd.Timestamp(ts[-1], unit='ms', tz='UTC')),
            'gaps': gaps, 'candle_sha256': _sha(cpath),
            'funding_rows': len(fdf),
            'funding_first': str(pd.Timestamp(first_ms, unit='ms', tz='UTC')),
            'funding_last': str(pd.Timestamp(last_ms, unit='ms', tz='UTC')),
            'funding_expected_grid': len(grid),
            'funding_grid_missing': len(grid_missing),
            'funding_coverage': round(coverage, 4),
            'funding_ok': bool(len(grid_missing) == 0 and coverage >= 0.98
                               and last_ms >= bar_last_end),
            'funding_sha256': _sha(fpath),
            'elapsed_s': round(time.time() - t0, 1),
        })
        print(pair, how, len(cdf), len(fdf), 'gaps', gaps,
              'funding_ok', entries[-1]['funding_ok'], flush=True)
    doc = {
        'tool': 'tools/v19_fetch_unseen.py',
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'source': 'Binance USD-M public futures klines + fundingRateHistory (keyless)',
        'period_end_exclusive': str(pd.Timestamp(END_MS, unit='ms', tz='UTC')),
        'cache': OUT, 'pairs': entries,
        'all_funding_ok': all(e['funding_ok'] for e in entries),
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.manifest)), exist_ok=True)
    with open(args.manifest, 'w') as fh:
        json.dump(doc, fh, indent=2)
        fh.write('\n')
    print('manifest written', args.manifest, 'all_funding_ok', doc['all_funding_ok'])
    return 0 if doc['all_funding_ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
