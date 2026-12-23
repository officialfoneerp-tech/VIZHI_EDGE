#!/usr/bin/env python3
"""Fetch/validate V25 public Binance USD-M 1h klines + settled funding.

Research-only. Public keyless endpoints; raw cache under public-data dir never
committed. Adds quote_volume (USDT quote asset volume, kline field 7) needed by
V25-H3; validates OHLCV and funding grid completeness fail-closed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tools.data_quality_gate import validate_ohlcv  # noqa: E402
import tools.v24_fetch_fresh_data as v24  # noqa: E402

HOUR_MS = 3_600_000
BASE = 'https://fapi.binance.com'


def get_json(url, timeout=25):
    req = urllib.request.Request(url, headers={'User-Agent': 'vizhi-v25-fetch'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8'))


def raw_symbol(pair):
    return pair.split('/')[0].upper() + 'USDT'


def fetch_klines(symbol, cutoff_ms, sleep=0.12):
    start = 0
    rows = {}
    pages = 0
    while True:
        params = urllib.parse.urlencode({'symbol': symbol, 'interval': '1h',
                                         'startTime': start, 'limit': 1500})
        url = f'{BASE}/fapi/v1/klines?{params}'
        batch = get_json(url)
        pages += 1
        if not batch:
            break
        last_ts = 0
        for b in batch:
            ts = int(b[0])
            if ts >= cutoff_ms:
                break
            rows[ts] = {'ts': ts, 'open': float(b[1]), 'high': float(b[2]),
                        'low': float(b[3]), 'close': float(b[4]),
                        'volume': float(b[5]), 'quote_volume': float(b[7])}
            last_ts = ts
        if last_ts == 0 or last_ts >= cutoff_ms - HOUR_MS:
            break
        nxt = last_ts + HOUR_MS
        if nxt <= start:
            break
        start = nxt
        time.sleep(sleep)
        if pages > 200:
            raise RuntimeError(f'{symbol}: too many pages')
    if not rows:
        raise RuntimeError(f'{symbol}: no klines')
    df = pd.DataFrame([rows[k] for k in sorted(rows)])
    return df, pages


def validate_quote(df):
    q = pd.to_numeric(df['quote_volume'], errors='coerce')
    errs = []
    if q.isna().any():
        errs.append('quote_volume NaN')
    if (q < 0).any():
        errs.append('negative quote_volume')
    if not np.isfinite(q.to_numpy(dtype=float)).all():
        errs.append('non-finite quote_volume')
    return {'rows': int(len(q)), 'nan': int(q.isna().sum()),
            'negative': int((q < 0).sum()),
            'nonfinite': int((~np.isfinite(q.to_numpy(dtype=float))).sum()),
            'zero': int((q == 0).sum()), 'errors': errs,
            'ok': not errs}


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--spec', required=True)
    ap.add_argument('--out-dir', required=True)
    ap.add_argument('--manifest-out', required=True)
    args = ap.parse_args(argv)
    spec = json.loads(Path(args.spec).read_text())
    pairs = spec['pairs']
    cutoff_utc = spec['cutoff_utc']
    cutoff_ms = int(pd.Timestamp(cutoff_utc).timestamp() * 1000)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'task_id': 'V25', 'venue': 'binance_usdm',
        'source': 'public keyless Binance USD-M fapi klines/fundingRate',
        'cutoff_utc': cutoff_utc,
        'spec_sha256': hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest(),
        'pairs': {}, 'failures': [], 'raw_cache': str(out_dir),
        'evaluation_window': spec.get('evaluation_window'),
        'cost_model': spec.get('costs'), 'totals': {}, 'ok': False,
    }
    totals = {'pairs_requested': len(pairs), 'pairs_ok': 0, 'rows_1h': 0,
              'funding_rows': 0, 'zero_volume_bars': 0}
    for pair in pairs:
        symbol = raw_symbol(pair)
        rec = {'pair': pair, 'symbol': symbol, 'errors': []}
        try:
            k1, pages = fetch_klines(symbol, cutoff_ms)
            rec['klines_meta'] = {'pages': pages,
                                  'url_template': f'{BASE}/fapi/v1/klines?symbol={symbol}&interval=1h&startTime=...&limit=1500'}
            v1 = validate_ohlcv(k1, HOUR_MS)
            vq = validate_quote(k1)
            rec['validation_1h'] = v1
            rec['validation_quote'] = vq
            if not v1.get('ok') or v1.get('missing_bars') or v1.get('duplicates') or v1.get('misaligned'):
                rec['errors'].append('1h validation: ' + '; '.join(v1.get('errors') or []))
            if not vq['ok']:
                rec['errors'].append('quote: ' + '; '.join(vq['errors']))
            # Include the cutoff-boundary funding settlement despite Binance's
            # 1-2 ms settlement timestamp jitter (> raw cutoff). The fixed
            # 60-second hour-grid tolerance and exit-boundary settlement rule
            # (fail-closed) apply; no events beyond cutoff+60s are used.
            fdf, fmeta = v24.fetch_funding(symbol, cutoff_ms + 60_000,
                                           start_ms=int(k1.ts.iloc[0]))
            fdf = fdf[fdf.ts <= cutoff_ms + 60_000].reset_index(drop=True)
            rec['funding_meta'] = fmeta
            fval, ferr = v24.validate_funding(fdf, int(k1.ts.iloc[0]),
                                              int(k1.ts.iloc[-1]) + HOUR_MS)
            rec['funding_validation'] = fval
            if not fval.get('ok'):
                rec['errors'].extend(['funding: ' + e for e in ferr])
            if rec['errors']:
                manifest['failures'].append({'pair': pair, 'errors': rec['errors']})
                manifest['pairs'][pair] = rec
                continue
            tag = pair.replace('/', '_').replace(':', '-')
            p1 = out_dir / f'{tag}_1h.csv.gz'
            pf = out_dir / f'{tag}_funding.csv'
            k1.to_csv(p1, index=False, compression='gzip')
            fdf.to_csv(pf, index=False)
            rec['files'] = {
                '1h': {'path': str(p1), 'sha256': sha256_file(p1), 'rows': int(len(k1)),
                       'first_ms': int(k1.ts.iloc[0]), 'last_ms': int(k1.ts.iloc[-1]),
                       'first_iso': pd.Timestamp(int(k1.ts.iloc[0]), unit='ms', tz='UTC').isoformat(),
                       'last_iso': pd.Timestamp(int(k1.ts.iloc[-1]), unit='ms', tz='UTC').isoformat()},
                'funding': {'path': str(pf), 'sha256': sha256_file(pf), 'rows': int(len(fdf)),
                            'first_ms': int(fdf.ts.iloc[0]), 'last_ms': int(fdf.ts.iloc[-1])},
            }
            rec['ok'] = True
            totals['pairs_ok'] += 1
            totals['rows_1h'] += int(len(k1))
            totals['funding_rows'] += int(len(fdf))
            totals['zero_volume_bars'] += int(v1.get('zero_volume_bars', 0))
        except Exception as exc:  # noqa: BLE001
            rec['errors'].append(f'{type(exc).__name__}: {exc}')
            manifest['failures'].append({'pair': pair, 'errors': rec['errors']})
        manifest['pairs'][pair] = rec
        print(f"V25 {pair}: {'ok' if rec.get('ok') else 'FAIL ' + '; '.join(rec['errors'])}",
              flush=True)
    manifest['totals'] = totals
    manifest['ok'] = (not manifest['failures'] and
                      totals['pairs_ok'] == len(pairs) and
                      totals['zero_volume_bars'] == 0)
    # Canonical manifest self-hash (hash of object without the field itself)
    manifest['manifest_sha256'] = hashlib.sha256(
        json.dumps(manifest, sort_keys=True, default=str).encode()).hexdigest()
    mp = Path(args.manifest_out)
    mp.parent.mkdir(parents=True, exist_ok=True)
    mp.write_text(json.dumps(manifest, indent=2, default=str) + '\n')
    print(json.dumps({'ok': manifest['ok'], 'totals': totals,
                      'manifest_sha256': manifest['manifest_sha256'],
                      'manifest_file_sha256': sha256_file(mp),
                      'failures': manifest['failures']}, indent=2))
    return 0 if manifest['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
