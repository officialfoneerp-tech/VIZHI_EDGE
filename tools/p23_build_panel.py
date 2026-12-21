#!/usr/bin/env python3
"""P23-REGIME verified panel builder (post-pre-registration).

Builds the unified 20-pair Binance USD-M 1h + settled-funding panel in
/tmp/ve-p23 from the existing verified pre-2024 and 730-day caches, fetching
only the 20 missing boundary 1h bars per pair (2024-12-14 00:00..19:00 UTC)
from the public keyless Binance USD-M endpoint. No strategy code/state,
config, risk, service or paper book is touched. Raw cache stays in /tmp; only
the manifest/evidence files under research/external_tech/evidence/p23/ are
written.

Fail-closed: no interpolation, no synthetic bars, no silent gap; any data
validation or boundary-fetch failure is recorded and the affected series is
not built.
"""
from __future__ import annotations

import hashlib
import json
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
from tools.data_quality_gate import validate_ohlcv  # noqa: E402

EVID = ROOT / 'research/external_tech/evidence/p23'
OUT = Path('/tmp/ve-p23')
UNIFIED = OUT / 'unified'
BOUNDARY_DIR = OUT / 'boundary'
CORE = ['BTC/USDT:USDT', 'ETH/USDT:USDT', 'SOL/USDT:USDT', 'XRP/USDT:USDT',
        'DOGE/USDT:USDT', 'ADA/USDT:USDT', 'BNB/USDT:USDT', 'LTC/USDT:USDT']
EXTRA = ['AVAX/USDT:USDT', 'LINK/USDT:USDT', 'DOT/USDT:USDT', 'BCH/USDT:USDT',
         'TRX/USDT:USDT', 'NEAR/USDT:USDT', 'APT/USDT:USDT', 'ARB/USDT:USDT',
         'OP/USDT:USDT', 'SUI/USDT:USDT', 'INJ/USDT:USDT', 'ATOM/USDT:USDT']
PAIRS = CORE + EXTRA
CUT_MS = int(pd.Timestamp('2026-12-15 00:00', tz='UTC').timestamp() * 1000)
HOUR_MS = 3_600_000
FUNDING_MS = 8 * HOUR_MS


def _tag(pair):
    return pair.replace('/', '_').replace(':', '-')


def _sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def _read_1h(path):
    d = pd.read_csv(path)
    cols = {c.lower(): c for c in d.columns}
    if 'ts' not in cols:
        raise ValueError(f'{path}: missing ts')
    out = pd.DataFrame({
        'ts': pd.to_numeric(d[cols['ts']], errors='coerce'),
        'open': pd.to_numeric(d[cols.get('open', 'o')], errors='coerce'),
        'high': pd.to_numeric(d[cols.get('high', 'h')], errors='coerce'),
        'low': pd.to_numeric(d[cols.get('low', 'l')], errors='coerce'),
        'close': pd.to_numeric(d[cols.get('close', 'c')], errors='coerce'),
        'volume': pd.to_numeric(d[cols.get('volume', 'v')], errors='coerce'),
    }).dropna(subset=['ts'])
    out['ts'] = out['ts'].astype('int64')
    return out.sort_values('ts').drop_duplicates('ts').reset_index(drop=True)


