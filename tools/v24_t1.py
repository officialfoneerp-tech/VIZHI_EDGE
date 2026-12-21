#!/usr/bin/env python3
"""V24-T1 — C2/VOL causal BTC regime/side guard (fixed pre-registered run).

Research-only implementation of
``research/external_tech/evidence/v24/T1/T1_PREREGISTRATION.md`` on the fresh
unseen T1 panel mounted read-only at ``VIZHI_FRESH_DATA`` (default
``/tmp/data/fresh``).  Exactly two primary arms share one fixed guard G:

  V24-T1-C2  : frozen C2 trend_pullback + funding tailwind + G
               vs frozen B-C2-FT;
  V24-T1-VOL : frozen V19 gate-first VOL_EXPANSION_4H + funding tailwind + G
               vs frozen B-VOL-FT.

Reference-only B-C2 (no funding filter) is reported descriptively.  No
threshold, pair, side or gate is tuned after results.

    VIZHI_FRESH_DATA=/tmp/data/fresh \
      /home/ubuntu/edge/.venv/bin/python tools/v24_t1.py
"""
from __future__ import annotations

import json
import math
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
for _p in (str(ROOT), str(ROOT / 'tools'), '/home/ubuntu/edge-research-v4',
           '/home/ubuntu/edge-research-v4/tools'):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from tools import v24_t1_common as vc  # noqa: E402
from tools import v24_t1_replay as vr  # noqa: E402

EVID = vc.EVID
ARMS = ('V24-T1-C2', 'V24-T1-VOL')
REPRODUCTION_COMMAND = (
    'cd /home/ubuntu/vizhi-autonomous/sandboxes/T1/implementation-36fc56cf && '
    'VIZHI_FRESH_DATA=/tmp/data/fresh /home/ubuntu/edge/.venv/bin/python '
    'tools/v24_t1.py')


# ---------------------------------------------------------------------------
# input build
# ---------------------------------------------------------------------------
def load_inputs():
    meta = vc.verify_manifest_and_prereg()
    quality = vc.validate_fresh_data()
    if not quality.get('ok'):
        raise RuntimeError('fresh data-quality gate failed: '
                           + '; '.join(quality.get('errors', [])))
    raw1 = {p: vc.load_raw_1h(p) for p in vc.PAIRS}
    raw4 = {p: vc.load_raw_4h(p) for p in vc.PAIRS}
    funding = {p: vc.FundingData(vc.load_funding_rows(p)) for p in vc.PAIRS}
    c2_frames = {p: vc.build_c2_frame(raw1[p]) for p in vc.PAIRS}
    vol_frames = {p: vc.build_vol_frame(raw1[p]) for p in vc.PAIRS}
    pair_ctx = {p: vc.build_pair_context(raw4[p]) for p in vc.PAIRS}
    btc_raw4 = vc.load_raw_4h(vc.CONTEXT_PAIR)
    btc_ctx = vc.build_btc_context(btc_raw4)
    return {
        'meta': meta, 'quality': quality, 'raw1': raw1, 'raw4': raw4,
        'funding': funding, 'c2_frames': c2_frames, 'vol_frames': vol_frames,
        'pair_ctx': pair_ctx, 'btc_raw4': btc_raw4, 'btc_ctx': btc_ctx,
    }


# ---------------------------------------------------------------------------
# frozen baselines, candidate arms, parity
# ---------------------------------------------------------------------------
def run_baselines(ctx):
    c2_ft, vol_ft, c2_ref = [], [], []
    audits = {'B-C2-FT': {}, 'B-VOL-FT': {}, 'B-C2-reference': {}}
    for p in vc.PAIRS:
        c2_ft.extend(vr.replay_c2_pair(
            p, ctx['c2_frames'][p], ctx['funding'][p],
            variant='funding_tailwind', btc_ctx=ctx['btc_ctx'],
            guard=False, pair_ctx=ctx['pair_ctx'][p],
            audit=audits['B-C2-FT']))
        vol_ft.extend(vr.replay_vol_pair(
            p, ctx['vol_frames'][p], ctx['funding'][p],
            threshold=vc.THRESHOLD, btc_ctx=ctx['btc_ctx'],
            guard=False, pair_ctx=ctx['pair_ctx'][p],
            audit=audits['B-VOL-FT']))
        c2_ref.extend(vr.replay_c2_pair(
            p, ctx['c2_frames'][p], ctx['funding'][p],
            variant='baseline', btc_ctx=ctx['btc_ctx'],
            guard=False, pair_ctx=ctx['pair_ctx'][p],
            audit=audits['B-C2-reference']))
    for rows in (c2_ft, vol_ft, c2_ref):
        rows.sort(key=lambda t: (t['entry_ms'], t['pair']))
    return {'B-C2-FT': c2_ft, 'B-VOL-FT': vol_ft,
            'B-C2-reference': c2_ref, 'audits': audits}


def run_candidates(ctx):
    c2, vol = [], []
    audits = {'V24-T1-C2': {}, 'V24-T1-VOL': {}}
    for p in vc.PAIRS:
        c2.extend(vr.replay_c2_pair(
            p, ctx['c2_frames'][p], ctx['funding'][p],
            variant='funding_tailwind', btc_ctx=ctx['btc_ctx'],
            guard=True, pair_ctx=ctx['pair_ctx'][p],
            audit=audits['V24-T1-C2']))
        vol.extend(vr.replay_vol_pair(
            p, ctx['vol_frames'][p], ctx['funding'][p],
            threshold=vc.THRESHOLD, btc_ctx=ctx['btc_ctx'],
            guard=True, pair_ctx=ctx['pair_ctx'][p],
            audit=audits['V24-T1-VOL']))
    c2.sort(key=lambda t: (t['entry_ms'], t['pair']))
    vol.sort(key=lambda t: (t['entry_ms'], t['pair']))
    return {'V24-T1-C2': c2, 'V24-T1-VOL': vol, 'audits': audits}


def run_parity(ctx, baselines):
    checks = []
    for p in vc.PAIRS:
        state = (ctx['raw1'][p], ctx['c2_frames'][p], ctx['funding'][p].rows)
        ref_c2 = vr.filter_reference_for_cutoff(
            vr.reference_c2_via_frozen(p, state, 'funding_tailwind'),
            ctx['funding'][p])
        ours_c2 = [t for t in baselines['B-C2-FT'] if t['pair'] == p]
        checks.append(vr.parity_compare(ours_c2, ref_c2,
                                        f'B-C2-FT::{p}'))
        ref_base = vr.filter_reference_for_cutoff(
            vr.reference_c2_via_frozen(p, state, 'baseline'),
            ctx['funding'][p])
        ours_base = [t for t in baselines['B-C2-reference'] if t['pair'] == p]
        checks.append(vr.parity_compare(ours_base, ref_base,
                                        f'B-C2-reference::{p}'))
        ref_vol = vr.filter_reference_for_cutoff(
            vr.reference_vol_via_frozen(p, ctx['vol_frames'][p],
                                        ctx['funding'][p]),
            ctx['funding'][p])
        ours_vol = [t for t in baselines['B-VOL-FT'] if t['pair'] == p]
        checks.append(vr.parity_compare(ours_vol, ref_vol,
                                        f'B-VOL-FT::{p}'))
    ok = all(c['ok'] for c in checks)
    return {'ok': ok, 'checks': checks}


