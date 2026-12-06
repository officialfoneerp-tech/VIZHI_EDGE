"""H8 variant engine: volatility stops, breakout-failure exit, partial profit.

All variants keep H8's entries, 10 % target and cost/funding model; only the
initial stop or the post-entry protection changes. Inputs used at decision time
come from the closed signal bar; MFE/exit checks use later bars only.

    python -m tools.research_v4.h8_variants --set development --json ...
    python -m tools.research_v4.h8_variants --set unseen --json ...
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from gold_oil_lab import indicators                       # noqa: E402
from tools.research_v4 import dataset, analyze             # noqa: E402
from tools.research_v4.crypto_trend import (SL_PCT, TF, TP_PCT, _atr,  # noqa: E402
                                            funding_covers, resample_4h)
from tools.research_v4.replay import execution_costs      # noqa: E402
from tools.strategy_replay import funding_cost_r, DEFAULT_PAIRS  # noqa: E402

UNSEEN_PRE2022 = ['LINK/USDT:USDT', 'AVAX/USDT:USDT', 'DOT/USDT:USDT',
                  'BCH/USDT:USDT', 'TRX/USDT:USDT', 'ATOM/USDT:USDT',
                  'NEAR/USDT:USDT']
VARIANTS = ('base', 'vol_stop', 'failure_exit', 'partial')
ATR_MULT = 1.5
FAILURE_BARS = 2
PARTIAL_FRACTION = 0.5


def _state(pair, tag):
    raw = dataset.load_candles('binance', pair, tag=tag)
    df = resample_4h(raw)
    d = indicators(df)
    d['atr'] = _atr(d)
    funding, _ = dataset.fetch_funding('binance', pair, int(d.ts.iloc[0]),
                                       int(d.ts.iloc[-1]) + TF * 3600000,
                                       tag=tag)
    return raw, d, funding


def simulate(pair, variant, tag='', equity=1000.0, risk_pct=1.0):
    raw, d, funding = _state(pair, tag)
    up = d['ema50'] > d['ema200']
    dn = d['ema50'] < d['ema200']
    long_sig = up & (d['c'] > d['dc20h'])
    short_sig = dn & (d['c'] < d['dc20l'])
    n = len(d)
    rows = []
    i = 210
    while i < n - 1:
        side = 1 if long_sig.iloc[i] else (-1 if short_sig.iloc[i] else 0)
        if not side:
            i += 1
            continue
        entry = float(d['o'].iloc[i + 1])
        atr = float(d['atr'].iloc[i]) if pd.notna(d['atr'].iloc[i]) else 0.0
        if variant == 'vol_stop':
            stop_dist = ATR_MULT * atr
            if stop_dist <= 0:
                i += 1
                continue
        else:
            stop_dist = SL_PCT * entry
        stop = entry - side * stop_dist
        target = entry + side * TP_PCT * entry
        risk0 = abs(entry - stop)
        level = float(d['dc20h'].iloc[i] if side == 1 else d['dc20l'].iloc[i])
        best = entry
        partial_done = False
        exit_px = exit_i = why = None
        for j in range(i + 1, n):
            op, hi, lo, cl = (float(d['o'].iloc[j]), float(d['h'].iloc[j]),
                              float(d['l'].iloc[j]), float(d['c'].iloc[j]))
            # Gap through a protective level fills at the open; stop wins if
            # a bar prints both (the frozen rule).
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
            best = max(best, hi) if side == 1 else min(best, lo)
            if variant == 'partial' and not partial_done:
                one_r = entry + side * risk0
                if (hi >= one_r) if side == 1 else (lo <= one_r):
                    partial_done = True
                    stop = entry
            if variant == 'failure_exit' and j - i <= FAILURE_BARS:
                back_inside = (cl < level) if side == 1 else (cl > level)
                if back_inside and j + 1 < n:
                    exit_px, exit_i, why = float(d['o'].iloc[j + 1]), j + 1, 'Breakout Failure'
                    break
        if exit_px is None:
            exit_i = n - 1
            exit_px, why = float(d['c'].iloc[exit_i]), 'End of Data'
        if partial_done:
            r_gross = PARTIAL_FRACTION * 1.0 + (1 - PARTIAL_FRACTION) * (
                side * (exit_px - entry) / risk0)
            # Extra maker exit on half the position at +1R.
            extra_fee = (0.0002 * (risk0 * PARTIAL_FRACTION / entry)) / (risk0 / entry)
        else:
            r_gross = side * (exit_px - entry) / risk0
            extra_fee = 0.0
        entry_dt = pd.Timestamp(d['dt'].iloc[i + 1])
        exit_dt = pd.Timestamp(d['dt'].iloc[exit_i]) + pd.Timedelta(hours=TF)
        entry_ms = int(entry_dt.timestamp() * 1000)
        exit_ms = int(exit_dt.timestamp() * 1000)
        hour_vol = float(d['v'].iloc[i]) * float(d['c'].iloc[i]) / TF
        costs = execution_costs(pair, entry, exit_px, risk0 / entry, hour_vol,
                                equity, risk_pct, entry_is_maker=False,
                                exit_is_maker=(why == 'Take Profit'),
                                venue='binance')
        fr = funding_cost_r('LONG' if side == 1 else 'SHORT', entry, risk0,
                            entry_ms, exit_ms, funding) if funding else 0.0
        rows.append({
            'pair': pair, 'side': side, 'entry': entry, 'exit': exit_px,
            'risk0': risk0, 'r': r_gross - costs['cost_r'] - fr - extra_fee,
            'r_gross': r_gross, 'cost_r': costs['cost_r'] + extra_fee,
            'funding_r': fr, 'reason': why,
            'entry_dt': str(entry_dt), 'exit_available_dt': str(exit_dt),
            'funding_complete': bool(funding_covers(funding, entry_ms, exit_ms)),
        })
        i = exit_i + 1
    return rows


def run(variant, pairs, tag):
    rows = []
    for p in pairs:
        rows.extend(r for r in simulate(p, variant, tag=tag) if r['funding_complete'])
    m = analyze.metrics(rows)
    return {'variant': variant, 'n': m['n'], 'expectancy_r': m['expectancy_r'],
            'total_r': m['total_r'], 'pf': m['pf'], 'win_pct': m['win_pct'],
            'maxdd_r': m['maxdd_r'], 'rows': rows}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--set', choices=('development', 'unseen'), required=True)
    ap.add_argument('--variants', default=','.join(VARIANTS))
    ap.add_argument('--json', required=True)
    args = ap.parse_args()
    pairs = DEFAULT_PAIRS[:8] if args.set == 'development' else UNSEEN_PRE2022
    tag = '' if args.set == 'development' else 'pre2022'
    out = {'set': args.set, 'pairs': pairs, 'tag': tag,
           'atr_mult': ATR_MULT, 'failure_bars': FAILURE_BARS,
           'partial_fraction': PARTIAL_FRACTION, 'variants': {}}
    for v in [x.strip() for x in args.variants.split(',')]:
        r = run(v, pairs, tag)
        out['variants'][v] = {k: r[k] for k in
                              ('n', 'expectancy_r', 'total_r', 'pf', 'win_pct', 'maxdd_r')}
        print(f'{args.set:12} {v:14} n={r["n"]:4d} exp={r["expectancy_r"]:+.3f} '
              f'PF={r["pf"]} tot={r["total_r"]:+.1f} win={r["win_pct"]}%')
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    json.dump(out, open(args.json, 'w'), indent=2, default=str)
    print('written', args.json)


if __name__ == '__main__':
    main()
