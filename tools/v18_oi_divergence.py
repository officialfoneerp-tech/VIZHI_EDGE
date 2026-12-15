#!/usr/bin/env python3
"""V18 OI–price divergence pilot (Gate USDT perps, 180-day data limit).

Gate publishes open-interest history for the last ~180 days only, so this is
a **pilot** on one 180-day window, not a qualification. Everything is on one
venue (Gate 4h candles resampled from the cached Gate 1h feed, Gate funding,
Gate OI) — no cross-venue mixing.

Pre-registered hypothesis (one rule, no threshold sweep):
  * FLOW_REVERSAL: over the last 24h (6 × 4h bars) the price moved ≥ 3 % and
    open interest FELL ≥ 1 % — the move was position closing (short covering
    or long liquidation). Trade in the direction of the move: stop 1.5×ATR(14),
    target 3R, 20-bar cap.
  * Diagnostic control, same entries when OI ROSE ≥ 1 % (new positions built).

Costs: 0.07 %/side + every Gate settlement in the holding window.
"""
import argparse
import bisect
import json
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path('/home/ubuntu/edge-v18')
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
CACHE = Path('/tmp/ve-qual/gate_oi')
GATE_1H = Path('/tmp/ve-replay')
FUND_CACHE = Path('/tmp/ve-qual/funding')
FEE = 0.0007
TF_MS = 4 * 3600 * 1000


def fetch_oi(pair, days=180):
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"{pair.replace('/', '_').replace(':', '-')}_4h.csv"
    if path.exists():
        f = pd.read_csv(path)
        return sorted((int(r.ts), float(r.oi)) for r in f.itertuples())
    import ccxt
    ex = ccxt.gate({'enableRateLimit': True, 'timeout': 30000,
                    'options': {'defaultType': 'swap'}})
    ex.load_markets()
    now = ex.milliseconds()
    cursor = now - days * 86400000
    rows = {}
    for _ in range(10):
        batch = ex.fetch_open_interest_history(pair, '4h', since=cursor,
                                               limit=500)
        if not batch:
            break
        for r in batch:
            v = r.get('openInterestValue') or r.get('openInterestAmount')
            if v is not None and r.get('timestamp'):
                rows[int(r['timestamp'])] = float(v)
        nxt = int(batch[-1]['timestamp']) + 1
        if nxt <= cursor or nxt >= now:
            break
        cursor = nxt
        time.sleep(ex.rateLimit / 1000.0)
    f = pd.DataFrame(sorted(rows.items()), columns=['ts', 'oi'])
    f.to_csv(path, index=False)
    return sorted((int(r.ts), float(r.oi)) for r in f.itertuples())


