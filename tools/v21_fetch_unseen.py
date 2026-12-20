#!/usr/bin/env python3
"""Fetch keyless public Binance USD-M 1h candles + settled funding for the
12 additional pre-2024-12-14 pairs used by V21's unseen panel.

Cache goes to /tmp/ve-v21-unseen/ (never into git). No keys, no signed
requests, no orders. Records hashes, counts, gaps and funding coverage.

    /home/ubuntu/edge/.venv/bin/python tools/v21_fetch_unseen.py \
      --manifest research/external_tech/evidence/v21/unseen_extra_manifest.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from datetime import datetime, timezone

import ccxt
import pandas as pd

PAIRS = [
    'AVAX/USDT:USDT', 'LINK/USDT:USDT', 'DOT/USDT:USDT', 'BCH/USDT:USDT',
    'TRX/USDT:USDT', 'NEAR/USDT:USDT', 'APT/USDT:USDT', 'ARB/USDT:USDT',
    'OP/USDT:USDT', 'SUI/USDT:USDT', 'INJ/USDT:USDT', 'ATOM/USDT:USDT',
]
START_MS = int(pd.Timestamp('2019-01-01', tz='UTC').timestamp() * 1000)
END_MS = int(pd.Timestamp('2024-12-14 00:00', tz='UTC').timestamp() * 1000)
BAR_MS = 3600_000
FUNDING_MS = 8 * BAR_MS
OUT = '/tmp/ve-v21-unseen'


def _sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def fetch_pair(ex, pair):
    tag = pair.replace('/', '_').replace(':', '-')
    cdir = os.path.join(OUT, 'binance')
    fdir = os.path.join(OUT, 'funding')
    os.makedirs(cdir, exist_ok=True)
    os.makedirs(fdir, exist_ok=True)
    cpath = os.path.join(cdir, f'{tag}_1h.csv.gz')
    fpath = os.path.join(fdir, f'binance_{tag}.csv')
    if os.path.exists(cpath) and os.path.exists(fpath):
        cdf = pd.read_csv(cpath)
        fdf = pd.read_csv(fpath)
        if len(cdf) > 500 and len(fdf) > 100:
            return cdf, fdf, 'cache'
    candles = {}
    since = START_MS
    pages = 0
    while since < END_MS and pages < 120:
        batch = ex.fetch_ohlcv(pair, '1h', since=since, limit=1000)
        if not batch:
            break
        for b in batch:
            if START_MS <= int(b[0]) < END_MS:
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
    since = START_MS
    pages = 0
    while since < END_MS and pages < 60:
        batch = ex.fetch_funding_rate_history(pair, since=since, limit=1000)
        if not batch:
            break
        for r in batch:
            ts = int(r['timestamp'])
            rate = r.get('fundingRate')
            if START_MS <= ts <= END_MS and rate is not None:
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
    for pair in PAIRS:
        t0 = time.time()
        cdf, fdf, how = fetch_pair(ex, pair)
        ts = cdf['ts'].astype('int64').tolist()
        gaps = sum(1 for a, b in zip(ts, ts[1:]) if b - a > BAR_MS * 1.5)
        tag = pair.replace('/', '_').replace(':', '-')
        cpath = os.path.join(OUT, 'binance', f'{tag}_1h.csv.gz')
        fpath = os.path.join(OUT, 'funding', f'binance_{tag}.csv')
        first_ms, last_ms = int(fdf['ts'].iloc[0]), int(fdf['ts'].iloc[-1])
        bar_first, bar_last_end = ts[0], ts[-1] + BAR_MS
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
              'missing_funding', len(grid_missing),
              'funding_ok', entries[-1]['funding_ok'], flush=True)
    doc = {
        'tool': 'tools/v21_fetch_unseen.py',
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
    print('manifest written', args.manifest,
          'all_funding_ok', doc['all_funding_ok'])
    return 0 if doc['all_funding_ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
