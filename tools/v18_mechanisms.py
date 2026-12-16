#!/usr/bin/env python3
"""V18 new-mechanism lab — pre-registered rules on 4h Binance perps.

Each mechanism is fixed **before** it is run (no parameter search). The 4h
frame is resampled from the cached 1h Binance candles; funding is the settled
Binance history; entry is the next 4h open after a closed signal bar; stop is
checked before target, gaps fill at the open; 0.07 %/side plus every settlement
in the hold.

Reserved validation: the period 2026-06-14 → 2026-12-15 is the holdout for
these mechanisms; development is 2024-12-15 → 2026-06-14. Thresholds are not
tuned on either.

Mechanisms
----------
1. MOM_BREAKOUT_4H  — Donchian-20 breakout with EMA50/200 alignment; stop
   1.5 ATR(14), target 3R, 30-bar cap. (Momentum breakout.)
2. TREND_RETEST_4H  — after a Donchian-20 breakout in the trend direction, a
   retest of the breakout level that closes back on the trend side of EMA50;
   stop 1.5 ATR, target 3R, 30 bars. (Trend continuation.)
3. VOL_EXPANSION_4H — ATR(14)/close crosses above its 70th percentile of the
   prior 100 bars and the bar closes in its own direction, aligned with EMA200;
   stop 1.5 ATR, target 3R, 20 bars. (Volatility expansion continuation.)
4. MEANREV_RSI2     — RSI(2) < 5 with ADX(14) < 20 and close above EMA200
   (long) or RSI(2) > 95, ADX < 20, close below EMA200 (short); exit when
   close crosses SMA5 or after 12 bars, stop 2 ATR. (Range mean reversion.)
5. FUNDING_DIVERGENCE — 3-day mean funding z-score vs its 30-day distribution:
   z <= -1.5 (shorts crowded, paying) with close > EMA50 → long; z >= +1.5
   with close < EMA50 → short; stop 1.5 ATR, target 3R, 20 bars. Contrarian
   crowding, distinct from the H6/H7 funding-carry trades.

Not previously tested: 1 is the gold/oil Donchian family at 4h on crypto with
a fresh trend filter; 2-5 differ from C2 (EMA20 pullback), H4 (2-ATR from
EMA20), H5 (1h volatility contraction), M1 (168h momentum) and H6/H7 (carry).
"""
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
CACHE = Path('/tmp/ve-qual/binance')
FUND = Path('/tmp/ve-qual/funding')
HOLD_START = pd.Timestamp('2026-06-14', tz='UTC')
FEE = 0.0007
TF_MS = 4 * 3600 * 1000
FUNDING_MS = 8 * 3600 * 1000
# Fixed data cut (exclusive) so the 730-day window is reproducible from the
# cached 1h files: excludes the final bucket that was still forming/partial
# when the cache was downloaded.
DATA_END_MS = int(pd.Timestamp('2026-12-15 00:00', tz='UTC').timestamp() * 1000)


def load(pair):
    path = CACHE / f"{pair.replace('/', '_').replace(':', '-')}_1h_17520.csv"
    if not path.exists():
        return None
    d = pd.read_csv(path)
    return prepare(d)


def prepare(d):
    """Resample 1h OHLCV to closed 4h bars and add the shared indicators."""
    d = d.rename(columns={c: c.lower() for c in d.columns})
    if 'close' not in d.columns and 'c' in d.columns:
        d = d.rename(columns={'o': 'open', 'h': 'high', 'l': 'low',
                              'c': 'close', 'v': 'volume'})
    d['dt'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
    d = d.set_index('dt').resample('4h').agg({
        'ts': 'first', 'open': 'first', 'high': 'max', 'low': 'min',
        'close': 'last', 'volume': 'sum'}).dropna().reset_index(
        names='bucket')
    # fixed, reproducible data end: drop the final bucket if it starts at or
    # after the cut (it was still forming when the cache was fetched)
    d = d[d['ts'].astype('int64') < DATA_END_MS].reset_index(drop=True)
    c = d['close'].astype(float)
    h, l = d['high'].astype(float), d['low'].astype(float)
    d['ema20'] = c.ewm(span=20, adjust=False).mean()
    d['ema50'] = c.ewm(span=50, adjust=False).mean()
    d['ema200'] = c.ewm(span=200, adjust=False).mean()
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()],
                   axis=1).max(axis=1)
    d['atr'] = tr.rolling(14).mean()
    delta = c.diff()
    up = delta.clip(lower=0).rolling(14).mean()
    dn = (-delta.clip(upper=0)).rolling(14).mean()
    d['rsi14'] = 100 - 100 / (1 + up / dn.replace(0, np.nan))
    d['rsi2'] = 100 - 100 / (1 + delta.clip(lower=0).rolling(2).mean()
                             / (-delta.clip(upper=0)).rolling(2).mean().replace(0, np.nan))
    plus = (h - h.shift()).clip(lower=0)
    minus = (l.shift() - l).clip(lower=0)
    trs = tr.rolling(14).mean().replace(0, np.nan)
    pdi = 100 * plus.rolling(14).mean() / trs
    mdi = 100 * minus.rolling(14).mean() / trs
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    d['adx'] = dx.rolling(14).mean()
    d['sma5'] = c.rolling(5).mean()
    d['hh20'] = h.rolling(20).max().shift(1)
    d['ll20'] = l.rolling(20).min().shift(1)
    d['atr_pct'] = d['atr'] / c
    pct = []
    vals = d['atr_pct'].to_numpy()
    for i in range(len(d)):
        lo = max(0, i - 100)
        win = vals[lo:i]
        pct.append(float((win <= vals[i]).mean()) if len(win) >= 20 and not np.isnan(vals[i]) else np.nan)
    d['atr_pct_rank'] = pct
    return d


