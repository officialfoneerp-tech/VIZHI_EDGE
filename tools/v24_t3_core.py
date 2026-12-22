#!/usr/bin/env python3
"""V24-T3 core: fresh-data loading, frozen C2 state, fixed exit arms.

RESEARCH ONLY. Implements the pre-registered V24-T3 experiment exactly:

* data come ONLY from the read-only fresh mount (VIZHI_FRESH_DATA, default
  /tmp/data/fresh) and the committed manifest DATA_MANIFEST_T3.json;
* the C2 `trend_pullback` state is built with the frozen research code
  (`resample_4h`, `gold_oil_lab.indicators`, `_atr`, `classify`, `_signal`)
  imported read-only from /home/ubuntu/edge-research-v4/tools;
* baseline (frozen rule) and one fixed candidate (50% partial take-profit at
  +1.0R, stop/target/30-bar cap unchanged on the residual) are replayed with
  identical entries, uniform 7 bps/side fees and settled funding.

Nothing here reads credentials, places orders, or touches strategy/config/
risk/paper state.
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
RESEARCH = Path('/home/ubuntu/edge-research-v4')
for _p in (str(ROOT), str(RESEARCH), str(RESEARCH / 'tools')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import ta  # noqa: E402

from tools.research_v4 import regime_framework as rf  # noqa: E402
from tools.research_v4.crypto_trend import _atr, resample_4h  # noqa: E402
from gold_oil_lab import indicators as frozen_indicators  # noqa: E402

TRIAL_ID = 'V24-T3'
PAIRS = [
    '1000SHIB/USDT:USDT', 'MASK/USDT:USDT', 'FLOW/USDT:USDT',
    'GMT/USDT:USDT', 'ROSE/USDT:USDT', 'API3/USDT:USDT', 'AR/USDT:USDT',
    'PEOPLE/USDT:USDT',
]
CUTOFF_UTC = '2026-12-15T00:00:00Z'
EVAL_WINDOW = {'start_utc': 'listing', 'end_utc': CUTOFF_UTC}
FEES = (0.0007, 0.0014, 0.0021)
FEE = 0.0007
SEED = 20261221
HOUR_MS = 3_600_000
TF4_MS = 14_400_000
WARMUP = 210
MAX_BARS = 30
RISK_STOP_ATR = 1.5
TARGET_R = 3.0
PARTIAL_FRAC = 0.5
PARTIAL_R = 1.0
N_TRIALS = 106
PORTFOLIO_RUNS = 5000
TRADE_BOOT_RUNS = 2000
PERMUTATIONS = 10000
DD_LIMITS = (0.10, 0.15)
RISK_GRID = (0.0025, 0.005, 0.01)
HEADLINE_RISK = 0.005
PRE_REG_REL = 'research/external_tech/evidence/v24/T3/T3_PREREGISTRATION.md'
MANIFEST_REL = 'research/external_tech/evidence/v24/T3/DATA_MANIFEST_T3.json'
COMMIT_REL = 'research/external_tech/evidence/v24/T3/PREREGISTRATION_COMMIT.json'
SPEC_REL = 'research/external_tech/evidence/v24/FRESH_DATA_SPEC.json'
REPRODUCTION_COMMAND = (
    '/home/ubuntu/edge/.venv/bin/python tools/v24_t3_analysis.py '
    '--data /tmp/data/fresh '
    '--manifest research/external_tech/evidence/v24/T3/DATA_MANIFEST_T3.json '
    '--out research/external_tech/evidence/v24/T3'
)
REPRODUCTION_ENV = {'VIZHI_FRESH_DATA': '/tmp/data/fresh'}


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def pair_tag(pair):
    return pair.replace('/', '_').replace(':', '-')


def ms_to_iso(ms):
    return pd.Timestamp(int(ms), unit='ms', tz='UTC').isoformat()


# ---------------------------------------------------------------------------
# Fresh data loading + fail-closed data-quality gate (pre-registration §2.2)
# ---------------------------------------------------------------------------

def _funding_checks(fdf, first_candle_ms, last_candle_ms_exclusive):
    ts = pd.to_numeric(fdf['ts'], errors='coerce').to_numpy()
    rates = pd.to_numeric(fdf['rate'], errors='coerce').to_numpy(float)
    out = {'rows': int(len(fdf))}
    out['duplicates'] = int(pd.Series(ts).duplicated().sum())
    hour_ms = HOUR_MS
    hour_idx = np.rint(ts / hour_ms).astype('int64')
    out['misaligned'] = int((np.abs(ts - hour_idx * hour_ms) > 60_000).sum())
    out['nonfinite'] = int((~np.isfinite(rates)).sum())
    idx8 = np.rint(ts / (8 * hour_ms)).astype('int64')
    grids = set(idx8.tolist())
    end8 = int(math.floor(last_candle_ms_exclusive / (8 * hour_ms)))
    start8 = int(math.ceil(first_candle_ms / (8 * hour_ms)))
    expected = set(range(start8, end8 + 1))
    out['missing_8h_grid'] = len(expected - grids)
    out['first_ms'] = int(ts.min())
    out['last_ms'] = int(ts.max())
    out['first_iso'] = ms_to_iso(out['first_ms'])
    out['last_iso'] = ms_to_iso(out['last_ms'])
    out['starts_late_gt_8d'] = bool(out['first_ms'] > first_candle_ms + 8 * 86_400_000)
    out['ts_nonfinite'] = int((~np.isfinite(ts)).sum())
    out['errors'] = []
    if out['rows'] == 0:
        out['errors'].append('empty funding')
    if out['duplicates']:
        out['errors'].append(f"{out['duplicates']} duplicate funding timestamps")
    if out['misaligned']:
        out['errors'].append(f"{out['misaligned']} funding timestamps >60s off hour grid")
    if out['nonfinite']:
        out['errors'].append(f"{out['nonfinite']} non-finite rates")
    if out['ts_nonfinite']:
        out['errors'].append(f"{out['ts_nonfinite']} non-finite timestamps")
    if out['missing_8h_grid']:
        out['errors'].append(f"{out['missing_8h_grid']} missing expected 8h grid settlements")
    if out['starts_late_gt_8d']:
        out['errors'].append('funding history starts >8 days after first candle')
    out['ok'] = not out['errors']
    return out


def _resample_consistency(df1h, df4h):
    """Check the committed 4h bars against complete frozen resampled buckets."""
    frozen = resample_4h(df1h)
    # Count 1h bars per 4h bucket directly (a complete bucket has exactly 4).
    d = df1h.copy()
    d['dt'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
    counts = d.set_index('dt')['close'].resample('4h').count()
    counts = counts[counts > 0]
    incomplete = counts[counts != 4]
    incomplete_ts = [int(pd.Timestamp(ix).timestamp() * 1000) for ix in incomplete.index]
    frozen_ts = set(int(x) for x in frozen['ts'].tolist())
    leading_incomplete = [t for t in incomplete_ts if t < min(frozen_ts)] if frozen_ts else incomplete_ts
    nonleading_incomplete = [t for t in incomplete_ts if t not in leading_incomplete]
    # Every complete (frozen) bucket must match the committed 4h file exactly.
    f4 = df4h[['ts', 'open', 'high', 'low', 'close', 'volume']].rename(
        columns={'open': 'f_o', 'high': 'f_h', 'low': 'f_l',
                 'close': 'f_c', 'volume': 'f_v'})
    m = f4.merge(frozen[['ts', 'o', 'h', 'l', 'c', 'v']], on='ts', how='inner')
    mis = 0
    max_diff = 0.0
    for a, b in (('f_o', 'o'), ('f_h', 'h'), ('f_l', 'l'),
                 ('f_c', 'c'), ('f_v', 'v')):
        va = m[a].to_numpy(float)
        vb = m[b].to_numpy(float)
        diff = np.abs(va - vb)
        # volume sums can differ by ~1 ulp of float64 depending on summation
        # order (relative <= 1e-15); prices match exactly.
        tol = 1e-12 * np.maximum(1.0, np.maximum(np.abs(va), np.abs(vb)))
        mis += int((diff > tol).sum())
        max_diff = max(max_diff, float((diff / np.maximum(1.0, np.abs(va))).max())
                       if len(diff) else 0.0)
    extra_ts = sorted(set(int(x) for x in df4h['ts'].tolist()) - frozen_ts)
    out = {
        'committed_4h_rows': int(len(df4h)),
        'frozen_complete_4h_rows': int(len(frozen)),
        'incomplete_buckets_1h_count': int(len(incomplete_ts)),
        'incomplete_bucket_ts': [ms_to_iso(t) for t in incomplete_ts],
        'leading_listing_edge_incomplete': [ms_to_iso(t) for t in leading_incomplete],
        'nonleading_incomplete_buckets': [ms_to_iso(t) for t in nonleading_incomplete],
        'extra_4h_ts_not_frozen': [ms_to_iso(t) for t in extra_ts],
        'complete_bucket_mismatches': int(mis),
        'complete_bucket_max_rel_diff': max_diff,
        'complete_buckets_ok': bool(mis == 0 and len(nonleading_incomplete) == 0
                                    and set(extra_ts).issubset(set(incomplete_ts))),
    }
    return out


def load_fresh_data(data_dir, manifest_path, pairs=None):
    """Load + validate the fresh mount. Fail-closed; returns (gate, data)."""
    data_dir = Path(data_dir)
    manifest_path = Path(manifest_path)
    pairs = list(pairs or PAIRS)
    manifest = json.loads(manifest_path.read_text())
    cutoff_ms = int(pd.Timestamp(CUTOFF_UTC).timestamp() * 1000)
    errors = []
    if manifest.get('ok') is not True:
        errors.append('manifest.ok != true')
    if manifest.get('failures'):
        errors.append(f"manifest.failures non-empty: {manifest.get('failures')}")
    man_pairs = list((manifest.get('pairs') or {}).keys())
    if man_pairs != pairs:
        errors.append(f'manifest pairs mismatch: {man_pairs}')
    totals = manifest.get('totals') or {}
    if totals.get('pairs_ok') != len(pairs) or totals.get('pairs_requested') != len(pairs):
        errors.append(f"pairs_ok/requested mismatch: {totals}")
    if totals.get('context_ok') != 1 or totals.get('context_requested') != 1:
        errors.append(f"context_ok/requested mismatch: {totals}")
    # spec consistency (FRESH_DATA_SPEC is authoritative data plan)
    spec_path = ROOT / SPEC_REL
    spec_info = {}
    if spec_path.exists():
        spec = json.loads(spec_path.read_text())
        task_spec = (spec.get('tasks') or {}).get('T3') or {}
        spec_sha = hashlib.sha256(
            json.dumps(task_spec, sort_keys=True).encode()).hexdigest()
        spec_info = {
            'spec_file_sha256': sha256_file(spec_path),
            'spec_task_sha256': spec_sha,
            'manifest_spec_sha256': manifest.get('spec_sha256'),
            'spec_sha_matches': spec_sha == manifest.get('spec_sha256'),
            'pairs_match_spec': task_spec.get('pairs') == pairs,
            'cutoff_matches_spec': task_spec.get('cutoff_utc') == manifest.get('cutoff_utc'),
            'evaluation_window_matches_spec': (
                task_spec.get('evaluation_window') == manifest.get('evaluation_window')),
        }
        if not spec_info['spec_sha_matches']:
            errors.append('manifest spec_sha256 mismatch')
        if not spec_info['pairs_match_spec']:
            errors.append('pair list does not match FRESH_DATA_SPEC T3')
        if not spec_info['cutoff_matches_spec']:
            errors.append('cutoff mismatch vs FRESH_DATA_SPEC T3')
    else:
        errors.append('FRESH_DATA_SPEC.json missing')
    if manifest.get('cutoff_utc') != CUTOFF_UTC:
        errors.append('manifest cutoff mismatch')
    if manifest.get('evaluation_window') != EVAL_WINDOW:
        errors.append('manifest evaluation_window mismatch')

    # Allowed files in the fresh mount (8 pairs x 3 + context BTC 4h + copy of manifest)
    allowed_files = {'fresh_data_manifest.json', 'CONTEXT_BTC_USDT-USDT_4h.csv.gz'}
    for p in pairs:
        t = pair_tag(p)
        allowed_files |= {f'{t}_1h.csv.gz', f'{t}_4h.csv.gz', f'{t}_funding.csv'}
    present = {x.name for x in data_dir.iterdir()} if data_dir.exists() else set()
    unexpected = sorted(present - allowed_files)
    if unexpected:
        errors.append(f'unexpected files in fresh mount: {unexpected}')
    missing_files = sorted(allowed_files - {'fresh_data_manifest.json'} - present)
    if missing_files:
        errors.append(f'missing fresh files: {missing_files}')

    pair_values = {}
    for pair in pairs:
        rec = manifest['pairs'][pair]
        tag = pair_tag(pair)
        p1 = data_dir / f'{tag}_1h.csv.gz'
        p4 = data_dir / f'{tag}_4h.csv.gz'
        pf = data_dir / f'{tag}_funding.csv'
        perr = []
        for key, path in (('1h', p1), ('4h', p4), ('funding', pf)):
            meta = (rec.get('files') or {}).get(key) or {}
            if not path.exists():
                perr.append(f'{key} file missing')
                continue
            actual_sha = sha256_file(path)
            if actual_sha != meta.get('sha256'):
                perr.append(f'{key} sha256 mismatch')
            if int(meta.get('rows', -1)) != int(len(pd.read_csv(path, usecols=['ts']))):
                perr.append(f'{key} row count mismatch vs manifest')
        df1h = pd.read_csv(p1).sort_values('ts').reset_index(drop=True)
        df4h = pd.read_csv(p4).sort_values('ts').reset_index(drop=True)
        fdf = pd.read_csv(pf).sort_values('ts').reset_index(drop=True)
        from tools.data_quality_gate import validate_ohlcv
        v1 = validate_ohlcv(df1h, HOUR_MS)
        v4 = validate_ohlcv(df4h, TF4_MS)
        fv = _funding_checks(fdf, int(df1h['ts'].iloc[0]),
                             int(df1h['ts'].iloc[-1]) + HOUR_MS)
        resamp = _resample_consistency(df1h, df4h)
        # cutoff / window checks
        last1 = int(df1h['ts'].iloc[-1]) + HOUR_MS
        last4 = int(df4h['ts'].iloc[-1]) + TF4_MS
        cutoff_ok = bool(last1 == cutoff_ms and last4 == cutoff_ms
                         and int(fdf['ts'].max()) <= cutoff_ms)
        if not cutoff_ok:
            perr.append('cutoff mismatch in data')
        if not v1.get('ok') or any(v1.get(k, 0) for k in (
                'missing_bars', 'duplicates', 'misaligned', 'ohlc_violations',
                'nan_rows', 'nonpositive_prices', 'unsorted')):
            perr.append(f'1h validation failed: {v1.get("errors")}')
        if not v4.get('ok') or any(v4.get(k, 0) for k in (
                'missing_bars', 'duplicates', 'misaligned', 'ohlc_violations',
                'nan_rows', 'nonpositive_prices', 'unsorted')):
            perr.append(f'4h validation failed: {v4.get("errors")}')
        if not fv.get('ok'):
            perr.append(f'funding validation failed: {fv.get("errors")}')
        if not resamp['complete_buckets_ok']:
            perr.append('4h complete-bucket resample consistency failed')
        # compare with manifest-recorded validation counts
        mv1 = rec.get('validation_1h') or {}
        mv4 = rec.get('validation_4h') or {}
        mfv = rec.get('funding_validation') or {}
        for name, got, exp in (
                ('1h', v1, mv1), ('4h', v4, mv4), ('funding', fv, mfv)):
            for k in ('rows', 'duplicates', 'misaligned', 'missing_bars',
                      'ohlc_violations', 'nan_rows', 'nonpositive_prices'):
                if k in exp and k in got and int(got[k]) != int(exp[k]):
                    perr.append(f'{name}.{k} {got[k]} != manifest {exp[k]}')
        if perr:
            errors.extend([f'{pair}: {e}' for e in perr])
        if rec.get('ok') is not True:
            errors.append(f'{pair}: manifest pair not ok')
        pair_values[pair] = {
            'raw_1h': df1h, 'file_4h': df4h, 'funding_df': fdf,
            'funding_list': sorted((int(r.ts), float(r.rate)) for r in fdf.itertuples()),
            'validation_1h': v1, 'validation_4h': v4,
            'funding_validation': fv, 'resample': resamp,
            'cutoff_ok': cutoff_ok, 'errors': perr,
            'file_sha256': {
                '1h': sha256_file(p1), '4h': sha256_file(p4), 'funding': sha256_file(pf)},
        }

    # Context-only BTC 4h (never traded, fail-closed)
    ctx_rec = (manifest.get('context_only') or {}).get('BTC/USDT:USDT') or {}
    pc = data_dir / 'CONTEXT_BTC_USDT-USDT_4h.csv.gz'
    ctx_err = []
    ctx_val = {}
    ctx_sha = None
    btc4 = None
    if not pc.exists():
        ctx_err.append('context BTC 4h file missing')
    else:
        ctx_sha = sha256_file(pc)
        exp_sha = (((ctx_rec.get('files') or {}).get('4h') or {}).get('sha256'))
        if ctx_sha != exp_sha:
            ctx_err.append('context BTC 4h sha256 mismatch')
        btc4 = pd.read_csv(pc).sort_values('ts').reset_index(drop=True)
        from tools.data_quality_gate import validate_ohlcv
        ctx_val = validate_ohlcv(btc4, TF4_MS)
        if not ctx_val.get('ok') or any(ctx_val.get(k, 0) for k in (
                'missing_bars', 'duplicates', 'misaligned', 'ohlc_violations',
                'nan_rows', 'nonpositive_prices', 'unsorted')):
            ctx_err.append(f'context BTC 4h validation failed: {ctx_val.get("errors")}')
        if int(btc4['ts'].iloc[-1]) + TF4_MS != cutoff_ms:
            ctx_err.append('context BTC 4h cutoff mismatch')
        if ctx_rec.get('ok') is not True:
            ctx_err.append('manifest context record not ok')
        if ctx_err:
            errors.extend(ctx_err)

    # Build frozen C2 state per pair (complete 4h buckets only, as frozen code)
    for pair in pairs:
        pv = pair_values[pair]
        pv['d4'] = build_c2_state(pv['raw_1h'])
        pv['btc_4h'] = btc4
    present_ok = (len(pair_values) == len(pairs) and all(
        not v['errors'] for v in pair_values.values()))
    gate_value = {
        'manifest_path': str(manifest_path),
        'manifest_ok': manifest.get('ok'),
        'manifest_manifest_sha256': manifest.get('manifest_sha256'),
        'manifest_file_sha256': sha256_file(manifest_path),
        'cutoff_utc': manifest.get('cutoff_utc'),
        'evaluation_window': manifest.get('evaluation_window'),
        'pairs_requested': len(pairs),
        'pairs_ok': sum(1 for v in pair_values.values() if not v['errors']),
        'context_requested': 1,
        'context_ok': 1 if not ctx_err else 0,
        'totals': totals,
        'spec': spec_info,
        'unexpected_files': unexpected,
        'missing_files': missing_files,
        'errors': errors,
        'pairs': {
            p: {
                'errors': pair_values[p]['errors'],
                'validation_1h': pair_values[p]['validation_1h'],
                'validation_4h': pair_values[p]['validation_4h'],
                'funding_validation': pair_values[p]['funding_validation'],
                'resample': pair_values[p]['resample'],
                'cutoff_ok': pair_values[p]['cutoff_ok'],
                'file_sha256': pair_values[p]['file_sha256'],
            } for p in pairs
        },
        'context_only': {
            'pair': 'BTC/USDT:USDT',
            'file_sha256': ctx_sha,
            'validation_4h': ctx_val,
            'errors': ctx_err,
        },
    }
    gate_value['data_quality_ok'] = bool(
        not errors and present_ok and not ctx_err and manifest.get('ok') is True)
    return gate_value, {
        'pairs': pair_values, 'btc_4h': btc4, 'manifest': manifest,
        'manifest_sha256': manifest.get('manifest_sha256'),
        'manifest_file_sha256': sha256_file(manifest_path),
        'cutoff_ms': cutoff_ms,
    }


def build_c2_state(raw_1h):
    """Exactly the frozen C2 state columns (`_state`), on fresh data."""
    df = resample_4h(raw_1h)
    d = frozen_indicators(df)
    d['ema20'] = d['c'].ewm(span=20, adjust=False).mean()
    d['rsi'] = ta.momentum.RSIIndicator(d['c'], window=14).rsi()
    d['adx'] = ta.trend.ADXIndicator(d['h'], d['l'], d['c'], window=14).adx()
    d['atr'] = _atr(d)
    d['vol_ratio'] = d['v'] / d['v'].rolling(20).mean()
    d['sma20'] = d['c'].rolling(20).mean()
    d['std20'] = d['c'].rolling(20).std()
    return d


# ---------------------------------------------------------------------------
# Fixed exit scanner + leg accounting (pre-registration §4.2)
# ---------------------------------------------------------------------------

def scan_exit(o, h, l, c, i, side, entry, risk0, stop, target,
              arm='baseline', max_bars=MAX_BARS):
    """Bar-by-bar exit scan from bar i+1 per the pre-registered rules.

    Returns dict with px1/px2 (partial/residual exit prices), t1_i/t2_i
    (their bar indices), exit_i (residual exit bar), reason, gap flags and
    partial_filled. Frozen baseline ignores the +1R level entirely.
    """
    n = len(c)
    one_r = entry + side * risk0
    if arm == 'baseline':
        px1 = px2 = None
        t1_i = t2_i = None
        reason = None
        gap_stop = gap_target = False
        exit_i = None
        for j in range(i + 1, n):
            op, hi, lo = float(o[j]), float(h[j]), float(l[j])
            if (op <= stop) if side == 1 else (op >= stop):
                px1 = px2 = op; t1_i = t2_i = j
                reason, gap_stop, exit_i = 'Stop Loss', True, j
                break
            if (op >= target) if side == 1 else (op <= target):
                px1 = px2 = op; t1_i = t2_i = j
                reason, gap_target, exit_i = 'Take Profit', True, j
                break
            if (lo <= stop) if side == 1 else (hi >= stop):
                px1 = px2 = float(stop); t1_i = t2_i = j
                reason, exit_i = 'Stop Loss', j
                break
            if (hi >= target) if side == 1 else (lo <= target):
                px1 = px2 = float(target); t1_i = t2_i = j
                reason, exit_i = 'Take Profit', j
                break
            if j - i >= max_bars:
                px1 = px2 = float(c[j]); t1_i = t2_i = j
                reason, exit_i = 'Time', j
                break
        if exit_i is None:
            j = n - 1
            px1 = px2 = float(c[j]); t1_i = t2_i = j
            reason, exit_i = 'End of Data', j
        return {'px1': px1, 'px2': px2, 't1_i': t1_i, 't2_i': t2_i,
                'exit_i': exit_i, 'reason': reason,
                'gap_stop': gap_stop, 'gap_target': gap_target,
                'partial_filled': False}

    # Candidate: resting 50% limit at +1.0R, residual keeps original stop/target/cap
    partial = False
    px1 = px2 = None
    t1_i = t2_i = None
    reason = None
    gap_stop = gap_target = False
    exit_i = None
    for j in range(i + 1, n):
        op, hi, lo = float(o[j]), float(h[j]), float(l[j])
        if (op <= stop) if side == 1 else (op >= stop):
            if partial:
                px2 = op; t2_i = j
            else:
                px1 = px2 = op; t1_i = t2_i = j
            reason, gap_stop, exit_i = 'Stop Loss', True, j
            break
        if (op >= target) if side == 1 else (op <= target):
            if partial:
                px2 = op; t2_i = j
            else:
                px1 = px2 = op; t1_i = t2_i = j
            reason, gap_target, exit_i = 'Take Profit', True, j
            break
        if (lo <= stop) if side == 1 else (hi >= stop):
            # stop wins over target and over +1R on the same bar
            if partial:
                px2 = float(stop); t2_i = j
            else:
                px1 = px2 = float(stop); t1_i = t2_i = j
            reason, exit_i = 'Stop Loss', j
            break
        if (hi >= target) if side == 1 else (lo <= target):
            if not partial:
                px1 = float(one_r); t1_i = j   # crossed +1R on the way to +3R
            px2 = float(target); t2_i = j
            partial = True
            reason, exit_i = 'Take Profit', j
            break
        if (not partial) and ((hi >= one_r) if side == 1 else (lo <= one_r)):
            px1 = float(one_r); t1_i = j
            partial = True
        if j - i >= max_bars:
            px2 = float(c[j]); t2_i = j
            if not partial:
                px1 = px2; t1_i = t2_i = j
            reason, exit_i = 'Time', j
            break
    if exit_i is None:
        j = n - 1
        px2 = float(c[j]); t2_i = j
        if not partial:
            px1 = px2; t1_i = t2_i = j
        reason, exit_i = 'End of Data', j
    return {'px1': float(px1), 'px2': float(px2), 't1_i': int(t1_i),
            't2_i': int(t2_i), 'exit_i': int(exit_i), 'reason': reason,
            'gap_stop': bool(gap_stop), 'gap_target': bool(gap_target),
            'partial_filled': bool(partial)}


def leg_accounting(side_s, entry, risk0, px1, px2, entry_ms, t1_ms, t2_ms,
                   funding, fee=FEE):
    """Exact pre-registered leg arithmetic (R units, risk0 unchanged)."""
    s = 1 if str(side_s).upper() == 'LONG' else -1
    r_gross_1 = 0.5 * s * (px1 - entry) / risk0
    r_gross_2 = 0.5 * s * (px2 - entry) / risk0
    r_gross = r_gross_1 + r_gross_2
    fee_r_1 = fee * (0.5 * entry + 0.5 * px1) / risk0
    fee_r_2 = fee * (0.5 * entry + 0.5 * px2) / risk0
    fee_r = fee_r_1 + fee_r_2
    F1 = rf.funding_cost_r(side_s, entry, risk0, entry_ms, t1_ms, funding)
    F2 = rf.funding_cost_r(side_s, entry, risk0, entry_ms, t2_ms, funding)
    funding_r_1 = 0.5 * F1
    funding_r_2 = 0.5 * F2
    funding_r = funding_r_1 + funding_r_2
    r = r_gross - fee_r - funding_r
    return {
        'r_gross': float(r_gross), 'fee_r': float(fee_r),
        'funding_r': float(funding_r), 'r': float(r),
        'r_gross_1': float(r_gross_1), 'r_gross_2': float(r_gross_2),
        'fee_r_1': float(fee_r_1), 'fee_r_2': float(fee_r_2),
        'funding_r_1': float(funding_r_1), 'funding_r_2': float(funding_r_2),
        'leg1_r': float(r_gross_1 - fee_r_1 - funding_r_1),
        'leg2_r': float(r_gross_2 - fee_r_2 - funding_r_2),
    }


def last_funding_le(funding, ms):
    """Last settled funding rate with ts <= ms (None if none)."""
    best = None
    for ts, rate in funding:
        if int(ts) <= int(ms):
            best = float(rate)
        else:
            break
    return best


def replay_pair(pair, d, funding, arm='baseline', fee=FEE,
                max_bars=MAX_BARS, warmup=WARMUP):
    """Replay one pair under the frozen baseline or the fixed candidate."""
    n = len(d)
    o = d['o'].to_numpy(float)
    h = d['h'].to_numpy(float)
    l = d['l'].to_numpy(float)
    c = d['c'].to_numpy(float)
    ts_arr = d['ts'].to_numpy('int64')
    dt_arr = d['dt'].to_numpy()
    rows = []
    i = int(warmup)
    while i < n - 1:
        regime, rconf = rf.classify(d, i)
        sig = rf._signal('trend_pullback', d, i, regime)
        if not sig:
            i += 1
            continue
        side_s, dist, fixed_target, mode = sig
        side = 1 if side_s == 'LONG' else -1
        entry = float(o[i + 1])
        stop = entry - side * dist
        risk0 = abs(entry - stop)
        if risk0 <= 0 or risk0 / entry > 0.15:
            i += 1
            continue
        target = (fixed_target if fixed_target is not None
                  else entry + side * TARGET_R * risk0)
        if (side == 1 and target <= entry) or (side == -1 and target >= entry):
            i += 1
            continue
        signal_bar_ts = int(ts_arr[i])
        entry_dt = pd.Timestamp(dt_arr[i + 1])
        entry_ms = int(entry_dt.timestamp() * 1000)
        out = scan_exit(o, h, l, c, i, side, entry, risk0, stop, target,
                        arm=arm, max_bars=max_bars)
        exit_i = out['exit_i']
        exit_dt = pd.Timestamp(dt_arr[exit_i]) + pd.Timedelta(hours=4)
        exit_ms = int(exit_dt.timestamp() * 1000)
        # Frozen funding-coverage guard: skip uncovered trades in both arms.
        if not rf.funding_covers(funding, entry_ms, exit_ms):
            i = exit_i + 1
            continue
        t1_dt = pd.Timestamp(dt_arr[out['t1_i']]) + pd.Timedelta(hours=4)
        t2_dt = pd.Timestamp(dt_arr[out['t2_i']]) + pd.Timedelta(hours=4)
        t1_ms = int(t1_dt.timestamp() * 1000)
        t2_ms = int(t2_dt.timestamp() * 1000)
        acc = leg_accounting(side_s, entry, risk0, out['px1'], out['px2'],
                             entry_ms, t1_ms, t2_ms, funding, fee=fee)
        rate = last_funding_le(funding, entry_ms)
        sgn = 1 if side_s == 'LONG' else -1
        rows.append({
            'pair': pair, 'arm': arm, 'side': side_s, 'side_sign': sgn,
            'entry': float(entry), 'exit': float(out['px2']),
            'stop': float(stop), 'target': float(target),
            'risk0': float(risk0),
            'entry_dt': str(entry_dt), 'entry_ms': entry_ms,
            'signal_bar_ts': signal_bar_ts,
            'exit_available_dt': str(exit_dt), 'exit_ms': exit_ms,
            'exit_bar_index': int(exit_i),
            'exit_bar_dt': str(pd.Timestamp(dt_arr[exit_i])),
            'reason': out['reason'], 'bars': int(exit_i - i),
            'regime': regime, 'regime_conf': float(rconf),
            'partial_filled': bool(out['partial_filled']),
            'px1': float(out['px1']), 'px2': float(out['px2']),
            'partial_exit_available_dt': str(t1_dt),
            'partial_exit_ms': t1_ms,
            'partial_exit_bar_index': int(out['t1_i']),
            'gap_through_stop': bool(out['gap_stop']),
            'gap_through_target': bool(out['gap_target']),
            'funding_rate_entry': rate,
            'carry_entry': (None if rate is None else float(-sgn * rate)),
            **acc,
        })
        i = exit_i + 1
    return rows


def replay_all(data, arm='baseline', fee=FEE, pairs=None):
    pairs = list(pairs or PAIRS)
    out = []
    for p in pairs:
        pv = data['pairs'][p]
        out.extend(replay_pair(p, pv['d4'], pv['funding_list'], arm=arm, fee=fee))
    out.sort(key=lambda t: (t['entry_ms'], t['pair'], t['side']))
    return out


# ---------------------------------------------------------------------------
# Causal BTC / pair trend context (descriptive buckets, never entry features)
# ---------------------------------------------------------------------------

def _trend_labels(close, ema50, ema200, slope6):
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


def build_context(data):
    btc4 = data['btc_4h'].copy()
    b = pd.DataFrame({
        'ts': btc4['ts'].astype('int64'),
        'c': btc4['close'].astype(float),
        'h': btc4['high'].astype(float),
        'l': btc4['low'].astype(float),
    })
    b['ema50'] = b['c'].ewm(span=50, adjust=False).mean()
    b['ema200'] = b['c'].ewm(span=200, adjust=False).mean()
    b['atr'] = _atr(b)
    b['atr_pct'] = b['atr'] / b['c']
    b['slope6'] = b['ema50'] - b['ema50'].shift(6)
    b['trend'] = _trend_labels(b['c'], b['ema50'], b['ema200'], b['slope6'])
    av = b['atr_pct'].to_numpy(float)
    rank = []
    for i in range(len(b)):
        lo = max(0, i - 199)
        win = av[lo:i + 1]
        win = win[np.isfinite(win)]
        if len(win) >= 20 and np.isfinite(av[i]):
            rank.append(float((win <= av[i]).mean()))
        else:
            rank.append(np.nan)
    b['vol_rank'] = rank
    b['vol_bucket'] = ['unknown' if not np.isfinite(x) else
                       ('high' if x >= 0.70 else ('low' if x <= 0.30 else 'mid'))
                       for x in b['vol_rank']]
    rev = []
    for i in range(len(b)):
        if i < 30 or b['trend'].iloc[i] == 'unknown' or b['trend'].iloc[i - 30] == 'unknown':
            rev.append('unknown')
        elif b['trend'].iloc[i] == b['trend'].iloc[i - 30]:
            rev.append('stable')
        elif b['trend'].iloc[i] == 'bull' and b['trend'].iloc[i - 30] != 'bull':
            rev.append('reversal_up')
        elif b['trend'].iloc[i] == 'bear' and b['trend'].iloc[i - 30] != 'bear':
            rev.append('reversal_down')
        else:
            rev.append('other')
    b['reversal'] = rev
    btc_ctx = b[['ts', 'trend', 'vol_bucket', 'vol_rank', 'reversal']].copy()
    pair_ctx = {}
    for p, pv in data['pairs'].items():
        d = pv['d4']
        cc = d['c'].astype(float)
        e50 = d['ema50'].astype(float)
        e200 = d['ema200'].astype(float)
        sl = e50 - e50.shift(6)
        pair_ctx[p] = pd.DataFrame({
            'ts': d['ts'].astype('int64'),
            'pair_trend': _trend_labels(cc, e50, e200, sl),
        })
    return {'btc': btc_ctx, 'pairs': pair_ctx}


def _at_closed_bar(frame, ts_ms):
    if frame is None or len(frame) == 0:
        return None
    cutoff = int(ts_ms) - TF4_MS
    ts = frame['ts'].to_numpy('int64')
    j = int(np.searchsorted(ts, cutoff, side='right')) - 1
    if j < 0:
        return None
    return frame.iloc[j]


def attach_context(trades, ctx):
    for t in trades:
        entry_ms = int(t['entry_ms'])
        b = _at_closed_bar(ctx['btc'], entry_ms)
        p = _at_closed_bar(ctx['pairs'].get(t['pair']), entry_ms)
        t['ctx_bar_ts'] = None if b is None else int(b['ts'])
        t['btc_trend'] = 'unknown' if b is None else str(b['trend'])
        t['btc_vol'] = 'unknown' if b is None else str(b['vol_bucket'])
        t['btc_vol_rank'] = (None if b is None or not np.isfinite(b['vol_rank'])
                             else round(float(b['vol_rank']), 4))
        t['btc_reversal'] = 'unknown' if b is None else str(b['reversal'])
        t['pair_trend'] = 'unknown' if p is None else str(p['pair_trend'])
    return trades


def entry_funding_missing(trades):
    return sum(1 for t in trades if t.get('funding_rate_entry') is None)


def hold_missing_settlements(trades, funding_by_pair):
    """Count 8h grid boundaries inside each hold window with no settlement."""
    missing = 0
    details = []
    for t in trades:
        funding = funding_by_pair[t['pair']]
        fts = np.array([x[0] for x in funding], dtype='int64')
        entry_ms = int(t['entry_ms'])
        for end_ms in {int(t['partial_exit_ms']), int(t['exit_ms'])}:
            g = ((entry_ms // (8 * HOUR_MS)) + 1) * 8 * HOUR_MS
            while g <= end_ms:
                if not len(fts) or np.min(np.abs(fts - g)) > 60_000:
                    missing += 1
                    if len(details) < 20:
                        details.append({'pair': t['pair'],
                                        'entry_dt': t['entry_dt'],
                                        'missing_grid_ms': int(g),
                                        'end_ms': end_ms})
                g += 8 * HOUR_MS
    return missing, details


# ---------------------------------------------------------------------------
# Synthetic known cases (used by tests and the causality gate)
# ---------------------------------------------------------------------------

def synthetic_known_cases():
    """Hand-computed long/short ordering and leg arithmetic checks."""
    checks = {}

    def bars(barlist):
        o = np.array([b[0] for b in barlist], float)
        h = np.array([b[1] for b in barlist], float)
        l = np.array([b[2] for b in barlist], float)
        c = np.array([b[3] for b in barlist], float)
        return o, h, l, c

    # 1. stop-first on an ambiguous bar (both stop and target touched)
    o, h, l, c = bars([(100, 100, 100, 100), (100, 135, 85, 100)])
    b = scan_exit(o, h, l, c, 0, 1, 100, 10, 90, 130, arm='baseline')
    k = scan_exit(o, h, l, c, 0, 1, 100, 10, 90, 130, arm='candidate')
    checks['stop_first_ambiguous_baseline'] = bool(
        b['reason'] == 'Stop Loss' and abs(b['px2'] - 90) < 1e-12)
    checks['stop_first_ambiguous_candidate'] = bool(
        k['reason'] == 'Stop Loss' and abs(k['px2'] - 90) < 1e-12
        and k['partial_filled'] is False and abs(k['px1'] - 90) < 1e-12)

    # 2. long partial at +1R on bar1, residual stopped on bar2
    o, h, l, c = bars([(100, 100, 100, 100), (100, 115, 99, 110),
                       (108, 109, 85, 90)])
    b = scan_exit(o, h, l, c, 0, 1, 100, 10, 90, 130, arm='baseline')
    k = scan_exit(o, h, l, c, 0, 1, 100, 10, 90, 130, arm='candidate')
    acc = leg_accounting('LONG', 100, 10, k['px1'], k['px2'],
                         0, 10 * HOUR_MS, 20 * HOUR_MS, [])
    acc_b = leg_accounting('LONG', 100, 10, b['px1'], b['px2'],
                           0, 20 * HOUR_MS, 20 * HOUR_MS, [])
    checks['long_partial_then_stop'] = bool(
        k['partial_filled'] and k['t1_i'] == 1 and k['t2_i'] == 2
        and abs(k['px1'] - 110) < 1e-12 and abs(k['px2'] - 90) < 1e-12
        and abs(acc['r_gross'] - 0.0) < 1e-12
        and abs(acc_b['r_gross'] + 1.0) < 1e-12
        and abs(acc['fee_r'] - FEE * (100 + 55 + 45) / 10) < 1e-12)

    # 3. long target touched without prior partial: 50% at +1R, 50% at target
    o, h, l, c = bars([(100, 100, 100, 100), (100, 135, 99, 130)])
    b = scan_exit(o, h, l, c, 0, 1, 100, 10, 90, 130, arm='baseline')
    k = scan_exit(o, h, l, c, 0, 1, 100, 10, 90, 130, arm='candidate')
    acc = leg_accounting('LONG', 100, 10, k['px1'], k['px2'], 0,
                         10 * HOUR_MS, 10 * HOUR_MS, [])
    checks['long_target_same_bar_partial'] = bool(
        b['reason'] == 'Take Profit' and abs(b['px2'] - 130) < 1e-12
        and k['reason'] == 'Take Profit' and k['partial_filled']
        and abs(k['px1'] - 110) < 1e-12 and abs(k['px2'] - 130) < 1e-12
        and abs(acc['r_gross'] - 2.0) < 1e-12)

    # 4. long time cap on the same bar as the +1R touch
    o, h, l, c = bars([(100, 100, 100, 100), (100, 115, 99, 112)])
    b = scan_exit(o, h, l, c, 0, 1, 100, 10, 90, 130, arm='baseline', max_bars=1)
    k = scan_exit(o, h, l, c, 0, 1, 100, 10, 90, 130, arm='candidate', max_bars=1)
    acc = leg_accounting('LONG', 100, 10, k['px1'], k['px2'], 0,
                         10 * HOUR_MS, 10 * HOUR_MS, [])
    checks['long_time_cap_with_partial'] = bool(
        b['reason'] == 'Time' and abs(b['px2'] - 112) < 1e-12
        and k['reason'] == 'Time' and k['partial_filled']
        and abs(k['px1'] - 110) < 1e-12 and abs(k['px2'] - 112) < 1e-12
        and abs(acc['r_gross'] - 1.1) < 1e-12)

    # 5. short mirror: partial at +1R (price 90) then residual stop at 110
    o, h, l, c = bars([(100, 100, 100, 100), (100, 101, 85, 90),
                       (92, 112, 89, 108)])
    b = scan_exit(o, h, l, c, 0, -1, 100, 10, 110, 70, arm='baseline')
    k = scan_exit(o, h, l, c, 0, -1, 100, 10, 110, 70, arm='candidate')
    acc = leg_accounting('SHORT', 100, 10, k['px1'], k['px2'], 0,
                         10 * HOUR_MS, 20 * HOUR_MS, [])
    checks['short_partial_then_stop'] = bool(
        b['reason'] == 'Stop Loss' and abs(b['px2'] - 110) < 1e-12
        and k['partial_filled'] and abs(k['px1'] - 90) < 1e-12
        and abs(k['px2'] - 110) < 1e-12 and abs(acc['r_gross'] - 0.0) < 1e-12)

    # 6. short target same bar without prior partial
    o, h, l, c = bars([(100, 100, 100, 100), (100, 99, 65, 70)])
    k = scan_exit(o, h, l, c, 0, -1, 100, 10, 110, 70, arm='candidate')
    acc = leg_accounting('SHORT', 100, 10, k['px1'], k['px2'], 0,
                         10 * HOUR_MS, 10 * HOUR_MS, [])
    checks['short_target_same_bar_partial'] = bool(
        k['reason'] == 'Take Profit' and k['partial_filled']
        and abs(k['px1'] - 90) < 1e-12 and abs(k['px2'] - 70) < 1e-12
        and abs(acc['r_gross'] - 2.0) < 1e-12)

    # 7. gap through stop: full exit at open, no partial
    o, h, l, c = bars([(100, 100, 100, 100), (85, 88, 84, 86)])
    b = scan_exit(o, h, l, c, 0, 1, 100, 10, 90, 130, arm='baseline')
    k = scan_exit(o, h, l, c, 0, 1, 100, 10, 90, 130, arm='candidate')
    checks['gap_through_stop'] = bool(
        b['reason'] == 'Stop Loss' and abs(b['px2'] - 85) < 1e-12
        and k['gap_stop'] and not k['partial_filled']
        and abs(k['px1'] - 85) < 1e-12 and abs(k['px2'] - 85) < 1e-12)

    # 8. gap through target: full exit at open, no partial on a gapped open
    o, h, l, c = bars([(100, 100, 100, 100), (135, 140, 134, 138)])
    b = scan_exit(o, h, l, c, 0, 1, 100, 10, 90, 130, arm='baseline')
    k = scan_exit(o, h, l, c, 0, 1, 100, 10, 90, 130, arm='candidate')
    checks['gap_through_target'] = bool(
        b['reason'] == 'Take Profit' and abs(b['px2'] - 135) < 1e-12
        and k['gap_target'] and not k['partial_filled']
        and abs(k['px1'] - 135) < 1e-12 and abs(k['px2'] - 135) < 1e-12)

    # 9. partial filled then gap through stop on a later bar
    o, h, l, c = bars([(100, 100, 100, 100), (100, 115, 99, 110),
                       (85, 88, 84, 86)])
    k = scan_exit(o, h, l, c, 0, 1, 100, 10, 90, 130, arm='candidate')
    acc = leg_accounting('LONG', 100, 10, k['px1'], k['px2'], 0,
                         10 * HOUR_MS, 20 * HOUR_MS, [])
    checks['partial_then_gap_stop'] = bool(
        k['partial_filled'] and k['gap_stop'] and abs(k['px1'] - 110) < 1e-12
        and abs(k['px2'] - 85) < 1e-12 and abs(acc['r_gross'] + 0.25) < 1e-12)

    # 10. leg arithmetic with settled funding: only settlements strictly after
    #     entry through each leg exit are charged; entry-time settlement is not.
    funding = [(1000, 0.001), (2000, 0.001), (3000, 0.002), (4000, 0.5)]
    acc = leg_accounting('LONG', 100, 10, 110, 90,
                         entry_ms=1000, t1_ms=2000, t2_ms=3000,
                         funding=funding, fee=FEE)
    expect_F1 = 100 * 0.001 / 10          # ts 2000 only
    expect_F2 = 100 * (0.001 + 0.002) / 10  # ts 2000 and 3000, not 1000/4000
    expect_funding = 0.5 * expect_F1 + 0.5 * expect_F2
    expect_fee = FEE * (100 + 0.5 * 110 + 0.5 * 90) / 10
    checks['leg_funding_arithmetic'] = bool(
        abs(acc['funding_r'] - expect_funding) < 1e-12
        and abs(acc['fee_r'] - expect_fee) < 1e-12
        and abs(acc['r'] - (0.0 - expect_fee - expect_funding)) < 1e-12
        and abs(acc['leg1_r'] + acc['leg2_r'] - acc['r']) < 1e-12)
    checks['all_ok'] = all(checks.values())
    return checks


def build_context_and_attach(data, trades):
    ctx = build_context(data)
    attach_context(trades, ctx)
    return ctx


def baseline_parity(data, harness_baseline_by_pair):
    """Gate 2: trade-for-trade parity with frozen simulate_pair_variant."""
    from tools import c2_variants as c2v
    out = {}
    all_ok = True
    for pair in PAIRS:
        pv = data['pairs'][pair]
        state = (pv['raw_1h'], pv['d4'], pv['funding_list'])
        frozen = c2v.simulate_pair_variant(pair, variant='baseline', state=state)
        ours = harness_baseline_by_pair.get(pair, [])
        fk = {}
        for t in frozen:
            key = (str(t['pair']), str(t['side']), str(t['entry_dt']),
                   str(t['exit_available_dt']), str(t['reason']))
            fk[key] = t
        ok = {}
        for t in ours:
            key = (str(t['pair']), str(t['side']), str(t['entry_dt']),
                   str(t['exit_available_dt']), str(t['reason']))
            ok[key] = t
        missing = sorted(set(fk) - set(ok))
        extra = sorted(set(ok) - set(fk))
        diffs = []
        for key in sorted(set(fk) & set(ok)):
            a, b = fk[key], ok[key]
            for f in ('entry', 'exit', 'risk0', 'r_gross'):
                d = abs(float(a[f]) - float(b[f]))
                if d > 1e-8:
                    diffs.append({'key': list(key), 'field': f, 'diff': d,
                                  'frozen': float(a[f]), 'harness': float(b[f])})
        frozen_cost_mean = (float(np.mean([t['cost_r'] for t in frozen]))
                            if frozen else None)
        uniform_fee_mean = (float(np.mean([t['fee_r'] for t in ours]))
                            if ours else None)
        frozen_net_mean = float(np.mean([t['r'] for t in frozen])) if frozen else None
        uniform_net_mean = float(np.mean([t['r'] for t in ours])) if ours else None
        pair_ok = (len(missing) == 0 and len(extra) == 0 and len(diffs) == 0)
        all_ok = all_ok and pair_ok
        out[pair] = {
            'frozen_n': len(frozen), 'harness_n': len(ours),
            'matched': len(set(fk) & set(ok)),
            'missing_in_harness': len(missing), 'extra_in_harness': len(extra),
            'value_diffs': len(diffs), 'max_abs_diff': max(
                (x['diff'] for x in diffs), default=0.0),
            'examples_missing': [list(x) for x in missing[:5]],
            'examples_extra': [list(x) for x in extra[:5]],
            'examples_diffs': diffs[:5],
            'cost_model_documented': {
                'frozen_cost_r_mean': frozen_cost_mean,
                'uniform_7bps_fee_r_mean': uniform_fee_mean,
                'frozen_net_r_mean': frozen_net_mean,
                'uniform_net_r_mean': uniform_net_mean,
                'note': ('frozen simulate_pair_variant applies Binance fee+spread+'
                         'impact via execution_costs; harness arms use the '
                         'pre-registered uniform 7 bps/side fee. Structural '
                         'fields, entry, exit, risk0 and r_gross match.'),
            },
            'ok': pair_ok,
        }
    return {'parity_all_ok': bool(all_ok), 'pairs': out}
