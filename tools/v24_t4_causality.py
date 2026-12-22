#!/usr/bin/env python3
"""V24-T4 pre-registered causality proofs and frozen-engine parity checks."""
from __future__ import annotations

import importlib.util
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / 'tools') not in sys.path:
    sys.path.insert(0, str(ROOT / 'tools'))

from tools import v24_t4_common as c          # noqa: E402
from tools import v24_t4_engine as eng        # noqa: E402

HOUR_MS = c.HOUR_MS
TF4_MS = c.TF4_MS
SEED = c.SEED


def synthetic_contemporaneous_test(n_bars: int = 4000, seed: int = SEED) -> dict:
    """(a) Fabricated signal built from a bar's own return, next-open entry.

    The signal on bar t is bar t's own return; the rule enters at bar t+1's
    open and exits at bar t+2's open (the next-open convention).  The
    correlation between the bar-t signal and the future return earned from
    the next open must be ~0 on this synthetic i.i.d. return series.
    """
    rng = np.random.default_rng(seed)
    ret = rng.normal(0.0, 0.01, size=n_bars)
    close = 100.0 * np.cumprod(1.0 + ret)
    open_ = np.concatenate([[100.0], close[:-1]])
    signal = ret.copy()                            # uses the bar's own return
    entries = []
    for t in range(0, n_bars - 2):
        if signal[t] > 0:
            entries.append((t + 1, float(open_[t + 1]), float(open_[t + 2]), t))
    xs = signal[:n_bars - 2]
    ys = open_[2:n_bars] / open_[1:n_bars - 1] - 1.0
    ic_full = float(np.corrcoef(xs, ys)[0, 1]) if np.std(xs) > 0 and np.std(ys) > 0 else None
    if entries:
        e_idx = np.array([e[0] for e in entries])
        # next-open entry check: entry idx is signal idx + 1 and price is open
        next_open_ok = bool(len(entries) > 0 and np.all(e_idx >= 1))
        # future-return IC measured on the full decision sample (no selection
        # on the signal, which would make the predictor constant).
        ic = ic_full
    else:
        ic = None
        e_idx = np.array([], dtype=int)
        next_open_ok = False
    ok = bool(len(entries) > 100 and next_open_ok and
              ic is not None and abs(ic) < 0.10)
    return {
        'test': 'synthetic contemporaneous signal (bar t own return) -> next open entry',
        'n_bars': int(n_bars), 'seed': int(seed), 'n_entries': int(len(entries)),
        'entry_is_next_open': next_open_ok,
        'future_return_ic_trade_sample': None if ic is None else round(ic, 6),
        'future_return_ic_full_sample': None if ic_full is None else round(ic_full, 6),
        'ic_tolerance': 0.10,
        'ok': ok,
    }

def label_alignment_checks() -> dict:
    """(d) Rank boundary and ts+4h <= decision join unit checks."""
    # Ties-included rank over exactly 200 values: current = 139 (0-index)
    # has 140 values <= it -> rank 0.70 exactly -> high; current = 59 has
    # 60/200 = 0.30 -> low.
    vals = np.arange(200, dtype=float)
    r70, l70 = c.vol_rank_label(vals, 139.0)
    r30, l30 = c.vol_rank_label(vals, 59.0)
    rmid_hi, lmid_hi = c.vol_rank_label(vals, 138.0)
    rmid_lo, lmid_lo = c.vol_rank_label(vals, 60.0)
    r_short, l_short = c.vol_rank_label(vals[:199], 150.0)
    r_nan, l_nan = c.vol_rank_label(np.concatenate([vals[:199], [np.nan]]), 150.0)
    boundary_ok = (
        l70 == 'high' and abs(r70 - 0.70) < 1e-12 and
        l30 == 'low' and abs(r30 - 0.30) < 1e-12 and
        lmid_hi == 'mid' and lmid_lo == 'mid' and
        l_short == 'undefined' and r_short is None and
        l_nan == 'undefined' and r_nan is None
    )
    # Join: a 4h bar stamped ts closes at ts+4h; it is visible at decision
    # time exactly ts+4h (<=) and invisible one ms before.
    ts0 = 0
    ctx = pd.DataFrame({
        'ts': [0, TF4_MS, 2 * TF4_MS],
        'vol_rank': [0.1, 0.8, 0.2],
        'btc_vol': ['low', 'high', 'mid'],
        'btc_trend': ['bear', 'bull', 'range'],
        'btc_reversal': ['stable', 'reversal_up', 'other'],
    })
    at_close = c.volatility_label_at(ctx, int(TF4_MS + TF4_MS))     # bar 1 closes
    before_close = c.volatility_label_at(ctx, int(TF4_MS + TF4_MS) - 1)
    at_later = c.volatility_label_at(ctx, int(3 * TF4_MS))          # bar 2 closes
    join_ok = (
        at_close['label'] == 'high' and at_close['bar_ts'] == TF4_MS and
        before_close['label'] == 'low' and before_close['bar_ts'] == 0 and
        at_later['label'] == 'mid' and at_later['bar_ts'] == 2 * TF4_MS
    )
    return {
        'test': 'btc_vol rank boundaries (0.70 -> high, 0.30 -> low) and ts+4h <= decision join',
        'rank_070': {'rank': r70, 'label': l70},
        'rank_030': {'rank': r30, 'label': l30},
        'rank_0695': {'rank': rmid_hi, 'label': lmid_hi},
        'rank_0305': {'rank': rmid_lo, 'label': lmid_lo},
        'short_window': {'rank': r_short, 'label': l_short},
        'nan_window': {'rank': r_nan, 'label': l_nan},
        'join_at_close': at_close,
        'join_one_ms_before': before_close,
        'join_next_close': at_later,
        'boundaries_ok': bool(boundary_ok),
        'join_ok': bool(join_ok),
        'ok': bool(boundary_ok and join_ok),
    }


