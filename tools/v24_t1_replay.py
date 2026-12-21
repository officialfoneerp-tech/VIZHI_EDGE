#!/usr/bin/env python3
"""V24-T1 frozen C2 / V19 VOL replay adapters + single fixed guard G.

The signal, stop, target, hold-cap, exit ordering and funding gate are the
frozen implementations.  The only addition is the pre-registered guard G,
applied gate-first before entry:

    reject a SHORT entry if causal btc_trend == bull OR
    btc_reversal == reversal_up; fail closed when causal BTC context is
    missing/undefined/insufficient.  LONG entries are never filtered by G.

Costs follow FRESH_DATA_SPEC.json / pre-registration section 3: 7 bps per side
on entry and exit notional, plus every settled funding event strictly after
entry through exit (dynamic intervals preserved, fail closed on any missing
expected 8h settlement).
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

from tools import v24_t1_common as vc  # noqa: E402


def _audit_add(audit: dict | None, key: str, n: int = 1):
    if audit is not None:
        audit[key] = int(audit.get(key, 0)) + int(n)


def _row_base(pair, stream, side_s, side, entry, exit_px, risk0, r_gross,
              fee_r, funding_r, reason, entry_ms, exit_ms, bars, i, extra=None):
    row = {
        'pair': pair, 'stream': stream, 'side': side_s, 'side_sign': side,
        'entry': float(entry), 'exit': float(exit_px), 'risk0': float(risk0),
        'r': float(r_gross - fee_r - funding_r),
        'r_gross': float(r_gross), 'cost_r': float(fee_r), 'fee_r': float(fee_r),
        'funding_r': float(funding_r), 'reason': reason,
        'bars': int(bars),
        'entry_ms': int(entry_ms), 'exit_ms': int(exit_ms),
        'entry_dt': pd.Timestamp(int(entry_ms), unit='ms', tz='UTC').isoformat(),
        'exit_available_dt': pd.Timestamp(int(exit_ms), unit='ms', tz='UTC').isoformat(),
        'dt': pd.Timestamp(int(exit_ms), unit='ms', tz='UTC').isoformat(),
        'entry_year': int(pd.Timestamp(int(entry_ms), unit='ms', tz='UTC').year),
    }
    if extra:
        row.update(extra)
    return row


def _attach_context(row, pair_ctx, btc_ctx, funding):
    row.update(vc.context_fields(btc_ctx, pair_ctx, funding,
                                 row['entry_ms'], row['side_sign']))
    return row


def replay_c2_pair(pair, d, funding: vc.FundingData, variant='funding_tailwind',
                   threshold=vc.THRESHOLD, btc_ctx=None, guard=False,
                   pair_ctx=None, audit=None):
    """C2 trend_pullback frozen loop (p23/v21 adapter).

    variant: 'funding_tailwind' = B-C2-FT; 'baseline' = reference B-C2.
    guard: apply the single fixed guard G gate-first before entry.
    """
    from tools.research_v4 import regime_framework as rf
    from tools.strategy_replay import funding_cost_r

    n = len(d)
    rows = []
    i = 210
    while i < n - 1:
        regime, rconf = rf.classify(d, i)
        sig = rf._signal('trend_pullback', d, i, regime)
        if not sig:
            i += 1
            continue
        side_s, dist, fixed_target, mode = sig
        side = 1 if side_s == 'LONG' else -1
        entry = float(d['o'].iloc[i + 1])
        stop = entry - side * dist
        risk0 = abs(entry - stop)
        if risk0 <= 0 or risk0 / entry > 0.15:
            _audit_add(audit, 'risk_invalid')
            i += 1
            continue
        entry_ms = int(d['ts'].iloc[i + 1])
        # guard G (gate-first; rejected signal consumes only its own bar)
        if guard:
            allowed, why, _ctx = vc.guard_decision(btc_ctx, side, entry_ms)
            if not allowed:
                _audit_add(audit, 'rejected_guard')
                _audit_add(audit, f'rejected_guard:{why}')
                i += 1
                continue
        # frozen funding tailwind gate, applied before entry
        rate = None
        carry = None
        if variant == 'funding_tailwind':
            rate = funding.last_rate(entry_ms)
            if rate is None:
                _audit_add(audit, 'rejected_funding_missing')
                i += 1
                continue
            carry = -side * float(rate)
            if carry < float(threshold):
                _audit_add(audit, 'rejected_funding_gate')
                i += 1
                continue
        target = (fixed_target if fixed_target is not None
                  else entry + side * 3.0 * risk0)
        if (side == 1 and target <= entry) or (side == -1 and target >= entry):
            _audit_add(audit, 'target_invalid')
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
        exit_ms = int(d['ts'].iloc[exit_i]) + vc.TF4_MS
        if entry_ms >= vc.CUTOFF_MS or exit_ms >= vc.CUTOFF_MS:
            _audit_add(audit, 'cutoff_excluded')
            i = exit_i + 1
            continue
        if not funding.complete(entry_ms, exit_ms):
            _audit_add(audit, 'funding_hold_incomplete')
            i = exit_i + 1
            continue
        fee_r = (entry + exit_px) * vc.FEE / risk0
        fr = funding_cost_r(side_s, entry, risk0, entry_ms, exit_ms,
                            funding.rows)
        r_gross = side * (exit_px - entry) / risk0
        bars = max(0, int((exit_ms - entry_ms) // vc.TF4_MS))
        row = _row_base(pair, 'c2_funding_tailwind', side_s, side, entry,
                        exit_px, risk0, r_gross, fee_r, fr, why, entry_ms,
                        exit_ms, bars, i, extra={
                            'signal_bar_ts': int(d['ts'].iloc[i]),
                            'regime': regime, 'regime_conf': rconf,
                            'mode': mode, 'strategy': 'C2_trend_pullback',
                            'variant': variant,
                            'funding_rate_entry': rate, 'carry_entry': carry,
                        })
        row = _attach_context(row, pair_ctx, btc_ctx, funding)
        rows.append(row)
        i = exit_i + 1
    return rows


def replay_vol_pair(pair, d, funding: vc.FundingData, threshold=vc.THRESHOLD,
                    btc_ctx=None, guard=False, pair_ctx=None, audit=None):
    """Frozen V19 gate-first VOL_EXPANSION_4H + funding tailwind loop."""
    import v18_mechanisms as vm

    n = len(d)
    out = []
    i = 210
    while i < n - 1:
        sig = vm.signals_vol_expansion(d, i)
        if not sig:
            i += 1
            continue
        side_s, dist, _target_spec, target_r, max_bars = sig
        side = 1 if side_s == 'LONG' else -1
        entry = float(d['open'].iloc[i + 1])
        stop = entry - side * dist
        risk0 = abs(entry - stop)
        if risk0 <= 0 or risk0 / entry > 0.25:
            _audit_add(audit, 'risk_invalid')
            i += 1
            continue
        entry_ms = int(d['ts'].iloc[i]) + vc.TF4_MS
        if guard:
            allowed, why, _ctx = vc.guard_decision(btc_ctx, side, entry_ms)
            if not allowed:
                _audit_add(audit, 'rejected_guard')
                _audit_add(audit, f'rejected_guard:{why}')
                i += 1
                continue
        rate = None
        carry = None
        if threshold is not None:
            rate = funding.last_rate(entry_ms)
            if rate is None:
                _audit_add(audit, 'rejected_funding_missing')
                i += 1
                continue
            carry = -side * float(rate)
            if carry < float(threshold):
                _audit_add(audit, 'rejected_funding_gate')
                i += 1
                continue
        target = entry + side * target_r * risk0
        exit_px = exit_i = exit_why = None
        for j in range(i + 1, n):
            o, h, l, c = (float(d['open'].iloc[j]), float(d['high'].iloc[j]),
                          float(d['low'].iloc[j]), float(d['close'].iloc[j]))
            if (o <= stop) if side == 1 else (o >= stop):
                exit_px, exit_i, exit_why = o, j, 'Stop Loss'
                break
            if (o >= target) if side == 1 else (o <= target):
                exit_px, exit_i, exit_why = o, j, 'Take Profit'
                break
            if (l <= stop) if side == 1 else (h >= stop):
                exit_px, exit_i, exit_why = stop, j, 'Stop Loss'
                break
            if (h >= target) if side == 1 else (l <= target):
                exit_px, exit_i, exit_why = target, j, 'Take Profit'
                break
            if j - i >= max_bars:
                exit_px, exit_i, exit_why = c, j, 'Time'
                break
        if exit_px is None:
            exit_i = n - 1
            exit_px, exit_why = float(d['close'].iloc[exit_i]), 'End of Data'
        exit_ms = int(d['ts'].iloc[exit_i]) + vc.TF4_MS
        if entry_ms >= vc.CUTOFF_MS or exit_ms >= vc.CUTOFF_MS:
            _audit_add(audit, 'cutoff_excluded')
            i = exit_i + 1
            continue
        if not funding.complete(entry_ms, exit_ms):
            _audit_add(audit, 'funding_hold_incomplete')
            i = exit_i + 1
            continue
        fee_r = (entry + exit_px) * vc.FEE / risk0
        fr = vm._funding_cost_r(side, entry, risk0, entry_ms, exit_ms,
                                funding.rows)
        r_gross = side * (exit_px - entry) / risk0
        bars = int(exit_i - i)
        row = _row_base(pair, 'vol_funding_tailwind', side_s, side, entry,
                        exit_px, risk0, r_gross, fee_r, fr, exit_why, entry_ms,
                        exit_ms, bars, i, extra={
                            'signal_bar_ts': int(d['ts'].iloc[i]),
                            'regime': None, 'regime_conf': None,
                            'mode': 'VOL_EXPANSION_4H',
                            'strategy': 'VOL_EXPANSION_4H',
                            'variant': 'funding_tailwind',
                            'funding_rate_entry': rate, 'carry_entry': carry,
                        })
        row = _attach_context(row, pair_ctx, btc_ctx, funding)
        out.append(row)
        i = exit_i + 1
    return out


# ---------------------------------------------------------------------------
# Independent frozen-reference baseline adapter for the parity gate
# ---------------------------------------------------------------------------
def _normalize_ref_c2(rows):
    out = []
    for t in rows:
        entry_ms = int(pd.Timestamp(t['entry_dt']).timestamp() * 1000)
        ex = t.get('exit_available_dt') or t.get('dt')
        exit_ms = int(pd.Timestamp(ex).timestamp() * 1000)
        out.append({
            'pair': t['pair'], 'side': str(t['side']).upper(),
            'entry_ms': entry_ms, 'exit_ms': exit_ms,
            'reason': t.get('reason'), 'entry': float(t['entry']),
            'exit': float(t['exit']), 'risk0': float(t['risk0']),
            'r': float(t['r']),
        })
    return out


def reference_c2_via_frozen(pair, state, variant='funding_tailwind'):
    """Frozen c2_variants loop with the pre-registered 7 bps/side cost."""
    from tools.research_v4 import regime_framework as rf
    import c2_variants as cv
    orig = rf.execution_costs

    def _flat_cost(_pair, entry, exit_px, stop_pct, quote_vol_usd,
                   account_equity, risk_pct, entry_is_maker, exit_is_maker,
                   stress=1.0, venue='binance', min_fee_r=0.0):
        risk0 = abs(float(entry) * float(stop_pct)) or 1.0
        fee = (float(entry) + float(exit_px)) * vc.FEE / risk0
        return {'fee_r': fee, 'slippage_r': 0.0, 'cost_r': fee,
                'notional_usd': 0.0, 'spread_bps': 0.0, 'impact_bps': 0.0}

    try:
        rf.execution_costs = _flat_cost
        rows = cv.simulate_pair_variant(
            pair, variant=variant, threshold=vc.THRESHOLD, state=state)
    finally:
        rf.execution_costs = orig
    return _normalize_ref_c2(rows)


def reference_vol_via_frozen(pair, d, funding: vc.FundingData):
    """Frozen V19 gate-first implementation (its own 7 bps/side FEE)."""
    import v19_vol_funding as v19
    rows = v19.replay_pair_gate_first(
        pair, d, funding.rows, threshold=vc.THRESHOLD)
    out = []
    for t in rows:
        out.append({
            'pair': t['pair'], 'side': str(t['side']).upper(),
            'entry_ms': int(t['entry_ms']), 'exit_ms': int(t['exit_ms']),
            'reason': t.get('reason'), 'entry': float(t['entry']),
            'exit': float(t['exit']), 'risk0': float(t['risk0']),
            'r': float(t['r']),
        })
    return out


def filter_reference_for_cutoff(rows, funding: vc.FundingData):
    return [t for t in rows
            if int(t['entry_ms']) < vc.CUTOFF_MS
            and int(t['exit_ms']) < vc.CUTOFF_MS
            and funding.complete(t['entry_ms'], t['exit_ms'])]


def parity_compare(ours, ref, label):
    def key(t):
        return (t['pair'], str(t['side']).upper(), int(t['entry_ms']),
                int(t['exit_ms']), str(t['reason']))

    om = {key(t): t for t in ours}
    rm = {key(t): t for t in ref}
    missing = sorted(set(rm) - set(om))
    extra = sorted(set(om) - set(rm))
    diffs = []
    max_diff = 0.0
    for k in sorted(set(om) & set(rm)):
        a, b = om[k], rm[k]
        for f in ('entry', 'exit', 'risk0', 'r'):
            d = abs(float(a[f]) - float(b[f]))
            max_diff = max(max_diff, d)
            if d > 1e-8:
                diffs.append({'key': list(k), 'field': f, 'diff': d,
                              'ours': a[f], 'ref': b[f]})
    return {
        'label': label, 'ours_n': len(ours), 'ref_n': len(ref),
        'matched': len(set(om) & set(rm)),
        'missing_in_ours': len(missing), 'extra_in_ours': len(extra),
        'value_diffs': len(diffs), 'max_abs_diff': max_diff,
        'examples_missing': [list(x) for x in missing[:5]],
        'examples_extra': [list(x) for x in extra[:5]],
        'examples_diffs': diffs[:5],
        'ok': len(missing) == 0 and len(extra) == 0 and len(diffs) == 0,
    }
