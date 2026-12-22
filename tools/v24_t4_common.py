#!/usr/bin/env python3
"""V24-T4 shared, research-only helpers.

Fixed pre-registered inputs/rules for the V24-T4 Adaptive volatility/regime
context trial.  No strategy, config, risk, paper state or service is modified.
Fresh public data is read only from VIZHI_FRESH_DATA (default /tmp/data/fresh)
and raw files are never written by this module.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / 'tools') not in sys.path:
    sys.path.insert(0, str(ROOT / 'tools'))

EVID = ROOT / 'research/external_tech/evidence/v24/T4'
MANIFEST_PATH = EVID / 'DATA_MANIFEST_T4.json'
FRESH_DEFAULT = '/tmp/data/fresh'
HOUR_MS = 3_600_000
TF4_MS = 14_400_000
SEED = 20261221
TRIAL_ID = 'V24-T4'
CUTOFF_UTC = '2026-12-15T00:00:00Z'
WINDOW_START_UTC = '2024-12-15T00:00:00Z'
WINDOW_END_UTC = '2026-12-15T00:00:00Z'
HALF_SPLIT_UTC = '2025-12-15T00:00:00Z'
FEE_PER_SIDE_BPS = 7.0

PAIRS = [
    'RSR/USDT:USDT', 'BEL/USDT:USDT', 'ZEN/USDT:USDT', 'SFP/USDT:USDT',
    'COTI/USDT:USDT', 'CHR/USDT:USDT', 'ALICE/USDT:USDT', 'GTC/USDT:USDT',
]
CONTEXT_PAIR = 'BTC/USDT:USDT'


def fresh_dir() -> Path:
    return Path(os.environ.get('VIZHI_FRESH_DATA', FRESH_DEFAULT))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def load_manifest(path: Path | None = None) -> dict:
    return json.loads(Path(path or MANIFEST_PATH).read_text())


def file_name_for_pair(pair: str, kind: str) -> str:
    tag = pair.replace('/', '_').replace(':', '-')
    if kind == '1h':
        return f'{tag}_1h.csv.gz'
    if kind == '4h':
        return f'{tag}_4h.csv.gz'
    if kind == 'funding':
        return f'{tag}_funding.csv'
    if kind == 'context_4h':
        return f'CONTEXT_{tag}_4h.csv.gz'
    raise ValueError(kind)


def verify_fresh_manifest(manifest: dict | None = None, data_dir: Path | None = None) -> dict:
    """Verify every committed manifest SHA-256 against the read-only mount."""
    manifest = manifest or load_manifest()
    data_dir = data_dir or fresh_dir()
    checks = []
    errors = []
    for pair in PAIRS:
        rec = (manifest.get('pairs') or {}).get(pair) or {}
        for kind in ('1h', '4h', 'funding'):
            meta = (rec.get('files') or {}).get(kind) or {}
            expected = meta.get('sha256')
            path = data_dir / file_name_for_pair(pair, kind)
            ok = path.exists()
            actual = sha256_file(path) if ok else None
            h_ok = bool(ok and expected and actual == expected)
            checks.append({
                'pair': pair, 'kind': kind, 'path': str(path),
                'expected_sha256': expected, 'actual_sha256': actual,
                'exists': ok, 'hash_ok': h_ok, 'rows_manifest': meta.get('rows'),
            })
            if not h_ok:
                errors.append(f'{pair}/{kind}: file missing or sha256 mismatch')
    ctx = (manifest.get('context_only') or {}).get(CONTEXT_PAIR) or {}
    meta = (ctx.get('files') or {}).get('4h') or {}
    expected = meta.get('sha256')
    path = data_dir / file_name_for_pair(CONTEXT_PAIR, 'context_4h')
    ok = path.exists()
    actual = sha256_file(path) if ok else None
    h_ok = bool(ok and expected and actual == expected)
    checks.append({
        'pair': CONTEXT_PAIR, 'kind': 'context_4h', 'path': str(path),
        'expected_sha256': expected, 'actual_sha256': actual,
        'exists': ok, 'hash_ok': h_ok, 'rows_manifest': meta.get('rows'),
    })
    if not h_ok:
        errors.append(f'{CONTEXT_PAIR}/context_4h: file missing or sha256 mismatch')
    return {
        'manifest_path': str(MANIFEST_PATH),
        'manifest_sha256': sha256_file(MANIFEST_PATH),
        'data_dir': str(data_dir),
        'checks': checks,
        'errors': errors,
        'ok': len(errors) == 0,
    }


def _read_kline_csv(path: Path, interval_ms: int) -> pd.DataFrame:
    d = pd.read_csv(path)
    cols = ['ts', 'open', 'high', 'low', 'close', 'volume']
    d = d[cols].copy()
    for c in cols:
        d[c] = pd.to_numeric(d[c], errors='coerce')
    d = d.sort_values('ts').reset_index(drop=True)
    return d


def load_klines(pair: str, kind: str = '1h', data_dir: Path | None = None) -> pd.DataFrame:
    data_dir = data_dir or fresh_dir()
    if pair == CONTEXT_PAIR and kind == '4h':
        path = data_dir / file_name_for_pair(pair, 'context_4h')
    else:
        path = data_dir / file_name_for_pair(pair, kind)
    interval = TF4_MS if kind == '4h' else HOUR_MS
    d = _read_kline_csv(path, interval)
    # Apply the pre-registered cutoff: a bar stamped ts closes at ts+interval
    # and no bar closing after CUTOFF_UTC is read.
    cutoff_ms = int(pd.Timestamp(CUTOFF_UTC).timestamp() * 1000)
    d = d[d['ts'] + interval <= cutoff_ms].reset_index(drop=True)
    return d


def load_funding(pair: str, data_dir: Path | None = None) -> tuple[pd.DataFrame, list[tuple[int, float]]]:
    data_dir = data_dir or fresh_dir()
    path = data_dir / file_name_for_pair(pair, 'funding')
    f = pd.read_csv(path)
    f = f[['ts', 'rate']].copy()
    f['ts'] = pd.to_numeric(f['ts'], errors='coerce').astype('int64')
    f['rate'] = pd.to_numeric(f['rate'], errors='coerce')
    cutoff_ms = int(pd.Timestamp(CUTOFF_UTC).timestamp() * 1000)
    f = f[f['ts'] <= cutoff_ms].sort_values('ts').reset_index(drop=True)
    rows = [(int(t), float(r)) for t, r in zip(f['ts'], f['rate'])]
    return f, rows


def resample_4h(raw: pd.DataFrame) -> pd.DataFrame:
    """Same complete-4-bar resample as the frozen V4 helper."""
    d = raw.copy()
    d['dt'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
    d = d.set_index('dt')
    o = pd.DataFrame({
        'open': d['open'].resample('4h').first(),
        'high': d['high'].resample('4h').max(),
        'low': d['low'].resample('4h').min(),
        'close': d['close'].resample('4h').last(),
        'volume': d['volume'].resample('4h').sum(),
        'n': d['close'].resample('4h').count(),
    }).dropna()
    o = o[o['n'] == 4].drop(columns=['n']).reset_index()
    o['ts'] = o['dt'].astype('int64') // 10 ** 6
    return o[['ts', 'open', 'high', 'low', 'close', 'volume']]


def htf_frame_raw(raw1h: pd.DataFrame, timeframe: str = '4h') -> pd.DataFrame:
    """Frozen strategy_replay.htf_frame semantics: resample then drop last row."""
    d = raw1h.copy()
    d['dt'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
    d = d.set_index('dt')
    o = pd.DataFrame({
        'open': d['open'].resample(timeframe).first(),
        'high': d['high'].resample(timeframe).max(),
        'low': d['low'].resample(timeframe).min(),
        'close': d['close'].resample(timeframe).last(),
        'volume': d['volume'].resample(timeframe).sum(),
    }).dropna()
    return o.iloc[:-1].reset_index()



def vol_rank_label(window_values, current) -> tuple[float | None, str]:
    """Pre-registered P23 ties-included rank label with a 200-bar floor.

    Requires the full trailing 200 finite closed-4h ATR/close values
    including the current one.  Returns (rank_or_None, label).
    """
    arr = np.asarray(window_values, dtype=float)
    try:
        cur = float(current)
    except (TypeError, ValueError):
        return None, 'undefined'
    if arr.size < 200 or not np.isfinite(cur) or not np.all(np.isfinite(arr[-200:])):
        return None, 'undefined'
    win = arr[-200:]
    rank = float((win <= cur).mean())
    if not np.isfinite(rank):
        return None, 'undefined'
    return rank, ('high' if rank >= 0.70 else ('low' if rank <= 0.30 else 'mid'))


def btc_context(data_dir: Path | None = None) -> dict:
    """Causal BTC 4h volatility/trend/reversal context + hourly leader frame.

    btc_vol definition (pre-registered, P23 definition with 200-bar floor):
    ATR14/close on closed BTC 4h bars, ties-included rank over the trailing
    200 closed 4h bars including the current one; high >= 0.70, low <= 0.30,
    otherwise mid; undefined when fewer than 200 finite bars exist.
    """
    import ta
    b4 = load_klines(CONTEXT_PAIR, '4h', data_dir)
    c = b4['close'].astype(float)
    h = b4['high'].astype(float)
    l = b4['low'].astype(float)
    atr = ta.volatility.average_true_range(h, l, c, window=14)
    atr_pct = atr / c
    ema50 = c.ewm(span=50, adjust=False).mean()
    ema200 = c.ewm(span=200, adjust=False).mean()
    slope6 = ema50 - ema50.shift(6)

    def trend_label(cc, e50, e200, sl):
        if pd.isna(e50) or pd.isna(e200) or pd.isna(sl):
            return 'unknown'
        if cc > e50 > e200 and sl > 0:
            return 'bull'
        if cc < e50 < e200 and sl < 0:
            return 'bear'
        return 'range'

    trend = [trend_label(float(c.iloc[i]), float(ema50.iloc[i]),
                         float(ema200.iloc[i]), float(slope6.iloc[i]))
             for i in range(len(b4))]
    av = atr_pct.to_numpy(dtype=float)
    ranks = np.full(len(b4), np.nan)
    labels = []
    for i in range(len(b4)):
        r, lab = vol_rank_label(av[max(0, i - 199):i + 1], av[i])
        if r is not None:
            ranks[i] = r
        labels.append(lab)
    reversal = []
    for i in range(len(b4)):
        if i < 30 or trend[i] == 'unknown' or trend[i - 30] == 'unknown':
            reversal.append('unknown')
        elif trend[i] == trend[i - 30]:
            reversal.append('stable')
        elif trend[i] == 'bull' and trend[i - 30] != 'bull':
            reversal.append('reversal_up')
        elif trend[i] == 'bear' and trend[i - 30] != 'bear':
            reversal.append('reversal_down')
        else:
            reversal.append('other')
    out = pd.DataFrame({
        'ts': b4['ts'].astype('int64'),
        'close': c,
        'high': h,
        'low': l,
        'open': b4['open'].astype(float),
        'volume': b4['volume'].astype(float),
        'atr': atr.astype(float),
        'atr_pct': atr_pct.astype(float),
        'vol_rank': ranks,
        'btc_vol': labels,
        'btc_trend': trend,
        'btc_reversal': reversal,
    })
    # Hourly expansion of the authorized BTC 4h context, used ONLY as the
    # frozen market-filter leader input.  The hourly close is strictly causal
    # (previous closed 4h close until the bucket's last hour, which receives
    # this bucket's close exactly at its close time).  Aggregating the four
    # synthetic hours back to 4h reproduces the actual 4h OHLC exactly, so
    # the frozen htf ADX reads the real 4h candle.
    rows = []
    prev_close = None
    for j, bar in b4.iterrows():
        o, hi, lo, cl = float(bar['open']), float(bar['high']), float(bar['low']), float(bar['close'])
        base = int(bar['ts'])
        pc = float(prev_close) if prev_close is not None else o
        for h_i in range(4):
            ts_h = base + h_i * HOUR_MS
            close_h = cl if h_i == 3 else pc
            open_h = o if h_i == 0 else pc
            rows.append({
                'ts': ts_h,
                'open': open_h,
                'high': hi,
                'low': lo,
                'close': close_h,
                'volume': float(bar['volume']) / 4.0,
            })
        prev_close = cl
    leader_raw1h = pd.DataFrame(rows)
    leader_raw1h = leader_raw1h[leader_raw1h['ts'] + HOUR_MS <= int(pd.Timestamp(CUTOFF_UTC).timestamp() * 1000)]
    leader_raw1h = leader_raw1h.reset_index(drop=True)
    return {'btc4h': out, 'leader_raw1h': leader_raw1h}


def volatility_label_at(ctx: pd.DataFrame, decision_ms: int) -> dict:
    """Last BTC 4h bar closed by decision_ms (ts+4h <= decision_ms)."""
    ts = ctx['ts'].to_numpy(dtype='int64')
    idx = int(np.searchsorted(ts + TF4_MS, int(decision_ms), side='right')) - 1
    if idx < 0:
        return {'label': 'undefined', 'rank': None, 'bar_ts': None,
                'btc_trend': None, 'btc_reversal': None}
    row = ctx.iloc[idx]
    rank = None if not np.isfinite(row['vol_rank']) else float(row['vol_rank'])
    return {
        'label': str(row['btc_vol']),
        'rank': rank,
        'bar_ts': int(row['ts']),
        'btc_trend': str(row['btc_trend']),
        'btc_reversal': str(row['btc_reversal']),
    }


def context_at_4h(frame: pd.DataFrame, decision_ms: int, kind: str) -> str | None:
    ts = frame['ts'].to_numpy(dtype='int64')
    idx = int(np.searchsorted(ts + TF4_MS, int(decision_ms), side='right')) - 1
    if idx < 0:
        return None
    return str(frame[kind].iloc[idx])


def pair_trend_frame(raw1h: pd.DataFrame) -> pd.DataFrame:
    d4 = resample_4h(raw1h)
    c = d4['close'].astype(float)
    e50 = c.ewm(span=50, adjust=False).mean()
    e200 = c.ewm(span=200, adjust=False).mean()
    sl = e50 - e50.shift(6)
    labels = []
    for i in range(len(d4)):
        cc, a50, a200, s0 = float(c.iloc[i]), float(e50.iloc[i]), float(e200.iloc[i]), float(sl.iloc[i])
        if pd.isna(a50) or pd.isna(a200) or pd.isna(s0):
            labels.append('unknown')
        elif cc > a50 > a200 and s0 > 0:
            labels.append('bull')
        elif cc < a50 < a200 and s0 < 0:
            labels.append('bear')
        else:
            labels.append('range')
    return pd.DataFrame({'ts': d4['ts'].astype('int64'), 'pair_trend': labels})


def funding_rows_in_hold(funding_rows: list[tuple[int, float]], entry_ms: int, exit_ms: int) -> tuple[float, list[int]]:
    total = 0.0
    used = []
    for ts, rate in funding_rows:
        if entry_ms < ts <= exit_ms:
            total += float(rate)
            used.append(ts)
    return total, used


def funding_hold_complete(funding_df: pd.DataFrame, entry_ms: int, exit_ms: int) -> dict:
    """Fail-closed coverage check for one hold window.

    Requires: funding series starts <= entry and ends >= exit; every 8h UTC
    grid boundary strictly in (entry, exit] has a settled row within 60s;
    and no gap between consecutive settled rows inside the hold exceeds 8h.
    """
    ts = funding_df['ts'].to_numpy(dtype='int64')
    if not len(ts) or int(ts[0]) > int(entry_ms) or int(ts[-1]) < int(exit_ms):
        return {'complete': False, 'reason': 'series_does_not_cover_hold',
                'missing_8h': None, 'max_gap_ms': None}
    # 8h grid boundaries strictly after entry through exit, allowing jitter.
    first8 = int(math.floor(entry_ms / (8 * HOUR_MS)) + 1) * 8 * HOUR_MS
    expected = list(range(first8, int(exit_ms) + 1, 8 * HOUR_MS))
    missing = []
    for g in expected:
        j = int(np.searchsorted(ts, g - 60_000, side='left'))
        found = False
        while j < len(ts) and ts[j] <= g + 60_000:
            if abs(int(ts[j]) - g) <= 60_000:
                found = True
                break
            j += 1
        if not found:
            missing.append(int(g))
    sub = ts[(ts > entry_ms) & (ts <= exit_ms)]
    include = np.concatenate([[entry_ms], sub, [exit_ms]]) if len(sub) else np.array([entry_ms, exit_ms])
    max_gap = int(np.max(np.diff(include))) if len(include) > 1 else 0
    # A dynamic 1h/4h/8h venue never has a gap above 8h inside valid coverage.
    if len(sub) >= 2:
        max_inner = int(np.max(np.diff(sub)))
    else:
        max_inner = 0
    ok = (not missing) and max_inner <= 8 * HOUR_MS + 60_000
    return {
        'complete': bool(ok),
        'reason': None if ok else (
            'missing_8h_settlement' if missing else 'gap_exceeds_8h'),
        'missing_8h': len(missing),
        'max_gap_ms': max_inner,
        'max_boundary_gap_ms': max_gap,
    }


def symbol_supported_offline(pair: str, manifest: dict | None = None) -> bool:
    """Offline venue-symbol validation from the validated manifest."""
    manifest = manifest or load_manifest()
    rec = (manifest.get('pairs') or {}).get(pair) or {}
    return bool(rec.get('symbol') and rec.get('ok'))


def stats_summary(rs, dates=None, sides=None) -> dict:
    r = np.asarray([x for x in rs if x is not None and np.isfinite(x)], dtype=float)
    if not len(r):
        return {'n': 0}
    wins = float(r[r > 0].sum())
    losses = float(-r[r < 0].sum())
    eq = np.cumsum(r)
    peak = np.maximum.accumulate(np.concatenate([[0.0], eq]))[1:]
    out = {
        'n': int(len(r)),
        'wins': int((r > 0).sum()),
        'losses': int((r < 0).sum()),
        'win_pct': round(float((r > 0).mean() * 100.0), 4),
        'expectancy_r': round(float(r.mean()), 6),
        'total_r': round(float(r.sum()), 6),
        'profit_factor': round(wins / losses, 6) if losses > 0 else None,
        'max_drawdown_r': round(float(np.max(peak - eq)), 6),
        'total_gross_r': round(float(r.sum()), 6),
        'median_r': round(float(np.median(r)), 6),
        'best_r': round(float(r.max()), 6),
        'worst_r': round(float(r.min()), 6),
        'std_r': round(float(r.std(ddof=1)), 6) if len(r) > 1 else None,
    }
    if dates is not None and len(dates) == len(r):
        by_year = {}
        for d, x in zip(dates, r):
            ts = pd.Timestamp(d)
            ts = ts.tz_localize('UTC') if ts.tzinfo is None else ts.tz_convert('UTC')
            y = str(ts.year)
            slot = by_year.setdefault(y, {'n': 0, 'total_r': 0.0, 'wins': 0})
            slot['n'] += 1
            slot['total_r'] = round(slot['total_r'] + float(x), 6)
            slot['wins'] += int(x > 0)
        for slot in by_year.values():
            slot['expectancy_r'] = round(slot['total_r'] / slot['n'], 6)
        out['by_year'] = by_year
    if sides is not None and len(sides) == len(r):
        split = {}
        for s, x in zip(sides, r):
            key = str(s).upper()
            slot = split.setdefault(key, {'n': 0, 'total_r': 0.0, 'wins': 0})
            slot['n'] += 1
            slot['total_r'] = round(slot['total_r'] + float(x), 6)
            slot['wins'] += int(x > 0)
        for slot in split.values():
            slot['expectancy_r'] = round(slot['total_r'] / slot['n'], 6)
            slot['win_pct'] = round(100.0 * slot['wins'] / slot['n'], 4)
            slot['profit_factor'] = None
        out['by_side'] = split
    return out


def group_stats(rows: list[dict], key_fn, r_key: str = 'r') -> dict:
    groups = {}
    for row in rows:
        key = key_fn(row)
        groups.setdefault(str(key), []).append(float(row[r_key]))
    out = {}
    for key, vals in sorted(groups.items()):
        s = stats_summary(vals)
        out[key] = s
    return out