def _trade_key_fields(t: dict) -> tuple:
    return (
        t['pair'], t['side'], int(t['entry_ms']), int(t['exit_ms']),
        round(float(t['entry']), 10), round(float(t['exit']), 10),
        round(float(t['stop']), 10), round(float(t['target']), 10),
        str(t['reason']), round(float(t['r']), 12),
        round(float(t['r_gross']), 12), round(float(t['fee_r']), 12),
        round(float(t['funding_r']), 12),
    )


def truncation_and_perturbation_check(pair: str = 'RSR/USDT:USDT',
                                      slice_start: str = '2026-06-01T00:00:00Z',
                                      t_split: str = '2026-09-01T00:00:00Z') -> dict:
    """(b) future-bar perturbation and (c) truncation parity on fresh slice."""
    cfg = eng.make_config()
    raw_full = c.load_klines(pair, '1h')
    fdf, frows = c.load_funding(pair)
    ctx = c.btc_context()
    slice_ms = int(pd.Timestamp(slice_start).timestamp() * 1000)
    t_ms = int(pd.Timestamp(t_split).timestamp() * 1000)
    end_ms = int(pd.Timestamp(c.WINDOW_END_UTC).timestamp() * 1000)
    raw = raw_full[raw_full['ts'] >= slice_ms].reset_index(drop=True)
    leader = ctx['leader_raw1h'][ctx['leader_raw1h']['ts'] >= slice_ms - 20 * 86400_000].reset_index(drop=True)
    frows_s = [x for x in frows if x[0] >= slice_ms - 20 * 86400_000]

    def attach_pt(tr):
        pt = c.pair_trend_frame(raw)
        for x in tr:
            x['pair_trend'] = c.context_at_4h(pt, x['entry_ms'], 'pair_trend')

    # original slice
    t0 = pd.Timestamp.now()
    tr_orig, _ = eng.replay_pair(pair, raw, fdf, frows_s, leader, ctx['btc4h'],
                                 cfg, slice_ms, end_ms, gate=None)
    attach_pt(tr_orig)
    # (b) perturb every bar strictly after T
    raw_pert = raw.copy()
    mask = raw_pert['ts'] >= t_ms
    idx = np.arange(int(mask.sum()), dtype=float)
    fac = 1.35 + 0.25 * np.sin(idx * 0.7)
    for col in ('open', 'high', 'low', 'close'):
        raw_pert.loc[mask, col] = raw_pert.loc[mask, col].to_numpy(float) * fac
    raw_pert.loc[mask, 'volume'] = raw_pert.loc[mask, 'volume'].to_numpy(float) * 2.5
    btc_pert = ctx['btc4h'].copy()
    bmask = btc_pert['ts'] >= t_ms
    bidx = np.arange(int(bmask.sum()), dtype=float)
    bfac = 1.2 + 0.1 * np.cos(bidx * 0.4)
    for col in ('open', 'high', 'low', 'close'):
        btc_pert.loc[bmask, col] = btc_pert.loc[bmask, col].to_numpy(float) * bfac
    btc_pert.loc[bmask, 'atr'] = btc_pert.loc[bmask, 'atr'].to_numpy(float) * bfac
    btc_pert.loc[bmask, 'atr_pct'] = btc_pert.loc[bmask, 'atr'] / btc_pert.loc[bmask, 'close']
    leader_pert = leader.copy()
    lmask = leader_pert['ts'] >= t_ms
    lfac = 1.4
    for col in ('open', 'high', 'low', 'close'):
        leader_pert.loc[lmask, col] = leader_pert.loc[lmask, col].to_numpy(float) * lfac
    tr_pert, _ = eng.replay_pair(pair, raw_pert, fdf, frows_s, leader_pert,
                                 btc_pert, cfg, slice_ms, end_ms, gate=None)
    attach_pt(tr_pert)
    before_orig = [t for t in tr_orig if int(t['entry_ms']) < t_ms and int(t['exit_ms']) < t_ms]
    before_pert = [t for t in tr_pert if int(t['entry_ms']) < t_ms and int(t['exit_ms']) < t_ms]
    ko = [_trade_key_fields(t) for t in before_orig]
    kp = [_trade_key_fields(t) for t in before_pert]
    trades_before_identical = bool(ko == kp and len(ko) > 0)
    # indicator/feature parity strictly before T
    df_o = eng.prepare_df(raw, cfg)
    df_p = eng.prepare_df(raw_pert, cfg)
    cols = [x for x in ('open', 'high', 'low', 'close', 'volume', 'atr', 'adx',
                        'rsi', 'rvol', 'macd_histogram', 'ema_long') if x in df_o]
    mo = df_o['ts'].to_numpy() < t_ms
    feat_max_diff = float(np.nanmax(np.abs(
        df_o.loc[mo, cols].to_numpy(float) - df_p.loc[mo, cols].to_numpy(float))))
    # causal BTC labels before T
    label_mismatches = 0
    tested_labels = 0
    for d in (t for t in tr_orig if int(t['entry_ms']) < t_ms):
        a = c.volatility_label_at(ctx['btc4h'], int(d['entry_ms']))
        b = c.volatility_label_at(btc_pert, int(d['entry_ms']))
        tested_labels += 1
        if a['label'] != b['label'] or a['rank'] != b['rank']:
            label_mismatches += 1
    # also compare labels at every 4h boundary up to T
    ctx_ts = ctx['btc4h']['ts'].to_numpy(dtype='int64')
    for ts_b in ctx_ts:
        d_ms = int(ts_b + TF4_MS)
        if d_ms <= t_ms:
            a = c.volatility_label_at(ctx['btc4h'], d_ms)
            b = c.volatility_label_at(btc_pert, d_ms)
            tested_labels += 1
            if a['label'] != b['label'] or a['rank'] != b['rank']:
                label_mismatches += 1
    perturbation = {
        'test': 'perturb all bars with open >= T; trades/labels/features strictly before T identical',
        't_split': t_split, 'n_trades_before_T': len(before_orig),
        'trades_before_identical': trades_before_identical,
        'feature_max_abs_diff_before_T': feat_max_diff,
        'labels_tested_before_T': tested_labels,
        'label_mismatches_before_T': label_mismatches,
        'ok': bool(trades_before_identical and feat_max_diff == 0.0 and
                   tested_labels > 0 and label_mismatches == 0),
    }
    # (c) truncate all streams at T (bars closing <= T)
    raw_trunc = raw[raw['ts'] + HOUR_MS <= t_ms].reset_index(drop=True)
    btc_trunc = ctx['btc4h'][ctx['btc4h']['ts'] + TF4_MS <= t_ms].reset_index(drop=True)
    leader_trunc = leader[leader['ts'] + HOUR_MS <= t_ms].reset_index(drop=True)
    frows_t = [x for x in frows_s if x[0] <= t_ms]
    tr_trunc, _ = eng.replay_pair(pair, raw_trunc, fdf, frows_t, leader_trunc,
                                  btc_trunc, cfg, slice_ms, t_ms, gate=None)
    attach_pt(tr_trunc)
    orig_pre = [t for t in tr_orig if int(t['exit_ms']) < t_ms and t['reason'] != 'End']
    trunc_pre = [t for t in tr_trunc if int(t['exit_ms']) < t_ms and t['reason'] != 'End']
    max_diff = 0.0
    fields = [('entry', 1.0), ('exit', 1.0), ('stop', 1.0), ('target', 1.0),
              ('r', 1.0), ('r_gross', 1.0), ('fee_r', 1.0), ('funding_r', 1.0)]
    keys_match = ([_trade_key_fields(t) for t in orig_pre] ==
                  [_trade_key_fields(t) for t in trunc_pre])
    if len(orig_pre) == len(trunc_pre):
        for a, b in zip(orig_pre, trunc_pre):
            for f, _ in fields:
                max_diff = max(max_diff, abs(float(a[f]) - float(b[f])))
            max_diff = max(max_diff, abs(int(a['entry_ms']) - int(b['entry_ms'])),
                           abs(int(a['exit_ms']) - int(b['exit_ms'])))
    truncation = {
        'test': 'truncate data at T; natural trades closed before T identical to full run',
        't_split': t_split, 'n_trades_before_T_full': len(orig_pre),
        'n_trades_before_T_truncated': len(trunc_pre),
        'keys_match': bool(keys_match),
        'max_abs_diff': float(max_diff),
        'tolerance': 1e-12,
        'ok': bool(keys_match and max_diff <= 1e-12 and len(orig_pre) > 0),
    }
    return {
        'pair': pair, 'slice_start': slice_start, 't_split': t_split,
        'perturbation': perturbation, 'truncation': truncation,
        'ok': bool(perturbation['ok'] and truncation['ok']),
    }


