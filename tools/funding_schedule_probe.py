#!/usr/bin/env python3
"""Capture authoritative funding-settlement schedules from a public venue.

The venue's own funding-rate history (`fundingTime`) is evidence of when it
actually settled. This tool records that evidence with provenance; it never
looks at VIZHI's ledger. Keyless, read-only, rate-limited.

Usage:
  python tools/funding_schedule_probe.py --out data/funding_schedules.json \
      --symbols BTCUSDT ETHUSDT SOLUSDT
"""
import argparse
import json
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, '.')
from core.funding_schedule import infer_interval_ms  # noqa: E402

ENDPOINTS = {
    'binance-usdm': 'https://fapi.binance.com/fapi/v1/fundingRate',
    'gate-usdt': 'https://api.gateio.ws/api/v4/futures/usdt/funding_rate',
}


def fetch(url, symbol, limit=200):
    if 'gateio' in url:
        q = urllib.parse.urlencode({'contract': symbol, 'limit': limit})
    else:
        q = urllib.parse.urlencode({'symbol': symbol, 'limit': limit})
    with urllib.request.urlopen(f'{url}?{q}', timeout=15) as r:
        return json.load(r)


def times_from(venue, rows):
    if venue == 'gate-usdt':
        return [int(r['t']) * 1000 for r in rows]
    return [int(r['fundingTime']) for r in rows]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--venue', default='binance-usdm', choices=sorted(ENDPOINTS))
    ap.add_argument('--symbols', nargs='+', required=True)
    ap.add_argument('--out', default='data/funding_schedules.json')
    args = ap.parse_args()
    now = datetime.now(timezone.utc).isoformat()
    try:
        with open(args.out, encoding='utf-8') as fh:
            data = json.load(fh)
    except FileNotFoundError:
        data = {'schema': 1, 'schedules': {}}
    data.setdefault('schema', 1)
    data.setdefault('schedules', {}).setdefault(args.venue, {})
    data.setdefault('sources', [])
    for sym in args.symbols:
        rows = fetch(ENDPOINTS[args.venue], sym)
        ts = times_from(args.venue, rows)
        interval, diff = infer_interval_ms(ts)
        if interval is None:
            print(f'{args.venue} {sym}: UNRESOLVED (diff={diff})')
            continue
        data['schedules'][args.venue][sym] = {
            'segments': [{'from_ms': 0, 'interval_ms': interval}],
            'samples': len(ts), 'first_ms': min(ts), 'last_ms': max(ts),
            'observed_diff_ms': diff,
            'source': f"{ENDPOINTS[args.venue]} fundingTime history",
        }
        print(f'{args.venue} {sym}: {interval / 3600000:g}h from {len(ts)} samples')
        time.sleep(0.3)
    data['sources'] = [s for s in data['sources']
                       if s.get('venue') != args.venue]
    data['sources'].append({'venue': args.venue,
                            'endpoint': ENDPOINTS[args.venue],
                            'fetched_at': now,
                            'method': 'public funding-rate history (keyless)'})
    data['generated_at'] = now
    with open(args.out, 'w', encoding='utf-8') as fh:
        json.dump(data, fh, indent=2, sort_keys=True)
    print('wrote', args.out)


if __name__ == '__main__':
    main()