# ---------------------------------------------------------------------------
# causality / truncation proofs (run before candidate results are read)
# ---------------------------------------------------------------------------
def btc_join_check(btc_ctx):
    """Boundary test and audit of the BTC causal join."""
    fake = pd.DataFrame({'ts': [0, vc.TF4_MS, 2 * vc.TF4_MS],
                         'trend': ['bull', 'bear', 'range'],
                         'reversal': ['stable', 'reversal_down', 'stable']})
    b0 = vc.row_at_closed(fake, vc.TF4_MS)
    b_before = vc.row_at_closed(fake, vc.TF4_MS - 1)
    b1 = vc.row_at_closed(fake, 2 * vc.TF4_MS)
    boundary_ok = bool(
        b0 is not None and int(b0['ts']) == 0
        and b_before is None
        and b1 is not None and int(b1['ts']) == vc.TF4_MS
    )
    # verify the join rule on every real BTC context bar: at its close it is
    # the latest usable bar, and 1 ms before its close it is never returned.
    violations = 0
    checked = 0
    ts_arr = btc_ctx['ts'].astype('int64').to_numpy()
    for ts in ts_arr:
        checked += 1
        ts = int(ts)
        at_close = vc.row_at_closed(btc_ctx, ts + vc.TF4_MS)
        before = vc.row_at_closed(btc_ctx, ts + vc.TF4_MS - 1)
        if at_close is None or int(at_close['ts']) != ts:
            violations += 1
        if before is not None and int(before['ts']) >= ts:
            violations += 1
    return {'boundary_ok': boundary_ok,
            'fake_boundary': {
                'decision_4h': None if b0 is None else int(b0['ts']),
                'decision_4h_minus_1': None if b_before is None else int(b_before['ts']),
                'decision_8h': None if b1 is None else int(b1['ts']),
            },
            'btc_rows_checked': checked,
            'join_violations': violations,
            'join_rule': 'latest bar with bar_ts + 4h <= decision_ms',
            'ok': bool(boundary_ok and violations == 0)}


def _compare_frames(full, trunc, cols, cut_ms, label):
    full = full[full['ts'].astype('int64') + vc.TF4_MS <= int(cut_ms)].reset_index(drop=True)
    trunc = trunc[trunc['ts'].astype('int64') + vc.TF4_MS <= int(cut_ms)].reset_index(drop=True)
    if len(full) != len(trunc):
        return {'label': label, 'ok': False,
                'error': f'row count {len(full)} vs {len(trunc)}'}
    diffs = {}
    for c in cols:
        if c not in full.columns or c not in trunc.columns:
            continue
        a = full[c].to_numpy()
        b = trunc[c].to_numpy()
        if a.dtype.kind in 'fc' or b.dtype.kind in 'fc':
            af = pd.to_numeric(full[c], errors='coerce').to_numpy(float)
            bf = pd.to_numeric(trunc[c], errors='coerce').to_numpy(float)
            eq = np.allclose(af, bf, rtol=1e-9, atol=1e-8, equal_nan=True)
            mx = float(np.nanmax(np.abs(af - bf))) if len(af) else 0.0
            if not eq:
                diffs[c] = mx if math.isfinite(mx) else 'nan/mismatch'
        else:
            eq = all((pd.isna(x) and pd.isna(y)) or str(x) == str(y)
                     for x, y in zip(a, b))
            if not eq:
                diffs[c] = 'value mismatch'
    return {'label': label, 'rows_compared': len(full),
            'diffs': diffs, 'ok': not diffs}


def _trades_before(rows, cut_ms):
    return [t for t in rows if int(t['exit_ms']) < int(cut_ms)]


def truncation_parity_check(ctx, pair=None, cut_indices=None):
    """Multiple-timestamp truncation parity on real fresh data (one pair)."""
    pair = pair or vc.PAIRS[0]
    raw1_full = ctx['raw1'][pair]
    raw4_pair = ctx['raw4'][pair]
    btc4 = ctx['btc_raw4']
    funding = ctx['funding'][pair]
    # keep the test bounded but real: use the first 24,000 1h bars
    raw1_slice = raw1_full.head(24000).reset_index(drop=True)
    t_end = int(raw1_slice['ts'].iloc[-1]) + vc.HOUR_MS
    raw4_slice = raw4_pair[raw4_pair['ts'] < t_end].reset_index(drop=True)
    btc_slice = btc4[btc4['ts'] < t_end].reset_index(drop=True)
    d_c2 = vc.build_c2_frame(raw1_slice)
    d_vol = vc.build_vol_frame(raw1_slice)
    pctx = vc.build_pair_context(raw4_slice)
    bctx = vc.build_btc_context(btc_slice)
    full_trades = {
        'c2_base': vr.replay_c2_pair(pair, d_c2, funding, 'funding_tailwind',
                                     btc_ctx=bctx, guard=False, pair_ctx=pctx),
        'c2_cand': vr.replay_c2_pair(pair, d_c2, funding, 'funding_tailwind',
                                     btc_ctx=bctx, guard=True, pair_ctx=pctx),
        'vol_base': vr.replay_vol_pair(pair, d_vol, funding, btc_ctx=bctx,
                                       guard=False, pair_ctx=pctx),
        'vol_cand': vr.replay_vol_pair(pair, d_vol, funding, btc_ctx=bctx,
                                       guard=True, pair_ctx=pctx),
    }
    if cut_indices is None:
        cut_indices = [int(len(d_c2) * f) for f in (0.55, 0.70, 0.85)]
    cuts = [int(d_c2['ts'].iloc[min(i, len(d_c2) - 2)]) + vc.TF4_MS for i in cut_indices]
    c2_cols = ['ts', 'o', 'h', 'l', 'c', 'v', 'ema20', 'ema50', 'ema200',
               'rsi', 'adx', 'atr', 'vol_ratio', 'sma20', 'std20']
    vol_cols = ['ts', 'open', 'high', 'low', 'close', 'volume', 'ema20',
                'ema50', 'ema200', 'atr', 'rsi14', 'rsi2', 'adx', 'sma5',
                'hh20', 'll20', 'atr_pct', 'atr_pct_rank']
    out = {'pair': pair, 'cuts': [], 'ok': True}
    for cut_ms in cuts:
        r1 = raw1_slice[raw1_slice['ts'] < cut_ms].reset_index(drop=True)
        r4 = raw4_slice[raw4_slice['ts'] < cut_ms].reset_index(drop=True)
        bt = btc_slice[btc_slice['ts'] < cut_ms].reset_index(drop=True)
        if len(r1) < 500 or len(r4) < 220:
            continue
        tx_c2 = vc.build_c2_frame(r1)
        tx_vol = vc.build_vol_frame(r1)
        tx_pctx = vc.build_pair_context(r4)
        tx_bctx = vc.build_btc_context(bt)
        checks = {
            'c2_features': _compare_frames(d_c2, tx_c2, c2_cols, cut_ms,
                                           'c2_features'),
            'vol_features': _compare_frames(d_vol, tx_vol, vol_cols, cut_ms,
                                            'vol_features'),
            'pair_labels': _compare_frames(pctx, tx_pctx,
                                           ['ts', 'pair_trend', 'ret_7d',
                                            'ret_30d'], cut_ms, 'pair_labels'),
            'btc_labels': _compare_frames(bctx, tx_bctx,
                                          ['ts', 'trend', 'reversal',
                                           'vol_bucket', 'vol_rank', 'ret_7d',
                                           'ret_30d'], cut_ms, 'btc_labels'),
        }
        tx_trades = {
            'c2_base': vr.replay_c2_pair(pair, tx_c2, funding,
                                         'funding_tailwind', btc_ctx=tx_bctx,
                                         guard=False, pair_ctx=tx_pctx),
            'c2_cand': vr.replay_c2_pair(pair, tx_c2, funding,
                                         'funding_tailwind', btc_ctx=tx_bctx,
                                         guard=True, pair_ctx=tx_pctx),
            'vol_base': vr.replay_vol_pair(pair, tx_vol, funding,
                                           btc_ctx=tx_bctx, guard=False,
                                           pair_ctx=tx_pctx),
            'vol_cand': vr.replay_vol_pair(pair, tx_vol, funding,
                                           btc_ctx=tx_bctx, guard=True,
                                           pair_ctx=tx_pctx),
        }
        for key in full_trades:
            a = _trades_before(full_trades[key], cut_ms)
            b = _trades_before(tx_trades[key], cut_ms)
            checks[f'{key}_trades'] = {
                'rows_compared': len(a), 'truncated_n': len(b),
                'ok': (len(a) == len(b) and all(
                    int(x['entry_ms']) == int(y['entry_ms'])
                    and int(x['exit_ms']) == int(y['exit_ms'])
                    and str(x['side']) == str(y['side'])
                    and abs(float(x['r']) - float(y['r'])) <= 1e-8
                    for x, y in zip(a, b))),
            }
        cut_out = {'cut_ms': int(cut_ms),
                   'cut_iso': pd.Timestamp(int(cut_ms), unit='ms',
                                           tz='UTC').isoformat(),
                   'checks': checks,
                   'ok': all(c.get('ok') for c in checks.values())}
        out['cuts'].append(cut_out)
        if not cut_out['ok']:
            out['ok'] = False
    if not out['cuts']:
        out['ok'] = False
        out['error'] = 'no usable truncation cuts'
    return out


