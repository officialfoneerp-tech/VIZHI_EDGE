#!/usr/bin/env python3
"""V24-T2 fixed replays: frozen baseline gates and the COFG candidate gate.

The signal, entry, stop, target, hold cap, exit ordering, next-open entry,
funding accounting and costs are the frozen C2 (`c2_variants.py`) and VOL
(`v19_vol_funding.py`) rules. The only varying element is the admission gate.

Gates implemented:
  c2_tailwind_5e-5 : frozen baseline, admit iff -side*last_settled_rate >= 5e-5
  cofg_k90         : pre-registered candidate COFG (K=90), admit iff
                     (SHORT and dev > 0) or (LONG and dev < 0) where
                     dev = rate[k*] - median(rate[k*-90 .. k*-1]), k* the last
                     settlement with ts <= D_i = signal_bar_ts + 4h.

Research-only; no network, no strategy/config/risk/paper-state change.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
for _p in (str(ROOT), str(ROOT / 'tools'), '/home/ubuntu/edge-research-v4',
           '/home/ubuntu/edge-research-v4/tools'):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import c2_variants as c2v  # noqa: E402
import v18_mechanisms as vm  # noqa: E402
import v19_vol_funding as v19  # noqa: E402
from tools.research_v4 import regime_framework as rf  # noqa: E402
from tools import v24_t2_data as d24  # noqa: E402

TF_MS = d24.TF4_MS
FUNDING_MS = d24.FUNDING_MS
FEE_PRIMARY = 0.0007  # 7.0 bps per side (FRESH_DATA_SPEC costs)
COFG_K = 90
BASELINE_GATE = 'c2_tailwind_5e-5'
CANDIDATE_GATE = 'cofg_k90'
FROZEN_THRESHOLD = 0.00005


class Gate:
    """Causal admission gate over one pair's settled funding series."""

    def __init__(self, name: str, frows: list):
        if name not in (BASELINE_GATE, CANDIDATE_GATE, 'unfiltered'):
            raise ValueError(f'unknown gate {name!r}')
        self.name = name
        self.ts = np.array([int(x[0]) for x in frows], dtype='int64')
        self.rates = np.array([float(x[1]) for x in frows], dtype=float)

    def new_counters(self) -> dict:
        return {'missing_funding_decisions': 0,
                'warmup_insufficient_funding_history': 0,
                'gate_rejected': 0}

    def decide(self, side: int, decision_ms: int, counters: dict | None = None):
        """Return (admit, meta). Pure function of information <= decision_ms."""
        if counters is None:
            counters = self.new_counters()
        k = int(np.searchsorted(self.ts, int(decision_ms), side='right')) - 1
        if self.name == 'unfiltered':
            rate = float(self.rates[k]) if k >= 0 else None
            return True, {'gate': 'unfiltered', 'k_star': k if k >= 0 else None,
                          'rate': rate, 'median': None, 'dev': None,
                          'carry': None if rate is None else -int(side) * rate}
        if k < 0:
            counters['missing_funding_decisions'] += 1
            return False, {'gate': self.name, 'k_star': None, 'rate': None,
                           'median': None, 'dev': None, 'carry': None}
        rate = float(self.rates[k])
        if self.name == BASELINE_GATE:
            carry = -int(side) * rate
            admit = bool(carry >= FROZEN_THRESHOLD)
            meta = {'gate': self.name, 'k_star': k, 'rate': rate,
                    'median': None, 'dev': None, 'carry': carry}
            if not admit:
                counters['gate_rejected'] += 1
            return admit, meta
        # COFG: pair-centred funding gate (K = 90 pre-registered)
        if k < COFG_K:
            counters['warmup_insufficient_funding_history'] += 1
            return False, {'gate': self.name, 'k_star': k, 'rate': rate,
                           'median': None, 'dev': None, 'carry': None}
        ref = self.rates[k - COFG_K:k]  # strictly earlier than k
        med = float(np.median(ref))
        dev = float(rate - med)
        admit = bool((-int(side) * dev) > 0.0)  # strict; dev == 0 rejects
        meta = {'gate': self.name, 'k_star': k, 'rate': rate,
                'median': med, 'dev': dev, 'carry': -int(side) * rate}
        if not admit:
            counters['gate_rejected'] += 1
        return admit, meta


