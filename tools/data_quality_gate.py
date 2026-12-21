#!/usr/bin/env python3
"""Reusable data-quality gate (V22 P1-1/P1-2).

Fail-closed checks for OHLCV datasets, manifests and funding reconciliation:

* schema/NaN, duplicate timestamps, interval alignment, missing bars,
  OHLC violations, non-positive prices and zero-volume flags;
* SHA-256 verification of every manifest file (raw caches stay outside git);
* venue-native symbol/coverage gaps recorded as warnings, never back-filled;
* cross-venue close deviation diagnostics where both venues overlap;
* funding reconciliation tolerance checks (default 1e-4 USD).

Primary datasets (`binance_1m`, `binance_4h`) must pass with 0 missing,
duplicate, alignment, OHLC or hash errors. Optional/partial venue data (Gate)
is reported, not silently replaced. No network, no database, no order code.

    python tools/data_quality_gate.py \
      --manifest research/external_tech/evidence/v22/data/dataset_manifest.json \
      --json /tmp/quality_gate.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

TF_MS = {'1m': 60_000, '4h': 14_400_000}
REQUIRED_COLS = ('ts', 'open', 'high', 'low', 'close', 'volume')
PRIMARY_KEYS = ('binance_1m', 'binance_4h')


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def validate_ohlcv(df, interval_ms, ts_col='ts', require_sorted=True):
    """Validate one OHLCV frame. Returns counts, flags and `ok`."""
    out = {'rows': int(len(df)), 'duplicates': 0, 'misaligned': 0,
           'missing_bars': 0, 'ohlc_violations': 0, 'nan_rows': 0,
           'nonpositive_prices': 0, 'zero_volume_bars': 0,
           'unsorted': False, 'errors': []}
    missing = [c for c in REQUIRED_COLS if c not in df.columns]
    if missing:
        out['errors'].append('missing columns: ' + ', '.join(missing))
        out['ok'] = False
        return out
    if df.empty:
        out['errors'].append('empty frame')
        out['ok'] = False
        return out
    d = df.copy()
    ts = pd.to_numeric(d[ts_col], errors='coerce')
    for c in ('open', 'high', 'low', 'close', 'volume'):
        d[c] = pd.to_numeric(d[c], errors='coerce')
    out['nan_rows'] = int(ts.isna().sum() + d[list(REQUIRED_COLS[1:])]
                          .isna().any(axis=1).sum())
    if ts.isna().any():
        out['errors'].append('unparseable timestamps')
    t = ts.dropna().astype('int64')
    out['duplicates'] = int(t.duplicated().sum())
    out['misaligned'] = int((t % int(interval_ms) != 0).sum())
    out['unsorted'] = bool(not t.is_monotonic_increasing)
    if len(t):
        uniq = sorted(t.unique())
        expected = int((uniq[-1] - uniq[0]) // int(interval_ms)) + 1
        out['missing_bars'] = max(0, expected - len(uniq))
    prices = d[['open', 'high', 'low', 'close']]
    out['nonpositive_prices'] = int((prices <= 0).any(axis=1).sum())
    high_ok = d['high'] >= prices.max(axis=1)
    low_ok = d['low'] <= prices.min(axis=1)
    out['ohlc_violations'] = int((~(high_ok & low_ok)).sum())
    out['zero_volume_bars'] = int((d['volume'] <= 0).sum())
    if out['duplicates']:
        out['errors'].append(f"{out['duplicates']} duplicate timestamp(s)")
    if out['misaligned']:
        out['errors'].append(f"{out['misaligned']} misaligned bar(s)")
    if out['missing_bars']:
        out['errors'].append(f"{out['missing_bars']} missing bar(s)")
    if out['ohlc_violations']:
        out['errors'].append(f"{out['ohlc_violations']} OHLC violation(s)")
    if out['nan_rows']:
        out['errors'].append(f"{out['nan_rows']} row(s) with NaN")
    if out['nonpositive_prices']:
        out['errors'].append(
            f"{out['nonpositive_prices']} non-positive price row(s)")
    if out['unsorted']:
        out['errors'].append('timestamps not sorted')
    out['ok'] = not out['errors']
    out['flags'] = {
        'zero_volume': out['zero_volume_bars'] > 0,
    }
    return out


def validate_funding_json(path):
    """Validate a funding-rate mapping `{timestamp_ms: rate}`."""
    out = {'events': 0, 'duplicates': 0, 'misaligned': 0,
           'nonfinite_rates': 0, 'errors': []}
    try:
        doc = json.loads(Path(path).read_text())
    except Exception as exc:                       # noqa: BLE001 - reported
        out['errors'].append(f'unreadable: {type(exc).__name__}: {exc}')
        out['ok'] = False
        return out
    if not isinstance(doc, dict):
        out['errors'].append('funding file is not a mapping')
        out['ok'] = False
        return out
    times = []
    for k, v in doc.items():
        try:
            t = int(k)
        except (TypeError, ValueError):
            out['errors'].append(f'bad timestamp key: {k!r}')
            continue
        times.append(t)
        try:
            r = float(v)
            if not np.isfinite(r):
                out['nonfinite_rates'] += 1
        except (TypeError, ValueError):
            out['nonfinite_rates'] += 1
        # Exchange funding timestamps carry a few ms of settlement jitter
        # (observed <= 7 ms on Binance USD-M); anything beyond 1 s off a
        # minute boundary is treated as misaligned.
        rem = t % 60_000
        if min(rem, 60_000 - rem) > 1000:
            out['misaligned'] += 1
    out['events'] = len(doc)
    out['duplicates'] = len(times) - len(set(times))
    if not doc:
        out['errors'].append('no funding events')
    if out['duplicates']:
        out['errors'].append('duplicate funding timestamps')
    if out['misaligned']:
        out['errors'].append('misaligned funding timestamps')
    if out['nonfinite_rates']:
        out['errors'].append('non-finite funding rate(s)')
    out['ok'] = not out['errors']
    return out


def cross_venue_deviation(b_df, g_df, max_abs_bp=None):
    """Compare close prices on overlapping timestamps (bp of Gate close)."""
    if b_df is None or g_df is None or b_df.empty or g_df.empty:
        return {'overlap_bars': 0, 'median_abs_bp': None,
                'p95_abs_bp': None, 'max_abs_bp': None,
                'exceeds_threshold': False, 'threshold_bp': max_abs_bp}
    m = b_df[['ts', 'close', 'volume']].merge(
        g_df[['ts', 'close', 'volume']], on='ts', suffixes=('_b', '_g'))
    if m.empty:
        return {'overlap_bars': 0, 'median_abs_bp': None,
                'p95_abs_bp': None, 'max_abs_bp': None,
                'exceeds_threshold': False, 'threshold_bp': max_abs_bp}
    dev = (m['close_b'] - m['close_g']) / m['close_g'] * 10000.0
    absdev = dev.abs()
    mx = float(absdev.max())
    return {
        'overlap_bars': int(len(m)),
        'median_abs_bp': round(float(absdev.median()), 3),
        'p95_abs_bp': round(float(absdev.quantile(0.95)), 3),
        'max_abs_bp': round(mx, 3),
        'gate_zero_volume_in_overlap': int((m['volume_g'] <= 0).sum()),
        'binance_zero_volume_in_overlap': int((m['volume_b'] <= 0).sum()),
        'threshold_bp': max_abs_bp,
        'exceeds_threshold': bool(max_abs_bp is not None and mx > max_abs_bp),
    }


def reconcile_funding(recorded, recomputed, tol=1e-4):
    """Compare recorded vs independently recomputed funding dollars."""
    diff = abs(float(recorded) - float(recomputed))
    return {'recorded': round(float(recorded), 10),
            'recomputed': round(float(recomputed), 10),
            'abs_diff': round(diff, 10),
            'tolerance': float(tol),
            'ok': bool(diff <= tol)}


def check_manifest(manifest_path, data_dir=None, strict_zero_volume=False,
                   max_cross_dev_bp=None):
    manifest_path = Path(manifest_path)
    doc = json.loads(manifest_path.read_text())
    data_dir = Path(data_dir) if data_dir else None
    problems, warnings = [], []
    pairs_out = {}
    totals = {
        'pairs': 0, 'files_checked': 0, 'files_missing': 0,
        'hash_mismatches': 0, 'rows_checked': 0,
        'missing_bars': 0, 'duplicates': 0, 'misaligned': 0,
        'ohlc_violations': 0, 'nan_rows': 0, 'nonpositive_prices': 0,
        'zero_volume_bars': 0, 'funding_events': 0,
        'funding_misaligned': 0, 'funding_nonfinite': 0,
    }
    for pair, rec in (doc.get('pairs') or {}).items():
        totals['pairs'] += 1
        p_out = {'files': {}, 'errors': [], 'warnings': []}
        frames = {}
        for key, meta in (rec.get('files') or {}).items():
            path = Path(meta.get('path') or '')
            if data_dir is not None and not path.exists():
                path = data_dir / path.name
            if not path.exists():
                totals['files_missing'] += 1
                if key in PRIMARY_KEYS:
                    msg = f'{pair}/{key}: missing required file'
                    p_out['errors'].append(msg)
                    problems.append(msg)
                else:
                    msg = f'{pair}/{key}: optional venue file absent'
                    p_out['warnings'].append(msg)
                    warnings.append(msg)
                continue
            totals['files_checked'] += 1
            f_out = {'path': str(path)}
            expected = meta.get('sha256')
            if expected:
                actual = sha256_file(path)
                f_out['sha256'] = actual
                f_out['hash_ok'] = actual == expected
                if actual != expected:
                    totals['hash_mismatches'] += 1
                    msg = f'{pair}/{key}: sha256 mismatch'
                    p_out['errors'].append(msg)
                    problems.append(msg)
            if key.endswith('_funding'):
                v = validate_funding_json(path)
                f_out.update(v)
                totals['funding_events'] += v['events']
                totals['funding_misaligned'] += v['misaligned']
                totals['funding_nonfinite'] += v['nonfinite_rates']
                if not v.get('ok'):
                    msg = f'{pair}/{key}: ' + '; '.join(v['errors'])
                    if key.startswith('binance'):
                        p_out['errors'].append(msg)
                        problems.append(msg)
                    else:
                        p_out['warnings'].append(msg)
                        warnings.append(msg)
            else:
                df = pd.read_csv(path)
                interval_ms = TF_MS['1m'] if key.endswith('_1m') else TF_MS['4h']
                v = validate_ohlcv(df, interval_ms)
                f_out.update(v)
                f_out['zero_volume_is_error'] = bool(
                    strict_zero_volume and v['zero_volume_bars'] > 0)
                if key.endswith('_1m'):
                    frames[key.split('_')[0]] = df
                totals['rows_checked'] += v['rows']
                totals['missing_bars'] += v['missing_bars']
                totals['duplicates'] += v['duplicates']
                totals['misaligned'] += v['misaligned']
                totals['ohlc_violations'] += v['ohlc_violations']
                totals['nan_rows'] += v['nan_rows']
                totals['nonpositive_prices'] += v['nonpositive_prices']
                totals['zero_volume_bars'] += v['zero_volume_bars']
                if v['zero_volume_bars']:
                    msg = (f"{pair}/{key}: {v['zero_volume_bars']} "
                           'zero-volume bar(s)')
                    if strict_zero_volume and key.startswith('binance'):
                        p_out['errors'].append(msg)
                        problems.append(msg)
                    else:
                        p_out['warnings'].append(msg)
                        warnings.append(msg)
                if not v.get('ok'):
                    msg = f'{pair}/{key}: ' + '; '.join(v['errors'])
                    if key in PRIMARY_KEYS or key.startswith('binance'):
                        p_out['errors'].append(msg)
                        problems.append(msg)
                    else:
                        p_out['warnings'].append(msg)
                        warnings.append(msg)
            p_out['files'][key] = f_out
        if 'binance' in frames and 'gate' in frames:
            dev = cross_venue_deviation(frames['binance'], frames['gate'],
                                        max_cross_dev_bp)
            p_out['cross_venue_1m'] = dev
            if dev.get('exceeds_threshold'):
                msg = (f"{pair}: cross-venue 1m max deviation "
                       f"{dev['max_abs_bp']} bp > {max_cross_dev_bp} bp")
                p_out['warnings'].append(msg)
                warnings.append(msg)
        p_out['ok'] = not p_out['errors']
        pairs_out[pair] = p_out
    return {
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'manifest': str(manifest_path),
        'strict_zero_volume': strict_zero_volume,
        'max_cross_dev_bp': max_cross_dev_bp,
        'ok': not problems,
        'problems': problems,
        'warnings': warnings,
        'totals': totals,
        'pairs': pairs_out,
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--manifest', required=True)
    ap.add_argument('--data-dir', default=None)
    ap.add_argument('--strict-zero-volume', action='store_true')
    ap.add_argument('--max-cross-dev-bp', type=float, default=None)
    ap.add_argument('--json', default=None)
    ap.add_argument('--md', default=None)
    args = ap.parse_args(argv)
    out = check_manifest(args.manifest, args.data_dir,
                         args.strict_zero_volume, args.max_cross_dev_bp)
    if args.json:
        Path(args.json).write_text(json.dumps(out, indent=2, default=str) + '\n')
    if args.md:
        t = out['totals']
        lines = [
            '# V22 Data-Quality Gate', '',
            f"Generated: {out['generated_utc']}", '',
            f"- **Verdict:** {'PASS' if out['ok'] else 'FAIL'}",
            f"- Manifest: `{out['manifest']}`",
            f"- Pairs: {t['pairs']}; files checked: {t['files_checked']}; "
            f"missing: {t['files_missing']}; hash mismatches: {t['hash_mismatches']}",
            f"- Rows: {t['rows_checked']}; missing bars: {t['missing_bars']}; "
            f"duplicates: {t['duplicates']}; misaligned: {t['misaligned']}; "
            f"OHLC violations: {t['ohlc_violations']}; NaN rows: {t['nan_rows']}; "
            f"non-positive prices: {t['nonpositive_prices']}",
            f"- Funding events: {t['funding_events']}; misaligned: "
            f"{t['funding_misaligned']}; non-finite: {t['funding_nonfinite']}",
            f"- Warnings (optional/partial venue coverage): {len(out['warnings'])}",
            f"- Problems: {len(out['problems'])}", '',
            '## Problems', '']
        lines += [f'- {p}' for p in out['problems'][:100]] or ['- none']
        lines += ['', '## Warnings (first 40)', '']
        lines += [f'- {w}' for w in out['warnings'][:40]] or ['- none']
        lines += ['', 'Fail-closed: primary Binance USD-M datasets must have 0 '
                  'missing/duplicate/misaligned/OHLC/hash errors. Gate gaps are '
                  'recorded as warnings and never back-filled from Binance.']
        Path(args.md).write_text('\n'.join(lines) + '\n')
    print(json.dumps({'ok': out['ok'], 'totals': out['totals'],
                      'problems': len(out['problems']),
                      'warnings': len(out['warnings'])}, indent=2))
    return 0 if out['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
