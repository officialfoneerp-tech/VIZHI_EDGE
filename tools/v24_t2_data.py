#!/usr/bin/env python3
"""V24-T2 fresh-data loading, manifest/hash verification and data-quality gate.

Research-only. Reads ONLY the read-only fresh mount (`VIZHI_FRESH_DATA`,
default `/tmp/data/fresh`) and the committed manifest. Never writes outside
the task evidence directory; never fetches anything; never touches a strategy,
config, risk limit, paper book or service.

Frozen research code is imported read-only from `/home/ubuntu/edge-research-v4`
(C2/VOL rules) and the repository `tools/`.
"""
from __future__ import annotations

import hashlib
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
for _p in (str(ROOT), str(ROOT / 'tools'), '/home/ubuntu/edge-research-v4',
           '/home/ubuntu/edge-research-v4/tools'):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from tools import data_quality_gate as dq  # noqa: E402

HOUR_MS = 3_600_000
TF4_MS = 4 * HOUR_MS
FUNDING_MS = 8 * HOUR_MS
CUTOFF_UTC = '2026-12-15T00:00:00Z'
CUTOFF_MS = int(pd.Timestamp(CUTOFF_UTC).timestamp() * 1000)
TSTAR_UTC = '2025-12-15T00:00:00Z'
TSTAR_MS = int(pd.Timestamp(TSTAR_UTC).timestamp() * 1000)
PAIRS = [
    'AXS/USDT:USDT', 'CHZ/USDT:USDT', 'ENJ/USDT:USDT', '1INCH/USDT:USDT',
    'ANKR/USDT:USDT', 'ICP/USDT:USDT', 'APE/USDT:USDT', 'WOO/USDT:USDT',
]
CONTEXT_PAIR = 'BTC/USDT:USDT'
CONTEXT_TAG = 'CONTEXT_BTC_USDT-USDT'
SEED = 20261221


def tag(pair: str) -> str:
    return pair.replace('/', '_').replace(':', '-')


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def fresh_file(data_dir, name: str) -> Path:
    return Path(data_dir) / name


def load_pair_frames(data_dir, pair: str) -> dict:
    """Load one fresh pair's 1h/4h/funding files (read-only)."""
    t = tag(pair)
    k1 = pd.read_csv(fresh_file(data_dir, f'{t}_1h.csv.gz'))
    k4 = pd.read_csv(fresh_file(data_dir, f'{t}_4h.csv.gz'))
    f = pd.read_csv(fresh_file(data_dir, f'{t}_funding.csv')).sort_values('ts')
    k1 = k1.sort_values('ts').reset_index(drop=True)
    k4 = k4.sort_values('ts').reset_index(drop=True)
    f = f.reset_index(drop=True)
    return {'1h': k1, '4h': k4, 'funding': f}


def funding_rows(fdf: pd.DataFrame) -> list:
    """Ascending settled funding events as (ts_ms, rate) tuples."""
    return sorted((int(r.ts), float(r.rate)) for r in fdf.itertuples())


def validate_funding_fresh(fdf: pd.DataFrame, first_candle_ms: int,
                           last_candle_ms: int) -> dict:
    """Same gate as tools/v24_fetch_fresh_data.py::validate_funding."""
    out = {'rows': int(len(fdf)), 'errors': []}
    if fdf.empty:
        out['errors'].append('empty funding')
        out['ok'] = False
        return out
    ts = fdf['ts'].astype('int64').to_numpy()
    rates = fdf['rate'].astype(float).to_numpy()
    hour_idx = np.rint(ts / HOUR_MS).astype('int64')
    mis = int((np.abs(ts - hour_idx * HOUR_MS) > 60_000).sum())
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
    # dynamic 1h/4h/8h interval histogram (allowed; counted, never rescaled)
    # gaps bucket to the nearest hour inside the 60 s timestamp tolerance
    gaps = np.diff(np.sort(ts))
    gap_h = np.rint(gaps / HOUR_MS).astype('int64')
    aligned_gap = np.abs(gaps - gap_h * HOUR_MS) <= 60_000
    hist = {
        '1h': int(((gap_h == 1) & aligned_gap).sum()),
        '2h': int(((gap_h == 2) & aligned_gap).sum()),
        '4h': int(((gap_h == 4) & aligned_gap).sum()),
        '8h': int(((gap_h == 8) & aligned_gap).sum()),
        'other': int((~np.isin(gap_h, [1, 2, 4, 8]) | ~aligned_gap).sum()),
        'bucketing': 'nearest hour; 60 s timestamp tolerance, never rescaled',
    }
    out.update({
        'first_ms': int(ts.min()), 'last_ms': int(ts.max()),
        'first_iso': pd.Timestamp(int(ts.min()), unit='ms', tz='UTC').isoformat(),
        'last_iso': pd.Timestamp(int(ts.max()), unit='ms', tz='UTC').isoformat(),
        'misaligned': mis, 'missing_8h_grid': missing8,
        'nonfinite': nonfinite, 'duplicates': dupes,
        'interval_histogram': hist,
        'ok': not out['errors'],
    })
    return out


