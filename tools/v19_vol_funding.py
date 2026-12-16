#!/usr/bin/env python3
"""V19 gate-first replay — Volatility Expansion 4H + Funding Tailwind.

This is the causal correction to the V18-CONT-1 post-hoc overlay: the frozen
funding gate is applied BEFORE entry, so a rejected signal consumes only its
own bar and can free the pair for a later signal. Signal rule, stop, target,
hold cap, costs (7 bps/side), funding convention and threshold are unchanged
from V18. The committed trade stream is the parity target for the V19 paper
engine.

    /home/ubuntu/edge-v14/.venv/bin/python tools/v19_vol_funding.py \
      --pairs 20 --json research/external_tech/evidence/v19/vol_funding_gate_first.json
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
from mc_robustness import optimal_block_length, simulate  # noqa: E402
import v18_mechanisms as vm  # noqa: E402

THRESHOLD = 0.00005
FEE = vm.FEE
TF_MS = vm.TF_MS
FUNDING_MS = vm.FUNDING_MS
HOLD_START = vm.HOLD_START


def _last_settled(rows, ms):
    rate = None
    for ts, r in rows:
        if int(ts) <= int(ms):
            rate = float(r)
        else:
            break
    return rate


def _holding_has_all_settlements(entry_ms, exit_ms, rows):
    expected = list(range(((int(entry_ms) // FUNDING_MS) + 1) * FUNDING_MS,
                          int(exit_ms) + 1, FUNDING_MS))
    seen = {int(round(int(ts) / FUNDING_MS)) * FUNDING_MS for ts, _ in rows}
    return all(ts in seen for ts in expected)


def replay_pair_gate_first(pair, d, funding, threshold=THRESHOLD,
                           rank_threshold=0.70, short_only=False):
    """Gate-first causal replay of one pair; threshold=None = unfiltered VOL.

    rank_threshold=0.70 and short_only=False are the frozen core defaults.
    They are parameters only so a separate, explicitly pre-registered trial
    module can call the same loop for fixed candidate variants.
    """
    rows = funding['rows'] if isinstance(funding, dict) else funding
    out = []
    n = len(d)
    i = 210
    while i < n - 1:
        if rank_threshold == 0.70:
            sig = vm.signals_vol_expansion(d, i)
        else:
            if i < 206 or i >= len(d) or i < 1:
                sig = None
            else:
                atr = d['atr'].iloc[i]
                pr = d['atr_pct_rank'].iloc[i - 1]
                rk = d['atr_pct_rank'].iloc[i]
                if (pd.isna(atr) or pd.isna(pr) or pd.isna(rk)
                        or not (float(pr) < float(rank_threshold) <= float(rk))):
                    sig = None
                else:
                    o0, c0 = float(d['open'].iloc[i]), float(d['close'].iloc[i])
                    e200 = float(d['ema200'].iloc[i])
                    dist0 = 1.5 * float(atr)
                    if c0 > o0 and c0 > e200:
                        sig = ('LONG', dist0, None, 3.0, 20)
                    elif c0 < o0 and c0 < e200:
                        sig = ('SHORT', dist0, None, 3.0, 20)
                    else:
                        sig = None
        if not sig:
            i += 1
            continue
        side_s, dist, target_spec, target_r, max_bars = sig
        side = 1 if side_s == 'LONG' else -1
        if short_only and side != -1:
            i += 1
            continue
        entry = float(d['open'].iloc[i + 1])
        stop = entry - side * dist
        risk0 = abs(entry - stop)
        if risk0 <= 0 or risk0 / entry > 0.25:
            i += 1
            continue
        entry_ms = int(d['ts'].iloc[i]) + TF_MS
        rate = _last_settled(rows, entry_ms)
        carry = None
        if threshold is not None:
            if rate is None:
                raise SystemExit(f'{pair}: no settled funding at/before {entry_ms}')
            carry = -side * float(rate)
            if carry < float(threshold):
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
        if not _holding_has_all_settlements(entry_ms, exit_ms, rows):
            raise SystemExit(f'{pair}: missing funding settlement in hold '
                             f'{entry_ms}..{exit_ms}')
        gross_r = side * (exit_px - entry) / risk0
        fee_r = (entry + exit_px) * FEE / risk0
        fr = vm._funding_cost_r(side, entry, risk0, entry_ms, exit_ms, funding)
        exit_dt = str(pd.Timestamp(exit_ms, unit='ms', tz='UTC'))
        out.append({
            'pair': pair, 'side': side_s,
            'entry_dt': str(pd.Timestamp(entry_ms, unit='ms', tz='UTC')),
            'exit_dt': exit_dt, 'entry_ms': int(entry_ms), 'exit_ms': int(exit_ms),
            'entry': entry, 'exit': float(exit_px), 'risk0': float(risk0),
            'r': float(gross_r - fee_r - fr), 'r_gross': float(gross_r),
            'fee_r': float(fee_r), 'funding_r': float(fr), 'reason': why,
            'bars': int(exit_i - i), 'dt': exit_dt,
            'funding_rate_entry': None if rate is None else float(rate),
            'carry_entry': None if carry is None else float(carry),
        })
        i = exit_i + 1
    return out


def stats(rows):
    if not rows:
        return {'n': 0}
    r = np.array([x['r'] for x in rows], float)
    wins, losses = r[r > 0], -r[r < 0]
    eq = np.cumsum(r)
    dd = float((eq - np.maximum.accumulate(eq)).min())
    return {'n': int(len(r)), 'win': round(float((r > 0).mean() * 100), 1),
            'exp': round(float(r.mean()), 4),
            'pf': round(float(wins.sum() / losses.sum()), 3)
            if losses.sum() > 0 else None,
            'tot': round(float(r.sum()), 2), 'maxdd_r': round(dd, 2)}


def _robustness(rows, hold_start=HOLD_START, runs=2000):
    df = pd.DataFrame(rows)
    df['entry'] = pd.to_datetime(df['entry_dt'], utc=True)
    df = df.sort_values('entry').reset_index(drop=True)
    out = {'all': stats(rows),
           'development': stats(df[df['entry'] < hold_start].to_dict('records')),
           'holdout': stats(df[df['entry'] >= hold_start].to_dict('records')),
           'pairs': {p: stats(g.to_dict('records'))
                     for p, g in df.groupby('pair')},
           'by_side': {p: stats(g.to_dict('records'))
                       for p, g in df.groupby('side')}}
    r = df['r'].to_numpy(float)
    if len(r) >= 11:
        mc = simulate(r, runs=runs,
                      block=optimal_block_length(r)['stationary'],
                      scheme='stationary', risk_frac=0.01, dd_limit=0.15)
        out['monte_carlo'] = {'runs': mc.runs,
                              'block': round(mc.block, 4),
                              'prob_exp_le_0': mc.prob_exp_le_0,
                              'dd_p95': round(mc.dd_p95, 4)}
    span = df['entry'].max() - df['entry'].min() if len(df) else None
    edges = [df['entry'].min() + span * i / 4 for i in range(4)] if len(df) else []
    folds = []
    for k in range(4):
        if not len(df):
            break
        seg = (df[(df['entry'] >= edges[k]) & (df['entry'] < edges[k + 1])]
               if k < 3 else df[df['entry'] >= edges[k]])
        st = stats(seg.to_dict('records'))
        folds.append({'fold': k + 1, 'n': st['n'], 'exp': st.get('exp'),
                      'pf': st.get('pf')})
    out['folds'] = folds
    # calendar months by exit day (same convention as V18 overlay's monthly view)
    df['exit'] = pd.to_datetime(df['exit_dt'], utc=True)
    mon = df.groupby(df['exit'].dt.strftime('%Y-%m'))['r'].agg(['sum', 'count'])
    out['monthly_by_exit'] = {
        m: {'r': round(float(row['sum']), 3), 'n': int(row['count'])}
        for m, row in mon.iterrows()}
    out['positive_exit_months'] = int((mon['sum'] > 0).sum())
    out['exit_months'] = int(len(mon))
    # stress: fee_r is one side-cost total; subtract it once for 2x total fee,
    # twice for 3x total fee (research FEE is conservative 7 bps/side).
    out['doubled_cost'] = stats(
        [{**t, 'r': t['r'] - t.get('fee_r', 0.0)} for t in rows])
    out['tripled_cost'] = stats(
        [{**t, 'r': t['r'] - 2.0 * t.get('fee_r', 0.0)} for t in rows])
    return out


def load_730d(pairs):
    data, funding = {}, {}
    for p in pairs:
        d = vm.load(p)
        f = vm.load_funding(p)
        if d is None or len(d) < 500 or not f or len(f['rows']) < 100:
            print('skip', p, 'candles', None if d is None else len(d),
                  'funding', 0 if not f else len(f['rows']), flush=True)
            continue
        data[p] = d
        funding[p] = f
    val, bad = {}, []
    for p, d in sorted(data.items()):
        rows = funding[p]['rows']
        first_ms, last_ms = int(rows[0][0]), int(rows[-1][0])
        bar_first = int(d['ts'].iloc[0])
        bar_last_end = int(d['ts'].iloc[-1]) + TF_MS
        expected = max(1, (bar_last_end - bar_first) // FUNDING_MS)
        coverage = len(rows) / expected
        ok = first_ms <= bar_first and last_ms >= bar_last_end and coverage >= 0.98
        val[p] = {'rows': len(rows), 'expected': expected,
                  'coverage': round(coverage, 4),
                  'first': str(pd.Timestamp(first_ms, unit='ms', tz='UTC')),
                  'last': str(pd.Timestamp(last_ms, unit='ms', tz='UTC')),
                  'ok': bool(ok)}
        if not ok:
            bad.append(p)
    if bad:
        raise SystemExit('funding coverage incomplete for: ' + ','.join(bad))
    return data, funding, val


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--pairs', type=int, default=20)
    ap.add_argument('--json', required=True)
    args = ap.parse_args(argv)
    from strategy_replay import DEFAULT_PAIRS
    pairs = DEFAULT_PAIRS[:args.pairs]
    data, funding, val = load_730d(pairs)
    rows = []
    baseline_rows = []
    for p in sorted(data):
        rows.extend(replay_pair_gate_first(p, data[p], funding[p]))
        baseline_rows.extend(replay_pair_gate_first(
            p, data[p], funding[p], threshold=None))
    rows.sort(key=lambda r: (r['entry_ms'], r['pair']))
    baseline_rows.sort(key=lambda r: (r['entry_ms'], r['pair']))
    out = {
        'tool': 'tools/v19_vol_funding.py',
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'trial_id': 'V19-CORR1',
        'method': 'causal gate-first replay before entry (V18-CONT-1 overlay filtered post-hoc)',
        'pairs': sorted(data), 'holdout_start': str(HOLD_START),
        'fee_per_side': FEE, 'threshold': THRESHOLD,
        'funding_validation': val,
        'gate_first': _robustness(rows),
        'baseline_unfiltered': _robustness(baseline_rows),
        'trades': rows,
    }
    Path(args.json).parent.mkdir(parents=True, exist_ok=True)
    Path(args.json).write_text(json.dumps(out, indent=2, default=str) + '\n')
    print(json.dumps({k: out[k] for k in ('gate_first',)}, indent=1)[:2500])
    print('written', args.json, 'trades', len(rows),
          'baseline', len(baseline_rows))
    return 0


if __name__ == '__main__':
    sys.exit(main())