def _fetch_boundary(pair, start_ms, next_start_ms):
    """Fetch exactly the missing 1h bars [start_ms, next_start_ms) for pair."""
    sym = pair.split('/')[0].upper() + 'USDT'
    expected = int((next_start_ms - start_ms) // HOUR_MS)
    q = urllib.parse.urlencode({'symbol': sym, 'interval': '1h',
                                'startTime': int(start_ms),
                                'endTime': int(next_start_ms - 1),
                                'limit': 100})
    url = f'https://fapi.binance.com/fapi/v1/klines?{q}'
    BOUNDARY_DIR.mkdir(parents=True, exist_ok=True)
    raw_path = BOUNDARY_DIR / f'binance_{_tag(pair)}_boundary.json'
    meta = {'pair': pair, 'symbol': sym, 'url': url,
            'start_ms': int(start_ms), 'next_start_ms': int(next_start_ms),
            'expected_rows': expected, 'raw_path': str(raw_path)}
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'vizhi-p23-audit'})
        with urllib.request.urlopen(req, timeout=20) as fh:
            body = fh.read()
        raw_path.write_bytes(body)
        doc = json.loads(body.decode('utf-8'))
        if not isinstance(doc, list):
            raise ValueError(f'unexpected response type {type(doc).__name__}')
        rows = []
        for b in doc:
            ts = int(b[0])
            if start_ms <= ts < next_start_ms:
                rows.append({'ts': ts, 'open': float(b[1]),
                             'high': float(b[2]), 'low': float(b[3]),
                             'close': float(b[4]), 'volume': float(b[5])})
        rows.sort(key=lambda r: r['ts'])
        meta.update({'http_ok': True, 'rows_returned': len(doc),
                     'rows_in_boundary': len(rows),
                     'raw_sha256': _sha(raw_path)})
        return pd.DataFrame(rows), meta
    except Exception as exc:                       # noqa: BLE001 - reported
        meta.update({'http_ok': False, 'error': f'{type(exc).__name__}: {exc}'})
        try:
            meta['raw_sha256'] = _sha(raw_path) if raw_path.exists() else None
        except Exception:
            meta['raw_sha256'] = None
        return None, meta


def _read_funding(path):
    d = pd.read_csv(path)
    if 'ts' not in d or 'rate' not in d:
        raise ValueError(f'{path}: missing ts/rate')
    out = pd.DataFrame({'ts': pd.to_numeric(d['ts'], errors='coerce'),
                        'rate': pd.to_numeric(d['rate'], errors='coerce')})
    return out.dropna().sort_values('ts').reset_index(drop=True)