def _check_ohlcv(df: pd.DataFrame, interval_ms: int, expected_rows: int,
                 expected_first: int, expected_last: int) -> dict:
    v = dq.validate_ohlcv(df, interval_ms)
    checks = {
        'rows_match': int(v['rows']) == int(expected_rows),
        'first_match': int(df['ts'].iloc[0]) == int(expected_first),
        'last_match': int(df['ts'].iloc[-1]) == int(expected_last),
        'zero_duplicates': v['duplicates'] == 0,
        'zero_misaligned': v['misaligned'] == 0,
        'zero_missing': v['missing_bars'] == 0,
        'zero_ohlc': v['ohlc_violations'] == 0,
        'zero_nan': v['nan_rows'] == 0,
        'zero_nonpositive': v['nonpositive_prices'] == 0,
        'sorted': not v['unsorted'],
    }
    v['checks'] = checks
    v['ok_strict'] = bool(v.get('ok')) and all(checks.values())
    return v


def verify_manifest(manifest: dict, data_dir) -> dict:
    """Re-verify the committed manifest's own hash, pairs and file hashes."""
    errors = []
    rec_hash = manifest.get('manifest_sha256')
    body = {k: v for k, v in manifest.items() if k != 'manifest_sha256'}
    recomputed = hashlib.sha256(
        json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()
    if recomputed != rec_hash:
        errors.append('manifest_sha256 mismatch')
    if manifest.get('task_id') != 'T2':
        errors.append('task_id != T2')
    if manifest.get('cutoff_utc') != CUTOFF_UTC:
        errors.append('cutoff mismatch')
    if not manifest.get('ok'):
        errors.append('manifest ok != true')
    if manifest.get('failures'):
        errors.append('manifest has failures')
    mp = manifest.get('pairs') or {}
    if sorted(mp) != sorted(PAIRS):
        errors.append('manifest pair set mismatch')
    data_dir = Path(data_dir)
    file_checks = {}
    for pair in PAIRS:
        rec = mp.get(pair) or {}
        if not rec.get('ok'):
            errors.append(f'{pair}: manifest pair not ok')
        files = rec.get('files') or {}
        for kind, name in (('1h', f'{tag(pair)}_1h.csv.gz'),
                           ('4h', f'{tag(pair)}_4h.csv.gz'),
                           ('funding', f'{tag(pair)}_funding.csv')):
            meta = files.get(kind) or {}
            path = data_dir / name
            if not path.exists():
                errors.append(f'{pair}: missing {name}')
                file_checks[f'{pair}:{kind}'] = {'ok': False, 'reason': 'missing'}
                continue
            sha = sha256_file(path)
            nrows = int(sum(1 for _ in open(path, 'rb'))) if kind == 'funding' else None
            if kind == 'funding':
                nrows = int(len(pd.read_csv(path)))
            else:
                nrows = int(len(pd.read_csv(path)))
            ok = (sha == meta.get('sha256') and nrows == int(meta.get('rows', -1)))
            file_checks[f'{pair}:{kind}'] = {
                'ok': bool(ok), 'sha256': sha, 'rows': nrows,
                'sha256_match': sha == meta.get('sha256'),
                'rows_match': nrows == int(meta.get('rows', -1)),
            }
            if not ok:
                errors.append(f'{pair}: {kind} hash/rows mismatch')
    ctx = (manifest.get('context_only') or {}).get(CONTEXT_PAIR) or {}
    ctx_meta = ((ctx.get('files') or {}).get('4h') or {})
    ctx_path = data_dir / f'{CONTEXT_TAG}_4h.csv.gz'
    if not ctx_path.exists():
        errors.append('missing context BTC 4h file')
        file_checks['context:4h'] = {'ok': False, 'reason': 'missing'}
    else:
        sha = sha256_file(ctx_path)
        nrows = int(len(pd.read_csv(ctx_path)))
        ok = (ctx.get('ok') is True and sha == ctx_meta.get('sha256')
              and nrows == int(ctx_meta.get('rows', -1)))
        file_checks['context:4h'] = {
            'ok': bool(ok), 'sha256': sha, 'rows': nrows,
            'sha256_match': sha == ctx_meta.get('sha256'),
            'rows_match': nrows == int(ctx_meta.get('rows', -1)),
        }
        if not ok:
            errors.append('context BTC 4h hash/rows/ok mismatch')
    return {
        'manifest_sha256': rec_hash,
        'manifest_sha256_recomputed': recomputed,
        'manifest_sha256_ok': recomputed == rec_hash,
        'pairs_requested': len(mp),
        'pairs_ok': sum(1 for p, r in mp.items() if r.get('ok')),
        'file_checks': file_checks,
        'errors': errors,
        'ok': not errors,
    }


def data_quality_gate(manifest_path, data_dir) -> dict:
    """Full fail-closed data-quality gate on the fresh mount + manifest."""
    manifest_path = Path(manifest_path)
    manifest = json.loads(manifest_path.read_text())
    ver = verify_manifest(manifest, data_dir)
    errors = list(ver['errors'])
    per_pair = {}
    totals = {'rows_1h': 0, 'rows_4h': 0, 'funding_rows': 0,
              'pairs_ok': 0, 'pairs_requested': len(PAIRS)}
    for pair in PAIRS:
        rec = (manifest.get('pairs') or {}).get(pair) or {}
        files = rec.get('files') or {}
        try:
            frames = load_pair_frames(data_dir, pair)
        except Exception as exc:  # noqa: BLE001
            errors.append(f'{pair}: load failed {exc}')
            per_pair[pair] = {'ok': False, 'errors': [str(exc)]}
            continue
        k1, k4, fdf = frames['1h'], frames['4h'], frames['funding']
        m1 = files.get('1h') or {}
        m4 = files.get('4h') or {}
        mf = files.get('funding') or {}
        v1 = _check_ohlcv(k1, HOUR_MS, m1.get('rows', -1),
                          m1.get('first_ms', -1), m1.get('last_ms', -1))
        v4 = _check_ohlcv(k4, TF4_MS, m4.get('rows', -1),
                          m4.get('first_ms', -1), m4.get('last_ms', -1))
        vf = validate_funding_fresh(fdf, int(k1['ts'].iloc[0]),
                                    int(k1['ts'].iloc[-1]) + HOUR_MS)
        cutoff_ok = (int(k1['ts'].iloc[-1]) + HOUR_MS <= CUTOFF_MS
                     and int(k4['ts'].iloc[-1]) + TF4_MS <= CUTOFF_MS
                     and int(fdf['ts'].iloc[-1]) <= CUTOFF_MS)
        # recorded manifest validation must also be ok with zero defects
        rec_ok = (rec.get('ok') is True
                  and (rec.get('validation_1h') or {}).get('ok') is True
                  and (rec.get('validation_4h') or {}).get('ok') is True
                  and (rec.get('funding_validation') or {}).get('ok') is True)
        pair_ok = bool(v1['ok_strict'] and v4['ok_strict'] and vf['ok']
                       and cutoff_ok and rec_ok)
        if not pair_ok:
            errors.append(f'{pair}: data quality failed')
        per_pair[pair] = {
            'ok': pair_ok,
            'validation_1h': v1, 'validation_4h': v4,
            'funding_validation': vf,
            'cutoff_respected': bool(cutoff_ok),
            'manifest_record_ok': bool(rec_ok),
        }
        totals['rows_1h'] += int(len(k1))
        totals['rows_4h'] += int(len(k4))
        totals['funding_rows'] += int(len(fdf))
        if pair_ok:
            totals['pairs_ok'] += 1
    # context-only BTC 4h (fail closed)
    ctx_path = fresh_file(data_dir, f'{CONTEXT_TAG}_4h.csv.gz')
    ctx_meta = (((manifest.get('context_only') or {}).get(CONTEXT_PAIR)
                 or {}).get('files') or {}).get('4h') or {}
    ctx = pd.read_csv(ctx_path).sort_values('ts').reset_index(drop=True)
    vc = _check_ohlcv(ctx, TF4_MS, ctx_meta.get('rows', -1),
                      ctx_meta.get('first_ms', -1), ctx_meta.get('last_ms', -1))
    ctx_ok = bool(vc['ok_strict'] and int(ctx['ts'].iloc[-1]) + TF4_MS <= CUTOFF_MS)
    if not ctx_ok:
        errors.append('context BTC 4h data quality failed')
    totals['context_ok'] = 1 if ctx_ok else 0
    totals['context_requested'] = 1
    return {
        'ok': not errors,
        'errors': errors,
        'manifest_verification': ver,
        'pairs': per_pair,
        'context_only': {CONTEXT_PAIR: {'ok': ctx_ok, 'validation_4h': vc}},
        'totals': totals,
        'manifest_path': str(manifest_path),
        'data_dir': str(data_dir),
    }


def build_c2_state(raw_1h: pd.DataFrame, frows: list):
    """Replicate frozen `regime_framework._state` on the fresh 1h frame."""
    from tools.research_v4.crypto_trend import resample_4h, _atr
    from gold_oil_lab import indicators
    import ta
    df = resample_4h(raw_1h)
    d = indicators(df)
    d['ema20'] = d['c'].ewm(span=20, adjust=False).mean()
    d['rsi'] = ta.momentum.RSIIndicator(d['c'], window=14).rsi()
    d['adx'] = ta.trend.ADXIndicator(d['h'], d['l'], d['c'], window=14).adx()
    d['atr'] = _atr(d)
    d['vol_ratio'] = d['v'] / d['v'].rolling(20).mean()
    d['sma20'] = d['c'].rolling(20).mean()
    d['std20'] = d['c'].rolling(20).std()
    return raw_1h, d, frows


def build_vol_state(raw_1h: pd.DataFrame, frows: list):
    """Replicate frozen `v18_mechanisms.prepare` / `load_funding`."""
    import v18_mechanisms as vm
    d = vm.prepare(raw_1h.copy())
    ts = np.array([x[0] for x in frows], dtype='int64')
    rates = np.array([x[1] for x in frows], dtype=float)
    z = np.full(len(rates), np.nan)
    for k in range(90, len(rates)):
        recent = rates[k - 8:k + 1].mean()
        base = rates[k - 89:k + 1]
        sd = base.std()
        if sd > 0:
            z[k] = (recent - base.mean()) / sd
    funding = {'rows': frows, 'ts': ts, 'z': z}
    return d, funding


def build_btc_context(data_dir) -> dict:
    """Causal BTC 4h regime context frame (P23 definitions, reporting only)."""
    from tools.research_v4.crypto_trend import _atr
    from tools import p23_common as pc
    ctx = pd.read_csv(fresh_file(data_dir, f'{CONTEXT_TAG}_4h.csv.gz'))
    ctx = ctx.sort_values('ts').reset_index(drop=True)
    b4 = pd.DataFrame({'ts': ctx['ts'].astype('int64'),
                       'c': ctx['close'].astype(float),
                       'h': ctx['high'].astype(float),
                       'l': ctx['low'].astype(float)})
    c = b4['c']
    b4['ema50'] = c.ewm(span=50, adjust=False).mean()
    b4['ema200'] = c.ewm(span=200, adjust=False).mean()
    b4['atr'] = _atr(b4)
    b4['atr_pct'] = b4['atr'] / c
    b4['slope6'] = b4['ema50'] - b4['ema50'].shift(6)
    b4['trend'] = pc._trend_labels(c, b4['ema50'], b4['ema200'], b4['slope6'])
    rank = []
    av = b4['atr_pct'].to_numpy()
    for i in range(len(b4)):
        lo = max(0, i - 199)
        win = av[lo:i + 1]
        win = win[np.isfinite(win)]
        if len(win) >= 20 and np.isfinite(av[i]):
            rank.append(float((win <= av[i]).mean()))
        else:
            rank.append(np.nan)
    b4['vol_rank'] = rank
    b4['vol_bucket'] = ['unknown' if not np.isfinite(x) else
                        ('high' if x >= 0.70 else ('low' if x <= 0.30 else 'mid'))
                        for x in b4['vol_rank']]
    rev = []
    for i in range(len(b4)):
        if i < 30 or b4['trend'].iloc[i] == 'unknown' or b4['trend'].iloc[i - 30] == 'unknown':
            rev.append('unknown')
        elif b4['trend'].iloc[i] == b4['trend'].iloc[i - 30]:
            rev.append('stable')
        elif b4['trend'].iloc[i] == 'bull' and b4['trend'].iloc[i - 30] != 'bull':
            rev.append('reversal_up')
        elif b4['trend'].iloc[i] == 'bear' and b4['trend'].iloc[i - 30] != 'bear':
            rev.append('reversal_down')
        else:
            rev.append('other')
    b4['reversal'] = rev
    return b4[['ts', 'trend', 'vol_bucket', 'reversal', 'vol_rank']].copy()


def context_at_closed_bar(frame: pd.DataFrame, entry_ms: int) -> dict:
    """Latest 4h bar closed by entry_ms: bar ts + 4h <= entry_ms (P23)."""
    cutoff = int(entry_ms) - TF4_MS
    ts = frame['ts'].to_numpy()
    j = int(np.searchsorted(ts, cutoff, side='right')) - 1
    if j < 0:
        return {'ctx_bar_ts': None, 'btc_trend': None, 'btc_vol': None,
                'btc_reversal': None}
    row = frame.iloc[j]
    return {'ctx_bar_ts': int(row['ts']), 'btc_trend': row['trend'],
            'btc_vol': row['vol_bucket'], 'btc_reversal': row['reversal']}
