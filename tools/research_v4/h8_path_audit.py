"""Chronological MFE/MAE audit for H8 using 1h candles.

The original diagnostic walked the 4h holding bars and took the bar's high/low.
On a 4h bar that contains both a stop and a later favourable spike, that counts
price movement that happened AFTER the stop. This module walks the venue's 1h
candles in order and stops at the first protective trigger, so a favourable
excursion is only counted if it occurred before the stop.

    python -m tools.research_v4.h8_path_audit \
        --json docs/research_v4/evidence/h8_path_audit_v4.json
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

from gold_oil_lab import indicators, simulate              # noqa: E402
from tools.research_v4 import dataset                       # noqa: E402
from tools.research_v4.crypto_trend import (SL_PCT, TF, TP_PCT, resample_4h)  # noqa: E402
from strategy_replay import DEFAULT_PAIRS                   # noqa: E402


def path_metrics(raw, tr):
    """Walk the trade on 1h bars; stop at the first stop, no post-stop MFE."""
    side = int(tr['side'])
    entry = float(tr['entry'])
    risk0 = float(tr['risk0'])
    stop = entry * (1 - SL_PCT * side)
    target = entry * (1 + TP_PCT * side)
    entry_ms = int(pd.Timestamp(tr['entry_dt']).timestamp() * 1000)
    exit_ms = int(pd.Timestamp(tr['exit_available_dt']).timestamp() * 1000)
    ts = raw['ts'].to_numpy(dtype='int64')
    lo_i = int(np.searchsorted(ts, entry_ms, side='left'))
    hi_i = int(np.searchsorted(ts, exit_ms, side='left'))
    mfe = mae = 0.0
    stopped = target_hit = False
    for j in range(lo_i, min(hi_i, len(raw))):
        o = float(raw['open'].iloc[j])
        h = float(raw['high'].iloc[j])
        l = float(raw['low'].iloc[j])
        if side == 1:
            if o <= stop:
                mae = min(mae, (o - entry) / risk0)
                stopped = True
                break
            if l <= stop:
                mae = min(mae, (stop - entry) / risk0)
                stopped = True
                break
            mfe = max(mfe, (h - entry) / risk0)
            mae = min(mae, (l - entry) / risk0)
            if h >= target:
                target_hit = True
                break
        else:
            if o >= stop:
                mae = min(mae, (entry - o) / risk0)
                stopped = True
                break
            if h >= stop:
                mae = min(mae, (entry - stop) / risk0)
                stopped = True
                break
            mfe = max(mfe, (entry - l) / risk0)
            mae = min(mae, (entry - h) / risk0)
            if l <= target:
                target_hit = True
                break
    return mfe, mae, stopped, target_hit


def run(venue='binance'):
    rows = []
    for pair in DEFAULT_PAIRS[:8]:
        raw = dataset.load_candles(venue, pair)
        df = resample_4h(raw)
        base = simulate(indicators(df), sl_pct=SL_PCT, tp_pct=TP_PCT, fee=0.0,
                        pair_tag=pair)
        for _, t in base.iterrows():
            mfe, mae, stopped, target_hit = path_metrics(raw, t)
            rows.append({
                'pair': pair, 'side': int(t['side']),
                'entry_dt': str(t['entry_dt']), 'r': float(t['r']),
                'mfe_1h': round(float(mfe), 4),
                'mae_1h': round(float(mae), 4),
                'stopped': bool(stopped), 'target_hit': bool(target_hit),
                'bars_1h': int(max(0, np.searchsorted(
                    raw['ts'].to_numpy(dtype='int64'),
                    int(pd.Timestamp(t['exit_available_dt']).timestamp() * 1000),
                    side='left') - np.searchsorted(
                    raw['ts'].to_numpy(dtype='int64'),
                    int(pd.Timestamp(t['entry_dt']).timestamp() * 1000),
                    side='left'))),
            })
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--venue', default='binance')
    ap.add_argument('--json', required=True)
    args = ap.parse_args()
    rows = run(args.venue)
    r = np.array([x['r'] for x in rows])
    mfe = np.array([x['mfe_1h'] for x in rows])
    losses = r <= 0
    out = {
        'sample': len(rows), 'venue': args.venue,
        'wins': int((r > 0).sum()), 'losses': int(losses.sum()),
        'losses_reached_1r_before_stop': int(((mfe >= 1.0) & losses).sum()),
        'losses_below_0_5r': int(((mfe < 0.5) & losses).sum()),
        'all_reached_1r': int((mfe >= 1.0).sum()),
        'mfe_median': round(float(np.median(mfe)), 3),
        'loss_mfe_median': round(float(np.median(mfe[losses])), 3) if losses.any() else None,
        'rows': rows,
    }
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    json.dump(out, open(args.json, 'w'), indent=2)
    print(json.dumps({k: v for k, v in out.items() if k != 'rows'}, indent=2))


if __name__ == '__main__':
    main()