# ---------------------------------------------------------------------------
# metrics and fixed gates
# ---------------------------------------------------------------------------
def _split_half(rows, half):
    if half == 1:
        return [t for t in rows if int(t['entry_ms']) < vc.SPLIT_MS]
    return [t for t in rows if int(t['entry_ms']) >= vc.SPLIT_MS]


def build_arm_metrics(rows):
    out = {
        'overall': vc.trade_stats(rows),
        'by_side': vc.group_stats(rows, lambda t: str(t['side']).upper()),
        'by_half': {
            'half1': {'window': f'entry < {vc.SPLIT_UTC}',
                      'stats': vc.trade_stats(_split_half(rows, 1))},
            'half2': {'window': f'entry >= {vc.SPLIT_UTC}',
                      'stats': vc.trade_stats(_split_half(rows, 2))},
        },
        'by_year': vc.group_stats(rows, lambda t: t['entry_year']),
        'by_regime': {
            'btc_trend': vc.group_stats(rows, lambda t: t.get('btc_trend')),
            'btc_reversal': vc.group_stats(rows, lambda t: t.get('btc_reversal')),
            'btc_vol': vc.group_stats(rows, lambda t: t.get('btc_vol')),
            'pair_trend': vc.group_stats(rows, lambda t: t.get('pair_trend')),
            'side': vc.group_stats(rows, lambda t: str(t['side']).upper()),
            'pair': vc.group_stats(rows, lambda t: t['pair']),
        },
    }
    return out


def _pf_value(stats):
    pf = stats.get('profit_factor')
    if pf is not None:
        return float(pf)
    if (stats.get('wins') or 0) > 0 and (stats.get('losses') or 0) == 0:
        return float('inf')
    return 0.0


def _cost_stress(rows):
    out = {}
    for mult in (1.0, 2.0, 3.0):
        s = vc.trade_stats(vc.stressed_rows(rows, mult))
        out[f'{int(mult)}x'] = s
    return out


def _arm_gates(cand_trades, base_trades, cand_m, base_m, *,
               boot, mtm, pbo_global, dsr, bh_arm, primary_inf):
    c = cand_m['overall']
    b = base_m['overall']
    cs_c = _cost_stress(cand_trades)
    cs_b = _cost_stress(base_trades)
    # year buckets with n >= 5; at least 2 and >= 60% positive
    years = cand_m['by_year']
    valid_years = {y: s for y, s in years.items() if (s.get('n') or 0) >= 5}
    pos_years = [y for y, s in valid_years.items()
                 if (s.get('expectancy_r') or 0.0) > 0]
    year_share = (len(pos_years) / len(valid_years)) if valid_years else None
    year_ok = bool(len(valid_years) >= vc.MIN_YEAR_BUCKETS
                   and year_share is not None
                   and year_share >= vc.MIN_YEAR_SHARE)
    # chronological halves: each half with n>=5 must be positive; n<5 is
    # reported as insufficient (cannot satisfy the gate)
    h1 = cand_m['by_half']['half1']['stats']
    h2 = cand_m['by_half']['half2']['stats']
    halves_ok = bool((h1.get('n') or 0) >= 5 and (h1.get('expectancy_r') or 0) > 0
                     and (h2.get('n') or 0) >= 5
                     and (h2.get('expectancy_r') or 0) > 0)
    # side split reporting + failed-side diagnostic
    sides_c = cand_m['by_side']
    sides_b = base_m['by_side']
    side_reported = bool('LONG' in sides_c and 'SHORT' in sides_c
                         and 'LONG' in sides_b and 'SHORT' in sides_b)
    failed_sides = [
        {'side': s, 'n': st.get('n'),
         'expectancy_r': st.get('expectancy_r')}
        for s, st in sides_c.items()
        if (st.get('n') or 0) >= 10
        and (st.get('expectancy_r') is not None)
        and st['expectancy_r'] < 0
    ]
    p2c, p2b = cs_c['2x'], cs_b['2x']
    p3c = cs_c['3x']
    cost_ok = bool(
        (p2c.get('expectancy_r') or 0) > 0
        and _pf_value(p2c) >= vc.MIN_PF_2X
        and (p2c.get('expectancy_r') or 0) > (p2b.get('expectancy_r') or 0)
        and _pf_value(p2c) > _pf_value(p2b)
        and (p3c.get('expectancy_r') or 0) > 0
    )
    boot_ok = bool(boot['candidate']['prob_dd_ge_limit']
                   <= boot['baseline']['prob_dd_ge_limit'])
    mtm_ok = bool(mtm['candidate']['max_dd_mtm']
                  <= mtm['baseline']['max_dd_mtm']
                  and mtm['candidate']['complete_data_ok']
                  and mtm['baseline']['complete_data_ok'])
    mt_ok = bool(primary_inf['p_primary'] < 1.0
                 and primary_inf['bh_ledger']['rejected']
                 and dsr.get('dsr') is not None
                 and float(dsr['dsr']) >= 0.95
                 and pbo_global.get('pbo') is not None
                 and float(pbo_global['pbo']) <= 0.50)
    gates = {
        'sample_adequacy': bool((c.get('n') or 0) >= vc.MIN_N),
        'net_expectancy': bool(
            (c.get('expectancy_r') or 0) > 0
            and (c.get('expectancy_r') or 0) > (b.get('expectancy_r') or 0)),
        'profit_factor': bool(
            _pf_value(c) >= vc.MIN_PF
            and _pf_value(c) > _pf_value(b)),
        'drawdown_no_worse': bool(
            (c.get('max_drawdown_r') or 0) <= (b.get('max_drawdown_r') or 0)),
        'year_bucket_stability': year_ok,
        'chronological_halves': halves_ok,
        'cost_stress': cost_ok,
        'side_split_reported': side_reported,
        'portfolio_drawdown_bootstrap': boot_ok,
        'mtm_cross_check': mtm_ok,
        'multiple_testing': mt_ok,
    }
    details = {
        'gates': gates,
        'values': {
            'candidate_n': c.get('n'), 'baseline_n': b.get('n'),
            'candidate_expectancy_r': c.get('expectancy_r'),
            'baseline_expectancy_r': b.get('expectancy_r'),
            'candidate_profit_factor': c.get('profit_factor'),
            'baseline_profit_factor': b.get('profit_factor'),
            'candidate_max_drawdown_r': c.get('max_drawdown_r'),
            'baseline_max_drawdown_r': b.get('max_drawdown_r'),
            'candidate_total_r': c.get('total_r'),
            'baseline_total_r': b.get('total_r'),
            'candidate_win_pct': c.get('win_pct'),
            'baseline_win_pct': b.get('win_pct'),
            'candidate_max_losing_streak': c.get('max_losing_streak'),
            'baseline_max_losing_streak': b.get('max_losing_streak'),
            'valid_year_buckets': len(valid_years),
            'positive_year_buckets': len(pos_years),
            'positive_year_share': year_share,
            'half1': h1, 'half2': h2,
            'half1_baseline': base_m['by_half']['half1']['stats'],
            'half2_baseline': base_m['by_half']['half2']['stats'],
            'cost_stress': {'candidate': cs_c, 'baseline': cs_b},
            'failed_side_diagnostic': failed_sides,
            'bootstrap_candidate_prob_dd_ge_15': boot['candidate']['prob_dd_ge_limit'],
            'bootstrap_baseline_prob_dd_ge_15': boot['baseline']['prob_dd_ge_limit'],
            'mtm_candidate_max_dd': mtm['candidate']['max_dd_mtm'],
            'mtm_baseline_max_dd': mtm['baseline']['max_dd_mtm'],
            'dsr': dsr.get('dsr'),
            'primary_p': primary_inf['p_primary'],
            'bh_adjusted_p': primary_inf['bh_arm']['adjusted_p'],
            'bh_ledger_adjusted_p': primary_inf['bh_ledger']['adjusted_p'],
            'pbo': pbo_global.get('pbo'),
        },
    }
    return details