def gate_candles(pair):
    tag = pair.replace('/', '_').replace(':', '-')
    path = GATE_1H / f'{tag}_1h_8760.csv'
    d = pd.read_csv(path)
    d['dt'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
    d = d.set_index('dt').resample('4h').agg({
        'ts': 'first', 'open': 'first', 'high': 'max', 'low': 'min',
        'close': 'last', 'volume': 'sum'}).dropna().reset_index(names='b')
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    if int(d['ts'].iloc[-1]) + TF_MS > now_ms:
        d = d.iloc[:-1]
    d = d.reset_index(drop=True)
    c, h, l = d['close'].astype(float), d['high'].astype(float), d['low'].astype(float)
    d['sma5'] = c.rolling(5).mean()
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    d['atr'] = tr.rolling(14).mean()
    return d


def gate_funding(pair, since_ms):
    FUND_CACHE.mkdir(parents=True, exist_ok=True)
    tag = pair.replace('/', '_').replace(':', '-')
    path = FUND_CACHE / f'gate_{tag}.csv'
    rows = {}
    if path.exists():
        f = pd.read_csv(path)
        rows = {int(r.ts): float(r.rate) for r in f.itertuples()}
    import ccxt
    ex = ccxt.gate({'enableRateLimit': True, 'timeout': 30000,
                    'options': {'defaultType': 'swap'}})
    ex.load_markets()
    floor = ex.milliseconds() - 179 * 86400000
    cursor = max(int(since_ms), floor)
    now = ex.milliseconds()
    for _ in range(10):
        try:
            batch = ex.fetch_funding_rate_history(pair, since=cursor, limit=1000)
        except Exception:
            break
        if not batch:
            break
        for r in batch:
            if r.get('fundingRate') is not None:
                rows[int(r['timestamp'])] = float(r['fundingRate'])
        nxt = int(batch[-1]['timestamp']) + 1
        if nxt <= cursor or nxt >= now:
            break
        cursor = nxt
        time.sleep(ex.rateLimit / 1000.0)
    if rows:
        pd.DataFrame(sorted(rows.items()), columns=['ts', 'rate']).to_csv(path, index=False)
    return sorted(rows.items())


def replay(d, oi_ts, oi_vals, funding, pair, mode):
    rows = []
    n = len(d)
    # OI series is in its own timestamps (ms); map each bar close to the last
    # published OI at or before the signal bar close.
    def oi_at(ms):
        k = bisect.bisect_right(oi_ts, ms) - 1
        return oi_vals[k] if k >= 0 else None
    def oi_at_lag(ms, bars=6):
        # last published OI at or before 24 h earlier
        k = bisect.bisect_right(oi_ts, ms - bars * TF_MS) - 1
        return oi_vals[k] if k >= 0 else None
    i = 215
    while i < n - 1:
        ts_i = int(d['ts'].iloc[i])
        c_i = float(d['close'].iloc[i])
        c_prev = float(d['close'].iloc[i - 6])
        ret = c_i / c_prev - 1
        oi_now = oi_at(ts_i + TF_MS)
        oi_prev = oi_at_lag(ts_i + TF_MS)
        if oi_now is None or oi_prev is None or oi_prev <= 0 or np.isnan(d['atr'].iloc[i]):
            i += 1
            continue
        oi_chg = oi_now / oi_prev - 1
        side = None
        if abs(ret) >= 0.03 and abs(oi_chg) >= 0.01:
            falling = oi_chg <= -0.01
            rising = oi_chg >= 0.01
            if mode == 'FLOW_REVERSAL' and falling:
                side = 1 if ret > 0 else -1
            elif mode == 'OI_BUILD_CONTROL' and rising:
                side = 1 if ret > 0 else -1
        if side is None:
            i += 1
            continue
        entry = float(d['open'].iloc[i + 1])
        stop = entry - side * 1.5 * float(d['atr'].iloc[i])
        risk0 = abs(entry - stop)
        if risk0 <= 0 or risk0 / entry > 0.25:
            i += 1
            continue
        target = entry + side * 3.0 * risk0
        exit_px = exit_i = why = None
        for j in range(i + 1, n):
            o, h, l, c = (float(d['open'].iloc[j]), float(d['high'].iloc[j]),
                          float(d['low'].iloc[j]), float(d['close'].iloc[j]))
            hit = None
            if (o <= stop) if side == 1 else (o >= stop):
                hit = (o, 'Stop Loss')
            elif (o >= target) if side == 1 else (o <= target):
                hit = (o, 'Take Profit')
            elif (l <= stop) if side == 1 else (h >= stop):
                hit = (stop, 'Stop Loss')
            elif (h >= target) if side == 1 else (l <= target):
                hit = (target, 'Take Profit')
            if hit:
                exit_px, exit_i, why = hit[0], j, hit[1]
                break
            if j - i >= 20:
                exit_px, exit_i, why = c, j, 'Time'
                break
        if exit_px is None:
            exit_i, exit_px, why = n - 1, float(d['close'].iloc[-1]), 'End'
        entry_ms = ts_i + TF_MS
        # d['ts'] is epoch milliseconds; add the bar duration directly
        # (pd.Timestamp(int) would interpret the value as nanoseconds)
        exit_ms = int(d['ts'].iloc[exit_i]) + TF_MS
        gross = side * (exit_px - entry) / risk0
        fee = (entry + exit_px) * FEE / risk0
        total = sum(r for t, r in funding if entry_ms < t <= exit_ms)
        fr = side * entry * total / risk0
        rows.append({'pair': pair, 'side': 'LONG' if side == 1 else 'SHORT',
                     'entry_dt': str(pd.Timestamp(entry_ms, unit='ms', tz='UTC')),
                     'exit_dt': str(pd.Timestamp(exit_ms, unit='ms', tz='UTC')),
                     'r': gross - fee - fr, 'r_gross': gross, 'fee_r': fee,
                     'funding_r': fr, 'reason': why, 'ret24': round(ret, 4),
                     'oi_chg24': round(oi_chg, 4)})
        i = exit_i + 1
    return rows


def stats(rows):
    if not rows:
        return {'n': 0}
    r = np.array([x['r'] for x in rows], float)
    wins, losses = r[r > 0], -r[r < 0]
    return {'n': int(len(r)), 'win': round(float((r > 0).mean() * 100), 1),
            'exp': round(float(r.mean()), 4),
            'pf': round(float(wins.sum() / losses.sum()), 3) if losses.sum() > 0 else None,
            'tot': round(float(r.sum()), 2)}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--pairs', type=int, default=8)
    ap.add_argument('--days', type=int, default=180)
    ap.add_argument('--json', required=True)
    args = ap.parse_args(argv)
    from strategy_replay import DEFAULT_PAIRS
    pairs = DEFAULT_PAIRS[:args.pairs]
    out = {'tool': 'tools/v18_oi_divergence.py',
           'generated_utc': datetime.now(timezone.utc).isoformat(),
           'venue': 'gate', 'window_days': args.days, 'pairs': pairs,
           'modes': {}}
    mode_rows = defaultdict(list)
    for p in pairs:
        try:
            oi = fetch_oi(p, args.days)
            d = gate_candles(p)
            since = int(d['ts'].iloc[-args.days * 6 if len(d) > args.days * 6 else 0])
            fund = gate_funding(p, since)
        except Exception as exc:                          # noqa: BLE001
            print('skip', p, type(exc).__name__, str(exc)[:100], flush=True)
            continue
        oi_ts = np.array([t for t, _ in oi], dtype='int64')
        oi_vals = np.array([v for _, v in oi], dtype=float)
        print(f'{p}: candles {len(d)} oi {len(oi)} funding {len(fund)}', flush=True)
        for mode in ('FLOW_REVERSAL', 'OI_BUILD_CONTROL'):
            rows = replay(d, oi_ts, oi_vals, fund, p, mode)
            mode_rows[mode].extend(rows)
    now = pd.Timestamp(datetime.now(timezone.utc))
    for mode, rows in mode_rows.items():
        rows.sort(key=lambda r: r['entry_dt'])
        df = pd.DataFrame(rows)
        res = {'all': stats(rows)}
        if len(df):
            ent = pd.to_datetime(df['entry_dt'], utc=True)
            for label, days in (('90d', 90), ('180d', 180)):
                res[label] = stats(df[ent >= now - pd.Timedelta(days=days)].to_dict('records'))
            res['by_pair'] = {p: stats(g.to_dict('records'))
                              for p, g in df.groupby('pair')}
            res['by_side'] = {s: stats(g.to_dict('records'))
                              for s, g in df.groupby('side')}
            res['monthly'] = {m: {'n': int(len(g)),
                                  'r': round(float(g['r'].sum()), 2)}
                              for m, g in df.groupby(ent.dt.strftime('%Y-%m'))}
        res['trades'] = rows
        out['modes'][mode] = res
        a = res['all']
        print(f"{mode:18} n={a['n']:4d} exp={a.get('exp',0):+.3f} "
              f"PF={a.get('pf')} win={a.get('win')}")
    Path(args.json).write_text(json.dumps(out, indent=2, default=str) + '\n')
    print('written', args.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
