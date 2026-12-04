"""Gold / oil strategy lab — read-only research, no orders, no bot imports.

Tests the 4h Donchian-20 breakout (EMA50/200 trend filter) with the owner's
fixed SL 3% / TP 10% on Gate's tradable contracts, plus a 5-year gold token
(PAXG/USDT spot) to cover regimes the new perps do not have.

Run:
    venv/bin/python tools/gold_oil_lab.py            # fetch + report
    venv/bin/python tools/gold_oil_lab.py --cached   # reuse /tmp CSVs

The rules being tested (exactly what the engine would run):
  long   : close > highest high of the previous 20 bars AND ema50 > ema200
  short  : close < lowest  low  of the previous 20 bars AND ema50 < ema200
  entry  : next bar open after the signal bar closes
  stop   : entry -/+ 3%       target: entry +/- 10%
  same bar touches both -> stop wins (conservative)
  fees   : 0.07% per side (0.05% taker + 0.02% slippage)
"""
import argparse
import json
import os
import sys
import time

import ccxt
import pandas as pd

SL_PCT = 0.03
TP_PCT = 0.10
FEE = 0.0007
START_BAR = 210
CACHE = '/tmp'


def fetch_paged(ex, symbol, timeframe, start_iso):
    since = ex.parse8601(start_iso)
    now = ex.milliseconds()
    rows = {}
    while True:
        batch = ex.fetch_ohlcv(symbol, timeframe, since=since, limit=1000)
        if not batch:
            break
        for b in batch:
            rows[b[0]] = b
        nxt = batch[-1][0] + ex.parse_timeframe(timeframe) * 1000
        if nxt <= since or nxt >= now:
            break
        since = nxt
        time.sleep(ex.rateLimit / 1000)
    df = pd.DataFrame(sorted(rows.values()), columns=['ts', 'o', 'h', 'l', 'c', 'v'])
    df['dt'] = pd.to_datetime(df['ts'], unit='ms', utc=True)
    return df


def resample(df, rule):
    d = df.set_index('dt')
    out = pd.DataFrame({
        'o': d['o'].resample(rule).first(),
        'h': d['h'].resample(rule).max(),
        'l': d['l'].resample(rule).min(),
        'c': d['c'].resample(rule).last(),
        'v': d['v'].resample(rule).sum(),
    }).dropna().reset_index()
    out['ts'] = out['dt'].astype('int64') // 10 ** 6
    return out


def indicators(df):
    df = df.copy()
    df['ema50'] = df['c'].ewm(span=50, adjust=False).mean()
    df['ema200'] = df['c'].ewm(span=200, adjust=False).mean()
    df['dc20h'] = df['h'].rolling(20).max().shift(1)
    df['dc20l'] = df['l'].rolling(20).min().shift(1)
    return df


def simulate(df, sl_pct=None, tp_pct=None, fee=None, pair_tag='GOLD/OIL'):
    """Replay one instrument. ``pair_tag`` labels the trades for a shared book."""
    sl_pct = SL_PCT if sl_pct is None else float(sl_pct)
    tp_pct = TP_PCT if tp_pct is None else float(tp_pct)
    fee = FEE if fee is None else float(fee)
    up = df['ema50'] > df['ema200']
    dn = df['ema50'] < df['ema200']
    long_sig = up & (df['c'] > df['dc20h'])
    short_sig = dn & (df['c'] < df['dc20l'])
    n = len(df)
    trades = []
    i = START_BAR
    while i < n - 1:
        side = 1 if long_sig.iloc[i] else (-1 if short_sig.iloc[i] else 0)
        if not side:
            i += 1
            continue
        entry = df['o'].iloc[i + 1]
        stop = entry * (1 - sl_pct * side)
        target = entry * (1 + tp_pct * side)
        exit_price = exit_i = None
        for j in range(i + 1, n):
            op, hi, lo = float(df['o'].iloc[j]), float(df['h'].iloc[j]), float(df['l'].iloc[j])
            # Events known at the OPEN print come first: a resting target
            # limit fills at the open the moment price opens through it, before
            # any later intrabar move can reach the stop. Then intrabar levels,
            # stop before target (the ambiguous-bar rule).
            if (op <= stop) if side == 1 else (op >= stop):
                exit_price, exit_i = op, j
                break
            if (op >= target) if side == 1 else (op <= target):
                exit_price, exit_i = op, j
                break
            if (lo <= stop) if side == 1 else (hi >= stop):
                exit_price, exit_i = stop, j
                break
            if (hi >= target) if side == 1 else (lo <= target):
                exit_price, exit_i = target, j
                break
        if exit_price is None:
            exit_i = n - 1
            exit_price = df['c'].iloc[exit_i]
        r = (side * (exit_price - entry) / entry - 2 * fee) / sl_pct
        trades.append({'dt': df['dt'].iloc[exit_i], 'side': side, 'r': r,
                       'exit_available_dt': str(df['dt'].iloc[exit_i] +
                                                pd.Timedelta(hours=4)),
                       'exit_bar_dt': str(df['dt'].iloc[exit_i]),
                       'bars': exit_i - i,
                       # Needed to place these trades in a shared portfolio
                       # with another strategy: entry time, entry price and
                       # the risk unit (1R = the stop distance).
                       'entry_dt': str(df['dt'].iloc[i + 1]),
                       'entry': float(entry), 'risk0': float(entry * sl_pct),
                       'exit': float(exit_price),
                       'pair': pair_tag})
        i = exit_i + 1
    return pd.DataFrame(trades)