# ---------------------------------------------------------------------------
# statistics: calendar-bucket bootstrap, DSR variance resampling, PBO, BH
# ---------------------------------------------------------------------------
def _daily_bucket_frames(rows):
    from collections import defaultdict as _dd
    sums, counts = _dd(float), _dd(int)
    for t in rows:
        key = pd.Timestamp(int(t['exit_ms']), unit='ms',
                           tz='UTC').floor('24h')
        sums[key] += float(t['r'])
        counts[key] += 1
    if not sums:
        return pd.Series(dtype=float), pd.Series(dtype=float)
    idx = pd.date_range(min(sums), max(sums), freq='24h', tz='UTC')
    s = pd.Series([sums.get(k, 0.0) for k in idx], index=idx, dtype=float)
    n = pd.Series([counts.get(k, 0) for k in idx], index=idx, dtype=float)
    return s, n


def _align_daily(series_list):
    idx = None
    for s in series_list:
        idx = s.index if idx is None else idx.union(s.index)
    idx = pd.date_range(min(idx), max(idx), freq='24h', tz='UTC')
    return [s.reindex(idx, fill_value=0.0) for s in series_list], idx


def _stationary_indices(n, block, runs, seed):
    from mc_robustness import stationary_bootstrap_indices
    rng = np.random.default_rng(int(seed))
    return stationary_bootstrap_indices(int(n), float(block), int(runs), rng)


def primary_inference(cand_rows, base_rows, arm, all_arms_p=None):
    """Calendar-bucket (24h) paired stationary-bootstrap inference.

    Candidate expectancy > 0 (candidate calendar buckets), candidate >
    baseline (paired calendar buckets, same resampled dates), seed 20261221,
    2000 resamples; block length from mc_robustness.optimal_block_length on
    the 24h calendar-bucket realised-R series.
    """
    from mc_robustness import optimal_block_length
    cs, cn = _daily_bucket_frames(cand_rows)
    bs, bn = _daily_bucket_frames(base_rows)
    (cs, bs), idx = _align_daily([cs, bs])
    # align candidate counts too
    _, cn_ = _daily_bucket_frames(cand_rows)
    _, bn_ = _daily_bucket_frames(base_rows)
    cn_ = cn_.reindex(idx, fill_value=0.0)
    bn_ = bn_.reindex(idx, fill_value=0.0)
    n_buckets = int(len(idx))
    block_c = float(optimal_block_length(cs.to_numpy())['stationary'])
    block_b = float(optimal_block_length(bs.to_numpy())['stationary'])
    diff_daily = cs - bs
    block_d = float(optimal_block_length(diff_daily.to_numpy())['stationary'])
    # candidate > 0
    idx_c = _stationary_indices(n_buckets, block_c, vc.BOOT_RUNS, vc.SEED)
    sums = cs.to_numpy()[idx_c].sum(axis=1)
    cnts = cn_.to_numpy()[idx_c].sum(axis=1)
    exp_boot = sums / np.where(cnts > 0, cnts, 1.0)
    p_zero = float((1 + int((exp_boot <= 0).sum())) / (vc.BOOT_RUNS + 1))
    ci_c = [float(np.percentile(exp_boot, 2.5)),
            float(np.percentile(exp_boot, 97.5))]
    # paired candidate vs baseline
    idx_d = _stationary_indices(n_buckets, block_d, vc.BOOT_RUNS, vc.SEED)
    csum = cs.to_numpy()[idx_d].sum(axis=1)
    ccnt = cn_.to_numpy()[idx_d].sum(axis=1)
    bsum = bs.to_numpy()[idx_d].sum(axis=1)
    bcnt = bn_.to_numpy()[idx_d].sum(axis=1)
    cexp = csum / np.where(ccnt > 0, ccnt, 1.0)
    bexp = bsum / np.where(bcnt > 0, bcnt, 1.0)
    diff_boot = cexp - bexp
    p_diff = float((1 + int((diff_boot <= 0).sum())) / (vc.BOOT_RUNS + 1))
    ci_d = [float(np.percentile(diff_boot, 2.5)),
            float(np.percentile(diff_boot, 97.5))]
    cand_exp = float(sum(t['r'] for t in cand_rows) / max(1, len(cand_rows)))
    base_exp = float(sum(t['r'] for t in base_rows) / max(1, len(base_rows)))
    p_primary = max(p_zero, p_diff)
    out = {
        'arm': arm, 'seed': vc.SEED, 'resamples': vc.BOOT_RUNS,
        'bucket_hours': 24, 'buckets': n_buckets,
        'block_buckets_candidate': block_c,
        'block_buckets_baseline': block_b,
        'block_buckets_difference': block_d,
        'effect_expectancy_r': cand_exp,
        'baseline_expectancy_r': base_exp,
        'effect_diff_r': cand_exp - base_exp,
        'ci95_candidate_exp_r': ci_c,
        'ci95_diff_r': ci_d,
        'p_value_candidate_gt_zero': p_zero,
        'p_value_candidate_gt_baseline': p_diff,
        'p_primary': p_primary,
        'prob_boot_exp_le_zero': float((exp_boot <= 0).mean()),
        'prob_boot_diff_le_zero': float((diff_boot <= 0).mean()),
    }
    return out


def _bootstrap_sharpe_variance(stream_rows_map):
    """Resample each stream's 24h calendar-bucket R series, compute Sharpe of
    each resampled path, pool across streams to estimate trial variance."""
    from mc_robustness import optimal_block_length
    pooled = []
    per_stream = {}
    for name, rows in sorted(stream_rows_map.items()):
        s, _n = _daily_bucket_frames(rows)
        if s.size < 11:
            per_stream[name] = {'error': 'fewer than 11 daily buckets'}
            continue
        block = float(optimal_block_length(s.to_numpy())['stationary'])
        idx = _stationary_indices(s.size, block, vc.BOOT_RUNS, vc.SEED)
        vals = s.to_numpy()[idx]
        mu = vals.mean(axis=1)
        sd = vals.std(axis=1, ddof=1)
        sr = np.where(sd > 1e-12, mu / np.where(sd > 1e-12, sd, 1.0), 0.0)
        per_stream[name] = {
            'buckets': int(s.size), 'block_buckets': block,
            'mean_sr': float(np.mean(sr)), 'var_sr': float(np.var(sr, ddof=1)),
            'p05_sr': float(np.percentile(sr, 5)),
            'p95_sr': float(np.percentile(sr, 95)),
        }
        pooled.append(sr)
    all_sr = np.concatenate(pooled) if pooled else np.array([])
    var = float(np.var(all_sr, ddof=1)) if all_sr.size > 1 else 0.0
    return {
        'seed': vc.SEED, 'resamples': vc.BOOT_RUNS,
        'bucket_hours': 24, 'streams': per_stream,
        'pooled_n': int(all_sr.size), 'pooled_var_sr': var,
    }


def compute_dsr(cand_rows, variance_resampling):
    from statistical_validation import deflated_sharpe_ratio
    s, _ = _daily_bucket_frames(cand_rows)
    if s.size < 2:
        return {'error': 'fewer than 2 daily buckets', 'dsr': None}
    var = float(variance_resampling['pooled_var_sr'])
    try:
        res = deflated_sharpe_ratio(
            s.to_numpy(float), n_trials=vc.LEDGER_TRIALS_AFTER,
            trial_sr_variance=var)
    except Exception as exc:  # noqa: BLE001
        return {'error': f'{type(exc).__name__}: {exc}', 'dsr': None}
    res['n_trials'] = vc.LEDGER_TRIALS_AFTER
    res['trial_sr_variance_source'] = 'DSR variance resampling (24h buckets)'
    res['trial_sr_variance'] = var
    res['returns_basis'] = '24h calendar-bucket realised R series'
    return res


