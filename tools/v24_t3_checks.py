#!/usr/bin/env python3
"""V24-T3 causality / parity / truncation checks (pre-registration §2.3)."""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

from tools.v24_t3_core import (  # noqa: E402
    FEES, HOUR_MS, PAIRS, SEED, TF4_MS, WARMUP, build_c2_state,
    last_funding_le, leg_accounting, replay_pair,
)


def _trade_key(t):
    return (t['pair'], t['side'], t['entry_dt'], t['exit_available_dt'],
            t['reason'])


def _cmp_fields(a, b, fields):
    diffs = []
    for f in fields:
        va, vb = a[f], b[f]
        if isinstance(va, (bool, np.bool_)) or isinstance(vb, (bool, np.bool_)):
            if bool(va) != bool(vb):
                diffs.append({'field': f, 'a': va, 'b': vb})
        elif isinstance(va, str) or isinstance(vb, str):
            if str(va) != str(vb):
                diffs.append({'field': f, 'a': va, 'b': vb})
        elif va is None or vb is None:
            if va != vb:
                diffs.append({'field': f, 'a': va, 'b': vb})
        else:
            d = abs(float(va) - float(vb))
            if d > 1e-9:
                diffs.append({'field': f, 'a': float(va), 'b': float(vb),
                              'diff': d})
    return diffs


NUM_FIELDS = ['entry', 'exit', 'risk0', 'target', 'stop', 'r_gross', 'fee_r',
              'funding_r', 'r', 'px1', 'px2', 'leg1_r', 'leg2_r']
STR_FIELDS = ['entry_dt', 'exit_available_dt', 'partial_exit_available_dt',
              'reason']
BOOL_FIELDS = ['partial_filled', 'gap_through_stop', 'gap_through_target']
ALL_FIELDS = NUM_FIELDS + STR_FIELDS + BOOL_FIELDS


def identical_entries_check(base, cand):
    bk = {_trade_key(t): t for t in base}
    ck = {_trade_key(t): t for t in cand}
    missing = sorted(set(bk) - set(ck))
    extra = sorted(set(ck) - set(bk))
    diffs = []
    for k in set(bk) & set(ck):
        a, b = bk[k], ck[k]
        for f in ('entry', 'risk0', 'stop', 'target', 'entry_dt', 'exit_available_dt'):
            va, vb = a[f], b[f]
            if isinstance(va, str) or isinstance(vb, str):
                if str(va) != str(vb):
                    diffs.append({'key': list(k), 'field': f})
            elif abs(float(va) - float(vb)) > 1e-12:
                diffs.append({'key': list(k), 'field': f,
                              'diff': abs(float(va) - float(vb))})
    return {
        'baseline_n': len(base), 'candidate_n': len(cand),
        'matched_keys': len(set(bk) & set(ck)),
        'missing': len(missing), 'extra': len(extra), 'value_diffs': len(diffs),
        'examples': diffs[:5],
        'ok': len(missing) == 0 and len(extra) == 0 and len(diffs) == 0,
    }


def next_open_entry_check(trades):
    """entry_ts == signal_bar_ts + 4h for 100% of trades."""
    bad = 0
    for t in trades:
        if int(t['entry_ms']) != int(t['signal_bar_ts']) + TF4_MS:
            bad += 1
    return {'n': len(trades), 'bad': int(bad),
            'all_next_open': bool(bad == 0 and len(trades) > 0),
            'rule': 'entry_ts == signal_bar_ts + 4h'}


