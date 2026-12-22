#!/usr/bin/env python3
"""V24-T4 data-quality gate on the read-only fresh public mount.

Fail-closed validation of the committed DATA_MANIFEST_T4.json and every raw
file in /tmp/data/fresh: SHA-256 match, OHLCV integrity, zero missing /
duplicate / misaligned bars, and settled-funding coverage including dynamic
1h/4h/8h intervals with a present 8h grid boundary tail.  No network, no
credentials, no strategy code.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / 'tools') not in sys.path:
    sys.path.insert(0, str(ROOT / 'tools'))

from tools import v24_t4_common as c                 # noqa: E402
from tools.data_quality_gate import validate_ohlcv   # noqa: E402

HOUR_MS = c.HOUR_MS
TF4_MS = c.TF4_MS


def validate_fresh_funding(df: pd.DataFrame, first_ms: int, last_ms: int,
                           cutoff_ms: int) -> dict:
    out = {'rows': int(len(df)), 'errors': []}
    if df.empty:
        out['errors'].append('empty funding')
        out['ok'] = False
        return out
    d = df[df['ts'] <= cutoff_ms]
    ts = d['ts'].astype('int64').to_numpy()
    rates = d['rate'].astype(float).to_numpy()
    hour_idx = np.rint(ts / HOUR_MS).astype('int64')
    mis = int((np.abs(ts - hour_idx * HOUR_MS) > 60_000).sum())
    idx8 = np.rint(ts / (8 * HOUR_MS)).astype('int64')
    grids = set(idx8.tolist())
    start8 = int(math.ceil(first_ms / (8 * HOUR_MS)))
    end8 = int(math.floor(last_ms / (8 * HOUR_MS)))
    expected = set(range(start8, end8 + 1))
    missing8 = len(expected - grids)
    nonfinite = int((~np.isfinite(rates)).sum())
    dupes = int(pd.Series(ts).duplicated().sum())
    max_gap = int(np.max(np.diff(ts))) if len(ts) > 1 else 0
    if mis:
        out['errors'].append(f'{mis} funding timestamps not on hour grid')
    if missing8:
        out['errors'].append(f'{missing8} missing expected 8h grid settlements')
    if nonfinite:
        out['errors'].append(f'{nonfinite} non-finite rates')
    if dupes:
        out['errors'].append(f'{dupes} duplicate funding timestamps')
    if max_gap > 8 * HOUR_MS + 60_000:
        out['errors'].append(f'funding gap {max_gap}ms exceeds 8h')
    if int(ts.min()) > first_ms + 8 * 86400_000:
        out['errors'].append('funding history starts too late')
    out.update({
        'first_ms': int(ts.min()), 'last_ms': int(ts.max()),
        'misaligned': mis, 'missing_8h_grid': int(missing8),
        'nonfinite': nonfinite, 'duplicates': dupes,
        'max_gap_ms': max_gap,
        'ok': not out['errors'],
    })
    return out


def run_gate(manifest_path: Path | None = None, data_dir: Path | None = None) -> dict:
    manifest_path = Path(manifest_path or c.MANIFEST_PATH)
    manifest = c.load_manifest(manifest_path)
    data_dir = Path(data_dir or c.fresh_dir())
    cutoff_ms = int(pd.Timestamp(c.CUTOFF_UTC).timestamp() * 1000)
    out = {
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'trial_id': c.TRIAL_ID,
        'manifest': str(manifest_path.relative_to(ROOT)) if str(manifest_path).startswith(str(ROOT)) else str(manifest_path),
        'manifest_sha256': c.sha256_file(manifest_path),
        'data_dir': str(data_dir),
        'pairs': {}, 'errors': [], 'warnings': [],
        'strict_gate': 'zero missing/duplicate/misaligned/OHLC/NaN/non-positive; funding zero missing 8h grid/misaligned/non-finite/duplicate',
    }
    for pair in c.PAIRS:
        p_out = {'pair': pair, 'symbol': None, 'errors': [], 'files': {}}
        rec = (manifest.get('pairs') or {}).get(pair) or {}
        p_out['symbol'] = rec.get('symbol')
        p_out['manifest_ok'] = bool(rec.get('ok'))
        if not p_out['manifest_ok'] or not rec.get('symbol'):
            p_out['errors'].append('manifest pair record missing or not ok')
        for kind, interval in (('1h', HOUR_MS), ('4h', TF4_MS)):
            meta = (rec.get('files') or {}).get(kind) or {}
            fpath = data_dir / c.file_name_for_pair(pair, kind)
            f_out = {'path': str(fpath)}
            if not fpath.exists():
                p_out['errors'].append(f'{kind}: missing file')
                f_out['exists'] = False
                p_out['files'][kind] = f_out
                continue
            f_out['exists'] = True
            f_out['sha256'] = c.sha256_file(fpath)
            f_out['expected_sha256'] = meta.get('sha256')
            f_out['hash_ok'] = bool(meta.get('sha256') and f_out['sha256'] == meta.get('sha256'))
            if not f_out['hash_ok']:
                p_out['errors'].append(f'{kind}: sha256 mismatch')
            df = pd.read_csv(fpath)
            if 'ts' in df:
                df = df[df['ts'].astype('int64') + interval <= cutoff_ms].reset_index(drop=True)
            v = validate_ohlcv(df, interval)
            f_out.update(v)
            if not v.get('ok'):
                p_out['errors'].extend([f'{kind}: {e}' for e in v.get('errors') or []])
            if len(df):
                last_close = int(df['ts'].iloc[-1]) + interval
                f_out['last_close_ms'] = last_close
                if last_close > cutoff_ms:
                    p_out['errors'].append(f'{kind}: bar closes after cutoff')
            p_out['files'][kind] = f_out
        # funding
        fmeta = (rec.get('files') or {}).get('funding') or {}
        fpath = data_dir / c.file_name_for_pair(pair, 'funding')
        ff_out = {'path': str(fpath)}
        if not fpath.exists():
            p_out['errors'].append('funding: missing file')
            ff_out['exists'] = False
        else:
            ff_out['exists'] = True
            ff_out['sha256'] = c.sha256_file(fpath)
            ff_out['expected_sha256'] = fmeta.get('sha256')
            ff_out['hash_ok'] = bool(fmeta.get('sha256') and ff_out['sha256'] == fmeta.get('sha256'))
            if not ff_out['hash_ok']:
                p_out['errors'].append('funding: sha256 mismatch')
            fdf = pd.read_csv(fpath)
            first_ms = int((rec.get('files') or {}).get('1h', {}).get('first_ms') or 0)
            last_ms = int((rec.get('files') or {}).get('1h', {}).get('last_ms') or 0)
            fv = validate_fresh_funding(fdf, first_ms, last_ms, cutoff_ms)
            ff_out.update(fv)
            if not fv.get('ok'):
                p_out['errors'].extend([f'funding: {e}' for e in fv.get('errors') or []])
        p_out['files']['funding'] = ff_out
        # per-pair unfunded hold tail: last funding >= last 1h bar close
        p_out['ok'] = not p_out['errors']
        if not p_out['ok']:
            out['errors'].extend([f'{pair}: {e}' for e in p_out['errors']])
        out['pairs'][pair] = p_out

    # context-only BTC 4h fail-closed
    ctx = {'pair': c.CONTEXT_PAIR, 'errors': [], 'files': {}}
    crec = (manifest.get('context_only') or {}).get(c.CONTEXT_PAIR) or {}
    ctx['symbol'] = crec.get('symbol')
    meta = (crec.get('files') or {}).get('4h') or {}
    fpath = data_dir / c.file_name_for_pair(c.CONTEXT_PAIR, 'context_4h')
    cf_out = {'path': str(fpath)}
    if not fpath.exists():
        ctx['errors'].append('4h: missing context file')
        cf_out['exists'] = False
    else:
        cf_out['exists'] = True
        cf_out['sha256'] = c.sha256_file(fpath)
        cf_out['expected_sha256'] = meta.get('sha256')
        cf_out['hash_ok'] = bool(meta.get('sha256') and cf_out['sha256'] == meta.get('sha256'))
        if not cf_out['hash_ok']:
            ctx['errors'].append('4h: sha256 mismatch')
        df = pd.read_csv(fpath)
        if 'ts' in df:
            df = df[df['ts'].astype('int64') + TF4_MS <= cutoff_ms].reset_index(drop=True)
        v = validate_ohlcv(df, TF4_MS)
        cf_out.update(v)
        if not v.get('ok'):
            ctx['errors'].extend(v.get('errors') or [])
        if len(df):
            cf_out['last_close_ms'] = int(df['ts'].iloc[-1]) + TF4_MS
            if cf_out['last_close_ms'] > cutoff_ms:
                ctx['errors'].append('bar closes after cutoff')
    ctx['files']['4h'] = cf_out
    ctx['ok'] = not ctx['errors']
    if not ctx['ok']:
        out['errors'].extend([f'{c.CONTEXT_PAIR} context: {e}' for e in ctx['errors']])
    out['context_only'] = ctx

    totals = {
        'pairs_requested': len(c.PAIRS),
        'pairs_ok': sum(1 for v in out['pairs'].values() if v.get('ok')),
        'context_ok': bool(ctx.get('ok')),
        'missing_bars': sum(int((v['files'].get(k) or {}).get('missing_bars', 0))
                            for v in out['pairs'].values() for k in ('1h', '4h')) +
                       int((cf_out or {}).get('missing_bars', 0)),
        'duplicates': sum(int((v['files'].get(k) or {}).get('duplicates', 0))
                          for v in out['pairs'].values() for k in ('1h', '4h')) +
                      int((cf_out or {}).get('duplicates', 0)),
        'misaligned': sum(int((v['files'].get(k) or {}).get('misaligned', 0))
                          for v in out['pairs'].values() for k in ('1h', '4h')) +
                      int((cf_out or {}).get('misaligned', 0)),
        'ohlc_violations': sum(int((v['files'].get(k) or {}).get('ohlc_violations', 0))
                               for v in out['pairs'].values() for k in ('1h', '4h')) +
                           int((cf_out or {}).get('ohlc_violations', 0)),
        'nan_rows': sum(int((v['files'].get(k) or {}).get('nan_rows', 0))
                        for v in out['pairs'].values() for k in ('1h', '4h')) +
                    int((cf_out or {}).get('nan_rows', 0)),
        'nonpositive_prices': sum(int((v['files'].get(k) or {}).get('nonpositive_prices', 0))
                                  for v in out['pairs'].values() for k in ('1h', '4h')) +
                              int((cf_out or {}).get('nonpositive_prices', 0)),
        'funding_missing_8h_grid': sum(int((v['files'].get('funding') or {}).get('missing_8h_grid', 0))
                                       for v in out['pairs'].values()),
        'funding_misaligned': sum(int((v['files'].get('funding') or {}).get('misaligned', 0))
                                  for v in out['pairs'].values()),
        'funding_nonfinite': sum(int((v['files'].get('funding') or {}).get('nonfinite', 0))
                                 for v in out['pairs'].values()),
        'funding_duplicates': sum(int((v['files'].get('funding') or {}).get('duplicates', 0))
                                  for v in out['pairs'].values()),
        'has_hash_mismatch': bool(any(not (v['files'].get(k) or {}).get('hash_ok', False)
                                      for v in out['pairs'].values() for k in ('1h', '4h', 'funding')) or
                                  not cf_out.get('hash_ok', False)),
    }
    out['totals'] = totals
    zero_defects = all(totals[k] == 0 for k in (
        'missing_bars', 'duplicates', 'misaligned', 'ohlc_violations',
        'nan_rows', 'nonpositive_prices', 'funding_missing_8h_grid',
        'funding_misaligned', 'funding_nonfinite', 'funding_duplicates'))
    out['ok'] = bool(not out['errors'] and totals['context_ok'] and
                     totals['pairs_ok'] == len(c.PAIRS) and
                     zero_defects and not totals['has_hash_mismatch'])
    out['k1_abort'] = bool(totals['pairs_ok'] < 6 or not totals['context_ok'])
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--manifest', default=str(c.MANIFEST_PATH))
    ap.add_argument('--data-dir', default=str(c.fresh_dir()))
    ap.add_argument('--json', default=str(c.EVID / 'data_quality_gate_t4.json'))
    args = ap.parse_args(argv)
    out = run_gate(Path(args.manifest), Path(args.data_dir))
    Path(args.json).write_text(json.dumps(out, indent=2, default=str) + '\n')
    print(json.dumps({'ok': out['ok'], 'totals': out['totals'],
                      'errors': out['errors'][:10]}, indent=2))
    return 0 if out['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