def compute_pbo(stream_map):
    from statistical_validation import probability_of_backtest_overfitting
    series = {}
    for name, rows in stream_map.items():
        s, _n = _daily_bucket_frames(rows)
        series[name] = s
    aligned, idx = _align_daily(list(series.values()))
    names = list(series)
    mat = np.column_stack([a.to_numpy(float) for a in aligned])
    out = {'names': names, 'periods': int(len(idx)), 'n_splits': 16}
    try:
        out['cscv_16'] = probability_of_backtest_overfitting(mat, n_splits=16)
        out['pbo'] = out['cscv_16'].get('pbo')
    except Exception as exc:  # noqa: BLE001
        out['pbo'] = None
        out['error'] = f'{type(exc).__name__}: {exc}'
    # per-arm two-column PBO (candidate vs baseline) as a diagnostic
    out['per_arm'] = {}
    for arm, cname, bname in (
            ('V24-T1-C2', 'c2_candidate', 'c2_baseline'),
            ('V24-T1-VOL', 'vol_candidate', 'vol_baseline')):
        if cname not in series or bname not in series:
            continue
        a, _ = _align_daily([series[cname], series[bname]])
        try:
            sub = probability_of_backtest_overfitting(
                np.column_stack([a[0].to_numpy(float),
                                 a[1].to_numpy(float)]), n_splits=16)
            out['per_arm'][arm] = sub
        except Exception as exc:  # noqa: BLE001
            out['per_arm'][arm] = {'error': f'{type(exc).__name__}: {exc}'}
    return out


def _bh_with_ledger(pvals, extra_null_trials):
    """BH over 2 arm p-values plus `extra_null_trials` conservative p=1 rows."""
    from statistical_validation import benjamini_hochberg
    m_total = len(pvals) + int(extra_null_trials)
    full = list(pvals) + [1.0] * int(extra_null_trials)
    bh = benjamini_hochberg(full, q=vc.FDR_Q)
    adj = bh['adjusted_pvalues'][:len(pvals)]
    rej = bh['rejected'][:len(pvals)]
    return {'m': m_total, 'q': vc.FDR_Q,
            'adjusted_pvalues': adj, 'rejected': rej, 'k': bh['k']}


# ---------------------------------------------------------------------------
# portfolio bootstrap and MTM cross-check
# ---------------------------------------------------------------------------
def trades_to_df(rows):
    d = pd.DataFrame(rows)
    if d.empty:
        return d
    d['entry_dt'] = pd.to_datetime(d['entry_ms'], unit='ms', utc=True)
    d['exit_dt'] = pd.to_datetime(d['exit_ms'], unit='ms', utc=True)
    d['exit_available_dt'] = d['exit_dt']
    return d


def portfolio_bootstrap_arm(rows, label):
    import portfolio_bootstrap as pb
    from mc_robustness import optimal_block_length
    df = trades_to_df(rows).sort_values('exit_dt')
    daily = pb.daily_r(df, bucket_hours=24)
    block = float(optimal_block_length(daily.to_numpy())['stationary'])
    res = pb.compound_stats(daily.to_numpy(), vc.RISK_FRAC, vc.BOOT_RUNS,
                            block, vc.DD_LIMIT, seed=vc.SEED)
    return {
        'label': label, 'tool': 'tools/portfolio_bootstrap.py',
        'risk_frac': vc.RISK_FRAC, 'dd_limit': vc.DD_LIMIT,
        'runs': vc.BOOT_RUNS, 'seed': vc.SEED, 'bucket_hours': 24,
        'buckets': int(daily.size), 'block_buckets': block,
        **res,
    }


def mtm_arm(rows, label, raw4_map):
    import portfolio_mtm as pm
    df = trades_to_df(rows)
    if df.empty:
        return {'label': label, 'tool': 'tools/portfolio_mtm.py',
                'error': 'no trades', 'max_dd_mtm': None,
                'complete_data_ok': False}
    old_cache, old_bin, old_cp = pm.CACHE, pm.BINANCE_DIR, pm.candle_paths

    def _cp(pair):
        p = vc.fresh_path(pair, '4h')
        return [str(p)] if p.exists() else []

    pm.CACHE = str(vc.FRESH)
    pm.BINANCE_DIR = str(vc.FRESH)
    pm.candle_paths = _cp
    try:
        res = pm.simulate_book(
            df[['pair', 'side', 'entry', 'exit', 'risk0', 'entry_dt',
                'exit_dt', 'cost_r', 'funding_r', 'r']].copy(),
            [vc.RISK_FRAC], risk_mode='per_trade', leverage=10.0,
            util=0.95, max_positions=5, sizing='equity',
            max_stale_hours=6.0)
    finally:
        pm.CACHE, pm.BINANCE_DIR, pm.candle_paths = old_cache, old_bin, old_cp
    lvl = res['levels'][f'{vc.RISK_FRAC:.4f}']
    quality = res.get('candle_quality') or {}
    complete = bool(quality and all(
        q.get('gaps_gt_1_5h', 0) == 0 and q.get('duplicates_removed', 0) == 0
        and q.get('bars', 0) > 0 for q in quality.values()))
    return {
        'label': label, 'tool': 'tools/portfolio_mtm.py',
        'command': ('tools/portfolio_mtm.py function simulate_book on fresh 4h '
                    'candles; risk=0.005, leverage=10, max_positions=5, '
                    'sizing=equity, max_stale_hours=6'),
        'n_trades': res.get('n_trades'), 'pairs': res.get('pairs'),
        'bars': res.get('bars'),
        'missing_candle_pairs': res.get('missing_candle_pairs'),
        'candle_quality': quality, 'complete_data_ok': complete,
        'risk_frac': vc.RISK_FRAC, 'leverage': 10.0, 'max_positions': 5,
        'max_dd_mtm': lvl.get('max_dd_mtm'),
        'max_dd_realized': lvl.get('max_dd_realized'),
        'max_r_drawdown': lvl.get('max_r_drawdown'),
        'worst_unrealized_fraction': lvl.get('worst_unrealized_fraction'),
        'final_equity': lvl.get('final_equity'),
        'admitted': lvl.get('admitted'), 'skipped': lvl.get('skipped'),
        'gap_losses': lvl.get('gap_losses'),
        'liquidated': lvl.get('liquidated'),
        'peak_open_positions': lvl.get('peak_open_positions'),
        'stale_marks': lvl.get('stale_marks'),
        'late_exits': lvl.get('late_exits'),
        'stale_entries': lvl.get('stale_entries'),
        'exits_worse_than_neg1r': int(sum(1 for t in rows
                                          if float(t['r']) < -1.0)),
        'oracle': {k: v for k, v in (lvl.get('oracle') or {}).items()
                   if k != 'fixed_fraction_replay'},
    }


def portfolio_sim_mtm_arm(rows, label, raw4_map):
    """Full convention MTM cross-check (max_open=5, same-side cap 3,
    block same pair, leverage 10, 4h marks bar_seconds=14400)."""
    import portfolio_sim as ps
    candles = {}
    for p, d in raw4_map.items():
        candles[p] = pd.DataFrame({'ts': d['ts'].astype('int64').to_numpy(),
                                   'close': d['close'].astype(float).to_numpy()})
    tr = []
    for t in rows:
        tr.append(dict(t))
    res = ps.simulate(
        tr, start_equity=1000.0, risk_pct=0.5, max_open=5, leverage=10.0,
        max_total_stop_risk_pct=10.0, max_margin_per_trade_pct=30.0,
        min_notional=5.0, same_side=None, block_same_pair=True,
        candles=candles, max_drawdown_percent=0.0,
        daily_loss_limit_percent=0.0, bar_seconds=14400,
        require_complete_data=True)
    return {
        'label': label, 'tool': 'tools/portfolio_sim.py',
        'validation_ok': bool(res.get('validation_ok')),
        'data_errors': res.get('data_errors') or [],
        'closed': res.get('closed'),
        'return_pct': res.get('return_pct'),
        'final_equity': res.get('final_equity'),
        'max_drawdown_pct': res.get('max_drawdown_pct'),
        'maxdd_dollars': res.get('maxdd_dollars'),
        'rejected': res.get('rejected'),
        'dollar_metrics': res.get('dollar_metrics'),
        'config': {'start_equity': 1000.0, 'risk_pct': 0.5, 'max_open': 5,
                   'leverage': 10.0, 'same_side': 'default', 'block_same_pair': True,
                   'bar_seconds': 14400, 'require_complete_data': True},
    }


