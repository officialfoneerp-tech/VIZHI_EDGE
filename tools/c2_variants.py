#!/usr/bin/env python3
"""Research-only C2 variants (frozen rule, research harness only).

C2 is defined in the separate `edge-research-v4` repository
(`tools/research_v4/regime_framework.py`). This tool imports that frozen rule
and re-implements its execution loop with two switches, so the baseline can be
proven byte-identical to the shipped simulator before a variant is judged:

baseline
    exactly the frozen simulator (fixed 3R target, 30-bar cap, next-open entry,
    intrabar stop-before-target, Binance commission+spread+impact, settled
    funding). The harness refuses to compare if its baseline differs from the
    shipped `simulate_pair` on any trade.
funding_tailwind
    take the trade only when the last settled funding rate before entry, from
    the trader's side, is not a cost: carry = -side * rate >= +0.00005
    (shorts paid when longs pay, longs paid when shorts pay).
trail_1.5
    after price reaches +1R, trail the stop 1.5 * ATR(14) behind the best
    excursion instead of holding for the fixed target.
funding_trail
    both of the above.

    C2_RESEARCH_REPO=/home/ubuntu/edge-research-v4 \
    .venv/bin/python tools/c2_variants.py \
        --variants baseline,funding_tailwind --json .../c2_variants.json
"""
import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

from mc_robustness import optimal_block_length, simulate  # noqa: E402
from strategy_replay import metrics                          # noqa: E402

DEFAULT_REPO = '/home/ubuntu/edge-research-v4'
PULLBACK_MAX_BARS = 30
TF = 4
RISK_PCT = 0.5


def _repo():
    repo = os.environ.get('C2_RESEARCH_REPO', DEFAULT_REPO)
    if repo not in sys.path:
        sys.path.insert(0, repo)
        sys.path.insert(0, str(Path(repo) / 'tools'))
    return repo


def _funding_before(funding, ms):
    last = None
    for ts, rate in funding:
        if int(ts) <= int(ms):
            last = float(rate)
        else:
            break
    return last