def report(name, t):
    if not len(t):
        print(f'{name:14} no trades')
        return
    wins = (t['r'] > 0).sum()
    eq = t['r'].cumsum()
    dd = (eq - eq.cummax()).min()
    pf = t.loc[t.r > 0, 'r'].sum() / abs(t.loc[t.r < 0, 'r'].sum())
    print(f"{name:14} n={len(t):3d} win={wins/len(t)*100:5.1f}% "
          f"exp={t['r'].mean():+.3f}R tot={t['r'].sum():+7.1f}R "
          f"pf={pf:4.2f} maxDD={dd:6.1f}R hold={t['bars'].mean():5.1f} bars")
    if len(t) >= 40:
        t = t.copy()
        t['y'] = pd.to_datetime(t['dt'], utc=True).dt.year
        for y, g in t.groupby('y'):
            w = (g['r'] > 0).sum()
            print(f"   {y}  n={len(g):3d} win={w/len(g)*100:5.1f}% "
                  f"tot={g['r'].sum():+6.1f}R")


def _doubled(tr, df, args):
    """Does the same rule survive twice the fee? Acceptance gate, not a knob."""
    d2 = simulate(df, sl_pct=args.sl, tp_pct=args.tp, fee=FEE * 2,
                  pair_tag=str(tr['pair'].iloc[0]) if len(tr) else 'GOLD/OIL')
    if not len(d2):
        return None
    neg = abs(d2.loc[d2.r < 0, 'r'].sum())
    return {'n': len(d2), 'exp_r': round(float(d2.r.mean()), 4),
            'tot_r': round(float(d2.r.sum()), 4),
            'pf': round(float(d2.loc[d2.r > 0, 'r'].sum() / neg), 4) if neg else None}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cached', action='store_true')
    ap.add_argument('--tp', type=float, default=TP_PCT,
                    help='take-profit %% as a fraction (default %(default)s)')
    ap.add_argument('--sl', type=float, default=SL_PCT,
                    help='stop-loss %% as a fraction (default %(default)s)')
    ap.add_argument('--sweep', action='store_true',
                    help='parameter sweep on cached bars: TP values, same SL')
    ap.add_argument('--json', default=None, help='write compact evidence JSON')
    ap.add_argument('--dump-trades', default=None,
                    help='write every trade (for cross-asset portfolio work)')
    args = ap.parse_args()

    jobs = [
        ('gate', 'XAU/USDT:USDT', 'XAU_gate_4h', '2026-01-14T00:00:00Z', '4h'),
        ('gate', 'CL/USDT:USDT', 'CL_gate_4h', '2026-04-30T00:00:00Z', '4h'),
        ('binance', 'PAXG/USDT', 'PAXG_bin_4h', '2021-01-01T00:00:00Z', '4h'),
        # Independent venue and actual futures contracts, not a proxy.
        ('binance', 'XAU/USDT:USDT', 'XAU_bin_4h', '2025-12-11T00:00:00Z', '4h'),
        ('binance', 'CL/USDT:USDT', 'CL_bin_4h', '2026-03-31T00:00:00Z', '4h'),
    ]
    print(f'SL {args.sl*100:.0f}% / TP {args.tp*100:.0f}% / fee {FEE*100:.2f}% per side\n')
    out_trades = []
    evidence = {'generated': __import__('datetime').datetime.now(
                    __import__('datetime').timezone.utc).isoformat(),
                'sl_pct': args.sl, 'tp_pct': args.tp, 'fee_per_side': FEE,
                'instruments': [], '_trades': []}
    for venue, symbol, tag, start, tf in jobs:
        path = os.path.join(CACHE, tag + '.csv')
        if args.cached and os.path.exists(path):
            df = pd.read_csv(path)
            df['dt'] = pd.to_datetime(df['ts'], unit='ms', utc=True)
        else:
            ex = getattr(ccxt, venue)({
                'enableRateLimit': True, 'timeout': 30000,
                'options': {'defaultType': 'future' if venue == 'binance' else 'swap'}})
            ex.load_markets()
            df = fetch_paged(ex, symbol, tf, start)
            df.to_csv(path, index=False)
        d = indicators(df)
        bh = (float(df['c'].iloc[-1]) / float(df['c'].iloc[0]) - 1) * 100
        print(f'--- {venue} {symbol} ({len(df)} bars, '
              f'{df.dt.iloc[0].date()} -> {df.dt.iloc[-1].date()}, '
              f'buy-hold {bh:+.1f}%) ---')
        tr = simulate(d, sl_pct=args.sl, tp_pct=args.tp,
                      pair_tag=f'{venue}:{symbol}')
        if len(tr):
            neg = abs(tr.loc[tr.r < 0, 'r'].sum())
            def part_stats(part):
                if not len(part):
                    return None
                pneg = abs(part.loc[part.r < 0, 'r'].sum())
                return {'n': len(part),
                        'win_pct': round(float((part.r > 0).mean() * 100), 3),
                        'exp_r': round(float(part.r.mean()), 4),
                        'tot_r': round(float(part.r.sum()), 4),
                        'pf': round(float(part.loc[part.r > 0, 'r'].sum() / pneg), 4)
                              if pneg else None}
            halves = [part_stats(tr.iloc[:len(tr) // 2]),
                      part_stats(tr.iloc[len(tr) // 2:])]
            halves = [h for h in halves if h]
            tq = tr.copy()
            tq['q'] = pd.to_datetime(tq['dt'], utc=True).dt.to_period('Q')
            quarters = [dict(period=str(q), **part_stats(g))
                        for q, g in tq.groupby('q')]
            evidence['instruments'].append({
                'venue': venue, 'symbol': symbol, 'bars': len(df),
                'first': str(df.dt.iloc[0]), 'last': str(df.dt.iloc[-1]),
                'buy_hold_pct': round((float(df['c'].iloc[-1]) /
                                       float(df['c'].iloc[0]) - 1) * 100, 3),
                'n': len(tr), 'win_pct': round(float((tr.r > 0).mean() * 100), 3),
                'exp_r': round(float(tr.r.mean()), 4),
                'tot_r': round(float(tr.r.sum()), 4),
                'pf': round(float(tr.loc[tr.r > 0, 'r'].sum() / neg), 4)
                      if neg else None,
                'maxdd_r': round(float((tr.r.cumsum() -
                                        tr.r.cumsum().cummax()).min()), 4),
                'halves': halves, 'quarters': quarters,
                'positive_quarters': sum(1 for q in quarters if q['tot_r'] > 0),
                'quarter_count': len(quarters),
                'doubled_cost': _doubled(tr, d, args),
                'positive_halves': sum(1 for h in halves if h['tot_r'] > 0),
                'half_count': len(halves)})
        if args.dump_trades and len(tr):
            out_trades.extend(tr.to_dict('records'))
        if args.sweep:
            # One line per TP, all three instruments, so the tuning choice is
            # reproducible from the same cached bars the report used.
            for tp in (2, 4, 6, 8, 10, 12, 15):
                t = simulate(d, sl_pct=args.sl, tp_pct=tp / 100.0)
                if not len(t):
                    continue
                eq = t['r'].cumsum()
                dd = (eq - eq.cummax()).min()
                neg = abs(t.loc[t.r < 0, 'r'].sum())
                pf = t.loc[t.r > 0, 'r'].sum() / neg if neg else float('inf')
                print(f'  TP {tp:2d}%  n={len(t):3d} win={(t.r > 0).mean()*100:5.1f}% '
                      f'exp={t.r.mean():+.3f}R tot={t.r.sum():+7.1f}R '
                      f'pf={pf:4.2f} maxDD={dd:6.1f}R')
        else:
            report(symbol.split('/')[0], simulate(d, sl_pct=args.sl, tp_pct=args.tp))
        print()
    if args.json:
        os.makedirs(os.path.dirname(args.json), exist_ok=True)
        __import__('json').dump(evidence, open(args.json, 'w'), indent=2)
        print('written', args.json)
    if args.dump_trades:
        import datetime as _dt
        payload = {'generated': _dt.datetime.now(_dt.timezone.utc).isoformat(),
                   'sl_pct': args.sl, 'tp_pct': args.tp, 'fee_per_side': FEE,
                   'trades': out_trades}
        os.makedirs(os.path.dirname(args.dump_trades) or '.', exist_ok=True)
        json.dump(payload, open(args.dump_trades, 'w'), indent=2, default=str)
        print('trades written', args.dump_trades, len(out_trades))


if __name__ == '__main__':
    sys.exit(main())