def truncation_parity(data, base_by_pair, cand_by_pair,
                      fractions=(0.7, 0.8, 0.9), pairs=None):
    """Replay on data truncated at 3 cutoffs; compare trades exited <= cutoff."""
    results = []
    all_ok = True
    for pair in (pairs or PAIRS):
        pv = data['pairs'][pair]
        d = pv['d4']
        funding = pv['funding_list']
        n = len(d)
        for frac in fractions:
            ncut = int(n * frac)
            if ncut <= WARMUP + 5:
                continue
            dcut = d.iloc[:ncut].reset_index(drop=True)
            cutoff_dt = pd.Timestamp(d['dt'].iloc[ncut - 1]) + pd.Timedelta(hours=4)
            cutoff_ms = int(cutoff_dt.timestamp() * 1000)
            arm_out = {}
            for arm, full_rows in (('baseline', base_by_pair[pair]),
                                   ('candidate', cand_by_pair[pair])):
                cut_rows = replay_pair(pair, dcut, funding, arm=arm)
                full_f = [t for t in full_rows if int(t['exit_ms']) <= cutoff_ms]
                fm = {_trade_key(t): t for t in full_f}
                cm = {_trade_key(t): t for t in cut_rows}
                missing = sorted(set(fm) - set(cm))
                diffs = []
                max_diff = 0.0
                for k in sorted(set(fm) & set(cm)):
                    dd = _cmp_fields(fm[k], cm[k], ALL_FIELDS)
                    for x in dd:
                        max_diff = max(max_diff, float(x.get('diff', 0.0)))
                    diffs.extend([{'key': list(k), **x} for x in dd])
                extra_boundary = []
                extra_nonboundary = []
                full_all_keys = {_trade_key(t) for t in full_rows}
                for k, t in cm.items():
                    if k in fm:
                        continue
                    if k in full_all_keys:
                        # full trade exits after the cutoff; truncation forced
                        # an earlier End of Data at the boundary
                        extra_boundary.append(list(k))
                    elif t['reason'] == 'End of Data' and int(t['exit_ms']) == cutoff_ms:
                        extra_boundary.append(list(k))
                    else:
                        extra_nonboundary.append(list(k))
                ok = (not missing and not diffs and not extra_nonboundary
                      and len(fm) > 0)
                all_ok = all_ok and ok
                arm_out[arm] = {
                    'n_full_filtered': len(fm), 'n_cut_total': len(cut_rows),
                    'matched': len(set(fm) & set(cm)),
                    'missing': len(missing), 'value_diffs': len(diffs),
                    'max_abs_diff': max_diff,
                    'extra_nonboundary': len(extra_nonboundary),
                    'boundary_end_of_data_artifacts': len(extra_boundary),
                    'examples_missing': [list(x) for x in missing[:3]],
                    'examples_diffs': diffs[:3],
                    'ok': bool(ok),
                }
            results.append({'pair': pair, 'fraction': float(frac),
                            'cutoff_utc': cutoff_dt.isoformat(),
                            'arms': arm_out})
    return {'all_ok': bool(all_ok), 'checks': results,
            'n_checks': len(results),
            'definition': ('data truncated at 70/80/90% of each pair 4h bars; '
                           'every full-run trade with exit_available_dt <= '
                           'cutoff must reproduce identically (entry, exit, '
                           'risk0, r within 1e-9) in both arms; boundary '
                           'End-of-Data artifacts counted separately')}