# ---------------------------------------------------------------------------
# main run
# ---------------------------------------------------------------------------
def main(argv=None):
    started = datetime.now(timezone.utc)
    ctx = load_inputs()
    meta = ctx['meta']
    quality = ctx['quality']
    # causality proofs before any candidate numbers
    causality = {
        'synthetic_future_ic': vc.synthetic_causality_check(vc.SEED),
        'btc_join': btc_join_check(ctx['btc_ctx']),
    }
    causality['ok'] = bool(causality['synthetic_future_ic']['ok']
                           and causality['btc_join']['ok'])
    truncation = truncation_parity_check(ctx)
    # frozen baselines + parity gate (before candidate evaluation)
    baselines = run_baselines(ctx)
    parity = run_parity(ctx, baselines)
    candidate = run_candidates(ctx) if parity['ok'] else {
        'V24-T1-C2': [], 'V24-T1-VOL': [], 'audits': {}}
    # audit every attached trade context join: ctx_bar_ts + 4h <= entry_ms
    join_violations = 0
    for rows in (baselines['B-C2-FT'], baselines['B-VOL-FT'],
                 baselines['B-C2-reference'], candidate['V24-T1-C2'],
                 candidate['V24-T1-VOL']):
        for t in rows:
            if t.get('ctx_bar_ts') is not None and \
                    int(t['ctx_bar_ts']) + vc.TF4_MS > int(t['entry_ms']):
                join_violations += 1
    causality['trade_context_join_violations'] = join_violations
    causality['ok'] = bool(causality['ok'] and join_violations == 0)

    streams = {
        'c2_candidate': candidate['V24-T1-C2'],
        'c2_baseline': baselines['B-C2-FT'],
        'vol_candidate': candidate['V24-T1-VOL'],
        'vol_baseline': baselines['B-VOL-FT'],
        'b_c2_reference': baselines['B-C2-reference'],
    }
    # metrics per arm
    metrics = {}
    arm_pairs = {
        'V24-T1-C2': ('c2_candidate', 'c2_baseline'),
        'V24-T1-VOL': ('vol_candidate', 'vol_baseline'),
    }
    arm_metrics = {}
    for arm, (cn, bn) in arm_pairs.items():
        cm = build_arm_metrics(streams[cn])
        bm = build_arm_metrics(streams[bn])
        arm_metrics[arm] = {'candidate': cm, 'baseline': bm}
        metrics[arm] = {
            'candidate': cm,
            'baseline': bm,
            'cost_stress': {
                'candidate': _cost_stress(streams[cn]),
                'baseline': _cost_stress(streams[bn]),
            },
        }
    metrics['B-C2-reference'] = {
        'stats': vc.trade_stats(streams['b_c2_reference']),
        'by_side': vc.group_stats(streams['b_c2_reference'],
                                  lambda t: str(t['side']).upper()),
        'by_half': {
            'half1': vc.trade_stats(_split_half(streams['b_c2_reference'], 1)),
            'half2': vc.trade_stats(_split_half(streams['b_c2_reference'], 2)),
        },
        'by_regime': {
            'btc_trend': vc.group_stats(streams['b_c2_reference'],
                                        lambda t: t.get('btc_trend')),
            'btc_reversal': vc.group_stats(streams['b_c2_reference'],
                                           lambda t: t.get('btc_reversal')),
            'btc_vol': vc.group_stats(streams['b_c2_reference'],
                                      lambda t: t.get('btc_vol')),
        },
    }
    # primary calendar-bucket inference per arm
    primary = {}
    for arm, (cn, bn) in arm_pairs.items():
        primary[arm] = primary_inference(streams[cn], streams[bn], arm)
    pvals = [primary[a]['p_primary'] for a in ARMS]
    from statistical_validation import benjamini_hochberg
    bh_two = benjamini_hochberg(pvals, q=vc.FDR_Q)
    bh_ledger_full = _bh_with_ledger(pvals, vc.LEDGER_TRIALS_AFTER - len(pvals))
    for i, arm in enumerate(ARMS):
        primary[arm]['bh_arm'] = {
            'm': bh_two['m'], 'q': vc.FDR_Q,
            'adjusted_p': float(bh_two['adjusted_pvalues'][i]),
            'rejected': bool(bh_two['rejected'][i]),
        }
        primary[arm]['bh_ledger'] = {
            'm': bh_ledger_full['m'], 'q': vc.FDR_Q,
            'adjusted_p': float(bh_ledger_full['adjusted_pvalues'][i]),
            'rejected': bool(bh_ledger_full['rejected'][i]),
        }
    # DSR variance resampling over the 5 tested streams
    var_resampling = _bootstrap_sharpe_variance(streams)
    dsr = {arm: compute_dsr(streams[arm_pairs[arm][0]], var_resampling)
           for arm in ARMS}
    pbo = compute_pbo(streams)
    # portfolio bootstrap + MTM cross-checks for both arms
    boot = {}
    mtm = {}
    psim = {}
    for arm, (cn, bn) in arm_pairs.items():
        boot[arm] = {
            'candidate': portfolio_bootstrap_arm(streams[cn], f'{arm}:candidate'),
            'baseline': portfolio_bootstrap_arm(streams[bn], f'{arm}:baseline'),
        }
        mtm[arm] = {
            'candidate': mtm_arm(streams[cn], f'{arm}:candidate', ctx['raw4']),
            'baseline': mtm_arm(streams[bn], f'{arm}:baseline', ctx['raw4']),
        }
        psim[arm] = {
            'candidate': portfolio_sim_mtm_arm(streams[cn],
                                               f'{arm}:candidate', ctx['raw4']),
            'baseline': portfolio_sim_mtm_arm(streams[bn],
                                              f'{arm}:baseline', ctx['raw4']),
        }
    # evaluate fixed arm gates
    arm_details = {}
    for arm, (cn, bn) in arm_pairs.items():
        arm_details[arm] = _arm_gates(
            streams[cn], streams[bn], arm_metrics[arm]['candidate'],
            arm_metrics[arm]['baseline'], boot=boot[arm], mtm=mtm[arm],
            pbo_global=pbo, dsr=dsr[arm], bh_arm=primary[arm]['bh_arm'],
            primary_inf=primary[arm])
    # top-level gates: all pre-registered gates required for PASS
    common_gates = {
        'data_quality': bool(quality.get('ok')),
        'causality_no_lookahead': bool(causality['ok']),
        'truncation_parity': bool(truncation.get('ok')),
        'baseline_parity_trade_for_trade': bool(parity.get('ok')),
    }
    arm_gate_keys = list(arm_details['V24-T1-C2']['gates'])
    gates = dict(common_gates)
    for k in arm_gate_keys:
        gates[k] = bool(all(arm_details[a]['gates'].get(k) for a in ARMS))
    gates['independent_reproduction'] = bool(
        parity.get('ok') and causality.get('ok') and truncation.get('ok'))
    verdict = 'PASS' if all(bool(v) for v in gates.values()) else 'REJECT'
    failed = [k for k, v in gates.items() if not bool(v)]
    result = {
        'trial_id': 'V24-T1',
        'pre_registration_sha256': meta['pre_registration_sha256'],
        'fresh_manifest_sha256': meta['fresh_manifest_sha256'],
        'fresh_manifest_file_sha256': meta['fresh_manifest_file_sha256'],
        'fresh_data_dir': meta['fresh_dir'],
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'verdict': verdict,
        'verdict_reason': ('all pre-registered gates passed'
                           if verdict == 'PASS' else
                           'failed gates: ' + ', '.join(failed)),
        'gates': {k: bool(v) for k, v in gates.items()},
        'gate_values': {
            'common': common_gates,
            'arms': {a: arm_details[a]['values'] for a in ARMS},
            'failed_gates': failed,
        },
        'arm_gates': {a: arm_details[a]['gates'] for a in ARMS},
        'metrics': metrics,
        'n': {a: {
            'candidate': arm_metrics[a]['candidate']['overall']['n'],
            'baseline': arm_metrics[a]['baseline']['overall']['n'],
        } for a in ARMS},
        'expectancy_r': {a: {
            'candidate': arm_metrics[a]['candidate']['overall']['expectancy_r'],
            'baseline': arm_metrics[a]['baseline']['overall']['expectancy_r'],
        } for a in ARMS},
        'profit_factor': {a: {
            'candidate': arm_metrics[a]['candidate']['overall']['profit_factor'],
            'baseline': arm_metrics[a]['baseline']['overall']['profit_factor'],
        } for a in ARMS},
        'max_drawdown_r': {a: {
            'candidate': arm_metrics[a]['candidate']['overall']['max_drawdown_r'],
            'baseline': arm_metrics[a]['baseline']['overall']['max_drawdown_r'],
        } for a in ARMS},
        'cost_stress': {
            a: {'candidate': _cost_stress(streams[arm_pairs[a][0]]),
                'baseline': _cost_stress(streams[arm_pairs[a][1]])}
            for a in ARMS},
        'statistics': {
            'seed': vc.SEED, 'resamples': vc.BOOT_RUNS,
            'block_length_estimator': 'mc_robustness.optimal_block_length '
                                      '(Politis-White 2004 + Patton-Politis-White 2009), '
                                      'applied to 24h calendar-bucket realised-R series',
            'fdr_q': vc.FDR_Q,
            'ledger_entries_before': vc.LEDGER_ENTRIES_BEFORE,
            'cumulative_trials_after': vc.LEDGER_TRIALS_AFTER,
            'primary_inference': primary,
            'bh_two_arm': bh_two,
            'bh_ledger_105': bh_ledger_full,
            'dsr_variance_resampling': var_resampling,
            'dsr': dsr,
            'pbo': pbo,
        },
        'bootstrap': boot,
        'mtm': mtm,
        'portfolio_sim_mtm': psim,
        'causality': causality,
        'truncation_parity': truncation,
        'parity': parity,
        'data_quality': {
            'ok': quality.get('ok'),
            'errors': quality.get('errors', []),
            'pairs': {p: {
                'ok': quality['pairs'][p]['ok'],
                'errors': quality['pairs'][p]['errors'],
                'validation_1h': quality['pairs'][p]['validation_1h'],
                'validation_4h': quality['pairs'][p]['validation_4h'],
                'funding_validation': quality['pairs'][p]['funding_validation'],
                'resample_match': quality['pairs'][p]['resample_match'],
            } for p in vc.PAIRS},
            'context': quality.get('context'),
        },
        'audits': {
            'baselines': baselines['audits'],
            'candidates': candidate.get('audits'),
        },
        'ledger': {
            'entries_before': vc.LEDGER_ENTRIES_BEFORE,
            'new_arms_this_trial': 2,
            'cumulative_after': vc.LEDGER_TRIALS_AFTER,
            'source': 'research/external_tech/evidence/v22/audit_register.json '
                      '(103 entries) + 2 pre-registered V24-T1 arms',
        },
        'command': REPRODUCTION_COMMAND,
        'reproduction_command': REPRODUCTION_COMMAND,
        'tests_command': ('cd /home/ubuntu/vizhi-autonomous/sandboxes/T1/'
                          'implementation-36fc56cf && VIZHI_FRESH_DATA=/tmp/data/fresh '
                          '/home/ubuntu/edge/.venv/bin/python -m pytest '
                          'tests/test_v24_t1.py -q'),
        'elapsed_seconds': round((datetime.now(timezone.utc) - started).total_seconds(), 3),
    }
    EVID.mkdir(parents=True, exist_ok=True)
    (EVID / 'result.json').write_text(
        json.dumps(result, indent=2, default=str) + '\n')
    write_report(result, arm_metrics)
    print(json.dumps({
        'verdict': verdict, 'failed_gates': failed,
        'C2': result['n']['V24-T1-C2'],
        'VOL': result['n']['V24-T1-VOL'],
        'C2_exp': result['expectancy_r']['V24-T1-C2'],
        'VOL_exp': result['expectancy_r']['V24-T1-VOL'],
        'result': str(EVID / 'result.json'),
    }, indent=2))
    return 0


