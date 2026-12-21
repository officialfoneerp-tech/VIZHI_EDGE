#!/usr/bin/env python3
"""V22 descriptive study of existing forward trades across market conditions.

Read-only, descriptive only: no strategy rule is changed, no new entry/exit
rule or parameter is evaluated, and no trial is registered or run.  It joins
the committed closed forward paper trades to the verified public Binance 4h
cache and reports how the existing all-short forward sample behaved when the
market was rising/falling and in high/low volatility, with explicit small-n
caveats.

    python tools/v22_market_condition_study.py
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
EVID = ROOT / 'research/external_tech/evidence/v22'
DATA = Path('/tmp/ve-v22')
SNAP = EVID / 'forward_paper_snapshot.json'
OUT_JSON = EVID / 'market_condition_study.json'
OUT_MD = EVID / 'market_condition_study.md'
TF4 = 14_400_000


def load_4h(pair):
    sym = pair.split('/')[0].upper() + 'USDT'
    p = DATA / f'binance_{sym}_4h.csv'
    if not p.exists():
        return None
    d = pd.read_csv(p)
    d['ts'] = d['ts'].astype('int64')
    return d.sort_values('ts').reset_index(drop=True)


def btc_context(btc, ms):
    """BTC 30-day return and realised vol (4h log-return std) at entry ms."""
    if btc is None:
        return None, None
    # causal: include only 4h bars closed by entry (bar open ts + 4h <= ms)
    sub = btc[btc['ts'] + TF4 <= ms]
    if len(sub) < 10:
        return None, None
    close = sub['close'].astype(float)
    now = float(close.iloc[-1])
    win = sub[sub['ts'] >= ms - 30 * 86400_000]
    if len(win) < 2:
        return None, None
    past = float(win['close'].iloc[0])
    ret30 = (now / past - 1.0) * 100.0
    lr = np.log(win['close'].astype(float) / win['close'].astype(float).shift(1)).dropna()
    vol = float(lr.std(ddof=1) * np.sqrt(6 * 365) * 100.0) if len(lr) > 2 else None
    return ret30, vol


def pair_hold_return(df, entry_ms, exit_ms):
    if df is None:
        return None
    sub = df[(df['ts'] >= entry_ms) & (df['ts'] < exit_ms)]
    if len(sub) < 2:
        return None
    a = float(sub['open'].iloc[0])
    b = float(sub['close'].iloc[-1])
    return (b / a - 1.0) * 100.0 if a else None


def _agg(rows):
    if not rows:
        return {'n': 0, 'win_pct': None, 'expectancy_r': None,
                'total_r': None, 'profit_factor': None}
    r = np.array([float(x['r']) for x in rows if x.get('r') is not None])
    if not len(r):
        return {'n': 0, 'win_pct': None, 'expectancy_r': None,
                'total_r': None, 'profit_factor': None}
    wins = r[r > 0].sum()
    losses = -r[r < 0].sum()
    return {
        'n': int(len(r)),
        'win_pct': round(float((r > 0).mean() * 100), 2),
        'expectancy_r': round(float(r.mean()), 4),
        'total_r': round(float(r.sum()), 4),
        'profit_factor': (round(float(wins / losses), 3)
                          if losses > 0 else None),
    }


def main():
    snap = json.loads(SNAP.read_text())
    btc = load_4h('BTC/USDT:USDT')
    trades = []
    for book, obj in snap.items():
        for t in obj.get('closed') or []:
            entry_ms, exit_ms = int(t['entry_ms']), int(t['exit_ms'])
            ret30, btcvol = btc_context(btc, entry_ms)
            hold = pair_hold_return(load_4h(t['pair']), entry_ms, exit_ms)
            btc_hold = pair_hold_return(btc, entry_ms, exit_ms)
            trades.append({
                'book': book, 'id': t['id'], 'pair': t['pair'],
                'side': t['side'], 'r': t.get('r'),
                'net_pnl': t.get('net_pnl'),
                'entry_ms': entry_ms, 'exit_ms': exit_ms,
                'entry_time': t.get('entry_time'),
                'exit_time': t.get('exit_time'),
                'btc_30d_return_pct': None if ret30 is None else round(ret30, 3),
                'btc_30d_vol_pct': None if btcvol is None else round(btcvol, 3),
                'pair_hold_return_pct': None if hold is None else round(hold, 3),
                'btc_hold_return_pct': (None if btc_hold is None
                                        else round(btc_hold, 3)),
            })
    vols = [x['btc_30d_vol_pct'] for x in trades
            if x['btc_30d_vol_pct'] is not None]
    vol_cut = float(np.median(vols)) if vols else None
    for x in trades:
        x['btc_trend_bucket'] = (
            'up_30d' if (x['btc_30d_return_pct'] or 0) > 0 else 'down_30d')
        if x['btc_30d_vol_pct'] is None or vol_cut is None:
            x['btc_vol_bucket'] = 'unknown'
        else:
            x['btc_vol_bucket'] = ('high_vol' if x['btc_30d_vol_pct'] >= vol_cut
                                   else 'low_vol')
    buckets = {}
    for name, pred in [
        ('btc_up_30d', lambda x: x['btc_trend_bucket'] == 'up_30d'),
        ('btc_down_30d', lambda x: x['btc_trend_bucket'] == 'down_30d'),
        ('btc_high_vol', lambda x: x['btc_vol_bucket'] == 'high_vol'),
        ('btc_low_vol', lambda x: x['btc_vol_bucket'] == 'low_vol'),
        ('btc_rose_over_hold', lambda x: (x['btc_hold_return_pct'] or 0) > 0),
        ('btc_fell_over_hold', lambda x: (x['btc_hold_return_pct'] or 0) <= 0),
        ('pair_rose_over_hold', lambda x: (x['pair_hold_return_pct'] or 0) > 0),
        ('pair_fell_over_hold', lambda x: (x['pair_hold_return_pct'] or 0) <= 0),
        ('all_forward', lambda x: True),
    ]:
        buckets[name] = _agg([x for x in trades if pred(x)])
    books = {}
    for book in snap:
        books[book] = _agg([x for x in trades if x['book'] == book])
    out = {
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'read_only_descriptive': True,
        'no_strategy_experiment': True,
        'methodology_correction': '2026-12-21 T0/P23: BTC context uses only 4h bars closed by entry (ts+4h<=entry_ms); hold return uses bars entry_ms<=ts<exit_ms. Original non-causal artifact preserved under research/external_tech/evidence/p23/V22_market_condition_study_original_non_causal.*',
        'data_source': 'committed forward_paper_snapshot.json + verified '
                       '/tmp/ve-v22 Binance 4h cache (manifest in data/)',
        'btc_vol_median_cut_pct': None if vol_cut is None else round(vol_cut, 3),
        'n_trades': len(trades),
        'buckets': buckets,
        'books': books,
        'trades': trades,
        'limitations': [
            'n=37 closed trades, all SHORT; buckets are descriptive and '
            'underpowered, not a test of any regime rule.',
            'BTC 30d context is measured at entry (all 37 entries followed a '
            'negative 30d BTC return); the forward window itself was a broad '
            'rally (BTC rose during 25/37 trade holds). Pair hold return is '
            'the realised 4h open-to-close move over the trade window.',
            'No parameter, rule, filter or strategy was changed or evaluated.',
        ],
    }
    OUT_JSON.write_text(json.dumps(out, indent=2, default=str) + '\n')
    lines = [
        '# V22 Descriptive Market-Condition Study of Existing Forward Trades', '',
        f"Generated: {out['generated_utc']}", '',
        '**Descriptive only; corrected 2026-12-21 (T0/P23) for causal bar alignment.** Original non-causal artifact preserved in `evidence/p23/V22_market_condition_study_original_non_causal.*`.',
        'No strategy rule, threshold or filter was changed',
        'or tested; no new experiment was run. n=37 closed forward trades (all',
        'SHORT) is too small for regime inference.', '',
        f"- BTC 30d realised-vol median cut: {out['btc_vol_median_cut_pct']}%", '',
        '## Buckets', '',
        '| Bucket | n | Win % | Expectancy R | Total R | PF |',
        '|---|---:|---:|---:|---:|---:|',
    ]
    for k, v in buckets.items():
        lines.append(f"| {k} | {v['n']} | {v['win_pct']} | "
                     f"{v['expectancy_r']} | {v['total_r']} | "
                     f"{v['profit_factor']} |")
    lines += ['', '## By book', '',
              '| Book | n | Win % | Expectancy R | Total R | PF |',
              '|---|---:|---:|---:|---:|---:|']
    for k, v in books.items():
        lines.append(f"| {k} | {v['n']} | {v['win_pct']} | "
                     f"{v['expectancy_r']} | {v['total_r']} | "
                     f"{v['profit_factor']} |")
    lines += ['', '## Limitations', ''] + [f'- {x}' for x in out['limitations']]
    OUT_MD.write_text('\n'.join(lines) + '\n')
    print(json.dumps({'n': len(trades), 'vol_cut': out['btc_vol_median_cut_pct'],
                      'buckets': buckets}, indent=2))


if __name__ == '__main__':
    main()