def future_bar_perturbation(data, base_by_pair, cand_by_pair, frac=0.7, pairs=None):
    """Perturb all bars after index k; trades exiting <= k must be identical."""
    out = []
    all_ok = True
    for pair in (pairs or PAIRS):
        pv = data['pairs'][pair]
        raw = pv['raw_1h']
        d = pv['d4']
        funding = pv['funding_list']
        k = int(len(d) * frac)
        cutoff_close = int(d['ts'].iloc[k]) + TF4_MS
        raw_pert = raw.copy()
        mask = raw_pert['ts'] >= cutoff_close
        for col in ('open', 'high', 'low', 'close'):
            raw_pert.loc[mask, col] = raw_pert.loc[mask, col].astype(float) * 1.37
        raw_pert.loc[mask, 'volume'] = raw_pert.loc[mask, 'volume'].astype(float) * 2.0
        d_pert = build_c2_state(raw_pert)

        # 1) indicator/feature invariance on bars <= k
        cols = ['o', 'h', 'l', 'c', 'v', 'ema20', 'ema50', 'ema200',
                'rsi', 'adx', 'atr', 'vol_ratio', 'sma20', 'std20']
        a = d.iloc[:k + 1]
        b = d_pert.iloc[:k + 1]
        max_feat_diff = 0.0
        nan_mismatch = 0
        for col in cols:
            va = a[col].to_numpy(float)
            vb = b[col].to_numpy(float)
            if not np.array_equal(np.isnan(va), np.isnan(vb)):
                nan_mismatch += 1
            fin = ~np.isnan(va) & ~np.isnan(vb)
            if fin.any():
                max_feat_diff = max(max_feat_diff, float(np.max(np.abs(va[fin] - vb[fin]))))
        feat_ok = bool(nan_mismatch == 0 and max_feat_diff <= 1e-9)

        # 2) replay invariance for trades decided and exited at/before bar k
        arm_out = {}
        for arm, full_rows in (('baseline', base_by_pair[pair]),
                               ('candidate', cand_by_pair[pair])):
            pert_rows = replay_pair(pair, d_pert, funding, arm=arm)
            f_sel = [t for t in full_rows if int(t['exit_bar_index']) <= k]
            p_sel = [t for t in pert_rows if int(t['exit_bar_index']) <= k]
            fm = {_trade_key(t): t for t in f_sel}
            pm = {_trade_key(t): t for t in p_sel}
            missing = sorted(set(fm) - set(pm))
            extra = sorted(set(pm) - set(fm))
            diffs = []
            max_diff = 0.0
            for key in sorted(set(fm) & set(pm)):
                dd = _cmp_fields(fm[key], pm[key], ALL_FIELDS)
                for x in dd:
                    max_diff = max(max_diff, float(x.get('diff', 0.0)))
                diffs.extend([{'key': list(key), **x} for x in dd])
            arm_ok = (len(missing) == 0 and len(extra) == 0 and len(diffs) == 0
                      and len(fm) > 0)
            all_ok = all_ok and arm_ok
            arm_out[arm] = {
                'compared_trades_exit_bar_le_k': len(fm),
                'perturbed_trades_exit_bar_le_k': len(p_sel),
                'missing': len(missing), 'extra': len(extra),
                'value_diffs': len(diffs), 'max_abs_diff': max_diff,
                'examples_diffs': diffs[:3], 'ok': bool(arm_ok),
            }
        pair_ok = bool(feat_ok and arm_out['baseline']['ok']
                       and arm_out['candidate']['ok'])
        all_ok = all_ok and pair_ok
        out.append({
            'pair': pair, 'bar_index_k': k,
            'cutoff_close_utc': pd.Timestamp(cutoff_close, unit='ms', tz='UTC').isoformat(),
            'features_max_abs_diff': max_feat_diff,
            'features_nan_mismatch': nan_mismatch,
            'features_identical': feat_ok,
            'arms': arm_out, 'ok': pair_ok,
        })
    return {'all_ok': bool(all_ok), 'checks': out,
            'definition': ('bars after index k perturbed (prices x1.37, volume '
                           'x2), state rebuilt and both arms replayed; '
                           'features and all trades exiting at/before k must '
                           'be identical')}


def future_return_ic_check(seed=SEED):
    """Synthetic i.i.d. future returns must not correlate with causal features.

    Also proves future-return perturbation cannot change past features via the
    future_bar_perturbation check. Here we generate a synthetic independent
    return series (seed fixed) and measure Pearson IC of causal features on
    bar i against the next-bar return; under no look-ahead it is ~0.
    """
    rng = np.random.default_rng(seed)
    n = 60_000
    logret = rng.normal(0.0, 0.005, size=n)
    close = 100.0 * np.exp(np.cumsum(logret))
    open_ = np.concatenate([[100.0], close[:-1]])
    hi_noise = np.abs(rng.normal(0.0, 0.001, size=n))
    lo_noise = np.abs(rng.normal(0.0, 0.001, size=n))
    high = np.maximum(open_, close) * (1.0 + hi_noise)
    low = np.minimum(open_, close) * (1.0 - lo_noise)
    ts0 = int(pd.Timestamp('2020-01-01T00:00:00Z').timestamp() * 1000)
    raw = pd.DataFrame({
        'ts': ts0 + np.arange(n) * HOUR_MS, 'open': open_, 'high': high,
        'low': low, 'close': close, 'volume': rng.lognormal(10.0, 1.0, size=n),
    })
    d = build_c2_state(raw)
    fwd = d['c'].shift(-1) / d['c'] - 1.0
    feats = {
        'close_over_ema20_minus_1': d['c'] / d['ema20'] - 1.0,
        'atr_pct': d['atr'] / d['c'],
        'rsi_scaled': d['rsi'] / 100.0,
        'adx_scaled': d['adx'] / 100.0,
    }
    ics = {}
    for name, f in feats.items():
        x = f.to_numpy(float)[WARMUP:-1]
        y = fwd.to_numpy(float)[WARMUP:-1]
        ok = np.isfinite(x) & np.isfinite(y)
        if ok.sum() < 100 or x[ok].std() == 0 or y[ok].std() == 0:
            ics[name] = None
            continue
        ics[name] = float(np.corrcoef(x[ok], y[ok])[0, 1])
    vals = [abs(v) for v in ics.values() if v is not None]
    max_abs_ic = max(vals) if vals else None
    return {
        'n_bars': int(n), 'n_4h_bars': int(len(d)), 'seed': int(seed),
        'feature_future_return_ic': ics,
        'max_abs_ic': None if max_abs_ic is None else float(max_abs_ic),
        'threshold_abs_ic': 0.05,
        'ok': bool(max_abs_ic is not None and max_abs_ic <= 0.05),
        'note': ('synthetic i.i.d. return series; causal features at bar i '
                 'vs next-bar return; under no look-ahead IC ~ 0'),
    }


