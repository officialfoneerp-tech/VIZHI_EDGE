#!/usr/bin/env python3
"""V24-T1 shared, read-only helpers: fresh data validation, causal BTC/pair
regime context and trade statistics.

Research-only.  No strategy, config, risk, paper state or service is touched.
The fresh public data is read from ``VIZHI_FRESH_DATA`` (default
``/tmp/data/fresh``) and the validated manifest committed on the task branch
is verified by SHA-256 before any computation.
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
for _p in (str(ROOT), str(ROOT / 'tools'), '/home/ubuntu/edge-research-v4',
           '/home/ubuntu/edge-research-v4/tools'):
    if _p not in sys.path:
        sys.path.insert(0, _p)

FRESH = Path(os.environ.get('VIZHI_FRESH_DATA', '/tmp/data/fresh'))
EVID = ROOT / 'research/external_tech/evidence/v24/T1'
MANIFEST_PATH = EVID / 'DATA_MANIFEST_T1.json'
PREREG_PATH = EVID / 'T1_PREREGISTRATION.md'
PREREG_COMMIT_PATH = EVID / 'PREREGISTRATION_COMMIT.json'

PAIRS = [
    'NEO/USDT:USDT', 'DASH/USDT:USDT', 'ZRX/USDT:USDT', 'BAT/USDT:USDT',
    'ONT/USDT:USDT', 'QTUM/USDT:USDT', 'KAVA/USDT:USDT', 'SUSHI/USDT:USDT',
]
CONTEXT_PAIR = 'BTC/USDT:USDT'

HOUR_MS = 3_600_000
TF4_MS = 14_400_000
FUNDING_MS = 8 * HOUR_MS
CUTOFF_UTC = '2026-12-15T00:00:00Z'
CUTOFF_MS = int(pd.Timestamp(CUTOFF_UTC).timestamp() * 1000)
SPLIT_UTC = '2023-06-15T00:00:00Z'
SPLIT_MS = int(pd.Timestamp(SPLIT_UTC).timestamp() * 1000)

FEE_BPS = 7.0
FEE = FEE_BPS / 10000.0
THRESHOLD = 0.00005
SEED = 20261221
BOOT_RUNS = 2000
DD_LIMIT = 0.15
RISK_FRAC = 0.005

MIN_N = 40
MIN_PF = 1.10
MIN_PF_2X = 1.05
MIN_YEAR_SHARE = 0.60
MIN_YEAR_BUCKETS = 2
LEDGER_ENTRIES_BEFORE = 103
LEDGER_TRIALS_AFTER = 105  # 103 recorded ledger rows + 2 new fixed arms
FDR_Q = 0.10


def sha256_file(path: Path | str) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def tag(pair: str) -> str:
    return pair.replace('/', '_').replace(':', '-')


def fresh_path(pair: str, kind: str) -> Path:
    if pair == CONTEXT_PAIR and kind == '4h':
        return FRESH / 'CONTEXT_BTC_USDT-USDT_4h.csv.gz'
    suffix = {'1h': '_1h.csv.gz', '4h': '_4h.csv.gz',
              'funding': '_funding.csv'}[kind]
    return FRESH / f'{tag(pair)}{suffix}'


def verify_manifest_and_prereg() -> dict:
    """Fail closed unless the committed pre-reg and fresh manifest match."""
    prereg_sha = sha256_file(PREREG_PATH)
    commit = json.loads(PREREG_COMMIT_PATH.read_text())
    if commit.get('pre_registration_sha256') != prereg_sha:
        raise RuntimeError('pre-registration SHA-256 does not match '
                           'PREREGISTRATION_COMMIT.json (hard abort)')
    manifest = json.loads(MANIFEST_PATH.read_text())
    manifest_sha = manifest.get('manifest_sha256')
    doc = dict(manifest)
    doc.pop('manifest_sha256', None)
    recomputed = hashlib.sha256(
        json.dumps(doc, sort_keys=True, default=str).encode()).hexdigest()
    if manifest_sha != recomputed:
        raise RuntimeError('DATA_MANIFEST_T1.json internal SHA-256 mismatch')
    if not manifest.get('ok') or manifest.get('failures'):
        raise RuntimeError('fresh data manifest is not ok / has failures')
    if set(manifest.get('pairs', {})) != set(PAIRS):
        raise RuntimeError('fresh manifest pair set differs from T1 spec')
    if CONTEXT_PAIR not in manifest.get('context_only', {}):
        raise RuntimeError('fresh manifest missing context-only BTC series')
    # verify every file hash and row count against the mounted fresh data
    for pair in PAIRS:
        rec = manifest['pairs'][pair]
        if not rec.get('ok'):
            raise RuntimeError(f'manifest pair not ok: {pair}')
        for kind in ('1h', '4h', 'funding'):
            meta = rec['files'][kind]
            path = fresh_path(pair, kind)
            if not path.exists():
                raise RuntimeError(f'missing fresh file {path}')
            actual = sha256_file(path)
            if actual != meta['sha256']:
                raise RuntimeError(f'SHA-256 mismatch {pair} {kind}: '
                                   f'{actual} != {meta["sha256"]}')
    ctx = manifest['context_only'][CONTEXT_PAIR]
    if not ctx.get('ok'):
        raise RuntimeError('context-only BTC manifest entry not ok')
    cpath = fresh_path(CONTEXT_PAIR, '4h')
    if not cpath.exists():
        raise RuntimeError(f'missing fresh context file {cpath}')
    if sha256_file(cpath) != ctx['files']['4h']['sha256']:
        raise RuntimeError('SHA-256 mismatch context-only BTC 4h')
    return {
        'pre_registration_sha256': prereg_sha,
        'fresh_manifest_sha256': manifest_sha,
        'fresh_manifest_file_sha256': sha256_file(MANIFEST_PATH),
        'manifest': manifest,
        'fresh_dir': str(FRESH),
    }


def validate_funding_csv(df: pd.DataFrame, first_candle_ms: int,
                         last_candle_ms: int) -> dict:
    """Fail-closed funding validation (dynamic 1h/4h/8h rows preserved)."""
    out = {'rows': int(len(df)), 'errors': []}
    if df.empty:
        out['errors'].append('empty funding')
        out['ok'] = False
        return out
    ts = pd.to_numeric(df['ts'], errors='coerce').astype('int64').to_numpy()
    rates = pd.to_numeric(df['rate'], errors='coerce').to_numpy(dtype=float)
    ordered = bool(np.all(np.diff(ts) > 0)) if len(ts) > 1 else True
    duplicates = int(pd.Series(ts).duplicated().sum())
    hour_idx = np.rint(ts / HOUR_MS).astype('int64')
    misaligned = int((np.abs(ts - hour_idx * HOUR_MS) > 60_000).sum())
    nonfinite = int((~np.isfinite(rates)).sum())
    idx8 = np.rint(ts / FUNDING_MS).astype('int64')
    grids = set(idx8.tolist())
    start8 = int(math.ceil(first_candle_ms / FUNDING_MS))
    end8 = int(math.floor(last_candle_ms / FUNDING_MS))
    expected = set(range(start8, end8 + 1))
    missing8 = len(expected - grids)
    if not ordered:
        out['errors'].append('funding timestamps not strictly increasing')
    if duplicates:
        out['errors'].append(f'{duplicates} duplicate funding timestamps')
    if misaligned:
        out['errors'].append(f'{misaligned} funding timestamps off hour grid')
    if nonfinite:
        out['errors'].append(f'{nonfinite} non-finite rates')
    if missing8:
        out['errors'].append(f'{missing8} missing expected 8h grid settlements')
    if int(ts.min()) > first_candle_ms + FUNDING_MS:
        out['errors'].append('funding starts too late')
    if int(ts.max()) < last_candle_ms:
        out['errors'].append('funding ends before cutoff')
    out.update({
        'first_ms': int(ts.min()), 'last_ms': int(ts.max()),
        'first_iso': pd.Timestamp(int(ts.min()), unit='ms', tz='UTC').isoformat(),
        'last_iso': pd.Timestamp(int(ts.max()), unit='ms', tz='UTC').isoformat(),
        'misaligned': misaligned, 'missing_8h_grid': missing8,
        'nonfinite': nonfinite, 'duplicates': duplicates,
        'ordered': ordered,
        'dynamic_extra_events': int(max(0, len(ts) - (end8 - start8 + 1))),
        'ok': not out['errors'],
    })
    return out


def _read_csv(path: Path) -> pd.DataFrame:
    d = pd.read_csv(path)
    d.columns = [str(c).lower() for c in d.columns]
    return d


def validate_fresh_data() -> dict:
    """Independent data-quality gate on all fresh pairs + context BTC."""
    from tools.data_quality_gate import validate_ohlcv
    from tools.research_v4.crypto_trend import resample_4h
    from tools.research_v4.crypto_trend import _atr as _ct_atr  # noqa: F401

    out = {'ok': True, 'pairs': {}, 'context': None, 'errors': []}
    for pair in PAIRS:
        p = {'pair': pair, 'ok': True, 'errors': []}
        raw1 = _read_csv(fresh_path(pair, '1h'))
        raw4 = _read_csv(fresh_path(pair, '4h'))
        v1 = validate_ohlcv(raw1, HOUR_MS)
        v4 = validate_ohlcv(raw4, TF4_MS)
        p['validation_1h'] = v1
        p['validation_4h'] = v4
        if not v1.get('ok') or v1.get('missing_bars') or v1.get('duplicates') \
                or v1.get('misaligned'):
            p['ok'] = False
            p['errors'].append('1h validation failed')
        if not v4.get('ok') or v4.get('missing_bars') or v4.get('duplicates') \
                or v4.get('misaligned'):
            p['ok'] = False
            p['errors'].append('4h validation failed')
        # exact aligned 4h resampling from 1h must match the provided 4h file
        res = resample_4h(raw1.copy())
        match = {'rows_1h_resampled': int(len(res)),
                 'rows_4h_file': int(len(raw4))}
        # The frozen resampler drops an incomplete first bucket at listing;
        # the validated fresh 4h file keeps that one partial first bucket
        # (zero missing bars thereafter).  Compare on the overlapping rows and
        # require any extra fresh 4h row to be a single leading partial bucket.
        res_ts = set(res['ts'].astype('int64').tolist())
        raw_ts = set(raw4['ts'].astype('int64').tolist())
        extra_fresh = sorted(raw_ts - res_ts)
        missing_in_fresh = sorted(res_ts - raw_ts)
        merged = res.merge(raw4, on='ts', suffixes=('_r', '_f'))
        diffs = {}
        if len(merged):
            for a, b in (('o', 'open'), ('h', 'high'), ('l', 'low'),
                         ('c', 'close'), ('v', 'volume')):
                diffs[a] = float(np.max(np.abs(
                    merged[a].to_numpy(float)
                    - merged[b].to_numpy(float))))
        else:
            for a in ('o', 'h', 'l', 'c', 'v'):
                diffs[a] = float('inf')
        over_ok = bool(len(merged) == len(res)
                       and all(diffs[a] <= 1e-8 for a in ('o', 'h', 'l', 'c'))
                       and diffs['v'] <= 1e-4)
        extra_ok = bool(not missing_in_fresh and len(extra_fresh) <= 1
                        and (not extra_fresh
                             or extra_fresh[0] == int(raw4['ts'].min())))
        match.update({
            'ts_equal_on_overlap': bool(len(merged) == len(res)),
            'max_abs_diff': diffs,
            'extra_fresh_rows': len(extra_fresh),
            'extra_fresh_row_is_first_bucket': bool(extra_fresh),
            'missing_in_fresh': len(missing_in_fresh),
            'ok': bool(over_ok and extra_ok),
        })
        p['resample_match'] = match
        if not match.get('ok'):
            p['ok'] = False
            p['errors'].append('4h resampling mismatch')
        fdf = _read_csv(fresh_path(pair, 'funding'))
        last_end = int(raw1['ts'].max()) + HOUR_MS
        fv = validate_funding_csv(fdf, int(raw1['ts'].min()), last_end)
        p['funding_validation'] = fv
        if not fv.get('ok'):
            p['ok'] = False
            p['errors'].append('funding validation failed')
        if int(raw1['ts'].max()) + HOUR_MS < CUTOFF_MS:
            p['ok'] = False
            p['errors'].append('1h data does not reach cutoff')
        if int(raw4['ts'].max()) + TF4_MS < CUTOFF_MS:
            p['ok'] = False
            p['errors'].append('4h data does not reach cutoff')
        out['pairs'][pair] = p
        if not p['ok']:
            out['ok'] = False
            out['errors'].append(f'{pair}: ' + '; '.join(p['errors']))
    # context-only BTC 4h series: mandatory, fail closed on any failure
    craw = _read_csv(fresh_path(CONTEXT_PAIR, '4h'))
    cv = validate_ohlcv(craw, TF4_MS)
    c = {'pair': CONTEXT_PAIR, 'validation_4h': cv,
         'first_ms': int(craw['ts'].min()), 'last_ms': int(craw['ts'].max()),
         'rows': int(len(craw)), 'errors': []}
    if not cv.get('ok') or cv.get('missing_bars') or cv.get('duplicates') \
            or cv.get('misaligned'):
        c['errors'].append('context 4h validation failed')
    if int(craw['ts'].max()) + TF4_MS < CUTOFF_MS:
        c['errors'].append('context does not reach cutoff')
    c['ok'] = not c['errors']
    out['context'] = c
    if not c['ok']:
        out['ok'] = False
        out['errors'].append('context: ' + '; '.join(c['errors']))
    return out


def load_raw_1h(pair: str) -> pd.DataFrame:
    return _read_csv(fresh_path(pair, '1h'))


def load_raw_4h(pair: str) -> pd.DataFrame:
    return _read_csv(fresh_path(pair, '4h'))


def load_funding_rows(pair: str) -> list[tuple[int, float]]:
    f = _read_csv(fresh_path(pair, 'funding')).sort_values('ts')
    return [(int(ts), float(rate))
            for ts, rate in zip(f['ts'].to_numpy(), f['rate'].to_numpy())]


class FundingData:
    """Sorted settled funding series with causal lookups."""

    def __init__(self, rows: list[tuple[int, float]]):
        self.rows = sorted((int(t), float(r)) for t, r in rows)
        self.ts = np.asarray([t for t, _ in self.rows], dtype=np.int64)
        self.rates = np.asarray([r for _, r in self.rows], dtype=float)
        self.first_ms = int(self.ts[0])
        self.last_ms = int(self.ts[-1])
        self.grid = {int(round(int(t) / FUNDING_MS))
                     for t in self.ts}

    def last_rate(self, ms: int):
        j = int(np.searchsorted(self.ts, int(ms), side='right')) - 1
        return float(self.rates[j]) if j >= 0 else None

    def complete(self, entry_ms: int, exit_ms: int) -> bool:
        """True only if every expected 8h settlement boundary in the hold
        exists (dynamic extra 1h/4h settlements are preserved and charged)."""
        entry_ms, exit_ms = int(entry_ms), int(exit_ms)
        if self.first_ms > entry_ms or self.last_ms < exit_ms:
            return False
        start = ((entry_ms // FUNDING_MS) + 1) * FUNDING_MS
        end = (exit_ms // FUNDING_MS) * FUNDING_MS
        if start > end:
            return True
        for g in range(start, end + 1, FUNDING_MS):
            if int(g // FUNDING_MS) not in self.grid:
                return False
        return True


# ---------------------------------------------------------------------------
# frozen C2 / V19 frames and causal BTC context (P23 definitions)
# ---------------------------------------------------------------------------
def build_c2_frame(raw: pd.DataFrame) -> pd.DataFrame:
    """Exact p23_common.c2_state indicator frame from fresh 1h data."""
    import ta
    from gold_oil_lab import indicators
    from tools.research_v4.crypto_trend import resample_4h, _atr
    df = resample_4h(raw.copy())
    d = indicators(df)
    d['ema20'] = d['c'].ewm(span=20, adjust=False).mean()
    d['rsi'] = ta.momentum.RSIIndicator(d['c'], window=14).rsi()
    d['adx'] = ta.trend.ADXIndicator(d['h'], d['l'], d['c'], window=14).adx()
    d['atr'] = _atr(d)
    d['vol_ratio'] = d['v'] / d['v'].rolling(20).mean()
    d['sma20'] = d['c'].rolling(20).mean()
    d['std20'] = d['c'].rolling(20).std()
    return d


def build_vol_frame(raw: pd.DataFrame) -> pd.DataFrame:
    """Exact frozen V19 overhead frame (v18_mechanisms.prepare)."""
    import v18_mechanisms as vm
    return vm.prepare(raw.copy())


def _trend_labels(close, ema50, ema200, slope6) -> list[str]:
    out = []
    for c, e50, e200, sl in zip(close, ema50, ema200, slope6):
        if pd.isna(e50) or pd.isna(e200) or pd.isna(sl):
            out.append('unknown')
        elif c > e50 > e200 and sl > 0:
            out.append('bull')
        elif c < e50 < e200 and sl < 0:
            out.append('bear')
        else:
            out.append('range')
    return out


def build_pair_context(raw4: pd.DataFrame) -> pd.DataFrame:
    d = raw4.sort_values('ts').reset_index(drop=True).copy()
    c = d['close'].astype(float)
    e50 = c.ewm(span=50, adjust=False).mean()
    e200 = c.ewm(span=200, adjust=False).mean()
    sl = e50 - e50.shift(6)
    return pd.DataFrame({
        'ts': d['ts'].astype('int64').to_numpy(),
        'close': c.to_numpy(float),
        'ema50': e50.to_numpy(float),
        'ema200': e200.to_numpy(float),
        'pair_trend': _trend_labels(c, e50, e200, sl),
        'ret_7d': (c / c.shift(42) - 1.0).to_numpy(float),
        'ret_30d': (c / c.shift(180) - 1.0).to_numpy(float),
    })


def build_btc_context(raw4: pd.DataFrame) -> pd.DataFrame:
    """Causal BTC regime frame: btc_trend / btc_reversal / btc_vol."""
    import ta
    d = raw4.sort_values('ts').reset_index(drop=True).copy()
    c = d['close'].astype(float)
    h = d['high'].astype(float)
    l = d['low'].astype(float)
    e50 = c.ewm(span=50, adjust=False).mean()
    e200 = c.ewm(span=200, adjust=False).mean()
    sl = e50 - e50.shift(6)
    atr = ta.volatility.average_true_range(h, l, c, window=14)
    atr_pct = atr / c
    trend = _trend_labels(c, e50, e200, sl)
    rank = []
    av = atr_pct.to_numpy()
    for i in range(len(d)):
        lo = max(0, i - 199)
        win = av[lo:i + 1]
        win = win[np.isfinite(win)]
        if len(win) >= 20 and np.isfinite(av[i]):
            rank.append(float((win <= av[i]).mean()))
        else:
            rank.append(np.nan)
    vol_bucket = ['unknown' if not np.isfinite(x) else
                  ('high' if x >= 0.70 else ('low' if x <= 0.30 else 'mid'))
                  for x in rank]
    rev = []
    for i in range(len(d)):
        if i < 30 or trend[i] == 'unknown' or trend[i - 30] == 'unknown':
            rev.append('unknown')
        elif trend[i] == trend[i - 30]:
            rev.append('stable')
        elif trend[i] == 'bull' and trend[i - 30] != 'bull':
            rev.append('reversal_up')
        elif trend[i] == 'bear' and trend[i - 30] != 'bear':
            rev.append('reversal_down')
        else:
            rev.append('other')
    return pd.DataFrame({
        'ts': d['ts'].astype('int64').to_numpy(),
        'close': c.to_numpy(float),
        'ema50': e50.to_numpy(float),
        'ema200': e200.to_numpy(float),
        'atr': atr.to_numpy(float),
        'atr_pct': atr_pct.to_numpy(float),
        'vol_rank': np.asarray(rank, dtype=float),
        'vol_bucket': vol_bucket,
        'trend': trend,
        'reversal': rev,
        'ret_7d': (c / c.shift(42) - 1.0).to_numpy(float),
        'ret_30d': (c / c.shift(180) - 1.0).to_numpy(float),
    })


def row_at_closed(frame: pd.DataFrame | None, decision_ms: int):
    """Latest bar whose close time ``bar_ts + 4h <= decision_ms``.

    This is the only join used for BTC / pair-local regime context.  A bar
    that would close after the decision is never returned.
    """
    if frame is None or len(frame) == 0:
        return None
    cutoff = int(decision_ms) - TF4_MS
    ts = frame['ts'].to_numpy(dtype=np.int64)
    j = int(np.searchsorted(ts, cutoff, side='right')) - 1
    if j < 0:
        return None
    return frame.iloc[j]


def _safe_float(v):
    if v is None:
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def context_fields(btc_ctx: pd.DataFrame, pair_ctx: pd.DataFrame | None,
                   funding: FundingData, entry_ms: int, side_sign: int) -> dict:
    b = row_at_closed(btc_ctx, entry_ms)
    p = row_at_closed(pair_ctx, entry_ms) if pair_ctx is not None else None
    rate = funding.last_rate(entry_ms)
    out = {
        'ctx_bar_ts': None if b is None else int(b['ts']),
        'btc_trend': None if b is None else str(b['trend']),
        'btc_reversal': None if b is None else str(b['reversal']),
        'btc_vol': None if b is None else str(b['vol_bucket']),
        'btc_vol_rank': None if b is None else _safe_float(b['vol_rank']),
        'btc_ret_7d': None if b is None else _safe_float(b['ret_7d']),
        'btc_ret_30d': None if b is None else _safe_float(b['ret_30d']),
        'pair_ctx_bar_ts': None if p is None else int(p['ts']),
        'pair_trend': None if p is None else str(p['pair_trend']),
        'pair_ret_7d': None if p is None else _safe_float(p['ret_7d']),
        'pair_ret_30d': None if p is None else _safe_float(p['ret_30d']),
        'funding_rate_entry': rate,
        'carry_entry': None if rate is None else -float(side_sign) * float(rate),
    }
    return out


def guard_decision(btc_ctx: pd.DataFrame, side_sign: int,
                   decision_ms: int) -> tuple[bool, str | None, dict | None]:
    """Fixed single guard G.

    SHORT is rejected when causal btc_trend == bull OR btc_reversal ==
    reversal_up, and fail-closed when the causal BTC context is missing,
    undefined or has insufficient history.  LONG is never filtered by G.
    """
    b = row_at_closed(btc_ctx, decision_ms)
    if side_sign != -1:
        return True, None, b
    if b is None:
        return False, 'missing_btc_context', None
    trend = str(b['trend'])
    rev = str(b['reversal'])
    if trend in ('unknown', 'nan', 'None') or rev in ('unknown', 'nan', 'None'):
        return False, 'undefined_or_insufficient_btc_context', b
    if trend == 'bull' or rev == 'reversal_up':
        return False, 'short_blocked_btc_bull_or_reversal_up', b
    return True, None, b


# ---------------------------------------------------------------------------
# trade statistics
# ---------------------------------------------------------------------------
def trade_stats(rows: list[dict]) -> dict:
    rows = sorted(rows, key=lambda t: (int(t['entry_ms']), str(t['pair'])))
    r = np.asarray([float(t['r']) for t in rows], dtype=float)
    n = int(r.size)
    if n == 0:
        return {'n': 0, 'wins': 0, 'losses': 0, 'win_pct': None,
                'expectancy_r': None, 'total_r': 0.0, 'profit_factor': None,
                'max_drawdown_r': 0.0, 'max_losing_streak': 0,
                'std_r': None, 'median_r': None, 'best_r': None,
                'worst_r': None}
    wins = r[r > 0]
    losses = -r[r < 0]
    eq = np.cumsum(r)
    peak = np.maximum.accumulate(np.concatenate([[0.0], eq]))[1:]
    dd = float(np.max(peak - eq)) if n else 0.0
    cur = best = 0
    for x in r:
        if x < 0:
            cur += 1
            best = max(best, cur)
        else:
            cur = 0
    pf = (float(wins.sum() / losses.sum()) if losses.sum() > 0
          else (None if wins.sum() > 0 else 0.0))
    return {
        'n': n,
        'wins': int(wins.size),
        'losses': int(losses.size),
        'win_pct': round(float((r > 0).mean() * 100.0), 6),
        'expectancy_r': round(float(r.mean()), 8),
        'total_r': round(float(r.sum()), 8),
        'profit_factor': None if pf is None else round(float(pf), 8),
        'max_drawdown_r': round(float(dd), 8),
        'max_losing_streak': int(best),
        'std_r': round(float(r.std(ddof=1)), 8) if n > 1 else None,
        'median_r': round(float(np.median(r)), 8),
        'best_r': round(float(r.max()), 8),
        'worst_r': round(float(r.min()), 8),
    }


def stressed_rows(rows: list[dict], mult: float) -> list[dict]:
    """Cost stress: multiply the 7 bps/side fee component by `mult`."""
    return [dict(t, r=float(t['r']) - (float(mult) - 1.0) * float(t.get('fee_r', 0.0)))
            for t in rows]


def group_stats(rows: list[dict], key_fn) -> dict:
    buckets: dict[str, list[dict]] = {}
    for t in rows:
        k = key_fn(t)
        k = 'unknown' if k is None else str(k)
        buckets.setdefault(k, []).append(t)
    return {k: trade_stats(v) for k, v in sorted(buckets.items())}


def pearson_ic(x, y) -> float | None:
    a = np.asarray(x, dtype=float)
    b = np.asarray(y, dtype=float)
    keep = np.isfinite(a) & np.isfinite(b)
    a, b = a[keep], b[keep]
    if len(a) < 3 or a.std() <= 0 or b.std() <= 0:
        return None
    return float(np.corrcoef(a, b)[0, 1])


def synthetic_causality_check(seed: int = SEED, n: int = 2000) -> dict:
    """Synthetic contemporaneous-feature test: IC vs next-bar return ~ 0."""
    rng = np.random.default_rng(int(seed))
    ret = rng.normal(0.0, 1.0, size=int(n))
    # feature known at bar t close (contemporaneous return), target = t+1 return
    feat = ret[:-1]
    future = ret[1:]
    ic = pearson_ic(feat, future)
    # causal EMA-trend feature built only from returns up to t, vs future return
    s = pd.Series(ret)
    ema = s.ewm(span=20, adjust=False).mean().to_numpy()
    feat2 = ema[:-1] - ema[:-1].mean()
    ic2 = pearson_ic(feat2, future)
    return {
        'seed': int(seed), 'n': int(n),
        'contemporaneous_feature_ic_vs_future': None if ic is None else round(ic, 6),
        'causal_ema_feature_ic_vs_future': None if ic2 is None else round(ic2, 6),
        'threshold': 0.10,
        'ok': bool(ic is not None and ic2 is not None
                   and abs(ic) < 0.10 and abs(ic2) < 0.10),
    }