def load_funding(pair):
    path = FUND / f"binance_{pair.replace('/', '_').replace(':', '-')}.csv"
    if not path.exists():
        return []
    f = pd.read_csv(path).sort_values('ts')
    ts = f['ts'].astype('int64').to_numpy()
    rates = f['rate'].astype(float).to_numpy()
    z = np.full(len(rates), np.nan)
    for k in range(90, len(rates)):
        recent = rates[k - 8:k + 1].mean()
        base = rates[k - 89:k + 1]
        sd = base.std()
        if sd > 0:
            z[k] = (recent - base.mean()) / sd
    return {'rows': sorted(zip(ts.tolist(), rates.tolist())),
            'ts': ts, 'z': z}


def _funding_cost_r(side, entry, risk0, entry_ms, exit_ms, funding):
    sign = 1 if side == 1 else -1
    rows = funding['rows'] if isinstance(funding, dict) else funding
    total = sum(rate for ts, rate in rows if entry_ms < ts <= exit_ms)
    return sign * entry * total / risk0


def signals_mom_breakout(d, i):
    if i < 205 or pd.isna(d['atr'].iloc[i]):
        return None
    c = float(d['close'].iloc[i])
    if c > float(d['hh20'].iloc[i]) and c > d['ema200'].iloc[i] and d['ema50'].iloc[i] > d['ema200'].iloc[i]:
        return 'LONG', 1.5 * float(d['atr'].iloc[i]), None, 3.0, 30
    if c < float(d['ll20'].iloc[i]) and c < d['ema200'].iloc[i] and d['ema50'].iloc[i] < d['ema200'].iloc[i]:
        return 'SHORT', 1.5 * float(d['atr'].iloc[i]), None, 3.0, 30
    return None


def signals_trend_retest(d, i):
    """A breakout within the last 6 bars, retested and held."""
    if i < 206 or pd.isna(d['atr'].iloc[i]):
        return None
    c = float(d['close'].iloc[i])
    lo_i = max(205, i - 6)
    up_trend = d['ema50'].iloc[i] > d['ema200'].iloc[i]
    dn_trend = d['ema50'].iloc[i] < d['ema200'].iloc[i]
    for k in range(lo_i, i):
        if up_trend and float(d['close'].iloc[k]) > float(d['hh20'].iloc[k]):
            level = float(d['hh20'].iloc[k])
            # retest: some bar after k traded at/below the level, and now holds above
            after = d.iloc[k + 1:i + 1]
            if len(after) and (after['low'] <= level).any() and c > level and c > float(d['ema50'].iloc[i]):
                return 'LONG', 1.5 * float(d['atr'].iloc[i]), None, 3.0, 30
        if dn_trend and float(d['close'].iloc[k]) < float(d['ll20'].iloc[k]):
            level = float(d['ll20'].iloc[k])
            after = d.iloc[k + 1:i + 1]
            if len(after) and (after['high'] >= level).any() and c < level and c < float(d['ema50'].iloc[i]):
                return 'SHORT', 1.5 * float(d['atr'].iloc[i]), None, 3.0, 30
    return None


def signals_vol_expansion(d, i):
    if i < 206 or pd.isna(d['atr'].iloc[i]) or pd.isna(d['atr_pct_rank'].iloc[i - 1]):
        return None
    prev_rank = d['atr_pct_rank'].iloc[i - 1]
    rank = d['atr_pct_rank'].iloc[i]
    if not (prev_rank < 0.70 <= rank):
        return None
    o, c = float(d['open'].iloc[i]), float(d['close'].iloc[i])
    if c > o and c > float(d['ema200'].iloc[i]):
        return 'LONG', 1.5 * float(d['atr'].iloc[i]), None, 3.0, 20
    if c < o and c < float(d['ema200'].iloc[i]):
        return 'SHORT', 1.5 * float(d['atr'].iloc[i]), None, 3.0, 20
    return None