def simulate_pair_variant(pair, variant='baseline', threshold=0.00005,
                          trail_atr=1.5, state=None):
    repo = _repo()
    from tools.research_v4 import regime_framework as rf
    raw, d, funding = state if state is not None else rf._state(pair)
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
            i += 1
            continue
        entry_dt = pd.Timestamp(d['dt'].iloc[i + 1])
        entry_ms = int(entry_dt.timestamp() * 1000)
        if 'funding' in variant:
            if variant == 'funding_short_only' and side != -1:
                i += 1
                continue
            rate = _funding_before(funding, entry_ms)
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
        trail_on = variant in ('trail_1.5', 'funding_trail')
        exit_px = exit_i = why = None
        best = entry
        armed = False
        for j in range(i + 1, n):
            op, hi, lo = (float(d['o'].iloc[j]), float(d['h'].iloc[j]),
                          float(d['l'].iloc[j]))
            if (op <= stop) if side == 1 else (op >= stop):
                exit_px, exit_i, why = op, j, 'Stop Loss'
                break
            if not trail_on:
                if (op >= target) if side == 1 else (op <= target):
                    exit_px, exit_i, why = op, j, 'Take Profit'
                    break
            if (lo <= stop) if side == 1 else (hi >= stop):
                exit_px, exit_i, why = stop, j, 'Stop Loss'
                break
            if not trail_on:
                if (hi >= target) if side == 1 else (lo <= target):
                    exit_px, exit_i, why = target, j, 'Take Profit'
                    break
            else:
                best = max(best, hi) if side == 1 else min(best, lo)
                one_r = entry + side * risk0
                if not armed and ((hi >= one_r) if side == 1 else (lo <= one_r)):
                    armed = True
                if armed:
                    cand = (best - trail_atr * atr if side == 1
                            else best + trail_atr * atr)
                    stop = max(stop, cand) if side == 1 else min(stop, cand)
            if j - i >= PULLBACK_MAX_BARS:
                exit_px, exit_i, why = float(d['c'].iloc[j]), j, 'Time'
                break
        if exit_px is None:
            exit_i = n - 1
            exit_px, why = float(d['c'].iloc[exit_i]), 'End of Data'
        exit_dt = pd.Timestamp(d['dt'].iloc[exit_i]) + pd.Timedelta(hours=TF)
        exit_ms = int(exit_dt.timestamp() * 1000)
        if not rf.funding_covers(funding, entry_ms, exit_ms):
            i = exit_i + 1
            continue
        hour_vol = float(d['v'].iloc[i]) * float(d['c'].iloc[i]) / TF
        costs = rf.execution_costs(pair, entry, exit_px, risk0 / entry,
                                   hour_vol, 1000.0, RISK_PCT,
                                   entry_is_maker=False,
                                   exit_is_maker=(why == 'Take Profit'),
                                   venue='binance')
        fr = rf.funding_cost_r(side_s, entry, risk0, entry_ms, exit_ms, funding)
        r_gross = side * (exit_px - entry) / risk0
        rows.append({
            'pair': pair, 'side': side_s, 'entry': entry, 'exit': exit_px,
            'risk0': risk0, 'r': r_gross - costs['cost_r'] - fr,
            'r_gross': r_gross, 'cost_r': costs['cost_r'], 'funding_r': fr,
            'reason': why, 'regime': regime,
            'bars': max(0, int((exit_ms - entry_ms) // (TF * 3600 * 1000))),
            'entry_dt': str(entry_dt), 'exit_available_dt': str(exit_dt),
            'dt': str(exit_dt),
        })
        i = exit_i + 1
    return rows


def _stats(rows):
    if not rows:
        return None
    m = metrics(rows)
    return m


def _monthly(rows):
    if not rows:
        return {'months': 0, 'positive_share': None}
    df = pd.DataFrame(rows)
    df['month'] = pd.to_datetime(df['dt'], utc=True).dt.strftime('%Y-%m')
    g = df.groupby('month')['r'].agg(['sum', 'count'])
    return {'months': int(len(g)), 'positive_share':
            round(float((g['sum'] > 0).mean()), 3),
            'monthly_r': {m: {'r': round(float(row['sum']), 3),
                              'n': int(row['count'])}
                          for m, row in g.iterrows()}}


def _mc(rows, runs=2000):
    r = np.asarray([x['r'] for x in rows], dtype=float)
    if len(r) < 10:
        return {'n': int(len(r)), 'skipped': 'fewer than 10 trades'}
    block = optimal_block_length(r)
    res = simulate(r, runs=runs, block=block['stationary'],
                   scheme='stationary', risk_frac=0.01, dd_limit=0.15)
    return {'n': int(len(r)), 'block': block, 'risk_frac': 0.01,
            'dd_limit': 0.15, **res.as_dict()}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--variants',
                    default='baseline,funding_tailwind,trail_1.5,funding_trail')
    ap.add_argument('--pairs', type=int, default=8)
    ap.add_argument('--threshold', type=float, default=0.00005)
    ap.add_argument('--trail-atr', type=float, default=1.5)
    ap.add_argument('--json', required=True)
    ap.add_argument('--validate', action='store_true',
                    help='require the baseline to match the frozen simulator')
    ap.add_argument('--threshold-scan', default='',
                    help='comma-separated carry thresholds; runs only the '
                         'funding filter and reports each, to show whether the '
                         'edge is a gradient or a lucky bucket')
    args = ap.parse_args(argv)
    repo = _repo()
    from tools.research_v4 import regime_framework as rf
    from tools.strategy_replay import DEFAULT_PAIRS
    pairs = DEFAULT_PAIRS[:args.pairs]
    # Pre-load state once per pair so every variant sees identical data.
    states = {}
    for pair in pairs:
        try:
            states[pair] = rf._state(pair)
        except Exception as exc:                       # noqa: BLE001
            print(f'{pair}: state failed {type(exc).__name__}: {exc}',
                  flush=True)
    now = datetime.now(timezone.utc)
    edges = {'30d': now - timedelta(days=30), '90d': now - timedelta(days=90),
             '180d': now - timedelta(days=180),
             '365d': now - timedelta(days=365),
             '730d': now - timedelta(days=730)}
    out = {'tool': 'tools/c2_variants.py',
           'generated_utc': now.isoformat(),
           'research_repo': repo, 'pairs': sorted(states),
           'threshold': args.threshold, 'trail_atr': args.trail_atr,
           'validation': {}, 'variants': {}}
    scan = [float(x) for x in args.threshold_scan.split(',') if x.strip()]
    if scan:
        out['threshold_scan'] = {}
        for thr in scan:
            rows = []
            for pair, state in states.items():
                rows.extend(simulate_pair_variant(
                    pair, variant='funding_tailwind', threshold=thr,
                    state=state))
            rows.sort(key=lambda r: (str(r['entry_dt']), str(r['pair'])))
            wins = {}
            for name, edge in edges.items():
                subset = [r for r in rows
                          if datetime.fromisoformat(str(r['entry_dt'])) >= edge]
                wins[name] = _stats(subset)
            ins = [r for r in rows
                   if datetime.fromisoformat(str(r['entry_dt'])) < edges['90d']]
            oos = [r for r in rows
                   if datetime.fromisoformat(str(r['entry_dt'])) >= edges['90d']]
            oos_stats = _stats(oos)
            item = {'windows': wins,
                    'in_sample': _stats(ins), 'out_of_sample': oos_stats,
                    'monthly_365': _monthly([r for r in rows if datetime.fromisoformat(
                        str(r['entry_dt'])) >= edges['365d']]),
                    'monte_carlo_365': _mc([r for r in rows if datetime.fromisoformat(
                        str(r['entry_dt'])) >= edges['365d']])}
            out['threshold_scan'][str(thr)] = item
            m = wins['365d'] or {}
            o = oos_stats or {}
            print(f"threshold {thr:+.5f}: 365d n={m.get('n', 0):4d} "
                  f"exp={m.get('exp', 0):+.3f}R pf={m.get('pf', 0):.2f} | "
                  f"OOS90 n={o.get('n', 0):3d} exp={o.get('exp', 0):+.3f}R",
                  flush=True)
        path = Path(args.json)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(out, indent=2, default=str) + '\n')
        print('written', path)
        return 0
    for v in [x.strip() for x in args.variants.split(',') if x.strip()]:
        all_rows = []
        for pair, state in states.items():
            all_rows.extend(simulate_pair_variant(
                pair, variant=v, threshold=args.threshold,
                trail_atr=args.trail_atr, state=state))
        all_rows.sort(key=lambda r: (str(r['entry_dt']), str(r['pair'])))
        if v == 'baseline' and args.validate:
            mismatches = 0
            checked = 0
            for pair, state in states.items():
                frozen = rf.simulate_pair(pair, 'trend_pullback')
                mine = [r for r in all_rows if r['pair'] == pair]
                checked += max(len(frozen), len(mine))
                if len(frozen) != len(mine):
                    mismatches += abs(len(frozen) - len(mine))
                    continue
                for a, b in zip(frozen, mine):
                    if (a['entry_dt'] != b['entry_dt']
                            or abs(a['r'] - b['r']) > 1e-9):
                        mismatches += 1
            out['validation'] = {'checked': checked,
                                 'mismatches': mismatches,
                                 'ok': mismatches == 0}
            print(f'baseline validation: checked={checked} '
                  f'mismatches={mismatches}', flush=True)
            if mismatches:
                print('BASELINE DOES NOT MATCH THE FROZEN SIMULATOR',
                      file=sys.stderr)
                return 3
        windows = {}
        for name, edge in edges.items():
            subset = [r for r in all_rows
                      if datetime.fromisoformat(str(r['entry_dt'])) >= edge]
            windows[name] = {'metrics': _stats(subset),
                             'monthly': _monthly(subset),
                             'monte_carlo': _mc(subset)}
        ins = [r for r in all_rows
               if datetime.fromisoformat(str(r['entry_dt'])) < edges['90d']]
        oos = [r for r in all_rows
               if datetime.fromisoformat(str(r['entry_dt'])) >= edges['90d']]
        out['variants'][v] = {
            'windows': windows,
            'oos_365_vs_last90': {'in_sample': _stats(ins),
                                  'out_of_sample': _stats(oos)},
            'trades': all_rows}
        m = windows['365d']['metrics'] or {}
        o = (windows['365d']['monte_carlo'] or {})
        print(f"{v:18} 365d n={m.get('n', 0):4d} exp={m.get('exp', 0):+.3f}R "
              f"pf={m.get('pf', 0):5.2f} P(E<=0)={o.get('prob_exp_le_0')}",
              flush=True)
    path = Path(args.json)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2, default=str) + '\n')
    print('written', path)
    return 0


if __name__ == '__main__':
    sys.exit(main())
