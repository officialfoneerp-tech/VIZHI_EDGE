"""Bounded momentum research: M1 time-series, M2 cross-sectional, M3 combo.

Rules are fixed before evaluation, enter on the NEXT bar open (the signal only
uses closed bars), and pay 0.07 %/side. No parameter sweep. The lab is
research-only; nothing here registers or promotes a strategy.

    .venv/bin/python tools/momentum_lab.py --pairs 8 --bars 5000 --json /tmp/ve/momentum.json
"""
import argparse
import json
import math
import os
import sys
from datetime import datetime, timezone

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from strategy_replay import DEFAULT_PAIRS, load_cached, load_funding, funding_cost_r  # noqa: E402
from strategy_matrix import metrics  # noqa: E402

FEE = 0.0007
LOOKBACK = 168          # 7 days of 1h bars
HOLD = 24               # 1 day
ATR_WINDOW = 24
STOP_ATR = 1.5


def _frame(raw):
    d = raw.copy()
    d['timestamp'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
    d = d.sort_values('timestamp').reset_index(drop=True)
    c = d['close'].astype(float)
    h, l = d['high'].astype(float), d['low'].astype(float)
    pc = c.shift(1)
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    d['atr'] = tr.rolling(ATR_WINDOW).mean()
    d['ema'] = c.ewm(span=200, adjust=False).mean()
    d['ema20'] = c.ewm(span=20, adjust=False).mean()
    d['ret'] = c.pct_change(LOOKBACK)
    d['next_open'] = d['open'].astype(float).shift(-1)
    d['hh24'] = h.rolling(24).max().shift(1)
    d['ll24'] = l.rolling(24).min().shift(1)
    d['atr_rank'] = d['atr'].rolling(200).apply(
        lambda s: float((s[-1] >= s).mean()), raw=True)
    return d


def _trade(signal_row, entry_row, exit_row, side, fee=FEE):
    """Enter at the next bar's OPEN; size from ATR known at the signal close."""
    ent = float(entry_row['open'])
    ex = float(exit_row['open'])
    risk = max(float(signal_row['atr']) * STOP_ATR, ent * 1e-6)
    gross = (ex - ent) / risk * (1 if side == 'LONG' else -1)
    fee_r = (ent + ex) * fee / risk
    ent_ts = entry_row['timestamp'] if 'timestamp' in entry_row else entry_row.name
    out_ts = exit_row['timestamp'] if 'timestamp' in exit_row else exit_row.name
    return {'side': side, 'entry': ent, 'exit': ex, 'r': gross - fee_r,
            'risk0': risk, 'entry_dt': str(ent_ts),
            'dt': str(out_ts), 'bars': HOLD}


def m1(frames):
    out = []
    for pair, d in frames.items():
        for i in range(220, len(d) - HOLD - 2):
            row = d.iloc[i]
            if not all(math.isfinite(float(row[k])) for k in ('atr', 'ema', 'ret', 'next_open')):
                continue
            if row['close'] > row['ema'] and row['ret'] > 0:
                side = 'LONG'
            elif row['close'] < row['ema'] and row['ret'] < 0:
                side = 'SHORT'
            else:
                continue
            x = d.iloc[i + 1 + HOLD]
            if not math.isfinite(float(x['open'])):
                continue
            t = _trade(row, d.iloc[i + 1], x, side)
            t.update(pair=pair)
            out.append(t)
    return out


def m2(frames):
    """Daily rebalance: long top 2 / short bottom 2 by 7-day return."""
    out = []
    pairs = sorted(frames)
    idx = {p: frames[p].set_index('timestamp') for p in pairs}
    common = sorted(set.intersection(*[set(v.index) for v in idx.values()]))
    for k in range(220, len(common) - HOLD - 1, HOLD):
        now = common[k]
        ranked = []
        for p in pairs:
            row = idx[p].loc[now]
            if math.isfinite(float(row['ret'])):
                ranked.append((float(row['ret']), p))
        if len(ranked) < 8:
            continue
        ranked.sort()
        picks = [(ranked[0][1], 'SHORT'), (ranked[1][1], 'SHORT'),
                 (ranked[-1][1], 'LONG'), (ranked[-2][1], 'LONG')]
        entry_ts = common[min(k + 1, len(common) - 1)]
        exit_ts = common[min(k + 1 + HOLD, len(common) - 1)]
        for p, side in picks:
            sig_row = idx[p].loc[now]
            entry_row, ex = idx[p].loc[entry_ts], idx[p].loc[exit_ts]
            if not (math.isfinite(float(entry_row['open'])) and math.isfinite(float(ex['open']))):
                continue
            t = _trade(sig_row, entry_row, ex, side)
            t.update(pair=p)
            out.append(t)
    return out


def m3(frames):
    """M2 ranking, but a pick is taken only if its own 7-day momentum agrees."""
    out = []
    pairs = sorted(frames)
    idx = {p: frames[p].set_index('timestamp') for p in pairs}
    common = sorted(set.intersection(*[set(v.index) for v in idx.values()]))
    for k in range(220, len(common) - HOLD - 1, HOLD):
        now = common[k]
        ranked = []
        for p in pairs:
            row = idx[p].loc[now]
            if math.isfinite(float(row['ret'])):
                ranked.append((float(row['ret']), p))
        if len(ranked) < 8:
            continue
        ranked.sort()
        picks = [(ranked[0][1], 'SHORT'), (ranked[1][1], 'SHORT'),
                 (ranked[-1][1], 'LONG'), (ranked[-2][1], 'LONG')]
        exit_ts = common[min(k + 1 + HOLD, len(common) - 1)]
        for p, side in picks:
            row = idx[p].loc[now]
            trend_long = row['close'] > row['ema'] and row['ret'] > 0
            trend_short = row['close'] < row['ema'] and row['ret'] < 0
            if (side == 'LONG' and not trend_long) or (side == 'SHORT' and not trend_short):
                continue
            entry_ts = common[min(k + 1, len(common) - 1)]
            entry_row, ex = idx[p].loc[entry_ts], idx[p].loc[exit_ts]
            if not (math.isfinite(float(entry_row['open'])) and math.isfinite(float(ex['open']))):
                continue
            t = _trade(row, entry_row, ex, side)
            t.update(pair=p)
            out.append(t)
    return out


def h4_range_reversion(frames):
    """Range-regime mean reversion: fade a >2 ATR stretch from EMA20, 24h hold."""
    out = []
    for pair, d in frames.items():
        for i in range(240, len(d) - HOLD - 2):
            row = d.iloc[i]
            need = ('atr', 'ema', 'ema20', 'close', 'next_open')
            if not all(math.isfinite(float(row[k])) for k in need):
                continue
            # Range only: price near its long EMA.
            if abs(float(row['close']) - float(row['ema'])) > float(row['atr']):
                continue
            if row['close'] < row['ema20'] - 2.0 * row['atr']:
                side = 'LONG'
            elif row['close'] > row['ema20'] + 2.0 * row['atr']:
                side = 'SHORT'
            else:
                continue
            x = d.iloc[i + 1 + HOLD]
            if not math.isfinite(float(x['open'])):
                continue
            t = _trade(row, d.iloc[i + 1], x, side)
            t.update(pair=pair)
            out.append(t)
    return out


def h5_vol_expansion(frames):
    """Volatility contraction then a 24-bar breakout, 24h hold."""
    out = []
    for pair, d in frames.items():
        for i in range(240, len(d) - HOLD - 2):
            row = d.iloc[i]
            need = ('atr', 'atr_rank', 'hh24', 'll24', 'next_open')
            if not all(math.isfinite(float(row[k])) for k in need):
                continue
            if float(row['atr_rank']) > 0.35:
                continue
            if row['close'] > row['hh24']:
                side = 'LONG'
            elif row['close'] < row['ll24']:
                side = 'SHORT'
            else:
                continue
            x = d.iloc[i + 1 + HOLD]
            if not math.isfinite(float(x['open'])):
                continue
            t = _trade(row, d.iloc[i + 1], x, side)
            t.update(pair=pair)
            out.append(t)
    return out


def _summary(trades):
    return metrics(trades) if trades else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pairs', type=int, default=8)
    ap.add_argument('--bars', type=int, default=5000)
    ap.add_argument('--json', default='/tmp/ve/momentum.json')
    ap.add_argument('--cached', action='store_true')
    ap.add_argument('--allow-partial-funding', action='store_true')
    ap.add_argument('--no-portfolio', action='store_true')
    ap.add_argument('--source', choices=('gate', 'extended'), default='gate')
    ap.add_argument('--exchange', choices=('binance', 'gate'), default='gate')
    ap.add_argument('--manifest', default='/tmp/ve-extended/manifest.json')
    args = ap.parse_args()
    pairs = DEFAULT_PAIRS[:args.pairs]
    frames = {}
    if args.source == 'extended':
        manifest = json.load(open(args.manifest))
        ext = str(args.exchange).lower()
        avail = {d.get('pair'): d for d in manifest.get('datasets', [])
                 if d.get('exchange') == ext and d.get('path') and not d.get('error')}
        for p in pairs:
            d = avail.get(p)
            if not d:
                print(f'{p}: not in extended {ext} dataset')
                continue
            try:
                raw = pd.read_csv(d['path'])
                frames[p] = _frame(raw)
            except Exception as e:
                print(f'{p}: extended load failed ({type(e).__name__})')
    else:
        for p in pairs:
            try:
                frames[p] = _frame(load_cached(p, '1h', args.bars, refresh=not args.cached))
            except Exception as e:
                print(f'{p}: unavailable ({type(e).__name__})')
    out = {'generated': datetime.now(timezone.utc).isoformat(),
           'pairs': list(frames), 'bars': args.bars, 'fee_per_side': FEE,
           'source': args.source, 'exchange': args.exchange,
           'lookback_bars': LOOKBACK, 'hold_bars': HOLD, 'strategies': {}}
    funding_by_pair = {}
    funding_errors = []
    for p, d in frames.items():
        try:
            start = int(pd.Timestamp(d['timestamp'].iloc[0]).timestamp() * 1000)
            end = int(pd.Timestamp(d['timestamp'].iloc[-1]).timestamp() * 1000)
            rows = load_funding(p, start, end,
                                venue='binance' if args.exchange == 'binance' else 'gateio')
            if not rows:
                raise ValueError('empty funding history')
            funding_by_pair[p] = rows
        except Exception as e:
            print(f'{p}: funding unavailable ({type(e).__name__})')
            funding_by_pair[p] = []
            funding_errors.append(f'{p}: {type(e).__name__}: {str(e)[:120]}')
    out['funding_valid'] = not funding_errors
    out['funding_errors'] = funding_errors
    if not out['funding_valid'] and not args.allow_partial_funding:
        print('FUNDING DATA INCOMPLETE — results are NOT fully validated')
    for name, fn in (('M1_time_series', m1), ('M2_cross_sectional', m2),
                     ('M3_rank_plus_trend', m3), ('H4_range_reversion', h4_range_reversion),
                     ('H5_vol_expansion', h5_vol_expansion)):
        tr = fn(frames)
        for t in tr:
            try:
                entry_ms = int(pd.Timestamp(t['entry_dt']).timestamp() * 1000)
                exit_ms = int(pd.Timestamp(t['dt']).timestamp() * 1000)
                t['funding_r'] = funding_cost_r(
                    t['side'], t['entry'], float(t['risk0']), entry_ms,
                    exit_ms, funding_by_pair.get(t['pair'], []))
                t['r'] = float(t['r']) - t['funding_r']
            except Exception:
                t['funding_r'] = 0.0
        # Realistic ownership: raw signals are filtered through the same
        # capital/slot/margin/exposure interface used by production replay.
        if args.no_portfolio:
            p_trades, p_result = tr, None
        else:
            from portfolio_sim import simulate
            p_result = simulate(tr, candles=frames, require_complete_data=False,
                                max_drawdown_percent=15.0,
                                daily_loss_limit_percent=10.0)
            p_trades = p_result['trades']
        m = _summary(tr)
        pm = _summary(p_trades)
        out['strategies'][name] = {
            'pooled': pm or m, 'raw_pooled': m, 'raw_trades': tr,
            'trades': p_trades,
            'portfolio': {k: v for k, v in (p_result or {}).items()
                          if k not in ('trades', 'equity_curve')},
        }
        print(name, 'raw=', m, 'portfolio=', pm)
    portfolio_valid = True
    for v in out['strategies'].values():
        pr = v.get('portfolio') or {}
        if pr and pr.get('validation_ok') is False:
            portfolio_valid = False
    out['portfolio_valid'] = portfolio_valid
    out['validation_ok'] = bool(out['funding_valid'] and portfolio_valid)
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    json.dump(out, open(args.json, 'w'), indent=2, default=str)
    print('written', args.json)
    if not out['validation_ok'] and not args.allow_partial_funding:
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