def signals_meanrev(d, i):
    if i < 206 or pd.isna(d['atr'].iloc[i]) or pd.isna(d['adx'].iloc[i]):
        return None
    if float(d['adx'].iloc[i]) >= 20:
        return None
    c = float(d['close'].iloc[i])
    if pd.notna(d['rsi2'].iloc[i]) and d['rsi2'].iloc[i] < 5 and c > float(d['ema200'].iloc[i]):
        return 'LONG', 2.0 * float(d['atr'].iloc[i]), ('sma5',), None, 12
    if pd.notna(d['rsi2'].iloc[i]) and d['rsi2'].iloc[i] > 95 and c < float(d['ema200'].iloc[i]):
        return 'SHORT', 2.0 * float(d['atr'].iloc[i]), ('sma5',), None, 12
    return None


def signals_funding_divergence(d, i, funding):
    if i < 206 or pd.isna(d['atr'].iloc[i]):
        return None
    ts_end = int(d['ts'].iloc[i]) + TF_MS
    idx = int(np.searchsorted(funding['ts'], ts_end, side='right')) - 1
    if idx < 0:
        return None
    z = funding['z'][idx]
    if not np.isfinite(z):
        return None
    c = float(d['close'].iloc[i])
    if z <= -1.5 and c > float(d['ema50'].iloc[i]):
        return 'LONG', 1.5 * float(d['atr'].iloc[i]), None, 3.0, 20
    if z >= 1.5 and c < float(d['ema50'].iloc[i]):
        return 'SHORT', 1.5 * float(d['atr'].iloc[i]), None, 3.0, 20
    return None


MECHANISMS = {
    'MOM_BREAKOUT_4H': ('breakout', signals_mom_breakout),
    'TREND_RETEST_4H': ('retest', signals_trend_retest),
    'VOL_EXPANSION_4H': ('vol', signals_vol_expansion),
    'MEANREV_RSI2_RANGE_4H': ('meanrev', signals_meanrev),
    'FUNDING_DIVERGENCE_4H': ('funding', signals_funding_divergence),
}


