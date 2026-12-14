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
import hashlib
import math
from pathlib import Path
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
        opening_exit = False
        for j in range(i + 1, n):
            op, hi, lo = float(df['o'].iloc[j]), float(df['h'].iloc[j]), float(df['l'].iloc[j])
            # Events known at the OPEN print come first: a resting target
            # limit fills at the open the moment price opens through it, before
            # any later intrabar move can reach the stop. Then intrabar levels,
            # stop before target (the ambiguous-bar rule).
            if (op <= stop) if side == 1 else (op >= stop):
                exit_price, exit_i = op, j
                opening_exit = True
                break
            if (op >= target) if side == 1 else (op <= target):
                exit_price, exit_i = op, j
                opening_exit = True
                break
            if (lo <= stop) if side == 1 else (hi >= stop):
                exit_price, exit_i = stop, j
                break
            if (hi >= target) if side == 1 else (lo <= target):
                exit_price, exit_i = target, j
                break
        forced_exit = exit_price is None
        if forced_exit:
            exit_i = n - 1
            exit_price = df['c'].iloc[exit_i]
        r = (side * (exit_price - entry) - (entry + exit_price) * fee) / (entry * sl_pct)
        trades.append({'dt': df['dt'].iloc[exit_i], 'side': side, 'r': r,
                       'exit_available_dt': str(df['dt'].iloc[exit_i] +
                                                pd.Timedelta(hours=0 if opening_exit else 4)),
                       'forced_exit': forced_exit,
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


def evaluate_frozen(trades, contract, root):
    """Validate dated partitions and venue mark funding from frozen inputs."""
    if not contract.get('funding_file'):
        raise ValueError('a settlement schedule with actual venue marks is required')
    payload = (root / contract['funding_file']).read_bytes()
    if hashlib.sha256(payload).hexdigest() != contract['funding_sha256']:
        raise ValueError('funding input hash differs from preregistration')
    funding = json.loads(payload)
    events = {}
    for row in funding:
        timestamp, rate, mark = int(row['timestamp']), float(row['rate']), float(row['mark'])
        if (timestamp in events or not math.isfinite(rate) or abs(rate) > .05
                or not math.isfinite(mark) or mark <= 0):
            raise ValueError(f'invalid or duplicate settlement at {timestamp}')
        events[timestamp] = (rate, mark)
    cadence = int(contract['funding_cadence_ms'])
    anchor = int(contract['funding_anchor_ms'])
    fee = float(contract['taker_fee_per_side'])
    slippage = float(contract['slippage_per_side'])
    if (cadence <= 0 or not all(math.isfinite(x) and 0 <= x < 1 for x in (fee, slippage))):
        raise ValueError('invalid funding cadence, fee or slippage')
    if len(contract['partitions']) < 3:
        raise ValueError('freeze at least three chronological partitions')
    previous_end = None
    results = {}
    for part in contract['partitions']:
        start, end = (pd.to_datetime(part[key], utc=True) for key in ('start', 'end'))
        if (not start < end or previous_end is not None and start < previous_end
                or part['name'] in results):
            raise ValueError('partitions overlap or are unordered')
        previous_end = end
        start_ms, end_ms = start.value // 10**6, end.value // 10**6
        first = anchor + ((start_ms - anchor + cadence - 1) // cadence) * cadence
        required = set(range(first, end_ms, cadence))
        if required != {t for t in events if start_ms <= t < end_ms}:
            raise ValueError(f'{part["name"]}: missing or unexpected funding settlement')
        normal, stress = [], []
        for trade in trades:
            entry_time = pd.to_datetime(trade['entry_dt'], utc=True)
            exit_time = pd.to_datetime(trade['exit_available_dt'], utc=True)
            if trade['forced_exit'] or not start <= entry_time <= exit_time < end:
                continue
            side, entry, exit_px = trade['side'], trade['entry'], trade['exit']
            funding_cash = -side * sum(
                rate * mark for ts, (rate, mark) in events.items()
                if entry_time.value // 10**6 < ts <= exit_time.value // 10**6
            )
            for factor, results_r in ((1, normal), (2, stress)):
                paid_entry = entry * (1 + factor * side * slippage)
                received_exit = exit_px * (1 - factor * side * slippage)
                costs = factor * fee * (paid_entry + received_exit)
                net = side * (received_exit - paid_entry) + funding_cash - costs
                results_r.append(net / trade['risk0'])
        n = len(normal)
        expectancy = sum(normal) / n if n else None
        doubled = sum(stress) / n if n else None
        def profit_factor(values):
            gains = sum(value for value in values if value > 0)
            losses = -sum(value for value in values if value < 0)
            return gains / losses if losses else math.inf if gains else 0.0

        pf, doubled_pf = profit_factor(normal), profit_factor(stress)
        passed = bool(n >= int(part['min_trades']) > 0 and
                      expectancy >= float(part['min_expectancy_r']) and
                      doubled >= float(part['min_doubled_expectancy_r']) and
                      pf >= float(part['min_pf']) and doubled_pf >= float(part['min_doubled_pf']))
        results[part['name']] = {'n': n, 'expectancy_r': expectancy,
                                 'doubled_expectancy_r': doubled, 'passed': passed,
                                 'pf': pf if math.isfinite(pf) else None,
                                 'doubled_pf': doubled_pf if math.isfinite(doubled_pf) else None}
    return {'accepted': all(item['passed'] for item in results.values()), 'partitions': results}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cached', action='store_true')
    ap.add_argument('--validation-manifest', type=Path)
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
    manifest = json.loads(args.validation_manifest.read_text()) if args.validation_manifest else None
    if manifest and (not args.cached or args.sweep or
                     (args.sl, args.tp) != (manifest['sl_pct'], manifest['tp_pct'])):
        ap.error('validation requires the frozen cached bars and exact SL/TP')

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
                'instruments': [], '_trades': [], 'validation': {}, 'validation_ok': False}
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
        contract_key = f'{venue}:{symbol}'
        contract = (manifest.get('contracts') or {}).get(contract_key) if manifest else None
        if contract:
            if hashlib.sha256(Path(path).read_bytes()).hexdigest() != contract['ohlcv_sha256']:
                raise ValueError(f'{contract_key}: frozen candle hash differs')
            stamp = pd.to_datetime(df['dt'], utc=True)
            if (stamp.duplicated().any() or
                    (stamp.diff().dropna() != pd.Timedelta(hours=4)).any()):
                raise ValueError(f'{contract_key}: non-contiguous candle coverage')
            for part in contract['partitions']:
                if (stamp.iloc[START_BAR] >= pd.to_datetime(part['start'], utc=True) or
                        stamp.iloc[-1] < pd.to_datetime(part['end'], utc=True)):
                    raise ValueError(f'{contract_key}: partition has inadequate candle coverage')
        d = indicators(df)
        bh = (float(df['c'].iloc[-1]) / float(df['c'].iloc[0]) - 1) * 100
        print(f'--- {venue} {symbol} ({len(df)} bars, '
              f'{df.dt.iloc[0].date()} -> {df.dt.iloc[-1].date()}, '
              f'buy-hold {bh:+.1f}%) ---')
        tr = simulate(d, sl_pct=args.sl, tp_pct=args.tp,
                      pair_tag=f'{venue}:{symbol}')
        if contract:
            evidence['validation'][contract_key] = evaluate_frozen(
                tr.to_dict('records'), contract, args.validation_manifest.parent)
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
    if manifest:
        expected = {f'{venue}:{symbol}' for venue, symbol, *_ in jobs if ':' in symbol}
        evidence['validation_ok'] = (expected == evidence['validation'].keys()
                                     and all(item['accepted'] for item in evidence['validation'].values()))
    else:
        # validation_ok is false by DESIGN without a frozen manifest: it means
        # "not a contract validation run", not "the numbers failed a check".
        # Say so inside the JSON so a reader cannot mistake one for the other
        # (V16.5 round-3 audit R3-4).
        evidence['validation'] = {
            'note': 'no --validation-manifest supplied; validation_ok is false '
                    'by design and is NOT a failed check',
            'manifest_required_for_accepted': True}
    if args.json:
        os.makedirs(os.path.dirname(args.json) or '.', exist_ok=True)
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
    return 2 if manifest and not evidence['validation_ok'] else 0


if __name__ == '__main__':
    sys.exit(main())
