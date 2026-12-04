"""Independent Binance/Gate 1h dataset builder with integrity manifest.

Candles are cached as compressed CSV outside git. Manifest records source,
instrument, coverage, gaps, duplicates, open-time convention and SHA-256.
No raw multi-gigabyte data is committed. This is the only place the extended
research pulls history; replay consumes the manifest and files.

    .venv/bin/python tools/extended_dataset.py --bars 12000 --pairs 20
"""
import argparse
import gzip
import hashlib
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import ccxt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from strategy_replay import DEFAULT_PAIRS  # noqa: E402

OUT = '/tmp/ve-extended'
BAR_MS = 3600_000


def _fetch(ex, pair, bars):
    now = ex.milliseconds()
    since = now - (bars + 5) * BAR_MS
    rows = {}
    while since < now:
        batch = ex.fetch_ohlcv(pair, '1h', since=since, limit=1000)
        if not batch:
            break
        for b in batch:
            rows[int(b[0])] = b
        nxt = int(batch[-1][0]) + BAR_MS
        if nxt <= since:
            break
        since = nxt
        time.sleep(ex.rateLimit / 1000.0)
    data = [rows[k] for k in sorted(rows)]
    return data


def _save(exchange, pair, rows, bars):
    d = os.path.join(OUT, exchange)
    os.makedirs(d, exist_ok=True)
    name = pair.replace('/', '_').replace(':', '-') + '.csv.gz'
    path = os.path.join(d, name)
    with gzip.open(path, 'wt', newline='') as f:
        f.write('ts,open,high,low,close,volume\n')
        for r in rows:
            f.write(','.join(str(x) for x in r) + '\n')
    ts = [int(r[0]) for r in rows]
    gaps = sum(1 for a, b in zip(ts, ts[1:]) if b - a > BAR_MS * 1.5)
    dup = len(ts) - len(set(ts))
    return {
        'exchange': exchange, 'pair': pair, 'contract_type': 'perpetual',
        'timeframe': '1h', 'timestamp_convention': 'open_time_ms',
        'bars': len(rows), 'first': ts[0] if ts else None,
        'last': ts[-1] if ts else None, 'gaps': gaps, 'duplicates': dup,
        'requested_bars': bars, 'path': path,
        'sha256': hashlib.sha256(open(path, 'rb').read()).hexdigest(),
        'complete': bool(ts and len(rows) >= bars * 0.95 and gaps == 0 and dup == 0),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pairs', type=int, default=20)
    ap.add_argument('--bars', type=int, default=12000)
    ap.add_argument('--json', default='/tmp/ve-extended/manifest.json')
    args = ap.parse_args()
    pairs = DEFAULT_PAIRS[:args.pairs]
    os.makedirs(OUT, exist_ok=True)
    manifest = {'generated': datetime.now(timezone.utc).isoformat(),
                'point_in_time_note': 'Current liquid Gate/Binance list; this is '
                'a survivorship-biased universe, not historical listing membership.',
                'datasets': []}

    def one(item):
        exchange, pair = item
        try:
            opt = {'enableRateLimit': True, 'timeout': 30000,
                   'options': {'defaultType': 'future' if exchange == 'binance' else 'swap'}}
            ex = getattr(ccxt, exchange)(opt)
            # Gate.io refuses requests older than its 10,000-point window.
            wanted = min(args.bars, 9000) if exchange == 'gate' else args.bars
            rows = _fetch(ex, pair, wanted)
            row = _save(exchange, pair, rows, wanted)
            m = ex.markets.get(pair) or {}
            info = m.get('info') or {}
            onboard = info.get('onboardDate') or m.get('created')
            try:
                row['onboard_ms'] = int(onboard) if onboard else None
            except Exception:
                row['onboard_ms'] = None
            row['listed_before_first_bar'] = bool(
                row['onboard_ms'] and row.get('first') and
                row['onboard_ms'] <= int(row['first']))
            row['active_now'] = bool(m.get('active', True))
            return row
        except Exception as e:
            return {'exchange': exchange, 'pair': pair, 'error': f'{type(e).__name__}: {str(e)[:200]}',
                    'complete': False}

    jobs = [(x, p) for x in ('binance', 'gate') for p in pairs]
    with ThreadPoolExecutor(max_workers=2) as ex:
        for i, row in enumerate(ex.map(one, jobs), 1):
            manifest['datasets'].append(row)
            print(i, row.get('exchange'), row.get('pair'), row.get('bars'), row.get('complete'),
                  row.get('error', ''), flush=True)
    manifest['complete'] = bool(manifest['datasets']) and all(
        d.get('complete') for d in manifest['datasets'])
    manifest['universe'] = {
        'members': len({d['pair'] for d in manifest['datasets']}),
        'venues': sorted({d['exchange'] for d in manifest['datasets']}),
        'point_in_time_listing_dates_recorded': True,
        'delisted_instruments_included': False,
        'survivorship_bias': 'Current liquid contracts only; delisted members cannot '
                             'be reconstructed from the public exchange API.',
    }
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    json.dump(manifest, open(args.json, 'w'), indent=2, default=str)
    print('written', args.json, 'complete=', manifest['complete'])
    return 0 if manifest['complete'] else 2


if __name__ == '__main__':
    sys.exit(main())
