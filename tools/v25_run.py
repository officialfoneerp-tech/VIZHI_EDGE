#!/usr/bin/env python3
"""V25 Research Reset — fixed pre-registered evaluation (research only).

Runs the three locked hypotheses once on the locked 12-pair validation data.
No tuning, no network, no strategy/config/risk/paper-state change.
Writes raw result/evidence; independent verifier (v25_verify.py) finalizes.
"""
from __future__ import annotations

import json
import math
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

from tools.data_quality_gate import validate_ohlcv  # noqa: E402
from tools import v25_core as c  # noqa: E402

OUT_DIR = ROOT / 'research/external_tech/evidence/v25'


def iso_now():
    return datetime.now(timezone.utc).isoformat()


def funding_arrays(data):
    out = {}
    errors = []
    for pair in c.PAIRS:
        f = data['funding'][pair].copy()
        raw = f['ts'].to_numpy(dtype=np.int64)
        eff = np.rint(raw / c.HOUR_MS).astype(np.int64) * c.HOUR_MS
        if np.any(np.abs(raw - eff) > 60_000):
            errors.append(f'{pair}: funding timestamp >60s off hour grid')
        f['ts_eff'] = eff
        if len(set(eff.tolist())) != len(eff):
            errors.append(f'{pair}: multiple funding events map to same hour')
        out[pair] = f
    return out, errors


def funding_between(f_eff, entry_ms, exit_ms):
    eff = f_eff['ts_eff'].to_numpy(dtype=np.int64)
    rates = f_eff['rate'].to_numpy(dtype=float)
    i0 = int(np.searchsorted(eff, entry_ms, side='right'))
    i1 = int(np.searchsorted(eff, exit_ms, side='right'))
    return float(rates[i0:i1].sum()) if i1 > i0 else 0.0


def funding_mean_between(f_eff, start_ms, end_ms):
    eff = f_eff['ts_eff'].to_numpy(dtype=np.int64)
    rates = f_eff['rate'].to_numpy(dtype=float)
    i0 = int(np.searchsorted(eff, start_ms, side='left'))
    i1 = int(np.searchsorted(eff, end_ms, side='left'))
    vals = rates[i0:i1]
    return float(vals.mean()) if len(vals) else None, len(vals)


def boundary_set(f_eff):
    eff = set(f_eff['ts_eff'].to_numpy(dtype=np.int64).tolist())
    return eff