def holding_has_all_settlements(entry_ms, exit_ms, seen_grid: set) -> bool:
    """Frozen `_holding_has_all_settlements` on a precomputed 8h-grid set."""
    expected = list(range(((int(entry_ms) // FUNDING_MS) + 1) * FUNDING_MS,
                          int(exit_ms) + 1, FUNDING_MS))
    return all(ts in seen_grid for ts in expected)


def settlement_grid(frows: list) -> set:
    return {int(round(int(ts) / FUNDING_MS)) * FUNDING_MS for ts, _ in frows}


def c2_signal(d, i):
    regime, rconf = rf.classify(d, i)
    sig = rf._signal('trend_pullback', d, i, regime)
    return regime, rconf, sig


def vol_signal(d, i):
    return vm.signals_vol_expansion(d, i)


def decision_at_bar(arm: str, d, i: int, gate: Gate, counters=None):
    """Signal + gate decision at bar i using closed-bar information only."""
    if arm == 'c2':
        regime, _rconf, sig = c2_signal(d, i)
        if not sig:
            return {'signal': None, 'regime': regime, 'side': None,
                    'gate_admits': None, 'gate_meta': None}
        side_s, dist, _fixed, _mode = sig
        side = 1 if side_s == 'LONG' else -1
        D = int(d['ts'].iloc[i]) + TF_MS
        admit, meta = gate.decide(side, D, counters)
        return {'signal': side_s, 'regime': regime, 'side': side,
                'dist': float(dist), 'gate_admits': bool(admit),
                'gate_meta': meta}
    sig = vol_signal(d, i)
    if not sig:
        return {'signal': None, 'side': None, 'gate_admits': None,
                'gate_meta': None}
    side_s, dist, _tspec, _tr, _mb = sig
    side = 1 if side_s == 'LONG' else -1
    D = int(d['ts'].iloc[i]) + TF_MS
    admit, meta = gate.decide(side, D, counters)
    return {'signal': side_s, 'side': side, 'dist': float(dist),
            'gate_admits': bool(admit), 'gate_meta': meta}


def _make_row(pair, arm, stream, gate: Gate, side_s, side, entry_ms, exit_ms,
              entry, exit_px, risk0, r_gross, fee_r, funding_r, reason, bars,
              signal_bar_ts, meta):
    return {
        'pair': pair, 'arm': arm, 'stream': stream,
        'side': side_s, 'side_sign': int(side),
        'signal_bar_ts': int(signal_bar_ts),
        'entry_ms': int(entry_ms), 'exit_ms': int(exit_ms),
        'entry_dt': pd.Timestamp(int(entry_ms), unit='ms', tz='UTC').isoformat(),
        'exit_dt': pd.Timestamp(int(exit_ms), unit='ms', tz='UTC').isoformat(),
        'entry': float(entry), 'exit': float(exit_px),
        'risk0': float(risk0), 'r_gross': float(r_gross),
        'fee_r': float(fee_r), 'funding_r': float(funding_r),
        'r': float(r_gross) - float(fee_r) - float(funding_r),
        'reason': reason, 'bars': int(bars),
        'gate': gate.name,
        'k_star': meta.get('k_star'), 'funding_rate_entry': meta.get('rate'),
        'carry_entry': meta.get('carry'), 'gate_median': meta.get('median'),
        'gate_dev': meta.get('dev'),
    }


def replay_c2(pair, d, frows, gate: Gate, stream: str, counters: dict):
    """Frozen C2 trend_pullback loop with the given gate, 7 bps/side cost."""
    rows = []
    seen = settlement_grid(frows)
    n = len(d)
    i = 210
    while i < n - 1:
        regime, _rconf, sig = c2_signal(d, i)
        if not sig:
            i += 1
            continue
        side_s, dist, fixed_target, _mode = sig
        side = 1 if side_s == 'LONG' else -1
        entry = float(d['o'].iloc[i + 1])
        stop = entry - side * dist
        risk0 = abs(entry - stop)
        if risk0 <= 0 or risk0 / entry > 0.15:
            i += 1
            continue
        signal_bar_ts = int(d['ts'].iloc[i])
        D_i = signal_bar_ts + TF_MS
        entry_ms = int(pd.Timestamp(d['dt'].iloc[i + 1]).timestamp() * 1000)
        if entry_ms != D_i:
            raise RuntimeError(f'{pair}: C2 next-open entry_ms != signal_ts+4h')
        admit, meta = gate.decide(side, D_i, counters)
        if not admit:
            i += 1
            continue
        target = (fixed_target if fixed_target is not None
                  else entry + side * 3.0 * risk0)
        if (side == 1 and target <= entry) or (side == -1 and target >= entry):
            i += 1
            continue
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
        if not holding_has_all_settlements(entry_ms, exit_ms, seen):
            raise RuntimeError(f'{pair}: missing settled funding in C2 hold '
                               f'{entry_ms}..{exit_ms}')
        r_gross = side * (exit_px - entry) / risk0
        fee_r = (entry + exit_px) * FEE_PRIMARY / risk0
        fr = rf.funding_cost_r(side_s, entry, risk0, entry_ms, exit_ms, frows)
        bars = max(0, int((exit_ms - entry_ms) // TF_MS))
        rows.append(_make_row(pair, 'c2', stream, gate, side_s, side,
                              entry_ms, exit_ms, entry, exit_px, risk0,
                              r_gross, fee_r, fr, why, bars,
                              signal_bar_ts, meta))
        i = exit_i + 1
    return rows


def replay_vol(pair, d, funding, frows, gate: Gate, stream: str,
               counters: dict):
    """Frozen VOL expansion loop with the given gate, 7 bps/side cost."""
    rows = []
    seen = settlement_grid(frows)
    n = len(d)
    i = 210
    while i < n - 1:
        sig = vol_signal(d, i)
        if not sig:
            i += 1
            continue
        side_s, dist, _target_spec, target_r, max_bars = sig
        side = 1 if side_s == 'LONG' else -1
        entry = float(d['open'].iloc[i + 1])
        stop = entry - side * dist
        risk0 = abs(entry - stop)
        if risk0 <= 0 or risk0 / entry > 0.25:
            i += 1
            continue
        signal_bar_ts = int(d['ts'].iloc[i])
        D_i = signal_bar_ts + TF_MS
        entry_ms = int(d['ts'].iloc[i]) + TF_MS
        admit, meta = gate.decide(side, D_i, counters)
        if not admit:
            i += 1
            continue
        target = entry + side * target_r * risk0 if target_r else None
        exit_px = exit_i = why = None
        for j in range(i + 1, n):
            o, h, l, c = (float(d['open'].iloc[j]), float(d['high'].iloc[j]),
                          float(d['low'].iloc[j]), float(d['close'].iloc[j]))
            if (o <= stop) if side == 1 else (o >= stop):
                exit_px, exit_i, why = o, j, 'Stop Loss'
                break
            if target is not None and ((o >= target) if side == 1 else (o <= target)):
                exit_px, exit_i, why = o, j, 'Take Profit'
                break
            if (l <= stop) if side == 1 else (h >= stop):
                exit_px, exit_i, why = stop, j, 'Stop Loss'
                break
            if target is not None and ((h >= target) if side == 1 else (l <= target)):
                exit_px, exit_i, why = target, j, 'Take Profit'
                break
            if j - i >= max_bars:
                exit_px, exit_i, why = c, j, 'Time'
                break
        if exit_px is None:
            exit_i = n - 1
            exit_px, why = float(d['close'].iloc[exit_i]), 'End of Data'
        exit_ms = int(d['ts'].iloc[exit_i]) + TF_MS
        if not holding_has_all_settlements(entry_ms, exit_ms, seen):
            raise RuntimeError(f'{pair}: missing settled funding in VOL hold '
                               f'{entry_ms}..{exit_ms}')
        gross_r = side * (exit_px - entry) / risk0
        fee_r = (entry + exit_px) * vm.FEE / risk0
        fr = vm._funding_cost_r(side, entry, risk0, entry_ms, exit_ms, funding)
        rows.append(_make_row(pair, 'vol', stream, gate, side_s, side,
                              entry_ms, exit_ms, entry, exit_px, risk0,
                              gross_r, fee_r, fr, why, int(exit_i - i),
                              signal_bar_ts, meta))
        i = exit_i + 1
    return rows


# ------------------------------------------------------------------ frozen refs
def frozen_c2_baseline(pair, state):
    return c2v.simulate_pair_variant(pair, variant='funding_tailwind',
                                     threshold=FROZEN_THRESHOLD, state=state)


def frozen_vol_baseline(pair, d_vol, funding):
    return v19.replay_pair_gate_first(pair, d_vol, funding,
                                      threshold=FROZEN_THRESHOLD)


def _norm_frozen_ref(arm: str, rows: list) -> list:
    out = []
    for t in rows:
        entry_ms = int(pd.Timestamp(t.get('entry_dt')).timestamp() * 1000)
        exit_ms = int(pd.Timestamp(
            t.get('exit_available_dt') or t.get('exit_dt')).timestamp() * 1000)
        out.append({
            'pair': t['pair'], 'arm': arm, 'side': t['side'],
            'entry_ms': entry_ms, 'exit_ms': exit_ms,
            'reason': t['reason'], 'entry': float(t['entry']),
            'exit': float(t['exit']), 'risk0': float(t['risk0']),
            'bars': int(t['bars']),
            'r_gross': float(t['r_gross']), 'funding_r': float(t['funding_r']),
        })
    return out


def compare_parity(ref_rows: list, our_rows: list) -> dict:
    """0 mismatches on selection/price fields + r recomputed at 7 bps/side."""
    def key(t):
        return (t['pair'], t['side'], int(t['entry_ms']), int(t['exit_ms']),
                str(t['reason']))

    ref = {key(t): t for t in ref_rows}
    ours = {key(t): t for t in our_rows}
    missing = sorted(set(ref) - set(ours))
    extra = sorted(set(ours) - set(ref))
    field_diffs = []
    r_diffs = []
    for k in sorted(set(ref) & set(ours)):
        a, b = ref[k], ours[k]
        for f in ('entry', 'exit', 'risk0', 'bars'):
            if f in ('entry', 'exit', 'risk0'):
                same = float(a[f]) == float(b[f])
            else:
                same = int(a[f]) == int(b[f])
            if not same:
                field_diffs.append({'key': list(k), 'field': f,
                                    'ref': a[f], 'ours': b[f]})
        r_ref = (float(a['r_gross'])
                 - (float(a['entry']) + float(a['exit'])) * FEE_PRIMARY
                 / float(a['risk0']) - float(a['funding_r']))
        r_ours = (float(b['r_gross'])
                  - (float(b['entry']) + float(b['exit'])) * FEE_PRIMARY
                  / float(b['risk0']) - float(b['funding_r']))
        d = abs(r_ref - r_ours)
        if d > 1e-8:
            r_diffs.append({'key': list(k), 'diff': d, 'ref': r_ref,
                            'ours': r_ours})
    return {
        'ref_n': len(ref_rows), 'ours_n': len(our_rows),
        'matched': len(set(ref) & set(ours)),
        'missing': len(missing), 'extra': len(extra),
        'field_diffs': len(field_diffs),
        'r_diffs_over_1e-8': len(r_diffs),
        'max_r_abs_diff': max((x['diff'] for x in r_diffs), default=0.0),
        'examples_missing': [list(x) for x in missing[:5]],
        'examples_extra': [list(x) for x in extra[:5]],
        'examples_field_diffs': field_diffs[:5],
        'examples_r_diffs': r_diffs[:5],
        'ok': (len(missing) == 0 and len(extra) == 0
               and len(field_diffs) == 0 and len(r_diffs) == 0),
    }


def truncation_parity(full_rows: list, trunc_rows: list, tstar_ms: int) -> dict:
    """Compare full vs truncated runs at fixed T* = 2025-12-15T00:00:00Z."""
    full_done = [t for t in full_rows if int(t['exit_ms']) <= tstar_ms]
    full_cross = [t for t in full_rows if int(t['exit_ms']) > tstar_ms]
    trunc_by_key = {(t['pair'], t['side'], int(t['entry_ms'])): t
                    for t in trunc_rows}
    full_entry_keys = {(t['pair'], t['side'], int(t['entry_ms']))
                       for t in full_rows}
    diffs = []
    matched = 0
    for t in full_done:
        k = (t['pair'], t['side'], int(t['entry_ms']))
        u = trunc_by_key.get(k)
        if u is None:
            diffs.append({'key': list(k), 'problem': 'missing_in_truncated'})
            continue
        for f in ('exit_ms', 'reason', 'entry', 'exit', 'risk0', 'bars'):
            same = (int(u[f]) == int(t[f]) if f in ('exit_ms', 'bars')
                    else (u[f] == t[f] if f == 'reason'
                          else float(u[f]) == float(t[f])))
            if not same:
                diffs.append({'key': list(k), 'field': f,
                              'full': t[f], 'trunc': u[f]})
        if abs(float(u['r']) - float(t['r'])) > 1e-8:
            diffs.append({'key': list(k), 'field': 'r',
                          'full': t['r'], 'trunc': u['r']})
        matched += 1
    extra_trunc = []
    for t in trunc_rows:
        k = (t['pair'], t['side'], int(t['entry_ms']))
        if k not in full_entry_keys:
            extra_trunc.append(list(k))
    return {
        'tstar_ms': int(tstar_ms),
        'full_n': len(full_rows), 'trunc_n': len(trunc_rows),
        'full_closed_by_tstar': len(full_done),
        'full_crossing_tstar_excluded': len(full_cross),
        'matched': matched,
        'diffs': len(diffs),
        'extra_in_truncated': len(extra_trunc),
        'examples': diffs[:5] + [{'extra': x} for x in extra_trunc[:5]],
        'ok': len(diffs) == 0 and len(extra_trunc) == 0,
    }