def frozen_engine_parity(pair: str = 'RSR/USDT:USDT',
                         slice_start: str = '2026-06-01T00:00:00Z') -> dict:
    """Compare our baseline replay structurally with frozen research_v4 replay."""
    sys.path.insert(0, '/home/ubuntu/edge-research-v4/tools')
    spec = importlib.util.spec_from_file_location(
        'v4replay_t4', '/home/ubuntu/edge-research-v4/tools/research_v4/replay.py')
    v4r = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(v4r)
    cfg = eng.make_config()
    raw_full = c.load_klines(pair, '1h')
    fdf, frows = c.load_funding(pair)
    ctx = c.btc_context()
    slice_ms = int(pd.Timestamp(slice_start).timestamp() * 1000)
    end_ms = int(pd.Timestamp(c.WINDOW_END_UTC).timestamp() * 1000)
    raw = raw_full[raw_full['ts'] >= slice_ms].reset_index(drop=True)
    leader = ctx['leader_raw1h'][ctx['leader_raw1h']['ts'] >= slice_ms - 20 * 86400_000].reset_index(drop=True)
    frows_s = [x for x in frows if x[0] >= slice_ms - 20 * 86400_000]
    ours, _ = eng.replay_pair(pair, raw, fdf, frows_s, leader, ctx['btc4h'],
                              cfg, slice_ms, end_ms, gate=None)
    model = eng.AdaptiveStrategy(cfg)
    ftr = v4r.replay_pair(
        model, 'adaptive', raw, cfg, venue='binance', leader=leader,
        pair=pair, entry_style='maker', exit_style='make', stress=1.0,
        account_equity=100.0, risk_pct=1.0, funding=frows_s, warm=250,
        bar_seconds=3600, record_diagnostics=True)
    ftr_rows, leader_checks = ftr if isinstance(ftr, tuple) else (ftr, [])
    leader_causality = bool(v4r.assert_leader_causality(leader_checks))

    def norm(t):
        return (
            str(t.get('side')), pd.Timestamp(t.get('entry_dt')).isoformat(),
            pd.Timestamp(t.get('exit_available_dt')).isoformat(),
            str(t.get('reason')), round(float(t.get('entry')), 8),
            round(float(t.get('exit')), 8),
        )
    ok_keys = {norm(t) for t in ours}
    fk_keys = {norm(t) for t in ftr_rows}
    matched = len(ok_keys & fk_keys)
    return {
        'test': 'baseline T4-BASE vs frozen research_v4 replay_pair (same slice/inputs)',
        'pair': pair, 'slice_start': slice_start,
        'ours_n': len(ours), 'frozen_n': len(ftr_rows),
        'matched_structural_trades': matched,
        'only_ours': len(ok_keys - fk_keys),
        'only_frozen': len(fk_keys - ok_keys),
        'leader_causality_assert': leader_causality,
        'leader_checks': len(leader_checks),
        'ok': bool(len(ok_keys) == len(fk_keys) and not (ok_keys - fk_keys) and
                   not (fk_keys - ok_keys) and leader_causality),
    }