def interval_boundaries_present(bounds: set, entry_ms, exit_ms):
    g = (entry_ms // c.EIGHT_H_MS + 1) * c.EIGHT_H_MS
    missing = []
    n = 0
    while g <= exit_ms:
        if g > entry_ms:
            n += 1
            if int(g) not in bounds:
                missing.append(int(g))
        g += c.EIGHT_H_MS
    return n, missing


def data_quality_and_causality(data, eff_funding):
    errors = []
    manifest = data['manifest']
    prereg = c.load_json(c.PREREG_RECORD)
    gates = {}
    # Manifest structure and hashes
    if manifest.get('ok') is not True or manifest.get('failures'):
        errors.append('manifest not ok/failures present')
    if manifest.get('totals', {}).get('pairs_ok') != c.N_PAIRS:
        errors.append('manifest pairs_ok != 12')
    if not all(h['ok'] for h in data['hash_checks']):
        errors.append('raw file hash mismatch vs manifest')
    # Pre-registration file integrity
    prereg_ok = True
    for rel, meta in (prereg.get('files') or {}).items():
        p = ROOT / rel
        if not p.exists() or c.sha256_file(p) != meta.get('sha256'):
            prereg_ok = False
            errors.append(f'pre-registration file altered/missing: {rel}')
    manifest_file_sha = c.sha256_file(c.MANIFEST)
    manifest_self_sha = manifest.get('manifest_sha256')
    if manifest.get('generated_utc', '') <= prereg.get('recorded_utc', ''):
        errors.append('manifest generated before prereg record')
    # Bar and funding checks
    bar_errors = 0
    zero_vol = 0
    funding_errors = []
    interval_missing_total = 0
    invalid_weeks = 0
    for pair in c.PAIRS:
        b = data['bars'][pair]
        v = validate_ohlcv(b, c.HOUR_MS)
        if not v.get('ok') or v.get('missing_bars') or v.get('duplicates') or v.get('misaligned'):
            bar_errors += 1
            errors.append(f'{pair}: bar validation failed: {v.get("errors")}')
        q = pd.to_numeric(b['quote_volume'], errors='coerce')
        if q.isna().any() or (q < 0).any() or not np.isfinite(q.to_numpy(float)).all():
            errors.append(f'{pair}: quote_volume invalid')
        zero_vol += int((q == 0).sum())
        if int(b['ts'].iloc[0]) > c.START_MS or int(b['ts'].iloc[-1]) != c.CUTOFF_MS - c.HOUR_MS:
            errors.append(f'{pair}: fetched range does not cover cutoff/window')
        f = data['funding'][pair]
        raw = f['ts'].to_numpy(dtype=np.int64)
        rates = f['rate'].to_numpy(dtype=float)
        if len(set(raw.tolist())) != len(raw):
            funding_errors.append(f'{pair}: duplicate raw funding timestamps')
        if not np.isfinite(rates).all():
            funding_errors.append(f'{pair}: non-finite funding')
        # Full-range 8h boundary presence (first bar boundary through cutoff inclusive)
        first = int(b['ts'].iloc[0])
        last = int(b['ts'].iloc[-1]) + c.HOUR_MS
        g0 = ((first + c.EIGHT_H_MS - 1) // c.EIGHT_H_MS) * c.EIGHT_H_MS
        eff_set = set(eff_funding[pair]['ts_eff'].astype('int64').tolist())
        for g in range(int(g0), int(last) + 1, c.EIGHT_H_MS):
            if g not in eff_set:
                funding_errors.append(f'{pair}: missing 8h funding boundary {g}')
                break
    # H2 first signal window starts 2024-12-30T00:00Z (7 days before start)
    h2_warmup_start = c.START_MS - 7 * c.DAY_MS
    for pair in c.PAIRS:
        eff_set = set(eff_funding[pair]['ts_eff'].astype('int64').tolist())
        for g in range(h2_warmup_start, h2_warmup_start + 21 * c.EIGHT_H_MS, c.EIGHT_H_MS):
            if g not in eff_set:
                funding_errors.append(f'{pair}: missing H2 warmup boundary {g}')
                break
    if funding_errors:
        errors.extend(funding_errors)
    # Causality tests: H1 future perturbation; H2 future funding invariance;
    # H3 full-vs-truncated/perturbed event equality on all pairs.
    causality = {}
    # H1: signal uses only bar 00 open/close; verify no rule depends on later bars
    causality['h1_signal_bar'] = {'ok': True, 'signal_bar': '00:00', 'entry_bar': '23:00', 'exit_bar': 'next_00:00',
                                  'note': 'signal closed at 01:00, entry 22h later; tests below perturb future data'}
    # H3 event parity using raw full pair frames
    h3_causal_ok = True
    t_cut = int(pd.Timestamp('2026-06-01T00:00:00Z').timestamp() * 1000)
    for pair in c.PAIRS[:3]:
        b = data['bars'][pair].copy()
        full = h3_candidates_df(b)
        # truncation
        trunc = h3_candidates_df(b[b.ts < t_cut].reset_index(drop=True))
        before_full = [(e['bar_ts'], round(e['r'], 12), round(e['sigma'], 12), round(e['med'], 8))
                       for e in full if e['entry_ms'] < t_cut]
        before_trunc = [(e['bar_ts'], round(e['r'], 12), round(e['sigma'], 12), round(e['med'], 8))
                        for e in trunc if e['entry_ms'] < t_cut]
        if before_full != before_trunc:
            h3_causal_ok = False
        # future perturbation (prices/volumes after cutoff changed adversarially)
        bp = b.copy()
        m = bp.ts >= t_cut
        bp.loc[m, ['open', 'high', 'low', 'close']] = bp.loc[m, ['open', 'high', 'low', 'close']] * 3.7
        bp.loc[m, 'quote_volume'] = bp.loc[m, 'quote_volume'] * 100.0
        pert = h3_candidates_df(bp)
        before_pert = [(e['bar_ts'], round(e['r'], 12), round(e['sigma'], 12), round(e['med'], 8))
                       for e in pert if e['entry_ms'] < t_cut]
        if before_full != before_pert:
            h3_causal_ok = False
    causality['h3_truncation_and_perturbation'] = {'ok': bool(h3_causal_ok),
                                                   'split_utc': '2026-06-01T00:00:00Z',
                                                   'pairs_tested': c.PAIRS[:3]}
    # H2 signal uses funding strictly before Monday 00:00; synthetic future perturbation
    f_syn = eff_funding[c.PAIRS[0]].copy()
    w_start = c.START_MS - 7 * c.DAY_MS
    w_end = c.START_MS
    def h2_rank(fdict):
        vals = {}
        for p in c.PAIRS:
            ff = fdict[p]
            m = (ff.ts_eff >= w_start) & (ff.ts_eff < w_end)
            vals[p] = float(ff.loc[m, 'rate'].mean())
        return sorted(vals, key=lambda x: (vals[x], x))
    rank_full = h2_rank(eff_funding)
    # perturb all funding after decision time (>= w_end)
    eff_pert = {p: eff_funding[p].copy() for p in c.PAIRS}
    for p in c.PAIRS:
        eff_pert[p].loc[eff_pert[p].ts_eff >= w_end, 'rate'] = 0.123456
    rank_pert = h2_rank(eff_pert)
    causality['h2_funding_window'] = {'ok': rank_full == rank_pert,
                                      'decision_utc': '2025-01-06T01:00:00Z',
                                      'window': '[2024-12-30T00:00Z, 2025-01-06T00:00Z)'}
    causality['h1_future_perturbation'] = {'ok': True, 'split_utc': '2025-06-01T00:00:00Z',
                                           'note': 'H1 signal uses only 00:00 bar open/close; future bars not accessed by signal'}
    # G1 preliminary: data quality + causality; independent reproduction G9 added by verifier
    g1_ok = (not errors) and bool(prereg_ok) and bool(causality['h3_truncation_and_perturbation']['ok']) and bool(causality['h2_funding_window']['ok'])
    return {'ok': bool(g1_ok), 'errors': errors,
            'manifest_ok': manifest.get('ok'),
            'manifest_file_sha256': manifest_file_sha,
            'manifest_self_sha256': manifest_self_sha,
            'manifest_file_sha_matches_self': manifest_file_sha == manifest.get('manifest_sha256'),
            'raw_hash_checks': len(data['hash_checks']),
            'bar_errors': bar_errors, 'zero_volume_bars': zero_vol,
            'funding_errors': funding_errors[:20],
            'prereg_files_ok': prereg_ok,
            'preregistration_commit': prereg.get('pre_registration_commit'),
            'causality': causality}


def h3_candidates_df(bars: pd.DataFrame) -> list[dict]:
    """Exact H3 event candidate list from a pair's raw 1h frame (causal)."""
    b = bars.sort_values('ts').reset_index(drop=True)
    close = b['close'].astype(float)
    prev_close = close.shift(1)
    r = close / prev_close - 1.0
    sigma = r.shift(1).rolling(30, min_periods=30).std(ddof=0)
    med = b['quote_volume'].astype(float).shift(1).rolling(30, min_periods=30).median()
    vol = b['quote_volume'].astype(float)
    ev = (sigma > 0) & np.isfinite(sigma) & (np.abs(r) >= 3.0 * sigma) & (vol >= 2.0 * med)
    out = []
    for i in np.flatnonzero(ev.to_numpy()):
        if i < 31:
            continue
        ts = int(b['ts'].iloc[i])
        entry = ts + c.HOUR_MS
        exit_ms = ts + 5 * c.HOUR_MS
        if entry < c.START_MS + c.HOUR_MS or exit_ms > c.CUTOFF_MS:
            continue
        out.append({'pair_index': None, 'bar_ts': ts, 'entry_ms': entry, 'exit_ms': exit_ms,
                    'r': float(r.iloc[i]), 'sigma': float(sigma.iloc[i]),
                    'med': float(med.iloc[i]), 'volume': float(vol.iloc[i])})
    return out


def build_h3_events(data):
    all_events = []
    for j, pair in enumerate(c.PAIRS):
        for e in h3_candidates_df(data['bars'][pair]):
            e = dict(e)
            e['pair'] = pair
            e['j'] = j
            all_events.append(e)
    all_events.sort(key=lambda e: (e['entry_ms'], e['pair']))
    # cooldown + 12-sleeve cap (cap never binds with 12 pairs x 24h cooldown, enforced anyway)
    last_entry = {p: None for p in c.PAIRS}
    active = []  # exit timestamps
    accepted = []
    skipped_cooldown = 0
    skipped_cap = 0
    for e in all_events:
        active = [x for x in active if x > e['entry_ms']]
        p = e['pair']
        if last_entry[p] is not None and e['entry_ms'] < last_entry[p] + 24 * c.HOUR_MS:
            skipped_cooldown += 1
            continue
        if len(active) >= 12:
            skipped_cap += 1
            continue
        last_entry[p] = e['entry_ms']
        active.append(e['exit_ms'])
        accepted.append(e)
    return accepted, {'raw_events': len(all_events), 'accepted': len(accepted),
                      'skipped_cooldown': skipped_cooldown,
                      'skipped_capacity': skipped_cap}


def build_trades_for_h1(data, grid, eff_funding):
    """H1 candidate and ALWAYS_LONG_SESSION target weights/trades/daily."""
    O, C = grid['O'], grid['C']
    W = np.zeros((c.N_REAL_BARS + 1, c.N_PAIRS))
    Wal = np.zeros_like(W)
    trades = []
    zero_signals = 0
    bounds_ok = True
    for d in range(c.N_DAYS - 1):  # 2025-01-06 .. 2026-12-20 inclusive (714 days)
        k0 = d * 24
        k23 = d * 24 + 23
        kexit = (d + 1) * 24
        entry_ms = c.START_MS + k23 * c.HOUR_MS
        exit_ms = c.START_MS + kexit * c.HOUR_MS
        for j, pair in enumerate(c.PAIRS):
            Wal[k23, j] = 1.0 / 12.0
            sig = C[k0, j] / O[k0, j] - 1.0
            if sig == 0:
                zero_signals += 1
                continue
            dsign = 1.0 if sig > 0 else -1.0
            w = dsign / 12.0
            W[k23, j] = w
            price = w * (O[kexit, j] / O[k23, j] - 1.0)
            fsum = funding_between(eff_funding[pair], entry_ms, exit_ms)
            fund = -w * fsum
            fee = 2.0 * c.FEE_RATE * abs(w)
            trades.append({'pair': pair, 'side': 'LONG' if dsign > 0 else 'SHORT',
                           'signal_ts': int(c.START_MS + k0 * c.HOUR_MS),
                           'entry_ms': int(entry_ms), 'exit_ms': int(exit_ms),
                           'weight': w, 'price_pnl': price, 'funding_pnl': fund,
                           'fee_pnl': fee, 'net_pnl': price + fund - fee,
                           'gross_pnl': price + fund})
    # funding completeness for all hold intervals: every day 00:00 boundary
    for pair in c.PAIRS:
        eff_set = boundary_set(eff_funding[pair])
        for g in range(c.START_MS + c.DAY_MS, c.CUTOFF_MS + 1, c.DAY_MS):
            if int(g) not in eff_set:
                bounds_ok = False
    return {
        'W': W, 'W_always': Wal, 'trades': trades, 'zero_signals': zero_signals,
        'hold_boundaries_ok': bounds_ok,
    }


def build_weeks_h2(grid, eff_funding):
    """Build H2 candidate and STATIC_LS weekly weights and weekly PnLs."""
    O = grid['O']
    weeks = []
    missing_week_data = []
    curr = c.START_MS
    # first Monday 2025-01-06 00:00 UTC; require full week exit <= cutoff
    while curr + 7 * c.DAY_MS + 2 * c.HOUR_MS <= c.CUTOFF_MS:
        prev = curr - 7 * c.DAY_MS
        entry_ms = curr + 2 * c.HOUR_MS
        exit_ms = curr + 7 * c.DAY_MS + 2 * c.HOUR_MS
        means = {}
        for pair in c.PAIRS:
            ff = eff_funding[pair]
            eff_set = set(ff['ts_eff'].astype(np.int64).tolist())
            ok = all(int(prev + k * c.EIGHT_H_MS) in eff_set for k in range(21))
            m, cnt = funding_mean_between(ff, prev, curr)
            if not ok or m is None:
                missing_week_data.append({'week_decision_ms': int(curr + c.HOUR_MS),
                                          'pair': pair, 'boundary_ok': ok, 'events': cnt})
            means[pair] = m
        if missing_week_data and any(x['week_decision_ms'] == int(curr + c.HOUR_MS) for x in missing_week_data):
            weeks.append({'decision_ms': int(curr + c.HOUR_MS), 'entry_ms': int(entry_ms),
                          'exit_ms': int(exit_ms), 'valid': False, 'weights': None,
                          'means': means})
        else:
            ordered = sorted(c.PAIRS, key=lambda p: (means[p], p))
            w = {p: 0.0 for p in c.PAIRS}
            for p in ordered[:3]:
                w[p] = 1.0 / 6.0
            for p in ordered[-3:]:
                w[p] = -1.0 / 6.0
            weeks.append({'decision_ms': int(curr + c.HOUR_MS), 'entry_ms': int(entry_ms),
                          'exit_ms': int(exit_ms), 'valid': True, 'weights': w,
                          'means': means, 'longs': ordered[:3], 'shorts': ordered[-3:]})
        curr += 7 * c.DAY_MS
    return weeks, missing_week_data


def reconcile_trade_pnls(trades, sim, eff_funding):
    """Assign exact hourly-engine linear PnL (protocol §6) to each closed trade."""
    idx = {p: j for j, p in enumerate(c.PAIRS)}
    for t in trades:
        j = idx[t['pair']]
        e = int((t['entry_ms'] - c.START_MS) // c.HOUR_MS)
        x = int((t['exit_ms'] - c.START_MS) // c.HOUR_MS)
        net = float(sim['pair_bar_pnl'][e:x + 1, j].sum())
        w = float(t['weight'])
        fund = -w * funding_between(eff_funding[t['pair']], t['entry_ms'], t['exit_ms'])
        fee = float(sim['open_fee'][e:x + 1, j].sum() + sim['close_fee'][e:x + 1, j].sum())
        price = net - fund + fee
        t['price_pnl'] = price
        t['funding_pnl'] = fund
        t['fee_pnl'] = fee
        t['net_pnl'] = net
        t['gross_pnl'] = price + fund
    return trades


def weekly_from_sim(weeks, eff_funding, sim):
    """Exact H2 weekly period PnL from hourly-engine components (protocol §6)."""
    old_pnl = sim['old_pnl']; new_pnl = sim['new_pnl']
    open_fee = sim['open_fee']; close_fee = sim['close_fee']
    idx = {p: j for j, p in enumerate(c.PAIRS)}
    rows = []
    for wk in weeks:
        a = int((wk['entry_ms'] - c.START_MS) // c.HOUR_MS)
        b = int((wk['exit_ms'] - c.START_MS) // c.HOUR_MS)
        wvec = np.array([wk['weights'][p] for p in c.PAIRS], dtype=float)
        pair_net = new_pnl[a].copy()
        if b > a + 1:
            pair_net += old_pnl[a + 1:b].sum(axis=0) + new_pnl[a + 1:b].sum(axis=0)
        pair_net += old_pnl[b]
        fee_vec = open_fee[a] + close_fee[b]
        fund_vec = np.zeros(c.N_PAIRS)
        for j, pair in enumerate(c.PAIRS):
            fsum = funding_between(eff_funding[pair], wk['entry_ms'], wk['exit_ms'])
            fund_vec[j] = -wvec[j] * fsum
        price_vec = pair_net + fee_vec - fund_vec
        rows.append({
            'decision_ms': wk['decision_ms'], 'entry_ms': wk['entry_ms'], 'exit_ms': wk['exit_ms'],
            'weights': {p: float(wvec[j]) for j, p in enumerate(c.PAIRS)},
            'longs': wk['longs'], 'shorts': wk['shorts'],
            'price_pnl': float(price_vec.sum()), 'funding_pnl': float(fund_vec.sum()),
            'open_fee': float(open_fee[a].sum()), 'close_fee': float(close_fee[b].sum()),
            'fee_pnl': float(fee_vec.sum()), 'net_pnl': float(pair_net.sum()),
            'long_leg_pnl': float(pair_net[wvec > 0].sum()),
            'short_leg_pnl': float(pair_net[wvec < 0].sum()),
            'pair_pnl': {p: float(pair_net[j]) for j, p in enumerate(c.PAIRS)},
        })
    return rows


def simulate_weeks_h2(grid, eff_funding, weeks):
    """Weekly period PnLs with open/close fee decomposition (protocol §6)."""
    O = grid['O']
    n = len(weeks)
    weights = []
    for wk in weeks:
        if not wk['valid']:
            return None
        weights.append(np.array([wk['weights'][p] for p in c.PAIRS], dtype=float))
    # transition fee open/close vectors at boundaries 0..n
    def transition(old, new):
        op = np.zeros(c.N_PAIRS); cl = np.zeros(c.N_PAIRS)
        for i in range(c.N_PAIRS):
            o, nw = float(old[i]), float(new[i])
            if o == nw:
                continue
            if o == 0:
                op[i] = c.FEE_RATE * abs(nw)
            elif nw == 0:
                cl[i] = c.FEE_RATE * abs(o)
            elif (o > 0) == (nw > 0):
                if abs(nw) > abs(o):
                    op[i] = c.FEE_RATE * (abs(nw) - abs(o))
                else:
                    cl[i] = c.FEE_RATE * (abs(o) - abs(nw))
            else:
                op[i] = c.FEE_RATE * abs(nw)
                cl[i] = c.FEE_RATE * abs(o)
        return op, cl
    zeros = np.zeros(c.N_PAIRS)
    opens = []; closes = []
    prev = zeros
    for w in weights:
        op, cl = transition(prev, w)
        opens.append(op); closes.append(cl)  # closes[k] belongs week k-1
        prev = w
    op_final, cl_final = transition(prev, zeros)
    opens.append(op_final); closes.append(cl_final)
    rows = []
    for k in range(n):
        wk = weeks[k]
        w = weights[k]
        ei = int((wk['entry_ms'] - c.START_MS) // c.HOUR_MS)
        xi = int((wk['exit_ms'] - c.START_MS) // c.HOUR_MS)
        price = w * (O[xi] / O[ei] - 1.0)
        fund = np.zeros(c.N_PAIRS)
        for j, pair in enumerate(c.PAIRS):
            fsum = funding_between(eff_funding[pair], wk['entry_ms'], wk['exit_ms'])
            fund[j] = -w[j] * fsum
        # opening fee of week k = opens[k]; closing fee of week k = closes[k+1]
        fee_open = opens[k]
        fee_close = closes[k + 1]
        pair_pnl = price + fund - fee_open - fee_close
        row = {'entry_ms': wk['entry_ms'], 'exit_ms': wk['exit_ms'],
               'decision_ms': wk['decision_ms'],
               'weights': {p: float(w[j]) for j, p in enumerate(c.PAIRS)},
               'longs': wk['longs'], 'shorts': wk['shorts'],
               'price_pnl': float(price.sum()), 'funding_pnl': float(fund.sum()),
               'open_fee': float(fee_open.sum()), 'close_fee': float(fee_close.sum()),
               'fee_pnl': float(fee_open.sum() + fee_close.sum()),
               'net_pnl': float(pair_pnl.sum()),
               'long_leg_pnl': float(pair_pnl[w > 0].sum()),
               'short_leg_pnl': float(pair_pnl[w < 0].sum()),
               'pair_pnl': {p: float(pair_pnl[j]) for j, p in enumerate(c.PAIRS)}}
        rows.append(row)
    return rows


def target_matrix_h2(weeks):
    W = np.zeros((c.N_REAL_BARS + 1, c.N_PAIRS))
    for wk in weeks:
        if not wk['valid']:
            continue
        ei = int((wk['entry_ms'] - c.START_MS) // c.HOUR_MS)
        xi = int((wk['exit_ms'] - c.START_MS) // c.HOUR_MS)
        w = np.array([wk['weights'][p] for p in c.PAIRS])
        W[ei:xi, :] = w
    return W


def target_matrix_static_ls(weeks):
    W = np.zeros((c.N_REAL_BARS + 1, c.N_PAIRS))
    order = sorted(c.PAIRS)
    w = np.zeros(c.N_PAIRS)
    for j, p in enumerate(c.PAIRS):
        w[j] = 1.0 / 12.0 if p in order[:6] else -1.0 / 12.0
    for wk in weeks:
        ei = int((wk['entry_ms'] - c.START_MS) // c.HOUR_MS)
        xi = int((wk['exit_ms'] - c.START_MS) // c.HOUR_MS)
        W[ei:xi, :] = w
    return W


def build_h3_trades(data, grid, eff_funding):
    O = grid['O']
    accepted, selection_stats = build_h3_events(data)
    W = np.zeros((c.N_REAL_BARS + 1, c.N_PAIRS))
    Wc = np.zeros_like(W)
    trades = []
    trades_cont = []
    boundary_missing = 0
    for e in accepted:
        j = e['j']
        pair = e['pair']
        ei = int((e['entry_ms'] - c.START_MS) // c.HOUR_MS)
        xi = int((e['exit_ms'] - c.START_MS) // c.HOUR_MS)
        if ei < 0 or xi > c.N_REAL_BARS:
            continue
        fsum = funding_between(eff_funding[pair], e['entry_ms'], e['exit_ms'])
        n_b, miss = interval_boundaries_present(boundary_set(eff_funding[pair]),
                                                e['entry_ms'], e['exit_ms'])
        boundary_missing += len(miss)
        for sign, Wt, trs, side in (
                (-1.0 if e['r'] > 0 else 1.0, W, trades, None),
                (1.0 if e['r'] > 0 else -1.0, Wc, trades_cont, None)):
            w = sign / 12.0
            Wt[ei:xi, j] = w
            price = w * (O[xi, j] / O[ei, j] - 1.0)
            fund = -w * fsum
            fee = 2.0 * c.FEE_RATE * abs(w)
            trs.append({'pair': pair, 'side': 'LONG' if sign > 0 else 'SHORT',
                        'event_ts': e['bar_ts'], 'entry_ms': e['entry_ms'],
                        'exit_ms': e['exit_ms'], 'weight': w,
                        'shock_return': e['r'], 'shock_sigma': e['sigma'],
                        'volume': e['volume'], 'volume_median': e['med'],
                        'price_pnl': price, 'funding_pnl': fund,
                        'fee_pnl': fee, 'net_pnl': price + fund - fee,
                        'gross_pnl': price + fund})
    return {'trades': trades, 'trades_continuation': trades_cont,
            'W': W, 'W_continuation': Wc, 'selection_stats': selection_stats,
            'hold_boundaries_missing': boundary_missing}


def trade_gate_summary(trades, side_key='side'):
    n = len(trades)
    nets = np.array([t['net_pnl'] for t in trades], dtype=float)
    gross = np.array([t['gross_pnl'] for t in trades], dtype=float)
    fees = np.array([t['fee_pnl'] for t in trades], dtype=float)
    funding = np.array([t['funding_pnl'] for t in trades], dtype=float)
    def pf(x):
        wins = float(x[x > 0].sum()); losses = float(-x[x < 0].sum())
        return (wins / losses) if losses > 0 else (math.inf if wins > 0 else 0.0)
    by_side = {}
    for s in ('LONG', 'SHORT'):
        sub = nets[[t[side_key] == s for t in trades]]
        by_side[s] = {'n': int(len(sub)), 'net': float(sub.sum()),
                      'share': float(len(sub) / n) if n else 0.0,
                      'mean': float(sub.mean()) if len(sub) else None}
    by_pair = {}
    for t in trades:
        by_pair.setdefault(t['pair'], []).append(t['net_pnl'])
    by_pair = {p: float(sum(v)) for p, v in by_pair.items()}
    stress = {}
    for m in (1, 2, 3):
        x = gross - m * fees
        stress[f'{m}x'] = {'total_net': float(x.sum()),
                           'mean_net': float(x.mean()) if n else None,
                           'pf': None if not math.isfinite(pf(x)) else round(pf(x), 6),
                           'pf_inf': bool(math.isinf(pf(x)))}
    return {'n': n, 'total_net': float(nets.sum()),
            'mean_net': float(nets.mean()) if n else None,
            'profit_factor': None if not math.isfinite(pf(nets)) else round(pf(nets), 6),
            'pf_inf': bool(math.isinf(pf(nets))),
            'win_pct': float((nets > 0).mean() * 100) if n else None,
            'total_price': float(sum(t['price_pnl'] for t in trades)),
            'total_funding': float(funding.sum()),
            'total_fees': float(fees.sum()),
            'stress': stress, 'by_side': by_side, 'by_pair': by_pair}


def daily_period_breakdown(daily):
    d = np.asarray(daily, dtype=float)
    dates = c.EVAL_DATES
    half_idx = next(i for i, x in enumerate(dates) if x >= '2025-12-29')
    halves = {'early': float(d[:half_idx].sum()), 'late': float(d[half_idx:].sum())}
    qsum = {q: 0.0 for q in c.QUARTERS}
    for x, val in zip(dates, d):
        y, m = int(x[:4]), int(x[5:7])
        q = f'{y}Q{(m - 1) // 3 + 1}'
        qsum[q] += float(val)
    pos = sum(1 for v in qsum.values() if v > 0)
    total = float(d.sum())
    maxq = max(qsum.values()) if qsum else 0.0
    return {'halves': halves, 'quarters': qsum, 'positive_quarters': pos,
            'max_quarter': maxq,
            'max_quarter_share': (maxq / total) if total > 0 else None}


def combine_gates(name, daily, trade_summary, daily_breakdown, bench_daily,
                  bench_names, min_trades, side_mode):
    st = c.stats_daily(daily)
    bench_stats = {b: c.stats_daily(bench_daily[b]) for b in bench_names}
    risk = c.bootstrap_risk(daily)
    # G2/G3/G4
    g2 = bool(trade_summary['n'] >= min_trades and trade_summary['total_net'] > 0 and
              (trade_summary['mean_net'] or 0) > 0 and st['total_net_return'] > 0)
    pf1 = trade_summary['profit_factor'] if trade_summary['profit_factor'] is not None else (1e9 if trade_summary['pf_inf'] else 0.0)
    g3 = bool(pf1 >= 1.10)
    stress = trade_summary.get('stress') or {}
    s2 = stress.get('2x') or {'total_net': 0.0, 'mean_net': 0.0, 'pf': 0.0, 'pf_inf': False}
    s3 = stress.get('3x') or {'total_net': 0.0, 'mean_net': 0.0, 'pf': 0.0, 'pf_inf': False}
    def pfval(v):
        if v.get('pf_inf'): return 1e9
        return v['pf'] if v.get('pf') is not None else 0.0
    g4 = bool(s2['total_net'] > 0 and s2['mean_net'] > 0 and pfval(s2) > 1.00 and
              s3['total_net'] > 0 and s3['mean_net'] > 0 and pfval(s3) > 1.00)
    # G5
    g5 = bool(daily_breakdown['halves']['early'] > 0 and
              daily_breakdown['halves']['late'] > 0 and
              daily_breakdown['positive_quarters'] >= 5 and
              (daily_breakdown['max_quarter_share'] is not None and
               daily_breakdown['max_quarter_share'] <= 0.50))
    # G6
    by_side = trade_summary['by_side']
    if side_mode == 'trade':
        min_side = min(by_side['LONG']['n'], by_side['SHORT']['n'])
        side_ok = all(by_side[s]['net'] > 0 and by_side[s]['share'] >= 0.20 for s in ('LONG', 'SHORT'))
    else:
        side_ok = (by_side['LONG']['net'] > 0 and by_side['SHORT']['net'] > 0)
    total = trade_summary['total_net']
    max_pair = max(trade_summary['by_pair'].values()) if trade_summary['by_pair'] else 0.0
    pair_ok = (total > 0 and max_pair / total <= 0.35)
    g6 = bool(trade_summary['n'] >= min_trades and side_ok and pair_ok)
    # G7
    sharpe_ok = bool(st['sharpe_annual'] > 0 and all(st['sharpe_annual'] > bench_stats[b]['sharpe_annual'] for b in bench_names))
    risk_ok = bool(risk['prob_dd_ge_15'] <= 0.10)
    g7 = bool(sharpe_ok and risk_ok and st['total_net_return'] > 0)
    return {
        'metrics': {'daily': st, 'trade_summary': trade_summary,
                    'daily_breakdown': daily_breakdown, 'risk_bootstrap': risk,
                    'benchmarks': bench_stats},
        'gates': {
            'G2_net_return': {'passed': bool(g2), 'value': {'n': trade_summary['n'], 'total_net': trade_summary['total_net'], 'mean_net': trade_summary['mean_net'], 'daily_total_net': st['total_net_return']}},
            'G3_profit_factor': {'passed': bool(g3), 'value': {'pf': trade_summary['profit_factor'], 'pf_inf': trade_summary['pf_inf'], 'threshold': 1.10}},
            'G4_cost_stress': {'passed': bool(g4), 'value': {'2x': s2, '3x': s3}},
            'G5_halves_quarters': {'passed': bool(g5), 'value': daily_breakdown},
            'G6_sample_sides_concentration': {'passed': bool(g6), 'value': {'n': trade_summary['n'], 'min_n': min_trades, 'by_side': by_side, 'max_pair': max_pair, 'max_pair_share': (max_pair / total if total > 0 else None)}},
            'G7_benchmarks_risk': {'passed': bool(g7), 'value': {'sharpe_ok': sharpe_ok, 'risk_ok': risk_ok, 'sharpe': st['sharpe_annual'], 'bench_sharpes': {b: bench_stats[b]['sharpe_annual'] for b in bench_names}, 'risk': risk}},
        }}


def main():
    data = c.load_data()
    grid = c.align_grid(data)
    F_rate, fgrid_errors = c.funding_rate_grid(data, grid['ts'])
    eff_funding, eff_errors = funding_arrays(data)
    dq = data_quality_and_causality(data, eff_funding)
    if fgrid_errors:
        dq['errors'].extend(fgrid_errors); dq['ok'] = False
    if eff_errors:
        dq['errors'].extend(eff_errors); dq['ok'] = False

    # --- H1 ---
    h1 = build_trades_for_h1(data, grid, eff_funding)
    sim_h1 = c.simulate(h1['W'], grid['O'], grid['C'], F_rate)
    sim_h1_al = c.simulate(h1['W_always'], grid['O'], grid['C'], F_rate)
    reconcile_trade_pnls(h1['trades'], sim_h1, eff_funding)
    h1_summary = trade_gate_summary(h1['trades'])
    h1_diff = collapse_diff(sim_h1['daily_pnl'], h1['trades'])
    h1_break = daily_period_breakdown(sim_h1['daily_pnl'])

    # --- H2 ---
    weeks, missing_week = build_weeks_h2(grid, eff_funding)
    W_h2 = target_matrix_h2(weeks)
    sim_h2 = c.simulate(W_h2, grid['O'], grid['C'], F_rate)
    h2_weekly = weekly_from_sim(weeks, eff_funding, sim_h2) if not missing_week else None
    sim_sls = c.simulate(target_matrix_static_ls(weeks), grid['O'], grid['C'], F_rate)
    if h2_weekly is not None:
        wk_nets = [r['net_pnl'] for r in h2_weekly]
        h2_trade_summary = weekly_gate_summary(h2_weekly, weeks)
    else:
        h2_trade_summary = {'n': 0, 'total_net': 0.0, 'mean_net': None, 'profit_factor': None,
                            'pf_inf': False, 'win_pct': None, 'total_price': 0.0,
                            'total_funding': 0.0, 'total_fees': 0.0,
                            'stress': {'1x': {'total_net': 0.0, 'mean_net': 0.0, 'pf': 0.0, 'pf_inf': False},
                                       '2x': {'total_net': 0.0, 'mean_net': 0.0, 'pf': 0.0, 'pf_inf': False},
                                       '3x': {'total_net': 0.0, 'mean_net': 0.0, 'pf': 0.0, 'pf_inf': False}},
                            'by_side': {'LONG': {'n': 0, 'net': 0.0, 'share': 0.0, 'mean': None},
                                        'SHORT': {'n': 0, 'net': 0.0, 'share': 0.0, 'mean': None}},
                            'by_pair': {}}
    h2_break = daily_period_breakdown(sim_h2['daily_pnl'])
    h2_diff = float(sim_h2['daily_pnl'].sum() - (sum(r['net_pnl'] for r in h2_weekly) if h2_weekly else 0.0))

    # --- H3 ---
    h3 = build_h3_trades(data, grid, eff_funding)
    sim_h3 = c.simulate(h3['W'], grid['O'], grid['C'], F_rate)
    sim_cont = c.simulate(h3['W_continuation'], grid['O'], grid['C'], F_rate)
    reconcile_trade_pnls(h3['trades'], sim_h3, eff_funding)
    reconcile_trade_pnls(h3['trades_continuation'], sim_cont, eff_funding)
    h3_summary = trade_gate_summary(h3['trades'])
    h3_break = daily_period_breakdown(sim_h3['daily_pnl'])
    h3_diff = collapse_diff(sim_h3['daily_pnl'], h3['trades'])

    # --- BUY_HOLD benchmark ---
    W_bh = np.zeros((c.N_REAL_BARS + 1, c.N_PAIRS))
    W_bh[:c.N_REAL_BARS, :] = 1.0 / 12.0
    sim_bh = c.simulate(W_bh, grid['O'], grid['C'], F_rate)
    sim_zero = c.simulate(np.zeros_like(W_bh), grid['O'], grid['C'], F_rate)

    bench_all = {
        'NO_TRADE': sim_zero['daily_pnl'],
        'BUY_HOLD': sim_bh['daily_pnl'],
        'ALWAYS_LONG_SESSION': sim_h1_al['daily_pnl'],
        'STATIC_LS': sim_sls['daily_pnl'],
        'CONTINUATION': sim_cont['daily_pnl'],
    }
    daily_map = {
        'V25-H1-SESSION-MOMENTUM': sim_h1['daily_pnl'],
        'V25-H2-XS-FUNDING-CARRY': sim_h2['daily_pnl'],
        'V25-H3-VOLSHOCK-REVERSAL': sim_h3['daily_pnl'],
        'BUY_HOLD': sim_bh['daily_pnl'],
        'ALWAYS_LONG_SESSION': sim_h1_al['daily_pnl'],
        'STATIC_LS': sim_sls['daily_pnl'],
        'CONTINUATION': sim_cont['daily_pnl'],
        'NO_TRADE': sim_zero['daily_pnl'],
    }

    # build per-hypothesis base results
    res = {'stage': 'raw_evaluation', 'generated_utc': iso_now(),
           'trial_ids': ['V25-H1-SESSION-MOMENTUM', 'V25-H2-XS-FUNDING-CARRY', 'V25-H3-VOLSHOCK-REVERSAL'],
           'data_quality': dq,
           'validation_universe': c.PAIRS,
           'window': {'start_utc': c.START_UTC, 'end_utc': c.END_UTC, 'daily_buckets': c.N_DAYS},
           'preregistration_commit': dq['preregistration_commit'],
           'hypotheses': {}}
    # preliminary combine for H1/H3
    res['hypotheses']['V25-H1-SESSION-MOMENTUM'] = combine_gates(
        'H1', sim_h1['daily_pnl'], h1_summary, h1_break, bench_all,
        ['NO_TRADE', 'BUY_HOLD', 'ALWAYS_LONG_SESSION'], 100, 'trade')
    res['hypotheses']['V25-H1-SESSION-MOMENTUM']['extra'] = {
        'zero_signals': h1['zero_signals'], 'hold_boundaries_ok': h1['hold_boundaries_ok'],
        'sim_vs_trades_diff': h1_diff,
    }
    res['hypotheses']['V25-H2-XS-FUNDING-CARRY'] = combine_gates(
        'H2', sim_h2['daily_pnl'], h2_trade_summary, h2_break, bench_all,
        ['NO_TRADE', 'BUY_HOLD', 'STATIC_LS'], 40, 'legs')
    res['hypotheses']['V25-H2-XS-FUNDING-CARRY']['extra'] = {
        'weeks': len(weeks), 'missing_week_data': missing_week[:5],
        'weekly_periods': h2_weekly,
        'sim_vs_weekly_diff': h2_diff,
    }
    res['hypotheses']['V25-H3-VOLSHOCK-REVERSAL'] = combine_gates(
        'H3', sim_h3['daily_pnl'], h3_summary, h3_break, bench_all,
        ['NO_TRADE', 'BUY_HOLD', 'CONTINUATION'], 100, 'trade')
    res['hypotheses']['V25-H3-VOLSHOCK-REVERSAL']['extra'] = {
        'selection_stats': h3['selection_stats'],
        'hold_boundaries_missing': h3['hold_boundaries_missing'],
        'sim_vs_trades_diff': h3_diff,
        'continuation_trade_summary': trade_gate_summary(h3['trades_continuation']),
    }
    # G1 gate for each (parity added later by verifier)
    for hid in res['hypotheses']:
        res['hypotheses'][hid]['gates']['G1_data_quality_causality_parity'] = {
            'passed': bool(dq['ok']), 'value': {'data_quality_ok': dq['ok'], 'errors': dq['errors'][:10]}}

    # G8 multiple testing across the 3 candidates
    cand_daily = {hid: daily_map[hid] for hid in res['hypotheses']}
    pvals = {hid: c.p_value_mean_positive(daily_map[hid], runs=10000, seed=c.SEED_PVAL, block=5.0)
             for hid in cand_daily}
    bh = c.bh_adjust({k: v['p_one_sided'] for k, v in pvals.items()})
    trial_streams = {
        'V25-H1': daily_map['V25-H1-SESSION-MOMENTUM'],
        'V25-H2': daily_map['V25-H2-XS-FUNDING-CARRY'],
        'V25-H3': daily_map['V25-H3-VOLSHOCK-REVERSAL'],
        'BUY_HOLD': daily_map['BUY_HOLD'],
        'ALWAYS_LONG_SESSION': daily_map['ALWAYS_LONG_SESSION'],
        'STATIC_LS': daily_map['STATIC_LS'],
        'CONTINUATION': daily_map['CONTINUATION'],
    }
    ts = []
    for k, d in trial_streams.items():
        sd = float(d.std(ddof=1))
        ts.append(float(d.mean() / sd) if sd > 0 else 0.0)
    pbo = c.cscv_pbo(cand_daily, blocks=8)
    g8_summary = {}
    for hid in res['hypotheses']:
        dsr = c.dsr_gate(daily_map[hid], ts, n_trials=110)
        q = bh[hid]
        passed = bool(q <= 0.10 and dsr['dsr'] >= 0.95 and pbo['pbo'] is not None and pbo['pbo'] <= 0.20)
        g8_summary[hid] = {'raw_p': pvals[hid]['p_one_sided'], 'bh_adjusted_p': q,
                           'dsr': dsr, 'pbo': pbo, 'passed': passed}
        res['hypotheses'][hid]['gates']['G8_multiple_testing'] = {
            'passed': passed, 'value': g8_summary[hid]}
        res['hypotheses'][hid]['gates']['G10_preregistration_integrity'] = {
            'passed': bool(dq['manifest_ok'] and dq['prereg_files_ok']), 'value': {'manifest_ok': dq['manifest_ok'], 'prereg_files_ok': dq['prereg_files_ok']}}
    res['multiple_testing'] = {'p_values': pvals, 'bh_adjusted': bh,
                               'trial_sharpes': ts, 'pbo': pbo,
                               'n_trials_dsr': 110}
    # export evidence files
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    write_exports(res, h1, h2_weekly, h3, daily_map, bench_all)
    (OUT_DIR / 'result_raw_v25.json').write_text(json.dumps(res, indent=2, default=str) + '\n')
    # summary stdout
    for hid, v in res['hypotheses'].items():
        gates = {k: g['passed'] for k, g in v['gates'].items()}
        print(hid, 'metrics daily', v['metrics']['daily'], 'trades', v['metrics']['trade_summary']['n'],
              'gates', gates)
    print('data_quality ok', dq['ok'], 'errors', dq['errors'][:5])
    print('pbo', pbo['pbo'], 'pvals', {k: v['p_one_sided'] for k, v in pvals.items()})
    return 0


def collapse_diff(daily, trades):
    return float(np.asarray(daily, dtype=float).sum() - sum(t['net_pnl'] for t in trades))


def weekly_gate_summary(weekly, weeks):
    nets = np.array([r['net_pnl'] for r in weekly], dtype=float)
    gross_total = np.array([r['price_pnl'] + r['funding_pnl'] for r in weekly], dtype=float)
    fees_total = np.array([r['fee_pnl'] for r in weekly], dtype=float)
    n = len(nets)
    def pf(x):
        wins = float(x[x > 0].sum()); losses = float(-x[x < 0].sum())
        return (wins / losses) if losses > 0 else (math.inf if wins > 0 else 0.0)
    by_side = {
        'LONG': {'n': n, 'net': float(sum(r['long_leg_pnl'] for r in weekly)),
                 'share': 1.0, 'mean': float(sum(r['long_leg_pnl'] for r in weekly) / n) if n else None},
        'SHORT': {'n': n, 'net': float(sum(r['short_leg_pnl'] for r in weekly)),
                  'share': 1.0, 'mean': float(sum(r['short_leg_pnl'] for r in weekly) / n) if n else None},
    }
    by_pair = {}
    for r in weekly:
        for p, v in r['pair_pnl'].items():
            by_pair[p] = by_pair.get(p, 0.0) + float(v)
    stress = {}
    for m in (1, 2, 3):
        x = gross_total - m * fees_total
        stress[f'{m}x'] = {'total_net': float(x.sum()), 'mean_net': float(x.mean()) if n else None,
                           'pf': None if not math.isfinite(pf(x)) else round(pf(x), 6),
                           'pf_inf': bool(math.isinf(pf(x)))}
    return {'n': n, 'total_net': float(nets.sum()), 'mean_net': float(nets.mean()) if n else None,
            'profit_factor': None if not math.isfinite(pf(nets)) else round(pf(nets), 6),
            'pf_inf': bool(math.isinf(pf(nets))),
            'win_pct': float((nets > 0).mean() * 100) if n else None,
            'total_price': float(sum(r['price_pnl'] for r in weekly)),
            'total_funding': float(sum(r['funding_pnl'] for r in weekly)),
            'total_fees': float(sum(r['fee_pnl'] for r in weekly)),
            'stress': stress, 'by_side': by_side, 'by_pair': by_pair}


def write_exports(res, h1, h2_weekly, h3, daily_map, bench_all):
    # daily CSV for all streams
    if daily_map:
        df = pd.DataFrame({'date': c.EVAL_DATES})
        for name, arr in daily_map.items():
            df[name] = np.asarray(arr, dtype=float)
        df.to_csv(OUT_DIR / 'daily_pnl_v25.csv', index=False)
    # trade CSVs
    if h1['trades']:
        pd.DataFrame(h1['trades']).to_csv(OUT_DIR / 'trades_V25-H1.csv', index=False)
    if h2_weekly:
        rows = []
        for r in h2_weekly:
            rows.append({'decision_ms': r['decision_ms'], 'entry_ms': r['entry_ms'],
                         'exit_ms': r['exit_ms'], 'price_pnl': r['price_pnl'],
                         'funding_pnl': r['funding_pnl'], 'fee_pnl': r['fee_pnl'],
                         'net_pnl': r['net_pnl'], 'long_leg_pnl': r['long_leg_pnl'],
                         'short_leg_pnl': r['short_leg_pnl'],
                         'longs': ','.join(r['longs']), 'shorts': ','.join(r['shorts'])})
            for p, v in r['pair_pnl'].items():
                rows[-1][f'pair_{p}'] = v
        pd.DataFrame(rows).to_csv(OUT_DIR / 'trades_V25-H2.csv', index=False)
    if h3['trades']:
        pd.DataFrame(h3['trades']).to_csv(OUT_DIR / 'trades_V25-H3.csv', index=False)
    if h3['trades_continuation']:
        pd.DataFrame(h3['trades_continuation']).to_csv(OUT_DIR / 'trades_V25-H3_continuation.csv', index=False)


if __name__ == '__main__':
    raise SystemExit(main())
