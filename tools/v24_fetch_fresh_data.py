#!/usr/bin/env python3
"""Fetch and validate fresh unseen public Binance USD-M data for V24 tasks.

Raw public klines/funding are cached under a runtime state directory (never
committed); only the manifest/hashes and validated data are exposed to the
isolated research agent. Fail-closed on gaps, duplicates, OHLC/NaN errors,
missing funding settlements, or cutoff mismatch.

No credentials, no paid API, no paper/live state touched.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
import sys
sys.path.insert(0, str(ROOT))
from tools.data_quality_gate import validate_ohlcv, validate_funding_json  # noqa: E402

HOUR_MS = 3_600_000
TF4_MS = 14_400_000
BASE = 'https://fapi.binance.com'


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def _get_json(url, timeout=20):
    req = urllib.request.Request(url, headers={'User-Agent': 'vizhi-v24-fetch'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8'))


def raw_symbol(pair):
    # "NEO/USDT:USDT" -> "NEOUSDT"; "1000SHIB/USDT:USDT" -> "1000SHIBUSDT"
    base = pair.split('/')[0].upper()
    return base + 'USDT'


def fetch_klines_1h(symbol, cutoff_ms, sleep=0.12):
    start = 0
    rows = {}
    pages = 0
    urls = []
    while True:
        params = urllib.parse.urlencode({
            'symbol': symbol, 'interval': '1h', 'startTime': start,
            'limit': 1500})
        url = f'{BASE}/fapi/v1/klines?{params}'
        urls.append(url)
        batch = _get_json(url)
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
                        'volume': float(b[5])}
            last_ts = ts
        if last_ts == 0 or last_ts >= cutoff_ms - HOUR_MS:
            break
        nxt = last_ts + HOUR_MS
        if nxt <= start:
            break
        start = nxt
        time.sleep(sleep)
        if pages > 200:
            raise RuntimeError(f'{symbol}: too many kline pages')
    if not rows:
        raise RuntimeError(f'{symbol}: no klines returned')
    df = pd.DataFrame([rows[k] for k in sorted(rows)])
    return df, {'urls_count': len(urls),
                'url_template': f'{BASE}/fapi/v1/klines?symbol={symbol}&interval=1h&startTime=...&limit=1500'}


def fetch_funding(symbol, cutoff_ms, start_ms=0, sleep=0.12):
    # Binance treats startTime=0 as unset and returns only the latest rows;
    # start from the first candle timestamp explicitly and paginate to cutoff.
    start = max(1, int(start_ms))
    rows = {}
    pages = 0
    while start <= cutoff_ms and pages < 80:
        params = urllib.parse.urlencode({
            'symbol': symbol, 'startTime': start,
            'endTime': int(cutoff_ms), 'limit': 1000})
        url = f'{BASE}/fapi/v1/fundingRate?{params}'
        batch = _get_json(url)
        pages += 1
        if not batch:
            break
        last = 0
        for b in batch:
            ts = int(b['fundingTime'])
            if ts > cutoff_ms:
                break
            rows[ts] = float(b['fundingRate'])
            last = ts
        if last == 0 or last >= cutoff_ms:
            break
        nxt = last + 1
        if nxt <= start:
            break
        start = nxt
        if len(batch) < 1000:
            break
        time.sleep(sleep)
    if not rows:
        raise RuntimeError(f'{symbol}: no funding history')
    df = pd.DataFrame({'ts': sorted(rows), 'rate': [rows[t] for t in sorted(rows)]})
    return df, {'url_template': f'{BASE}/fapi/v1/fundingRate?symbol={symbol}&startTime=...&endTime=...&limit=1000',
                'pages': pages}


def validate_funding(df, first_candle_ms, last_candle_ms):
    out = {'rows': int(len(df)), 'errors': []}
    if df.empty:
        out['errors'].append('empty funding')
        return out, out['errors']
    ts = df['ts'].astype('int64').to_numpy()
    rates = df['rate'].astype(float).to_numpy()
    # dynamic 1h/4h/8h settlements allowed; timestamps within 60s of hour grid
    hour_idx = np.rint(ts / HOUR_MS).astype('int64')
    mis = int((np.abs(ts - hour_idx * HOUR_MS) > 60_000).sum())
    # 8h grid boundaries must be present through the candle tail
    idx8 = np.rint(ts / (8 * HOUR_MS)).astype('int64')
    grids = set(idx8.tolist())
    end8 = int(math.floor(last_candle_ms / (8 * HOUR_MS)))
    start8 = int(math.ceil(first_candle_ms / (8 * HOUR_MS)))
    expected = set(range(start8, end8 + 1))
    missing8 = len(expected - grids)
    nonfinite = int((~np.isfinite(rates)).sum())
    dupes = int(pd.Series(ts).duplicated().sum())
    if mis:
        out['errors'].append(f'{mis} funding timestamps not on hour grid')
    if missing8:
        out['errors'].append(f'{missing8} missing expected 8h grid settlements')
    if nonfinite:
        out['errors'].append(f'{nonfinite} non-finite rates')
    if dupes:
        out['errors'].append(f'{dupes} duplicate funding timestamps')
    if int(ts.min()) > first_candle_ms + 8 * 86400_000:
        out['errors'].append('funding history starts too late')
    out.update({'first_ms': int(ts.min()), 'last_ms': int(ts.max()),
                'first_iso': pd.Timestamp(int(ts.min()), unit='ms', tz='UTC').isoformat(),
                'last_iso': pd.Timestamp(int(ts.max()), unit='ms', tz='UTC').isoformat(),
                'misaligned': mis, 'missing_8h_grid': missing8,
                'nonfinite': nonfinite, 'duplicates': dupes,
                'ok': not out['errors']})
    return out, out['errors']


def resample_4h(df):
    d = df.copy()
    d['dt'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
    d = d.set_index('dt')
    o = d.resample('4h').agg({'open': 'first', 'high': 'max', 'low': 'min',
                              'close': 'last', 'volume': 'sum'}).dropna()
    o = o.reset_index()
    o['ts'] = o['dt'].astype('int64') // 10**6
    o = o[['ts', 'open', 'high', 'low', 'close', 'volume']]
    return o


def fetch_context_only(spec, cutoff_ms, out_dir):
    contexts = spec.get('context_only') or []
    out = {}
    for ctx in contexts:
        pair = ctx.get('pair')
        symbol = raw_symbol(pair)
        rec = {'pair': pair, 'symbol': symbol, 'timeframe': ctx.get('timeframe', '4h'),
               'purpose': ctx.get('purpose'), 'errors': []}
        try:
            k1, meta1 = fetch_klines_1h(symbol, cutoff_ms)
            rec['klines_meta'] = meta1
            k4 = resample_4h(k1)
            v4 = validate_ohlcv(k4, TF4_MS)
            rec['validation_4h'] = v4
            if not v4['ok'] or v4['missing_bars'] or v4['duplicates'] or v4['misaligned']:
                rec['errors'].append('context 4h validation failed: ' + '; '.join(v4.get('errors') or []))
            if rec['errors']:
                out[pair] = rec
                continue
            tag = 'CONTEXT_' + pair.replace('/', '_').replace(':', '-')
            p4 = out_dir / f'{tag}_4h.csv.gz'
            k4.to_csv(p4, index=False, compression='gzip')
            rec['files'] = {
                '4h': {'path': str(p4), 'sha256': sha256_file(p4), 'rows': int(len(k4)),
                       'first_ms': int(k4.ts.iloc[0]), 'last_ms': int(k4.ts.iloc[-1]),
                       'first_iso': pd.Timestamp(int(k4.ts.iloc[0]), unit='ms', tz='UTC').isoformat(),
                       'last_iso': pd.Timestamp(int(k4.ts.iloc[-1]), unit='ms', tz='UTC').isoformat()}}
            rec['ok'] = True
        except Exception as exc:                     # noqa: BLE001
            rec['errors'].append(f'{type(exc).__name__}: {exc}')
        out[pair] = rec
        print(f'CONTEXT {pair}: ' + ('ok' if rec.get('ok') else 'FAIL ' + '; '.join(rec['errors'])),
              flush=True)
    return out


def fetch_task(spec, task_id, out_dir, manifest_out=None):
    task_spec = (spec.get('tasks') or {}).get(task_id)
    if not task_spec:
        raise ValueError(f'no task spec for {task_id}')
    cutoff = task_spec.get('cutoff_utc') or spec.get('cutoff_utc')
    cutoff_ms = int(pd.Timestamp(cutoff).timestamp() * 1000)
    pairs = task_spec.get('pairs') or []
    if not pairs:
        raise ValueError('empty pair list')
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'task_id': task_id, 'venue': 'binance_usdm',
        'source': 'public keyless Binance USD-M fapi klines/fundingRate',
        'cutoff_utc': cutoff, 'spec_sha256': hashlib.sha256(
            json.dumps(task_spec, sort_keys=True).encode()).hexdigest(),
        'pairs': {}, 'failures': [], 'raw_cache': str(out_dir),
        'unseen_fresh': task_spec.get('unseen_note'),
        'evaluation_window': task_spec.get('evaluation_window'),
        'context_only': {},
    }
    totals = {'pairs_requested': len(pairs), 'pairs_ok': 0, 'rows_1h': 0,
              'rows_4h': 0, 'funding_rows': 0}
    for pair in pairs:
        symbol = raw_symbol(pair)
        rec = {'pair': pair, 'symbol': symbol, 'errors': []}
        try:
            k1, meta1 = fetch_klines_1h(symbol, cutoff_ms)
            rec['klines_meta'] = meta1
            # validate 1h
            v1 = validate_ohlcv(k1, HOUR_MS)
            rec['validation_1h'] = v1
            if not v1['ok'] or v1['missing_bars'] or v1['duplicates'] or v1['misaligned']:
                rec['errors'].append('1h validation failed: ' + '; '.join(
                    v1.get('errors') or []))
            k4 = resample_4h(k1)
            v4 = validate_ohlcv(k4, TF4_MS)
            rec['validation_4h'] = v4
            if not v4['ok'] or v4['missing_bars'] or v4['duplicates'] or v4['misaligned']:
                rec['errors'].append('4h validation failed: ' + '; '.join(
                    v4.get('errors') or []))
            fdf, fmeta = fetch_funding(symbol, cutoff_ms, start_ms=int(k1.ts.iloc[0]))
            rec['funding_meta'] = fmeta
            fval, ferrs = validate_funding(
                fdf, int(k1.ts.iloc[0]), int(k1.ts.iloc[-1]) + HOUR_MS)
            rec['funding_validation'] = fval
            if not fval.get('ok'):
                rec['errors'].extend(['funding: ' + e for e in ferrs])
            if rec['errors']:
                manifest['failures'].append({'pair': pair, 'errors': rec['errors']})
                manifest['pairs'][pair] = rec
                continue
            # write raw cache files (gz for 1h/4h; funding csv)
            tag = pair.replace('/', '_').replace(':', '-')
            p1 = out_dir / f'{tag}_1h.csv.gz'
            k1.to_csv(p1, index=False, compression='gzip')
            p4 = out_dir / f'{tag}_4h.csv.gz'
            k4.to_csv(p4, index=False, compression='gzip')
            pf = out_dir / f'{tag}_funding.csv'
            fdf.to_csv(pf, index=False)
            rec['files'] = {
                '1h': {'path': str(p1), 'sha256': sha256_file(p1),
                       'rows': int(len(k1)),
                       'first_ms': int(k1.ts.iloc[0]),
                       'last_ms': int(k1.ts.iloc[-1]),
                       'first_iso': pd.Timestamp(int(k1.ts.iloc[0]), unit='ms', tz='UTC').isoformat(),
                       'last_iso': pd.Timestamp(int(k1.ts.iloc[-1]), unit='ms', tz='UTC').isoformat()},
                '4h': {'path': str(p4), 'sha256': sha256_file(p4),
                       'rows': int(len(k4)),
                       'first_ms': int(k4.ts.iloc[0]),
                       'last_ms': int(k4.ts.iloc[-1]),
                       'first_iso': pd.Timestamp(int(k4.ts.iloc[0]), unit='ms', tz='UTC').isoformat(),
                       'last_iso': pd.Timestamp(int(k4.ts.iloc[-1]), unit='ms', tz='UTC').isoformat()},
                'funding': {'path': str(pf), 'sha256': sha256_file(pf),
                            'rows': int(len(fdf)),
                            'first_ms': int(fdf.ts.iloc[0]),
                            'last_ms': int(fdf.ts.iloc[-1])},
            }
            rec['ok'] = True
            totals['pairs_ok'] += 1
            totals['rows_1h'] += int(len(k1))
            totals['rows_4h'] += int(len(k4))
            totals['funding_rows'] += int(len(fdf))
        except Exception as exc:                     # noqa: BLE001
            rec['errors'].append(f'{type(exc).__name__}: {exc}')
            manifest['failures'].append({'pair': pair, 'errors': rec['errors']})
        manifest['pairs'][pair] = rec
        print(f'{task_id} {pair}: ' + ('ok' if rec.get('ok') else 'FAIL ' + '; '.join(rec['errors'])),
              flush=True)
    # context-only public series (never traded; fail closed on failure)
    ctx = fetch_context_only(spec, cutoff_ms, out_dir)
    manifest['context_only'] = ctx
    ctx_fail = [p for p, r in ctx.items() if not r.get('ok')]
    for p in ctx_fail:
        manifest['failures'].append({'context_only': p, 'errors': ctx[p].get('errors')})
    totals['context_requested'] = len(ctx)
    totals['context_ok'] = sum(1 for r in ctx.values() if r.get('ok'))
    manifest['totals'] = totals
    manifest['ok'] = (not manifest['failures'] and
                      totals['pairs_ok'] == len(pairs) and
                      totals['context_ok'] == totals['context_requested'])
    manifest['manifest_sha256'] = hashlib.sha256(
        json.dumps(manifest, sort_keys=True, default=str).encode()).hexdigest()
    if manifest_out:
        mp = Path(manifest_out)
        mp.parent.mkdir(parents=True, exist_ok=True)
        mp.write_text(json.dumps(manifest, indent=2, default=str) + '\n')
    return manifest


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--spec', required=True)
    ap.add_argument('--task', required=True)
    ap.add_argument('--out-dir', required=True)
    ap.add_argument('--manifest-out', default=None)
    args = ap.parse_args(argv)
    spec = json.loads(Path(args.spec).read_text())
    m = fetch_task(spec, args.task, args.out_dir, args.manifest_out)
    print(json.dumps({'ok': m['ok'], 'totals': m['totals'],
                      'failures': m['failures']}, indent=2))
    return 0 if m['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