def _fmt(v, nd=4):
    if v is None:
        return 'NA'
    if isinstance(v, bool):
        return 'true' if v else 'false'
    if isinstance(v, float):
        return f'{v:.{nd}f}'
    return str(v)


def write_report(result, arm_metrics):
    lines = []
    lines.append('# V24-T1 result — C2/VOL causal BTC regime/side guard')
    lines.append('')
    lines.append(f"- Trial ID: `V24-T1`")
    lines.append(f"- Generated UTC: {result['generated_utc']}")
    lines.append(f"- Pre-registration SHA-256: `{result['pre_registration_sha256']}`")
    lines.append(f"- Fresh manifest SHA-256: `{result['fresh_manifest_sha256']}`")
    lines.append(f"- Verdict: **{result['verdict']}**")
    lines.append(f"- Reason: {result['verdict_reason']}")
    lines.append('- Fresh data: `/tmp/data/fresh` (read-only), validated manifest '
                 '`research/external_tech/evidence/v24/T1/DATA_MANIFEST_T1.json`')
    lines.append('- Rules: frozen C2 `trend_pullback` and frozen V19 gate-first '
                 '`VOL_EXPANSION_4H` + funding tailwind (`carry >= +0.00005`), '
                 '7 bps/side fee, all settled funding events in hold, next 4h open, '
                 'stop-first/gap-at-open.')
    lines.append('- Single fixed guard G: reject SHORT entry when causal '
                 '`btc_trend == bull` OR `btc_reversal == reversal_up`; '
                 'fail closed on missing/undefined BTC context; LONG unfiltered.')
    lines.append('')
    lines.append('## Fixed gates')
    lines.append('')
    lines.append('| Gate | Result |')
    lines.append('|---|---|')
    for k, v in result['gates'].items():
        lines.append(f'| {k} | {_fmt(bool(v))} |')
    lines.append('')
    lines.append('## Primary metrics (fresh T1, full window, net of costs)')
    lines.append('')
    lines.append('| Arm | n cand/base | exp R cand/base | PF cand/base | '
                 'total R cand/base | maxDD R cand/base | win% cand/base |')
    lines.append('|---|---:|---:|---:|---:|---:|---:|')
    for arm in ARMS:
        c = arm_metrics[arm]['candidate']['overall']
        b = arm_metrics[arm]['baseline']['overall']
        lines.append(
            f"| {arm} | {c['n']}/{b['n']} | "
            f"{_fmt(c['expectancy_r'])}/{_fmt(b['expectancy_r'])} | "
            f"{_fmt(c['profit_factor'])}/{_fmt(b['profit_factor'])} | "
            f"{_fmt(c['total_r'],2)}/{_fmt(b['total_r'],2)} | "
            f"{_fmt(c['max_drawdown_r'],2)}/{_fmt(b['max_drawdown_r'],2)} | "
            f"{_fmt(c['win_pct'],2)}/{_fmt(b['win_pct'],2)} |")
    ref = result['metrics']['B-C2-reference']['stats']
    lines.append(f"| B-C2-reference (no funding filter) | {ref['n']}/- | "
                 f"{_fmt(ref['expectancy_r'])}/- | {_fmt(ref['profit_factor'])}/- | "
                 f"{_fmt(ref['total_r'],2)}/- | {_fmt(ref['max_drawdown_r'],2)}/- | "
                 f"{_fmt(ref['win_pct'],2)}/- |")
    lines.append('')
    lines.append('## Side split and chronological halves')
    lines.append('')
    lines.append('| Arm | Side | n | exp R | PF | maxDD R |')
    lines.append('|---|---|---:|---:|---:|---:|')
    for arm in ARMS:
        for side in ('LONG', 'SHORT'):
            for role in ('candidate', 'baseline'):
                st = arm_metrics[arm][role].get('by_side', {}).get(side, {})
                lines.append(f"| {arm} {role} | {side} | {st.get('n', 0)} | "
                             f"{_fmt(st.get('expectancy_r'))} | "
                             f"{_fmt(st.get('profit_factor'))} | "
                             f"{_fmt(st.get('max_drawdown_r'),2)} |")
    lines.append('')
    lines.append('| Arm | Half | n cand/base | exp R cand/base |')
    lines.append('|---|---|---:|---:|')
    for arm in ARMS:
        for half in ('half1', 'half2'):
            c = arm_metrics[arm]['candidate']['by_half'][half]['stats']
            b = arm_metrics[arm]['baseline']['by_half'][half]['stats']
            lines.append(f"| {arm} | {half} | {c['n']}/{b['n']} | "
                         f"{_fmt(c['expectancy_r'])}/{_fmt(b['expectancy_r'])} |")
    lines.append('')
    lines.append('## Cost stress (7 / 14 / 21 bps per side)')
    lines.append('')
    lines.append('| Arm | Role | 1x exp/PF | 2x exp/PF | 3x exp/PF/total R |')
    lines.append('|---|---|---:|---:|---:|')
    for arm in ARMS:
        for role in ('candidate', 'baseline'):
            cs = result['cost_stress'][arm][role]
            s1, s2, s3 = cs['1x'], cs['2x'], cs['3x']
            lines.append(f"| {arm} | {role} | "
                         f"{_fmt(s1['expectancy_r'])}/{_fmt(s1['profit_factor'])} | "
                         f"{_fmt(s2['expectancy_r'])}/{_fmt(s2['profit_factor'])} | "
                         f"{_fmt(s3['expectancy_r'])}/{_fmt(s3['profit_factor'])}/{_fmt(s3['total_r'],2)} |")
    lines.append('')
    lines.append('## Regime buckets (candidate / baseline n, expectancy R)')
    lines.append('')
    lines.append('| Dimension | Bucket | C2 cand/base | VOL cand/base |')
    lines.append('|---|---|---:|---:|')
    for dim in ('btc_trend', 'btc_reversal', 'btc_vol', 'pair_trend'):
        buckets = sorted(set(
            list(arm_metrics['V24-T1-C2']['candidate']['by_regime'][dim]) +
            list(arm_metrics['V24-T1-C2']['baseline']['by_regime'][dim])))
        for bkt in buckets:
            vals = []
            for arm in ARMS:
                c = arm_metrics[arm]['candidate']['by_regime'][dim].get(bkt, {})
                b = arm_metrics[arm]['baseline']['by_regime'][dim].get(bkt, {})
                vals.append(f"{c.get('n', 0)}/{b.get('n', 0)}: "
                            f"{_fmt(c.get('expectancy_r'))}/{_fmt(b.get('expectancy_r'))}")
            lines.append(f'| {dim} | {bkt} | {vals[0]} | {vals[1]} |')
    lines.append('')
    lines.append('## Statistical accounting')
    lines.append('')
    lines.append(f"- Seed `{result['statistics']['seed']}`, "
                 f"{result['statistics']['resamples']} stationary-bootstrap resamples, "
                 f"block length via `{result['statistics']['block_length_estimator']}`.")
    for arm in ARMS:
        p = result['statistics']['primary_inference'][arm]
        d = result['statistics']['dsr'][arm]
        lines.append(f"- {arm}: candidate exp {_fmt(p['effect_expectancy_r'])}, "
                     f"CI95 [{_fmt(p['ci95_candidate_exp_r'][0])}, "
                     f"{_fmt(p['ci95_candidate_exp_r'][1])}], "
                     f"p(>0)={_fmt(p['p_value_candidate_gt_zero'],6)}, "
                     f"diff vs baseline {_fmt(p['effect_diff_r'])}, "
                     f"CI95 [{_fmt(p['ci95_diff_r'][0])}, {_fmt(p['ci95_diff_r'][1])}], "
                     f"p(diff>0)={_fmt(p['p_value_candidate_gt_baseline'],6)}, "
                     f"p_primary={_fmt(p['p_primary'],6)}, "
                     f"BH2 adj p={_fmt(p['bh_arm']['adjusted_p'],6)}, "
                     f"ledger-105 adj p={_fmt(p['bh_ledger']['adjusted_p'],6)}, "
                     f"DSR={_fmt(d.get('dsr'))}, PBO={_fmt(result['statistics']['pbo'].get('pbo'))}.")
    lines.append('')
    lines.append(f"- DSR variance resampling: pooled_var_sr="
                 f"{_fmt(result['statistics']['dsr_variance_resampling']['pooled_var_sr'],8)}, "
                 f"n_trials={result['statistics']['cumulative_trials_after']}.")
    lines.append(f"- CSCV PBO (16 blocks, daily buckets, 5 tested streams): "
                 f"{_fmt(result['statistics']['pbo'].get('pbo'))}; "
                 f"periods={result['statistics']['pbo'].get('periods')}.")
    lines.append('')
    lines.append('## Portfolio bootstrap and MTM cross-check')
    lines.append('')
    lines.append('| Arm | Role | P(DD>=15%) bootstrap | DD p50/p95 | MTM max DD | '
                 'MTM realised DD | exits < -1R | peak open |')
    lines.append('|---|---|---:|---:|---:|---:|---:|---:|')
    for arm in ARMS:
        for role in ('candidate', 'baseline'):
            b = result['bootstrap'][arm][role]
            m = result['mtm'][arm][role]
            lines.append(f"| {arm} | {role} | "
                         f"{_fmt(b.get('prob_dd_ge_limit'))} | "
                         f"{_fmt(b.get('dd_p50'))}/{_fmt(b.get('dd_p95'))} | "
                         f"{_fmt(m.get('max_dd_mtm'))} | "
                         f"{_fmt(m.get('max_dd_realized'))} | "
                         f"{m.get('exits_worse_than_neg1r')} | "
                         f"{m.get('peak_open_positions')} |")
    lines.append('')
    lines.append('Portfolio-bootstrap: `tools/portfolio_bootstrap.py` '
                 '`compound_stats` on 24h calendar buckets, risk 0.5%/trade, '
                 'dd_limit 0.15, seed 20261221, 2000 resamples. '
                 'MTM: `tools/portfolio_mtm.py` `simulate_book` on fresh 4h '
                 'candles, risk 0.005, max_positions=5, leverage=10, '
                 'sizing=equity, complete-data check; supplementary full '
                 'convention `tools/portfolio_sim.py` cross-check is in result.json.')
    lines.append('')
    lines.append('## Data quality, causality and parity')
    lines.append('')
    lines.append(f"- Fresh pairs passing data-quality gate: "
                 f"{sum(1 for p in vc.PAIRS if result['data_quality']['pairs'][p]['ok'])}/8; "
                 f"context BTC 4h ok: {_fmt(result['data_quality']['context']['ok'])}.")
    lines.append(f"- Synthetic future-return IC: "
                 f"{result['causality']['synthetic_future_ic']['contemporaneous_feature_ic_vs_future']} "
                 f"/ {result['causality']['synthetic_future_ic']['causal_ema_feature_ic_vs_future']} "
                 f"(threshold 0.10); BTC join boundary ok: "
                 f"{_fmt(result['causality']['btc_join']['boundary_ok'])}.")
    lines.append(f"- Truncation parity: {_fmt(result['truncation_parity']['ok'])} "
                 f"({len(result['truncation_parity']['cuts'])} cuts on {result['truncation_parity']['pair']}).")
    lines.append(f"- Baseline trade-for-trade parity vs frozen reference: "
                 f"{_fmt(result['parity']['ok'])} "
                 f"({sum(1 for c in result['parity']['checks'] if c['ok'])}/"
                 f"{len(result['parity']['checks'])} pair/stream checks).")
    lines.append('')
    lines.append('## Reproduction')
    lines.append('')
    lines.append('```bash')
    lines.append(result['command'])
    lines.append(result['tests_command'])
    lines.append('```')
    lines.append('')
    lines.append('No strategy, config, risk limit, paper state or service was touched. '
                 'Research-only; any candidate promotion requires separate owner approval.')
    lines.append('')
    (EVID / 'T1_RESULT.md').write_text('\n'.join(lines) + '\n')


if __name__ == '__main__':
    raise SystemExit(main())
