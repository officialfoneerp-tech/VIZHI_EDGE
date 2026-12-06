"""H8 failure anatomy: why the 4h Donchian trend rule's PF is only ~1.13.

Diagnostic only. It does not change the frozen H8 rule, entries, exits or
costs: it re-reads the same signal series, then walks each trade forward to
measure MFE/MAE and the conditions at entry. The output exists to justify (or
reject) later pre-registered filters, never to tune the rule on the window
being measured.

    python -m tools.research_v4.h8_diagnostics \
        --json docs/research_v4/evidence/h8_diagnostics_v4.json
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

def _enrich(df):
    d = indicators(df)
    import ta
    d['atr'] = ta.volatility.average_true_range(d['h'], d['l'], d['c'], window=14)
    d['adx'] = ta.trend.ADXIndicator(d['h'], d['l'], d['c'], window=14).adx()
    rng = d['c'].pct_change()
    d['rvol20'] = rng.rolling(20).std()
    d['vol_ratio'] = d['v'] / d['v'].rolling(20).mean()
    return d


def _stats(rows):
    if not rows:
        return {'n': 0}
    r = np.array([x['r'] for x in rows], dtype=float)
    wins = r[r > 0]
    losses = -r[r < 0]
    return {
        'n': int(len(r)), 'expectancy_r': round(float(r.mean()), 4),
        'total_r': round(float(r.sum()), 3),
        'win_pct': round(float((r > 0).mean() * 100), 2),
        'avg_win_r': round(float(wins.mean()), 3) if len(wins) else None,
        'avg_loss_r': round(float(-losses.mean()), 3) if len(losses) else None,
        'pf': round(float(wins.sum() / losses.sum()), 3) if losses.sum() else None,
        'mfe_r_median': round(float(np.median([x['mfe_r'] for x in rows])), 3),
        'mae_r_median': round(float(np.median([x['mae_r'] for x in rows])), 3),
        'bars_median': round(float(np.median([x['bars'] for x in rows])), 1),
    }


def _group(rows, key, buckets):
    out = {}
    for name, lo, hi in buckets:
        sel = [x for x in rows if x.get(key) is not None and lo <= x[key] < hi]
        out[name] = _stats(sel)
    return out


def analyse_pair(pair, venue='binance'):
    raw = dataset.load_candles(venue, pair)
    df = resample_4h(raw)
    d = _enrich(df)
    base = simulate(indicators(df), sl_pct=SL_PCT, tp_pct=TP_PCT, fee=0.0,
                    pair_tag=pair)
    rows = []
    for _, t in base.iterrows():
        side = int(t['side'])
        entry = float(t['entry'])
        risk0 = float(t['risk0'])
        ent = pd.Timestamp(t['entry_dt'])
        ex = pd.Timestamp(t['exit_available_dt'])
        idx = d.index[d['dt'] == ent]
        if not len(idx):
            continue
        i = int(idx[0])
        seg = d.iloc[i:d.index[d['dt'] <= ex].max() + 1]
        hi = float(seg['h'].max())
        lo = float(seg['l'].min())
        mfe = ((hi - entry) if side == 1 else (entry - lo)) / risk0
        mae = ((entry - lo) if side == 1 else (hi - entry)) / risk0
        # Decision-bar features only: the entry is at the OPEN of bar i, so
        # bar i's high/low/close/volume are still in the future and must not
        # be used to explain or filter the decision.
        sig = d.iloc[max(0, i - 1)]
        rng = float(sig['h'] - sig['l'])
        close_pos = ((float(sig['c']) - float(sig['l'])) / rng) if rng > 0 else None
        atr = float(sig['atr']) if pd.notna(sig['atr']) else None
        rows.append({
            'pair': pair, 'side': side, 'entry_dt': str(ent),
            'r': float(t['r']), 'reason': 'win' if float(t['r']) > 0 else 'loss',
            'mfe_r': float(mfe), 'mae_r': float(mae),
            'bars': int(t['bars']),
            'atr_pct': (atr / entry) if atr else None,
            'adx': float(sig['adx']) if pd.notna(sig['adx']) else None,
            'ema_dist_atr': abs(float(sig['ema50']) - entry) / atr if atr else None,
            'range_atr': (float(sig['dc20h'] - sig['dc20l']) / atr) if atr else None,
            'close_pos': float(close_pos) if close_pos is not None else None,
            'vol_ratio': float(sig['vol_ratio']) if pd.notna(sig['vol_ratio']) else None,
            'gap_r': ((entry - float(sig['c'])) * side) / risk0,
            'trend': 'up' if float(sig['ema50']) > float(sig['ema200']) else 'down',
        })
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--venue', default='binance')
    ap.add_argument('--json', required=True)
    args = ap.parse_args()
    rows = []
    for pair in DEFAULT_PAIRS[:8]:
        rows.extend(analyse_pair(pair, args.venue))
    r = np.array([x['r'] for x in rows])
    wins = r[r > 0]; losses = -r[r < 0]
    out = {
        'sample': len(rows), 'pair': args.venue,
        'summary': _stats(rows),
        'payoff': {
            'avg_win_r': round(float(wins.mean()), 3),
            'avg_loss_r': round(float(-losses.mean()), 3),
            'win_pct': round(float((r > 0).mean() * 100), 2),
            'required_win_pct_for_pf_1_5': round(float(1.5 * losses.mean() / (wins.mean() + 1.5 * losses.mean()) * 100), 2),
            'mfe_hist': {
                'lt_0.5R': int((np.array([x['mfe_r'] for x in rows]) < 0.5).sum()),
                '0.5_1R': int(((np.array([x['mfe_r'] for x in rows]) >= 0.5) & (np.array([x['mfe_r'] for x in rows]) < 1)).sum()),
                '1_2R': int(((np.array([x['mfe_r'] for x in rows]) >= 1) & (np.array([x['mfe_r'] for x in rows]) < 2)).sum()),
                'ge_2R': int((np.array([x['mfe_r'] for x in rows]) >= 2).sum()),
            },
            'losses_with_mfe_ge_1R': int(sum(1 for x in rows if x['r'] <= 0 and x['mfe_r'] >= 1)),
            'losses_with_mfe_lt_0_5R': int(sum(1 for x in rows if x['r'] <= 0 and x['mfe_r'] < 0.5)),
        },
        'by_side': _group(rows, 'side', [('long', 1, 2), ('short', -1, 0)]),
        'by_trend': _group(rows, 'trend', [('up', 'up', 'upz'), ('down', 'down', 'downz')]),
        'by_adx': _group(rows, 'adx', [('lt15', 0, 15), ('15_20', 15, 20), ('20_25', 20, 25), ('ge25', 25, 999)]),
        'by_atr_pct': _group(rows, 'atr_pct', [('lt0.8%', 0, .008), ('0.8_1.2%', .008, .012), ('1.2_1.8%', .012, .018), ('ge1.8%', .018, 9)]),
        'by_range_atr': _group(rows, 'range_atr', [('lt3', 0, 3), ('3_5', 3, 5), ('5_8', 5, 8), ('ge8', 8, 999)]),
        'by_close_pos': _group(rows, 'close_pos', [('lt0.5', 0, .5), ('0.5_0.75', .5, .75), ('0.75_0.9', .75, .9), ('ge0.9', .9, 1.01)]),
        'by_gap_r': _group(rows, 'gap_r', [('lt0', -9, 0), ('0_0.1', 0, .1), ('0.1_0.3', .1, .3), ('ge0.3', .3, 9)]),
        'by_vol_ratio': _group(rows, 'vol_ratio', [('lt0.8', 0, .8), ('0.8_1.2', .8, 1.2), ('1.2_2', 1.2, 2), ('ge2', 2, 999)]),
        'by_ema_dist': _group(rows, 'ema_dist_atr', [('lt1', 0, 1), ('1_2', 1, 2), ('2_3', 2, 3), ('ge3', 3, 999)]),
        'trades': rows,
    }
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    json.dump(out, open(args.json, 'w'), indent=2, default=str)
    print(json.dumps({k: out[k] for k in ('summary', 'payoff', 'by_side', 'by_trend', 'by_adx', 'by_range_atr', 'by_close_pos', 'by_gap_r')}, indent=1, default=str))


if __name__ == '__main__':
    main()