def replay(d, funding, pair, kind, fn):
    rows = []
    n = len(d)
    i = 210
    while i < n - 1:
        sig = fn(d, i, funding) if kind == 'funding' else fn(d, i)
        if not sig:
            i += 1
            continue
        side_s, dist, target_spec, target_r, max_bars = sig
        side = 1 if side_s == 'LONG' else -1
        entry = float(d['open'].iloc[i + 1])
        stop = entry - side * dist
        risk0 = abs(entry - stop)
        if risk0 <= 0 or risk0 / entry > 0.25:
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
            if target_spec == ('sma5',) and pd.notna(d['sma5'].iloc[j]):
                if (side == 1 and c > float(d['sma5'].iloc[j])) or \
                        (side == -1 and c < float(d['sma5'].iloc[j])):
                    exit_px, exit_i, why = c, j, 'SMA5'
                    break
            if j - i >= max_bars:
                exit_px, exit_i, why = c, j, 'Time'
                break
        if exit_px is None:
            exit_i = n - 1
            exit_px, why = float(d['close'].iloc[exit_i]), 'End of Data'
        entry_ms = int(d['ts'].iloc[i]) + TF_MS
        # d['ts'] is epoch milliseconds; convert explicitly (a bare
        # pd.Timestamp(int) would interpret it as nanoseconds -> 1970)
        exit_dt = (pd.Timestamp(int(d['ts'].iloc[exit_i]), unit='ms', tz='UTC')
                   + pd.Timedelta(hours=4))
        exit_ms = int(d['ts'].iloc[exit_i]) + TF_MS
        gross = side * (exit_px - entry) / risk0
        fee = (entry + exit_px) * FEE / risk0
        fr = _funding_cost_r(side, entry, risk0, entry_ms, exit_ms, funding)
        rows.append({
            'pair': pair, 'side': side_s,
            'entry_dt': str(pd.Timestamp(entry_ms, unit='ms', tz='UTC')),
            'exit_dt': str(exit_dt), 'entry_ms': entry_ms, 'exit_ms': exit_ms,
            'entry': entry, 'exit': exit_px, 'risk0': risk0,
            'r': gross - fee - fr, 'r_gross': gross, 'fee_r': fee,
            'funding_r': fr, 'reason': why, 'bars': int(exit_i - i),
            'dt': str(exit_dt)})
        i = exit_i + 1
    return rows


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


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--pairs', type=int, default=20)
    ap.add_argument('--json', required=True)
    ap.add_argument('--mechanisms', default=','.join(MECHANISMS))
    args = ap.parse_args(argv)
    from strategy_replay import DEFAULT_PAIRS
    pairs = DEFAULT_PAIRS[:args.pairs]
    data, funding = {}, {}
    for p in pairs:
        d = load(p)
        f = load_funding(p)
        if d is None or len(d) < 500 or not f or len(f['rows']) < 100:
            print('skip', p, 'candles', None if d is None else len(d),
                  'funding', 0 if not f else len(f['rows']), flush=True)
            continue
        data[p] = d
        funding[p] = f
    # Funding validity is a gate, not a silent zero: every pair's cache must
    # start at/before the first closed bar and end at/after the last bar close,
    # with >=98 % of expected 8 h settlements. A partial cache fails closed.
    funding_validation = {}
    bad_funding = []
    for p, d in sorted(data.items()):
        rows = funding[p]['rows'] if isinstance(funding[p], dict) else funding[p]
        if not rows:
            funding_validation[p] = {'ok': False, 'error': 'no funding rows'}
            bad_funding.append(p)
            continue
        first_ms, last_ms = int(rows[0][0]), int(rows[-1][0])
        bar_first = int(d['ts'].iloc[0])
        bar_last_end = int(d['ts'].iloc[-1]) + TF_MS
        expected = max(1, (bar_last_end - bar_first) // FUNDING_MS)
        coverage = len(rows) / expected
        ok = first_ms <= bar_first and last_ms >= bar_last_end and coverage >= 0.98
        funding_validation[p] = {
            'rows': len(rows), 'expected': expected,
            'coverage': round(coverage, 4),
            'first': str(pd.Timestamp(first_ms, unit='ms', tz='UTC')),
            'last': str(pd.Timestamp(last_ms, unit='ms', tz='UTC')),
            'ok': bool(ok)}
        if not ok:
            bad_funding.append(p)
    if bad_funding:
        raise SystemExit('funding coverage incomplete for: ' + ', '.join(bad_funding)
                         + '; refusing to treat missing funding as zero')
    out = {'tool': 'tools/v18_mechanisms.py',
           'generated_utc': datetime.now(timezone.utc).isoformat(),
           'pairs': sorted(data), 'holdout_start': str(HOLD_START),
           'fee_per_side': FEE, 'funding_validation': funding_validation,
           'mechanisms': {}}
    now = pd.Timestamp(datetime.now(timezone.utc))
    for name in [m.strip() for m in args.mechanisms.split(',') if m.strip()]:
        kind, fn = MECHANISMS[name]
        rows = []
        for p, d in data.items():
            rows.extend(replay(d, funding[p], p, kind, fn))
        rows.sort(key=lambda r: r['entry_ms'])
        if not rows:
            out['mechanisms'][name] = {'error': 'no trades'}
            print(name, 'NO TRADES')
            continue
        df = pd.DataFrame(rows)
        df['entry_ts'] = pd.to_datetime(df['entry_dt'], utc=True)
        windows = {}
        for label, days in (('30d', 30), ('90d', 90), ('180d', 180),
                            ('365d', 365), ('730d', 730)):
            sub = df[df['entry_ts'] >= now - pd.Timedelta(days=days)]
            windows[label] = stats(sub.to_dict('records'))
        dev = df[df['entry_ts'] < HOLD_START]
        hold = df[df['entry_ts'] >= HOLD_START]
        sel = df[df['entry_ts'] >= now - pd.Timedelta(days=365)]
        monthly = sel.groupby(sel['entry_ts'].dt.strftime('%Y-%m'))['r'].sum()
        out['mechanisms'][name] = {
            'all': stats(rows), 'windows': windows,
            'development': stats(dev.to_dict('records')),
            'holdout': stats(hold.to_dict('records')),
            'monthly_365': {m: round(float(v), 2) for m, v in monthly.items()},
            'positive_months_365': int((monthly > 0).sum()),
            'months_365': int(len(monthly)),
            'trades': rows,
        }
        print(f"{name:24} n={len(rows):4d} exp={out['mechanisms'][name]['all']['exp']:+.3f} "
              f"PF={out['mechanisms'][name]['all']['pf']} "
              f"dev={out['mechanisms'][name]['development'].get('exp')} "
              f"hold={out['mechanisms'][name]['holdout'].get('exp')} "
              f"n_hold={out['mechanisms'][name]['holdout'].get('n')}")
    Path(args.json).write_text(json.dumps(out, indent=2, default=str) + '\n')
    print('written', args.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())