def funding_causality_check(data, trades, seed=SEED):
    """Entry context uses ts <= entry; hold funding uses entry < ts <= leg exit."""
    # Synthetic
    funding = [(1000, 0.001), (2000, 0.01), (3000, -0.02), (4000, 0.5)]
    base = leg_accounting('LONG', 100.0, 10.0, 110.0, 90.0,
                          1000, 2000, 3000, funding, fee=FEES[0])
    f_entry = [(1000, 0.999), (2000, 0.01), (3000, -0.02), (4000, 0.5)]
    f_after = [(1000, 0.001), (2000, 0.01), (3000, -0.02), (4000, 99.0)]
    f_inhold = [(1000, 0.001), (2000, 0.777), (3000, -0.02), (4000, 0.5)]
    a_entry = leg_accounting('LONG', 100.0, 10.0, 110.0, 90.0,
                             1000, 2000, 3000, f_entry, fee=FEES[0])
    a_after = leg_accounting('LONG', 100.0, 10.0, 110.0, 90.0,
                             1000, 2000, 3000, f_after, fee=FEES[0])
    a_inhold = leg_accounting('LONG', 100.0, 10.0, 110.0, 90.0,
                              1000, 2000, 3000, f_inhold, fee=FEES[0])
    syn_ok = bool(
        abs(a_entry['funding_r'] - base['funding_r']) < 1e-12
        and abs(a_after['funding_r'] - base['funding_r']) < 1e-12
        and abs(a_inhold['funding_r'] - base['funding_r']) > 1e-6
        and last_funding_le(funding, 1000) == 0.001
        and last_funding_le(f_entry, 1000) == 0.999)

    # Actual data: perturb settlements at/after boundary outside hold for all
    # sampled trades; entry context rate must also be unchanged.
    checked = 0
    entry_checked = 0
    max_diff_after = 0.0
    entry_rate_unchanged = True
    for t in trades:
        funding_list = data['pairs'][t['pair']]['funding_list']
        after = [(ts, (rate * 50.0 if ts > int(t['exit_ms']) else rate))
                 for ts, rate in funding_list]
        acc2 = leg_accounting(t['side'], t['entry'], t['risk0'], t['px1'],
                              t['px2'], int(t['entry_ms']),
                              int(t['partial_exit_ms']), int(t['exit_ms']),
                              after, fee=FEES[0])
        max_diff_after = max(max_diff_after,
                             abs(acc2['funding_r'] - float(t['funding_r'])))
        checked += 1
        # entry context must only read ts <= entry_ms
        after_entry = [(ts, (rate * 50.0 if ts > int(t['entry_ms']) else rate))
                       for ts, rate in funding_list]
        if last_funding_le(after_entry, int(t['entry_ms'])) != t['funding_rate_entry']:
            entry_rate_unchanged = False
        entry_checked += 1
    actual_ok = bool(checked > 0 and max_diff_after < 1e-12
                     and entry_rate_unchanged)
    return {
        'synthetic_ok': syn_ok,
        'actual_trades_checked': checked,
        'actual_entry_rate_checked': entry_checked,
        'actual_max_abs_funding_diff_after_exit_perturbation': max_diff_after,
        'actual_entry_rate_unchanged': bool(entry_rate_unchanged),
        'actual_ok': actual_ok,
        'ok': bool(syn_ok and actual_ok),
        'rule': ('entry context: last settled rate with ts <= entry_ms; hold '
                 'funding: entry_ms < ts <= leg_exit_ms; settlement exactly at '
                 'entry not charged'),
    }