def _merge_funding(parts, pair):
    """Merge funding files; exact duplicate timestamps must agree; any
    disagreement or missing expected 8h grid fails closed."""
    frames = []
    for label, df in parts:
        x = df.copy()
        x['source'] = label
        frames.append(x)
    allf = pd.concat(frames, ignore_index=True).sort_values(['ts', 'rate'])
    # group identical timestamps; rates must agree (within exact float)
    dup = allf.groupby('ts')['rate'].nunique()
    bad_dups = int((dup > 1).sum())
    dedup = allf.drop_duplicates('ts', keep='first').sort_values('ts')
    ts = dedup['ts'].astype('int64').to_numpy()
    rates = dedup['rate'].astype(float).to_numpy()
    nonfinite = int((~np.isfinite(rates)).sum())
    # expected settled grid: every 8h boundary between first and last grid
    # boundaries must be present (exchange settlement timestamps can carry
    # sub-second jitter; canonicalise to nearest 8h index for coverage).
    idx = np.rint(ts / FUNDING_MS).astype('int64')
    grids = set(idx.tolist())
    g0, g1 = int(idx.min()), int(idx.max())
    expected = set(range(g0, g1 + 1))
    grid_missing = len(expected - grids)
    grid_extra = len(grids - expected)
    # valid settlement timestamps are on an hour boundary (allowing 1h/4h/8h
    # dynamic exchange funding intervals); timestamp jitter <= 60s
    hour_idx = np.rint(ts / HOUR_MS).astype('int64')
    off_ms = np.abs(ts - hour_idx * HOUR_MS)
    misaligned = int((off_ms > 60_000).sum())
    hour_stride = np.diff(hour_idx) if len(hour_idx) > 1 else np.array([])
    interval_counts = {str(int(k * 1)) + 'h': int((hour_stride == k).sum())
                       for k in sorted(set(hour_stride.tolist())) if k > 0}
    return {
        'rows': int(len(dedup)), 'first_ms': int(ts[0]),
        'last_ms': int(ts[-1]),
        'first_iso': pd.Timestamp(int(ts[0]), unit='ms', tz='UTC').isoformat(),
        'last_iso': pd.Timestamp(int(ts[-1]), unit='ms', tz='UTC').isoformat(),
        'duplicate_timestamp_conflicts': bad_dups,
        'nonfinite': nonfinite, 'grid_first': int(g0 * FUNDING_MS),
        'grid_last': int(g1 * FUNDING_MS), 'grid_missing': int(grid_missing),
        'grid_extra': int(grid_extra), 'misaligned_gt_60s': misaligned,
        'settlement_interval_counts': interval_counts,
        'coverage': round(len(grids) / max(1, len(expected)), 6),
        'ok': not (bad_dups or nonfinite or grid_missing or misaligned),
    }, dedup


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    UNIFIED.mkdir(parents=True, exist_ok=True)
    BOUNDARY_DIR.mkdir(parents=True, exist_ok=True)
    EVID.mkdir(parents=True, exist_ok=True)
    manifest = {
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'investigation': 'P23-REGIME',
        'pre_registration_commit': '26651856cf433ac0620a94fa2b7c0596bdb4eff2',
        'pre_registration_addendum_01_commit': 'f5834903a7e6f1aa30bd82dab729bf7e9bd8910d',
        'pre_registration_addendum_02_commit': '851159e59a05875fea64b5d13e2e236f6ddfc04f',
        'pre_registration_path': 'research/external_tech/evidence/p23/P23_PREREGISTRATION.md',
        'source_endpoints': {
            'boundary_klines': 'https://fapi.binance.com/fapi/v1/klines',
        },
        'raw_cache': '/tmp/ve-p23',
        'period': {'expected_first': None, 'expected_last': None},
        'pairs': {},
        'gold_oil_sources': {},
        'totals': {},
        'failures': [],
        'read_only': True,
    }
    # Gold/oil source references (existing V4 evidence + raw caches)
    for p in sorted(Path('/tmp').glob('XAU_*_4h.csv')) + sorted(Path('/tmp').glob('CL_*_4h.csv')):
        manifest['gold_oil_sources'][str(p)] = {'sha256': _sha(p),
                                                'bytes': p.stat().st_size}
    for p in sorted(Path('/home/ubuntu/edge-research-v4/docs/research_v4/evidence').glob('gold_oil*.json')):
        manifest['gold_oil_sources'][str(p)] = {'sha256': _sha(p),
                                                'bytes': p.stat().st_size}
    totals = {'pairs': 0, 'pairs_ok': 0, 'rows': 0, 'missing_bars': 0,
              'duplicates': 0, 'misaligned': 0, 'ohlc_violations': 0,
              'nan_rows': 0, 'nonpositive_prices': 0, 'zero_volume_bars': 0,
              'funding_rows': 0, 'funding_ok': 0, 'boundary_fetched': 0}
    pair_out = {}
    for pair in PAIRS:
        tag = _tag(pair)
        info = {'pair': pair, 'sources': {}, 'errors': []}
        # pre-2024 source
        if pair in CORE:
            pre_root = Path('/tmp/ve-v19')
        else:
            pre_root = Path('/tmp/ve-v21-unseen')
        pre_file = pre_root / 'binance' / f'{tag}_1h.csv.gz'
        pre_fund = pre_root / 'funding' / f'binance_{tag}.csv'
        recent_file = Path('/tmp/ve-qual/binance') / f'{tag}_1h_17520.csv'
        recent_fund = Path('/tmp/ve-qual/funding') / f'binance_{tag}.csv'
        try:
            pre = _read_1h(pre_file)
            recent = _read_1h(recent_file)
            # common fixed cut and exact per-pair missing boundary range
            pre = pre[pre.ts < CUT_MS].reset_index(drop=True)
            recent = recent[recent.ts < CUT_MS].reset_index(drop=True)
            missing_start = int(pre.ts.iloc[-1]) + HOUR_MS
            missing_next = int(recent.ts.iloc[0])
            if missing_next <= missing_start or (missing_next - missing_start) % HOUR_MS:
                raise ValueError(f'non-contiguous source boundary {missing_start}..{missing_next}')
            info['sources']['pre_2024'] = {
                'path': str(pre_file), 'sha256': _sha(pre_file),
                'rows': int(len(pre)), 'first_ms': int(pre.ts.iloc[0]),
                'last_ms': int(pre.ts.iloc[-1]),
                'first_iso': pd.Timestamp(int(pre.ts.iloc[0]), unit='ms', tz='UTC').isoformat(),
                'last_iso': pd.Timestamp(int(pre.ts.iloc[-1]), unit='ms', tz='UTC').isoformat()}
            info['sources']['recent_730d'] = {
                'path': str(recent_file), 'sha256': _sha(recent_file),
                'rows': int(len(recent)), 'first_ms': int(recent.ts.iloc[0]),
                'last_ms': int(recent.ts.iloc[-1]),
                'first_iso': pd.Timestamp(int(recent.ts.iloc[0]), unit='ms', tz='UTC').isoformat(),
                'last_iso': pd.Timestamp(int(recent.ts.iloc[-1]), unit='ms', tz='UTC').isoformat()}
            # boundary
            expected_boundary = int((missing_next - missing_start) // HOUR_MS)
            bdf, bmeta = _fetch_boundary(pair, missing_start, missing_next)
            info['sources']['boundary_2024_12_14'] = bmeta
            if bdf is None or len(bdf) != expected_boundary:
                info['errors'].append(
                    f'boundary fetch/row count failed: {len(bdf) if bdf is not None else 0} rows, expected {expected_boundary}')
                manifest['failures'].append({'pair': pair, 'error': info['errors'][-1]})
                pair_out[pair] = info
                continue
            # validate segments and merged frame
            vals = {}
            for name, frame in (('pre', pre), ('boundary', bdf), ('recent', recent)):
                v = validate_ohlcv(frame, HOUR_MS)
                vals[name] = v
            merged = pd.concat([pre, bdf, recent], ignore_index=True)
            merged = merged.sort_values('ts')
            # duplicates / gaps
            vmerge = validate_ohlcv(merged, HOUR_MS)
            info['validation'] = {'segments': vals, 'merged': vmerge}
            # check exact contiguity between segments
            seg_gaps = {
                'pre_to_boundary': int(bdf.ts.iloc[0] - pre.ts.iloc[-1]),
                'boundary_to_recent': int(recent.ts.iloc[0] - bdf.ts.iloc[-1]),
            }
            info['segment_steps_ms'] = seg_gaps
            # funding
            fpre = _read_funding(pre_fund)
            frecent = _read_funding(recent_fund)
            finfo, fmerged = _merge_funding([('pre_2024', fpre),
                                            ('recent_730d', frecent)], pair)
            info['funding_validation'] = finfo
            info['funding_sources'] = {
                'pre_2024': {'path': str(pre_fund), 'sha256': _sha(pre_fund),
                             'rows': int(len(fpre))},
                'recent_730d': {'path': str(recent_fund), 'sha256': _sha(recent_fund),
                                'rows': int(len(frecent))}}
            # acceptance gates
            if (not vmerge['ok'] or vmerge['missing_bars'] or vmerge['duplicates']
                    or vmerge['misaligned'] or vmerge['ohlc_violations']
                    or vmerge['nan_rows'] or vmerge['nonpositive_prices']
                    or seg_gaps['pre_to_boundary'] != HOUR_MS
                    or seg_gaps['boundary_to_recent'] != HOUR_MS):
                info['errors'].append('merged OHLCV/continuity validation failed')
            if not finfo['ok'] or finfo['last_ms'] < int(merged.ts.iloc[-1]):
                info['errors'].append('funding validation/grid coverage failed')
            if info['errors']:
                manifest['failures'].append({'pair': pair, 'error': '; '.join(info['errors'])})
                pair_out[pair] = info
                continue
            # write unified files
            ufile = UNIFIED / f'binance_{tag}_1h.csv.gz'
            merged.to_csv(ufile, index=False, compression='gzip')
            ffund = UNIFIED / f'binance_{tag}_funding.csv'
            fmerged.to_csv(ffund, index=False)
            info['unified'] = {
                'candles': {'path': str(ufile), 'sha256': _sha(ufile),
                            'rows': int(len(merged)),
                            'first_ms': int(merged.ts.iloc[0]),
                            'last_ms': int(merged.ts.iloc[-1]),
                            'first_iso': pd.Timestamp(int(merged.ts.iloc[0]), unit='ms', tz='UTC').isoformat(),
                            'last_iso': pd.Timestamp(int(merged.ts.iloc[-1]), unit='ms', tz='UTC').isoformat()},
                'funding': {'path': str(ffund), 'sha256': _sha(ffund),
                            'rows': int(len(fmerged)),
                            'first_ms': int(fmerged.ts.iloc[0]),
                            'last_ms': int(fmerged.ts.iloc[-1])}}
            info['ok'] = True
            totals['pairs_ok'] += 1
            totals['rows'] += int(vmerge['rows'])
            for k in ('missing_bars', 'duplicates', 'misaligned',
                      'ohlc_violations', 'nan_rows', 'nonpositive_prices',
                      'zero_volume_bars'):
                totals[k] += int(vmerge[k])
            totals['funding_rows'] += int(finfo['rows'])
            totals['funding_ok'] += 1
            totals['boundary_fetched'] += 1
        except Exception as exc:                   # noqa: BLE001 - reported
            info['errors'].append(f'{type(exc).__name__}: {exc}')
            manifest['failures'].append({'pair': pair, 'error': info['errors'][-1]})
        totals['pairs'] += 1
        pair_out[pair] = info

    manifest['pairs'] = pair_out
    manifest['totals'] = totals
    manifest['ok'] = (not manifest['failures'] and totals['pairs_ok'] == len(PAIRS)
                      and totals['funding_ok'] == len(PAIRS)
                      and all(totals[k] == 0 for k in (
                          'missing_bars', 'duplicates', 'misaligned',
                          'ohlc_violations', 'nan_rows', 'nonpositive_prices')))
    (EVID / 'data_manifest.json').write_text(json.dumps(manifest, indent=2, default=str) + '\n')
    lines = [
        '# P23-REGIME Verified Data Panel Manifest', '',
        f"Generated: {manifest['generated_utc']}", '',
        f"- **Verdict:** {'PASS' if manifest['ok'] else 'FAIL'}",
        f"- Pre-registration commit: `{manifest['pre_registration_commit']}` (addendum 01 `{manifest['pre_registration_addendum_01_commit']}`)",
        f"- Pairs: {totals['pairs']} (ok {totals['pairs_ok']}); boundary fetched: {totals['boundary_fetched']}",
        f"- Rows: {totals['rows']}; missing bars: {totals['missing_bars']}; duplicates: {totals['duplicates']}; misaligned: {totals['misaligned']}; OHLC violations: {totals['ohlc_violations']}; NaN rows: {totals['nan_rows']}; non-positive prices: {totals['nonpositive_prices']}; zero-volume bars: {totals['zero_volume_bars']}",
        f"- Funding rows: {totals['funding_rows']}; funding ok: {totals['funding_ok']}/20",
        f"- Failures: {len(manifest['failures'])}", '',
        '## Pairs', '',
        '| Pair | Unified first | Unified last | Candles | Funding rows | Funding coverage | Boundary |',
        '|---|---|---|---:|---:|---:|---|']
    for pair, info in pair_out.items():
        u = info.get('unified') or {}
        c = u.get('candles') or {}
        f = info.get('funding_validation') or {}
        lines.append(
            f"| {pair} | {c.get('first_iso','-')} | {c.get('last_iso','-')} | "
            f"{c.get('rows','-')} | {f.get('rows','-')} | {f.get('coverage','-')} | "
            f"{'ok' if info.get('ok') else 'FAIL: ' + '; '.join(info.get('errors') or [])} |")
    lines += ['', 'Raw pre-2024 and 730-day caches stay in `/tmp`; only this '
              'manifest with source/unified SHA-256 hashes is committed. '
              'Boundary fetch URLs, raw response hashes and validation are '
              'in `data_manifest.json`.']
    (EVID / 'DATA_MANIFEST_P23.md').write_text('\n'.join(lines) + '\n')
    print(json.dumps({'ok': manifest['ok'], 'totals': totals,
                      'failures': manifest['failures']}, indent=2))
    return 0 if manifest['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(build())
