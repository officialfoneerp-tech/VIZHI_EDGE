#!/usr/bin/env python3
"""V21 pre-registered breadth regime filters (V21-T1 / V21-T2).

This module is research-only. It implements the fixed rules in
`research/external_tech/evidence/v21/V21_PREREGISTRATION.md` with no parameter
sweeps and no change to any live/paper strategy, risk limit or config.

Key properties:
  * frozen C2 / V19 VOL replay loops, extended only by a gate-first causal
    breadth filter (a rejected signal consumes only its own bar);
  * breadth at a 4h signal bar uses only aligned 4h closes/EMA50 up to that
    bar for the fixed 8 core pairs, requires >=100 bars and >=6 eligible pairs,
    and rejects breadth == 0.50;
  * every trade's hold must contain every expected 8h funding settlement
    (fail closed) and all cached data is audited before any candidate run;
  * adapter parity checks run before candidate results and abort on mismatch.

    /home/ubuntu/edge/.venv/bin/python tools/v21_breadth.py \
      --json research/external_tech/evidence/v21/breadth_trials.json
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, '/home/ubuntu/edge-research-v4')
sys.path.insert(0, '/home/ubuntu/edge-research-v4/tools')

CORE = [
    'BTC/USDT:USDT', 'ETH/USDT:USDT', 'BNB/USDT:USDT', 'XRP/USDT:USDT',
    'LTC/USDT:USDT', 'ADA/USDT:USDT', 'DOGE/USDT:USDT', 'SOL/USDT:USDT',
]
EXTRA = [
    'AVAX/USDT:USDT', 'LINK/USDT:USDT', 'DOT/USDT:USDT', 'BCH/USDT:USDT',
    'TRX/USDT:USDT', 'NEAR/USDT:USDT', 'APT/USDT:USDT', 'ARB/USDT:USDT',
    'OP/USDT:USDT', 'SUI/USDT:USDT', 'INJ/USDT:USDT', 'ATOM/USDT:USDT',
]
PAIRS20 = [
    'BTC/USDT:USDT', 'ETH/USDT:USDT', 'SOL/USDT:USDT', 'XRP/USDT:USDT',
    'DOGE/USDT:USDT', 'ADA/USDT:USDT', 'BNB/USDT:USDT', 'LTC/USDT:USDT',
    'AVAX/USDT:USDT', 'LINK/USDT:USDT', 'DOT/USDT:USDT', 'BCH/USDT:USDT',
    'TRX/USDT:USDT', 'NEAR/USDT:USDT', 'APT/USDT:USDT', 'ARB/USDT:USDT',
    'OP/USDT:USDT', 'SUI/USDT:USDT', 'INJ/USDT:USDT', 'ATOM/USDT:USDT',
]
CACHE_730 = '/tmp/ve-qual'
CACHE_CORE_UNSEEN = '/tmp/ve-v19'
CACHE_EXTRA_UNSEEN = '/tmp/ve-v21-unseen'
V19_MANIFEST = ROOT / 'research/external_tech/evidence/v19/unseen_data_manifest.json'
V21_MANIFEST = ROOT / 'research/external_tech/evidence/v21/unseen_extra_manifest.json'
TF_MS = 4 * 3600 * 1000
FUNDING_MS = 8 * 3600 * 1000
FEE = 0.0007
THRESHOLD = 0.00005
DEV_START = pd.Timestamp('2024-12-15 00:00', tz='UTC')
HOLD_START = pd.Timestamp('2026-06-14 00:00', tz='UTC')
MIN_N = 40
MIN_PF = 1.10
MIN_YEAR_SHARE = 0.60
MIN_YEAR_BUCKETS = 2
BREADTH_MIN_ELIGIBLE = 6
BREADTH_MIN_BARS = 100


def _tag(pair):
    return pair.replace('/', '_').replace(':', '-')


# ---------------------------------------------------------------------------
# funding helpers / fail-closed settlement coverage
# ---------------------------------------------------------------------------
def funding_rows_from_file(path):
    f = pd.read_csv(path).sort_values('ts')
    return sorted((int(ts), float(rate)) for ts, rate in zip(f['ts'], f['rate']))


def funding_rows_of(funding):
    if isinstance(funding, dict):
        return funding['rows']
    return funding


def holding_settlements_complete(funding, entry_ms, exit_ms):
    """True only if the hold window has every expected settled 8h event.

    The boundary rule matches the engine/V19: settlements strictly after entry
    through and including exit, on the 8h grid. Missing boundary or interior
    events fail closed (the trade is not counted).
    """
    rows = funding_rows_of(funding)
    if not rows:
        return False
    entry_ms, exit_ms = int(entry_ms), int(exit_ms)
    first_ts, last_ts = int(rows[0][0]), int(rows[-1][0])
    if first_ts > entry_ms or last_ts < exit_ms:
        return False
    start = ((entry_ms // FUNDING_MS) + 1) * FUNDING_MS
    end = (exit_ms // FUNDING_MS) * FUNDING_MS
    if start > end:
        return True
    have = {int(round(int(ts) / FUNDING_MS)) * FUNDING_MS for ts, _ in rows}
    return all(ts in have for ts in range(start, end + 1, FUNDING_MS))


def grid_audit(funding, bar_first_ms=None, bar_last_end_ms=None):
    """Strict grid audit: zero missing 8h settlements, coverage 1.0."""
    rows = funding_rows_of(funding)
    if not rows:
        return {'rows': 0, 'grid_missing': 1, 'coverage': 0.0, 'ok': False}
    ts = [int(t) for t, _ in rows]
    first_ms = min(ts)
    last_ms = max(ts)
    g0 = (first_ms // FUNDING_MS) * FUNDING_MS
    g1 = (last_ms // FUNDING_MS) * FUNDING_MS
    grid = set(range(g0, g1 + 1, FUNDING_MS))
    seen = {int(round(t / FUNDING_MS)) * FUNDING_MS for t in ts}
    missing = len(grid - seen)
    coverage = len(seen) / len(grid) if grid else 0.0
    end = int(bar_last_end_ms) if bar_last_end_ms is not None else last_ms
    tail_missing = 0
    if bar_last_end_ms is not None:
        tail_missing = len([t for t in range(g1, end + 1, FUNDING_MS)
                            if t not in seen]) if end > g1 else 0
    ok = (missing == 0 and tail_missing == 0 and coverage >= 1.0 - 1e-12
          and last_ms >= end)
    return {'rows': len(rows), 'grid_missing': missing,
            'tail_missing': tail_missing, 'coverage': round(coverage, 6),
            'first_ms': first_ms, 'last_ms': last_ms,
            'bar_first_ms': int(bar_first_ms) if bar_first_ms is not None else None,
            'bar_last_end_ms': int(bar_last_end_ms) if bar_last_end_ms is not None else None,
            'ok': bool(ok)}


# ---------------------------------------------------------------------------
# aligned 4h bars, breadth definition and causality
# ---------------------------------------------------------------------------
def raw_frame(path):
    raw = pd.read_csv(path)
    raw.columns = [str(c).lower() for c in raw.columns]
    return raw


def aligned_4h(raw):
    from tools.research_v4.crypto_trend import resample_4h
    r = raw.copy()
    r.columns = [str(c).lower() for c in r.columns]
    return resample_4h(r)


def build_breadth_map(core_frames):
    """Build causal breadth lookup from core aligned 4h frames.

    Each frame needs columns `ts` (open ms) and `c` (or `close`). EMA50 is
    `span=50, adjust=False` on the aligned closes. A pair is eligible at ts
    only when it has >=100 aligned bars up to and including ts and finite
    EMA50/close.
    """
    eligible = defaultdict(int)
    above = defaultdict(int)
    for pair in CORE:
        d = core_frames.get(pair)
        if d is None or not len(d):
            continue
        closes = d['c'].astype(float) if 'c' in d.columns else d['close'].astype(float)
        ts = d['ts'].astype('int64').to_numpy()
        ema = closes.ewm(span=50, adjust=False).mean()
        c_arr = closes.to_numpy(dtype=float)
        e_arr = ema.to_numpy(dtype=float)
        for idx in range(len(ts)):
            if idx + 1 < BREADTH_MIN_BARS:
                continue
            c, e = c_arr[idx], e_arr[idx]
            if not (math.isfinite(c) and math.isfinite(e)):
                continue
            t = int(ts[idx])
            eligible[t] += 1
            if c > e:
                above[t] += 1
    out = {}
    for t, k in eligible.items():
        a = above.get(t, 0)
        out[t] = {'eligible': int(k), 'above': int(a),
                  'breadth': (a / k) if k else None}
    return out


def breadth_allows(breadth_map, signal_ts, side):
    """Gate: >=6 eligible, LONG only breadth>0.50, SHORT only breadth<0.50."""
    row = breadth_map.get(int(signal_ts)) if breadth_map else None
    if not row or row.get('eligible', 0) < BREADTH_MIN_ELIGIBLE:
        return False
    b = row.get('breadth')
    if b is None:
        return False
    if side in (1, 'LONG', 'long'):
        return b > 0.50
    if side in (-1, 'SHORT', 'short'):
        return b < 0.50
    return False


# ---------------------------------------------------------------------------
# data builders
# ---------------------------------------------------------------------------
def build_c2_frame(raw, funding):
    """Frozen C2 frame builder (same indicators as rf._state / V20 unseen)."""
    from tools.gold_oil_lab import indicators
    from tools.research_v4.crypto_trend import _atr, resample_4h
    import ta
    r = raw.copy()
    r.columns = [str(c).lower() for c in r.columns]
    d = resample_4h(r)
    d = indicators(d)
    d['ema20'] = d['c'].ewm(span=20, adjust=False).mean()
    d['rsi'] = ta.momentum.RSIIndicator(d['c'], window=14).rsi()
    d['adx'] = ta.trend.ADXIndicator(d['h'], d['l'], d['c'], window=14).adx()
    d['atr'] = _atr(d)
    d['vol_ratio'] = d['v'] / d['v'].rolling(20).mean()
    d['sma20'] = d['c'].rolling(20).mean()
    d['std20'] = d['c'].rolling(20).std()
    rows = funding_rows_of(funding)
    if rows:
        first_funding = int(rows[0][0])
        d = d[d['ts'].astype('int64') >= first_funding].reset_index(drop=True)
    return d


def build_vol_unseen_frame(raw, funding):
    """Frozen V19 unseen VOL frame builder (prepare_unseen + start filter)."""
    from v19_unseen_validation import prepare_unseen
    r = raw.copy()
    r.columns = [str(c).lower() for c in r.columns]
    d = prepare_unseen(r)
    rows = funding_rows_of(funding)
    if rows:
        first_funding = int(rows[0][0])
        d = d[d['ts'].astype('int64') >= first_funding].reset_index(drop=True)
    return d


def load_730d_context(pairs=PAIRS20):
    """Load 730d raw, funding, C2 frames, VOL frames, aligned core frames."""
    raw_by, funding_by = {}, {}
    for p in pairs:
        tag = _tag(p)
        raw_by[p] = raw_frame(f'{CACHE_730}/binance/{tag}_1h_17520.csv')
        funding_by[p] = funding_rows_from_file(
            f'{CACHE_730}/funding/binance_{tag}.csv')
    c2_frames = {p: build_c2_frame(raw_by[p], funding_by[p]) for p in pairs}
    vol_frames = {p: aligned_4h(raw_by[p]) for p in pairs}
    # VOL 730d frozen loader used by V19 (vm.load / load_funding), including
    # its DATA_END_MS cut and ATR/EMA definitions; use it for VOL replays.
    from v19_vol_funding import load_730d as v19_load_730d
    vdata, vfunding, vval = v19_load_730d(pairs)
    return {
        'raw': raw_by, 'funding': funding_by,
        'c2_frames': c2_frames, 'aligned': vol_frames,
        'vol_frames': vdata, 'vol_funding': vfunding,
        'vol_funding_validation': vval,
    }


def load_unseen_context(pairs=PAIRS20, core=None, extra=None):
    """Load unseen raw/funding for all 20 pairs (8 core + 12 additional)."""
    core = set(core or CORE)
    extra = set(extra or EXTRA)
    raw_by, funding_by, source = {}, {}, {}
    for p in pairs:
        tag = _tag(p)
        if p in core:
            base = CACHE_CORE_UNSEEN
            source[p] = base
        elif p in extra:
            base = CACHE_EXTRA_UNSEEN
            source[p] = base
        else:
            raise ValueError(f'no unseen cache mapping for {p}')
        raw_by[p] = raw_frame(f'{base}/binance/{tag}_1h.csv.gz')
        funding_by[p] = funding_rows_from_file(
            f'{base}/funding/binance_{tag}.csv')
    aligned = {p: aligned_4h(raw_by[p]) for p in pairs}
    c2_frames = {p: build_c2_frame(raw_by[p], funding_by[p]) for p in pairs}
    vol_frames = {p: build_vol_unseen_frame(raw_by[p], funding_by[p])
                  for p in pairs}
    return {
        'raw': raw_by, 'funding': funding_by, 'source': source,
        'aligned': aligned, 'c2_frames': c2_frames, 'vol_frames': vol_frames,
    }


def audit_context(ctx, label, pairs):
    """Audit funding grid, unseen overlap and raw manifest checks."""
    audit = {}
    expected = {(V19_MANIFEST, p) for p in CORE} if label == 'unseen' else set()
    bad = []
    for p in pairs:
        raw = ctx['raw'][p]
        f = ctx['funding'][p]
        bar_first = int(raw['ts'].min())
        bar_end = int(raw['ts'].max()) + 3600_000
        a = grid_audit(f, bar_first, bar_end)
        a['source'] = ctx.get('source', {}).get(p)
        audit[p] = a
        if not a['ok']:
            bad.append(p)
    info = {'pairs': len(pairs), 'bad_funding': bad,
            'all_funding_ok': len(bad) == 0, 'by_pair': audit}
    if label == 'unseen':
        man19 = json.load(open(V19_MANIFEST))
        man21 = json.load(open(V21_MANIFEST))
        max_unseen_ts = max(int(ctx['raw'][p]['ts'].max()) for p in pairs)
        v18_min = int(ctx['raw'][CORE[0]]['ts'].min())  # not used for overlap
        # Explicit overlap check against 730d cache start for every pair.
        min730 = min(int(ctx['raw'][p]['ts'].min()) for p in pairs) \
            if False else None
        # Load first timestamp from the V18/V19 730d cache.
        v18_starts = {}
        for p in pairs:
            q = f'{CACHE_730}/binance/{_tag(p)}_1h_17520.csv'
            v18_starts[p] = int(pd.read_csv(q, usecols=['ts'])['ts'].min())
        overlap = sum(1 for p in pairs
                      if int(ctx['raw'][p]['ts'].max()) + 3600_000 > v18_starts[p])
        info.update({
            'period_end_exclusive': '2024-12-14T00:00:00+00:00',
            'max_unseen_candle_open_ms': max_unseen_ts,
            'max_unseen_available_ms': max_unseen_ts + 3600_000,
            'v18_min_candle_ms': min(v18_starts.values()),
            'overlap_bars': int(overlap),
            'manifest19_all_funding_ok': bool(man19.get('all_funding_ok')),
            'manifest21_all_funding_ok': bool(man21.get('all_funding_ok')),
        })
        if overlap or not man19.get('all_funding_ok') or not man21.get('all_funding_ok'):
            info['ok'] = False
            raise SystemExit(f'unseen data audit failed: {info}')
        info['ok'] = True
    else:
        info['ok'] = len(bad) == 0
        if bad:
            raise SystemExit(f'730d funding audit failed for {bad}')
    return info


# ---------------------------------------------------------------------------
# replay loops
# ---------------------------------------------------------------------------
def _last_settled(rows, ms):
    rate = None
    for ts, r in rows:
        if int(ts) <= int(ms):
            rate = float(r)
        else:
            break
    return rate


def replay_c2_pair(pair, d, funding, variant='baseline', threshold=THRESHOLD,
                   breadth_map=None, include_breadth=False):
    """Frozen C2 replay (matches c2_variants.simulate_pair_variant).

    `include_breadth=True` applies the pre-registered causal breadth gate
    immediately after the signal is produced: a rejected signal consumes only
    its own bar (`i += 1`), matching gate-first semantics.
    """
    from tools.research_v4 import regime_framework as rf
    funding_list = funding_rows_of(funding)
    n = len(d)
    rows = []
    i = 210
    while i < n - 1:
        regime, _rconf = rf.classify(d, i)
        sig = rf._signal('trend_pullback', d, i, regime)
        if not sig:
            i += 1
            continue
        side_s, dist, fixed_target, _mode = sig
        side = 1 if side_s == 'LONG' else -1
        if include_breadth and not breadth_allows(
                breadth_map, int(d['ts'].iloc[i]), side_s):
            i += 1
            continue
        entry = float(d['o'].iloc[i + 1])
        stop = entry - side * dist
        risk0 = abs(entry - stop)
        if risk0 <= 0 or risk0 / entry > 0.15:
            i += 1
            continue
        entry_dt = pd.Timestamp(d['dt'].iloc[i + 1])
        entry_ms = int(entry_dt.timestamp() * 1000)
        if 'funding' in variant:
            if variant == 'funding_short_only' and side != -1:
                i += 1
                continue
            rate = _last_settled(funding_list, entry_ms)
            if rate is None:
                i += 1
                continue
            carry = -side * rate
            if carry < threshold:
                i += 1
                continue
        target = (fixed_target if fixed_target is not None
                  else entry + side * 3.0 * risk0)
        if (side == 1 and target <= entry) or (side == -1 and target >= entry):
            i += 1
            continue
        atr = float(d['atr'].iloc[i]) if pd.notna(d['atr'].iloc[i]) else risk0
        exit_px = exit_i = why = None
        for j in range(i + 1, n):
            op, hi, lo = (float(d['o'].iloc[j]), float(d['h'].iloc[j]),
                          float(d['l'].iloc[j]))
            if (op <= stop) if side == 1 else (op >= stop):
                exit_px, exit_i, why = op, j, 'Stop Loss'
                break
            if (op >= target) if side == 1 else (op <= target):
                exit_px, exit_i, why = op, j, 'Take Profit'
                break
            if (lo <= stop) if side == 1 else (hi >= stop):
                exit_px, exit_i, why = stop, j, 'Stop Loss'
                break
            if (hi >= target) if side == 1 else (lo <= target):
                exit_px, exit_i, why = target, j, 'Take Profit'
                break
            if j - i >= 30:
                exit_px, exit_i, why = float(d['c'].iloc[j]), j, 'Time'
                break
        if exit_px is None:
            exit_i = n - 1
            exit_px, why = float(d['c'].iloc[exit_i]), 'End of Data'
        exit_dt = pd.Timestamp(d['dt'].iloc[exit_i]) + pd.Timedelta(hours=4)
        exit_ms = int(exit_dt.timestamp() * 1000)
        if not rf.funding_covers(funding_list, entry_ms, exit_ms):
            i = exit_i + 1
            continue
        if not holding_settlements_complete(funding_list, entry_ms, exit_ms):
            i = exit_i + 1
            continue
        hour_vol = float(d['v'].iloc[i]) * float(d['c'].iloc[i]) / 4.0
        costs = rf.execution_costs(
            pair, entry, exit_px, risk0 / entry, hour_vol, 1000.0, 0.5,
            entry_is_maker=False, exit_is_maker=(why == 'Take Profit'),
            venue='binance')
        fr = rf.funding_cost_r(side_s, entry, risk0, entry_ms, exit_ms,
                               funding_list)
        r_gross = side * (exit_px - entry) / risk0
        rows.append({
            'pair': pair, 'side': side_s, 'entry': entry, 'exit': exit_px,
            'risk0': risk0, 'r': r_gross - costs['cost_r'] - fr,
            'r_gross': r_gross, 'cost_r': costs['cost_r'],
            'fee_r': costs['fee_r'], 'slippage_r': costs['slippage_r'],
            'funding_r': fr, 'reason': why, 'regime': regime,
            'bars': max(0, int((exit_ms - entry_ms) // TF_MS)),
            'entry_dt': str(entry_dt), 'exit_available_dt': str(exit_dt),
            'dt': str(exit_dt),
        })
        i = exit_i + 1
    return rows


def replay_vol_pair(pair, d, funding, threshold=THRESHOLD,
                    breadth_map=None, include_breadth=False):
    """Frozen V19 gate-first VOL_EXPANSION_4H + funding tailwind replay."""
    import v18_mechanisms as vm
    rows_in = funding_rows_of(funding)
    funding_obj = {'rows': rows_in}
    out = []
    n = len(d)
    i = 210
    while i < n - 1:
        sig = vm.signals_vol_expansion(d, i)
        if not sig:
            i += 1
            continue
        side_s, dist, _target_spec, target_r, max_bars = sig
        side = 1 if side_s == 'LONG' else -1
        if include_breadth and not breadth_allows(
                breadth_map, int(d['ts'].iloc[i]), side_s):
            i += 1
            continue
        entry = float(d['open'].iloc[i + 1])
        stop = entry - side * dist
        risk0 = abs(entry - stop)
        if risk0 <= 0 or risk0 / entry > 0.25:
            i += 1
            continue
        entry_ms = int(d['ts'].iloc[i]) + TF_MS
        rate = _last_settled(rows_in, entry_ms) if threshold is not None else None
        if threshold is not None and rate is None:
            raise SystemExit(f'{pair}: no settled funding at/before {entry_ms}')
        carry = None if rate is None else -side * float(rate)
        if threshold is not None and carry < threshold:
            i += 1
            continue
        target = entry + side * target_r * risk0
        exit_px = exit_i = why = None
        for j in range(i + 1, n):
            o, h, l, c = (float(d['open'].iloc[j]), float(d['high'].iloc[j]),
                          float(d['low'].iloc[j]), float(d['close'].iloc[j]))
            if (o <= stop) if side == 1 else (o >= stop):
                exit_px, exit_i, why = o, j, 'Stop Loss'
                break
            if (o >= target) if side == 1 else (o <= target):
                exit_px, exit_i, why = o, j, 'Take Profit'
                break
            if (l <= stop) if side == 1 else (h >= stop):
                exit_px, exit_i, why = stop, j, 'Stop Loss'
                break
            if (h >= target) if side == 1 else (l <= target):
                exit_px, exit_i, why = target, j, 'Take Profit'
                break
            if j - i >= max_bars:
                exit_px, exit_i, why = c, j, 'Time'
                break
        if exit_px is None:
            exit_i = n - 1
            exit_px, why = float(d['close'].iloc[exit_i]), 'End of Data'
        exit_ms = int(d['ts'].iloc[exit_i]) + TF_MS
        if not holding_settlements_complete(rows_in, entry_ms, exit_ms):
            # fail closed: a hold without every settlement is not counted.
            i = exit_i + 1
            continue
        gross_r = side * (exit_px - entry) / risk0
        fee_r = (entry + exit_px) * FEE / risk0
        fr = vm._funding_cost_r(side, entry, risk0, entry_ms, exit_ms,
                                funding_obj)
        exit_dt = str(pd.Timestamp(exit_ms, unit='ms', tz='UTC'))
        out.append({
            'pair': pair, 'side': side_s,
            'entry_dt': str(pd.Timestamp(entry_ms, unit='ms', tz='UTC')),
            'exit_dt': exit_dt, 'entry_ms': int(entry_ms),
            'exit_ms': int(exit_ms), 'entry': entry, 'exit': float(exit_px),
            'risk0': float(risk0), 'r': float(gross_r - fee_r - fr),
            'r_gross': float(gross_r), 'fee_r': float(fee_r),
            'funding_r': float(fr), 'reason': why,
            'bars': int(exit_i - i), 'dt': exit_dt,
            'funding_rate_entry': None if rate is None else float(rate),
            'carry_entry': None if carry is None else float(carry),
        })
        i = exit_i + 1
    return out


# ---------------------------------------------------------------------------
# stats / gates
# ---------------------------------------------------------------------------
def stats(rows):
    if not rows:
        return {'n': 0}
    r = np.asarray([x['r'] for x in rows], dtype=float)
    wins, losses = r[r > 0], -r[r < 0]
    eq = np.cumsum(r)
    dd = float((eq - np.maximum.accumulate(eq)).min()) if len(eq) else 0.0
    return {
        'n': int(len(r)),
        'win': round(float((r > 0).mean() * 100), 1),
        'exp': round(float(r.mean()), 4),
        'pf': round(float(wins.sum() / losses.sum()), 3)
        if losses.sum() > 0 else None,
        'tot': round(float(r.sum()), 2),
        'maxdd_r': round(dd, 2),
    }


def max_losing_streak(rows):
    if not rows:
        return 0
    ordered = sorted(rows, key=lambda r: (
        str(r.get('exit_available_dt', r.get('dt', r.get('entry_dt', '')))),
        str(r.get('pair', ''))))
    cur = best = 0
    for r in ordered:
        if float(r['r']) < 0:
            cur += 1
            best = max(best, cur)
        else:
            cur = 0
    return int(best)


def monthly_trade_stats(rows):
    if not rows:
        return {'months': 0, 'monthly_by_exit': {}}
    by = defaultdict(list)
    for r in rows:
        ts = pd.Timestamp(r.get('exit_available_dt', r.get('dt', r['entry_dt'])))
        by[ts.strftime('%Y-%m')].append(r)
    monthly = {}
    for m in sorted(by):
        s = stats(by[m])
        monthly[m] = {'r': s.get('tot'), 'exp': s.get('exp'),
                      'n': s.get('n'), 'pf': s.get('pf')}
    active = [v for v in monthly.values() if v['n']]
    pos = sum(1 for v in active if (v.get('r') or 0) > 0)
    return {
        'months': len(active),
        'positive_months': pos,
        'positive_share': round(pos / len(active), 3) if active else None,
        'worst_month_r': min((v['r'] for v in active), default=None),
        'best_month_r': max((v['r'] for v in active), default=None),
        'monthly_by_exit': monthly,
    }


def cost_stress(rows):
    def stressed(mult):
        return [dict(r, r=float(r['r']) - (mult - 1) * float(r.get('fee_r', 0.0)))
                for r in rows]
    return {'doubled_fee': stats(stressed(2)),
            'tripled_fee': stats(stressed(3))}


def year_stats(rows):
    g = defaultdict(list)
    for r in rows:
        g[int(pd.Timestamp(r['entry_dt']).year)].append(r)
    by = {str(y): stats(v) for y, v in sorted(g.items())}
    valid = {y: s for y, s in by.items() if (s.get('n') or 0) >= 5}
    pos = sum(1 for s in valid.values() if (s.get('exp') or 0) > 0)
    return {
        'by_year': by, 'year_buckets_n_ge_5': len(valid),
        'positive_year_buckets': pos,
        'positive_year_share': round(pos / len(valid), 3) if valid else None,
    }


def extended(rows):
    out = dict(stats(rows))
    out['max_losing_streak'] = max_losing_streak(rows)
    out['monthly'] = monthly_trade_stats(rows)
    out['cost_stress'] = cost_stress(rows)
    out['years'] = year_stats(rows)
    return out


def entry_comparison_gate(cand, base):
    """Four fixed comparisons used at dev/holdout/unseen for T1/T2."""
    return {
        'n_ge_half_baseline': (cand.get('n') or 0) >= 0.50 * (base.get('n') or 0),
        'expectancy_gt_baseline': (cand.get('exp') or 0) > (base.get('exp') or 0),
        'pf_ge_baseline': (cand.get('pf') or 0) >= (base.get('pf') or 0),
        'maxdd_r_no_worse_than_baseline':
            (cand.get('maxdd_r') if cand.get('maxdd_r') is not None else -1e18)
            >= (base.get('maxdd_r') if base.get('maxdd_r') is not None else -1e18),
    }


def unseen_absolute_gate(cand):
    ys = cand.get('years')
    if ys is None:
        ys = year_stats([])
    share = ys.get('positive_year_share')
    return {
        'n_ge_40': (cand.get('n') or 0) >= MIN_N,
        'positive_expectancy': (cand.get('exp') or 0) > 0,
        'pf_ge_1_10': (cand.get('pf') or 0) >= MIN_PF,
        'year_buckets_n_ge_5_at_least_2': ys.get('year_buckets_n_ge_5', 0) >= MIN_YEAR_BUCKETS,
        'positive_year_share_ge_60pct': (share is not None and share >= MIN_YEAR_SHARE),
    }


def unseen_gate(cand, base):
    g = unseen_absolute_gate(cand)
    g.update(entry_comparison_gate(cand, base))
    return g


def entry_trial_verdict(stage_results, gates):
    """Sequential verdict: stage_results is list of evaluated stages only."""
    if not gates.get('dev_passed'):
        return 'REJECTED_AT_DEV'
    if not gates.get('holdout_passed'):
        return 'REJECTED_AT_HOLDOUT'
    unseen = stage_results.get('unseen') or {}
    cand = unseen.get('candidate') or {}
    if (cand.get('n') or 0) < MIN_N:
        return 'INSUFFICIENT'
    if not gates.get('unseen_passed'):
        return 'REJECTED_AT_UNSEEN'
    return 'PASS_CANDIDATE'


def split_dev_hold(rows):
    dev, hold = [], []
    for r in rows:
        ts = pd.Timestamp(r['entry_dt'])
        if ts < DEV_START:
            continue
        if ts < HOLD_START:
            dev.append(r)
        else:
            hold.append(r)
    return dev, hold


def compare_trades(a_rows, b_rows, fields, sort_key=('entry_ms', 'pair')):
    a = sorted(a_rows, key=lambda r: tuple(r.get(k) for k in sort_key))
    b = sorted(b_rows, key=lambda r: tuple(r.get(k) for k in sort_key))
    checked = max(len(a), len(b))
    mismatches = abs(len(a) - len(b))
    if len(a) == len(b):
        for x, y in zip(a, b):
            for f in fields:
                vx, vy = x.get(f), y.get(f)
                if f == 'r':
                    if abs(float(vx) - float(vy)) > 1e-9:
                        mismatches += 1
                        break
                elif str(vx) != str(vy):
                    mismatches += 1
                    break
    return {'recomputed': len(a), 'committed': len(b),
            'checked': checked, 'mismatches': mismatches,
            'ok': mismatches == 0}


def parity_checks(c730, cunseen, log=print):
    """Run every adapter/parity check fixed in V21_PREREGISTRATION.md."""
    from tools.research_v4 import regime_framework as rf
    checks = {}
    # 1) 730d committed C2 baseline 850/850 using frozen /tmp/ve-v4 states.
    states = {p: rf._state(p) for p in CORE}
    rows = []
    for p in CORE:
        _raw, d, funding = states[p]
        rows.extend(replay_c2_pair(p, d, funding, variant='baseline'))
    committed = json.load(open(
        ROOT / 'research/external_tech/evidence/strategy/c2_variants.json'
    ))['variants']['baseline']['trades']
    checks['c2_730d_baseline_850'] = compare_trades(
        rows, committed, ('pair', 'entry_dt', 'side', 'r'),
        sort_key=('entry_dt', 'pair'))
    log('parity C2 730d baseline:', checks['c2_730d_baseline_850'])

    # 1b) builder parity vs rf._state on the frozen /tmp/ve-v4 frame.
    from tools.research_v4 import dataset
    bm = 0
    for p in CORE:
        tag = _tag(p)
        raw = raw_frame(f'/tmp/ve-v4/binance/{tag}_1h.csv.gz')
        f = pd.read_csv(f'/tmp/ve-v4/funding/funding_binance_{tag}.csv').sort_values('ts')
        flist = sorted((int(ts), float(rate)) for ts, rate in zip(f['ts'], f['rate']))
        built = build_c2_frame(raw, flist)
        ref = states[p][1].reset_index(drop=True)
        if len(built) != len(ref):
            bm += abs(len(built) - len(ref))
            continue
        for col in ('c', 'ema20', 'ema50', 'ema200', 'atr', 'rsi', 'adx'):
            if not np.allclose(built[col].to_numpy(float),
                               ref[col].to_numpy(float), equal_nan=True,
                               atol=1e-12, rtol=0):
                bm += 1
                break
    checks['c2_frame_builder_vs_rf_state'] = {
        'pairs': len(CORE), 'mismatches': bm, 'ok': bm == 0}
    log('parity C2 builder:', checks['c2_frame_builder_vs_rf_state'])

    # 2) 730d committed V19 VOL gate-first 357/357.
    rows = []
    for p in PAIRS20:
        if p in c730['vol_frames'] and p in c730['vol_funding']:
            rows.extend(replay_vol_pair(p, c730['vol_frames'][p],
                                        c730['vol_funding'][p],
                                        threshold=THRESHOLD))
    committed = json.load(open(
        ROOT / 'research/external_tech/evidence/v19/vol_funding_gate_first.json'
    ))['trades']
    checks['vol_730d_gate_first_357'] = compare_trades(
        rows, committed, ('pair', 'entry_ms', 'side', 'r'),
        sort_key=('entry_ms', 'pair'))
    log('parity VOL 730d:', checks['vol_730d_gate_first_357'])

    # 3) unseen core-8 C2 baseline 1833 and funding_tailwind 657 vs V20.
    v20 = json.load(open(
        ROOT / 'research/external_tech/evidence/v20/c2_unseen_validation.json'))
    for label, tid, variant in (
            ('c2_unseen_e1_1833', 'V20-C2-E1', 'baseline'),
            ('c2_unseen_e2_657', 'V20-C2-E2', 'funding_tailwind')):
        rows = []
        for p in CORE:
            rows.extend(replay_c2_pair(p, cunseen['c2_frames'][p],
                                       cunseen['funding'][p],
                                       variant=variant, threshold=THRESHOLD))
        committed = v20['trials'][tid]['trades']
        checks[label] = compare_trades(
            rows, committed, ('pair', 'entry_dt', 'side', 'r'),
            sort_key=('entry_dt', 'pair'))
        log(f'parity {label}:', checks[label])

    # 4) unseen core-8 VOL+funding 436 vs V19.
    rows = []
    for p in CORE:
        rows.extend(replay_vol_pair(p, cunseen['vol_frames'][p],
                                    cunseen['funding'][p],
                                    threshold=THRESHOLD))
    committed = json.load(open(
        ROOT / 'research/external_tech/evidence/v19/unseen_validation.json'
    ))['trades']
    checks['vol_unseen_core_436'] = compare_trades(
        rows, committed, ('pair', 'entry_ms', 'side', 'r'),
        sort_key=('entry_ms', 'pair'))
    log('parity VOL unseen core:', checks['vol_unseen_core_436'])

    if not all(c.get('ok') for c in checks.values()):
        raise SystemExit(f'V21 adapter/parity failed: {checks}')
    return checks


def _run_stream(frames, funding, pairs, replay_fn, variant=None,
                breadth_map=None, include_breadth=False):
    rows = []
    for p in pairs:
        if variant is None:
            rows.extend(replay_fn(p, frames[p], funding[p],
                                  breadth_map=breadth_map,
                                  include_breadth=include_breadth))
        else:
            rows.extend(replay_fn(p, frames[p], funding[p], variant=variant,
                                  threshold=THRESHOLD,
                                  breadth_map=breadth_map,
                                  include_breadth=include_breadth))
    rows.sort(key=lambda r: (pd.Timestamp(r['entry_dt']), r['pair']))
    return rows


def run_trials(c730, cunseen, log=print):
    parity = parity_checks(c730, cunseen, log=log)
    unseen_audit = audit_context(cunseen, 'unseen', PAIRS20)
    audit730 = audit_context(c730, '730d', PAIRS20)
    log('audits ok', audit730['all_funding_ok'], unseen_audit['all_funding_ok'])

    b730 = build_breadth_map(c730['aligned'])
    bunseen = build_breadth_map(cunseen['aligned'])

    # 730d streams for T1 (C2 baseline/breadth) and T2 (VOL+funding/breadth).
    c2_base_730 = _run_stream(c730['c2_frames'], c730['funding'], PAIRS20,
                              replay_c2_pair, variant='baseline')
    c2_br_730 = _run_stream(c730['c2_frames'], c730['funding'], PAIRS20,
                            replay_c2_pair, variant='baseline',
                            breadth_map=b730, include_breadth=True)
    vol_base_730 = _run_stream(c730['vol_frames'], c730['vol_funding'], PAIRS20,
                               replay_vol_pair,
                               variant=None, include_breadth=False)
    vol_br_730 = _run_stream(c730['vol_frames'], c730['vol_funding'], PAIRS20,
                             replay_vol_pair, variant=None,
                             breadth_map=b730, include_breadth=True)
    c2_base_dev, c2_base_hold = split_dev_hold(c2_base_730)
    c2_br_dev, c2_br_hold = split_dev_hold(c2_br_730)
    vol_base_dev, vol_base_hold = split_dev_hold(vol_base_730)
    vol_br_dev, vol_br_hold = split_dev_hold(vol_br_730)
    log('730d sizes: c2 base', len(c2_base_730), 'br', len(c2_br_730),
        'vol base', len(vol_base_730), 'br', len(vol_br_730))

    trials = {}

    def build_entry_trial(tid, rule, base_dev, base_hold, cand_dev, cand_hold,
                          unseen_runner):
        ext_bd = extended(base_dev)
        ext_cd = extended(cand_dev)
        dev_gate = entry_comparison_gate(ext_cd, ext_bd)
        item = {
            'trial_id': tid, 'rule': rule,
            'stages': {
                'dev': {'baseline': ext_bd, 'candidate': ext_cd,
                        'gate': dev_gate},
                'holdout': None, 'unseen': None,
            },
            'gates': {'dev_passed': all(dev_gate.values())},
            'breakdown': {},
        }
        if not item['gates']['dev_passed']:
            item['verdict'] = 'REJECTED_AT_DEV'
            log(tid, item['verdict'], 'dev', ext_cd, 'base', ext_bd)
            return item
        ext_bh = extended(base_hold)
        ext_ch = extended(cand_hold)
        hold_gate = entry_comparison_gate(ext_ch, ext_bh)
        item['stages']['holdout'] = {'baseline': ext_bh, 'candidate': ext_ch,
                                     'gate': hold_gate}
        item['gates']['holdout_passed'] = all(hold_gate.values())
        if not item['gates']['holdout_passed']:
            item['verdict'] = 'REJECTED_AT_HOLDOUT'
            log(tid, item['verdict'], 'holdout', ext_ch, 'base', ext_bh)
            return item
        ub, uc = unseen_runner()
        ext_ub, ext_uc = extended(ub), extended(uc)
        ug = unseen_gate(ext_uc, ext_ub)
        item['stages']['unseen'] = {'baseline': ext_ub, 'candidate': ext_uc,
                                    'gate': ug}
        item['gates']['unseen_passed'] = all(ug.values())
        item['verdict'] = entry_trial_verdict(item['stages'], item['gates'])
        item['breakdown'] = {
            'unseen_candidate_by_side': _group(uc, lambda r: r['side']),
            'unseen_candidate_by_year': ext_uc['years']['by_year'],
            'unseen_candidate_by_component': {
                'core8': stats([r for r in uc if r['pair'] in set(CORE)]),
                'extra12': stats([r for r in uc if r['pair'] in set(EXTRA)]),
            },
            'unseen_candidate_by_pair': _group(uc, lambda r: r['pair']),
        }
        log(tid, item['verdict'], 'unseen', ext_uc, 'base', ext_ub)
        return item

    def _group(rows, fn):
        g = defaultdict(list)
        for r in rows:
            g[str(fn(r))].append(r)
        return {k: stats(v) for k, v in sorted(g.items())}

    # T1 unseen runner (only executed if dev+holdout pass).
    def t1_unseen():
        ub = _run_stream(cunseen['c2_frames'], cunseen['funding'], PAIRS20,
                         replay_c2_pair, variant='baseline')
        uc = _run_stream(cunseen['c2_frames'], cunseen['funding'], PAIRS20,
                         replay_c2_pair, variant='baseline',
                         breadth_map=bunseen, include_breadth=True)
        # verify core-8 baseline subset matches parity stream count 1833
        core_b = [r for r in ub if r['pair'] in set(CORE)]
        if len(core_b) != 1833:
            raise SystemExit(f'unseen C2 core baseline mismatch {len(core_b)}')
        return ub, uc

    def t2_unseen():
        ub = _run_stream(cunseen['vol_frames'], cunseen['funding'], PAIRS20,
                         replay_vol_pair, variant=None, include_breadth=False)
        uc = _run_stream(cunseen['vol_frames'], cunseen['funding'], PAIRS20,
                         replay_vol_pair, variant=None,
                         breadth_map=bunseen, include_breadth=True)
        core_b = [r for r in ub if r['pair'] in set(CORE)]
        if len(core_b) != 436:
            raise SystemExit(f'unseen VOL core baseline mismatch {len(core_b)}')
        return ub, uc

    trials['V21-T1'] = build_entry_trial(
        'V21-T1', 'frozen C2 trend_pullback baseline + causal core-8 EMA50 breadth alignment',
        c2_base_dev, c2_base_hold, c2_br_dev, c2_br_hold, t1_unseen)
    trials['V21-T2'] = build_entry_trial(
        'V21-T2', 'frozen V19 gate-first VOL_EXPANSION_4H + funding tailwind + causal core-8 EMA50 breadth alignment',
        vol_base_dev, vol_base_hold, vol_br_dev, vol_br_hold, t2_unseen)

    out = {
        'tool': 'tools/v21_breadth.py',
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'preregistration': 'research/external_tech/evidence/v21/V21_PREREGISTRATION.md',
        'parameters': {
            'threshold': THRESHOLD, 'fee': FEE, 'breadth_core_pairs': CORE,
            'breadth_min_eligible': BREADTH_MIN_ELIGIBLE,
            'breadth_min_bars': BREADTH_MIN_BARS,
            'dev_start': str(DEV_START), 'holdout_start': str(HOLD_START),
            'trials': ['V21-T1', 'V21-T2'],
        },
        'data': {
            '730d': {
                'pairs': len(PAIRS20),
                'funding': {p: {k: v for k, v in audit730['by_pair'][p].items()
                                if k != 'by_pair'} for p in PAIRS20},
                'all_funding_ok': audit730['all_funding_ok'],
            },
            'unseen': {k: v for k, v in unseen_audit.items() if k != 'by_pair'},
        },
        'adapter_validation': parity,
        'trials': trials,
    }
    # compact trade samples for evidence (keep full candidate streams)
    out['streams_summary'] = {
        'c2_base_730': stats(c2_base_730),
        'c2_breadth_730': stats(c2_br_730),
        'vol_funding_730': stats(vol_base_730),
        'vol_breadth_730': stats(vol_br_730),
    }
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', required=True)
    args = ap.parse_args(argv)
    c730 = load_730d_context(PAIRS20)
    cunseen = load_unseen_context(PAIRS20)
    out = run_trials(c730, cunseen)
    Path(args.json).parent.mkdir(parents=True, exist_ok=True)
    Path(args.json).write_text(json.dumps(out, indent=2, default=str) + '\n')
    print('written', args.json)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
