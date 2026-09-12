"""Backtest the bot's entry rules on historical Binance 5m data.

Replicates strategy.py v3.5 conditions (ADX, volume, RSI, MACD, 200-EMA,
anti-chase, 1h HTF trend, confirmation candle) and risk_manager exits
(SL 1.5 ATR, TP 3.0 ATR, breakeven at +1 ATR, trail at +2 ATR), including
taker fees. Compares entry variants side by side.

Usage: ./venv/bin/python backtest.py [days] [max_pairs]
"""
import sys, time, math
import yaml
import pandas as pd

from core.indicators import Indicators

FEE = 0.0005          # taker per leg
SL_M, TP_M = 1.5, 3.0
BE_AT, BE_TO = 1.0, 0.1
TRAIL_AT, TRAIL_D = 2.0, 1.0
MAX_HOLD = 288        # 24h of 5m candles
COOLDOWN = 3

def fetch_all(ex, pair, tf, days):
    ms = ex.parse_timeframe(tf) * 1000
    since = ex.milliseconds() - days * 86400_000
    out = []
    while True:
        batch = ex.fetch_ohlcv(pair, tf, since=since, limit=1500)
        if not batch:
            break
        out += batch
        new_since = batch[-1][0] + ms
        if new_since <= since or new_since > ex.milliseconds():
            break
        since = new_since
        time.sleep(ex.rateLimit / 1000)
    df = pd.DataFrame(out, columns=['timestamp','open','high','low','close','volume'])
    df = df.drop_duplicates('timestamp')
    df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
    return df.reset_index(drop=True)

def htf_series(h1, period=50):
    """1h trend per candle, shifted so a 5m candle only sees CLOSED 1h data."""
    ema = h1['close'].ewm(span=period, adjust=False).mean()
    up = (h1['close'] > ema) & (ema >= ema.shift(2))
    dn = (h1['close'] < ema) & (ema <= ema.shift(2))
    tr = pd.Series('FLAT', index=h1.index)
    tr[up] = 'UP'; tr[dn] = 'DOWN'
    return pd.Series(tr.values, index=h1['timestamp']).shift(1)

def simulate(df, i, side, atr, sl_m=SL_M, tp_dist=None, stages=True):
    """Walk forward from entry at close of candle i. Returns R multiple (fee-net).
    tp_dist: absolute TP distance (defaults to TP_M * atr). stages=False disables
    breakeven/trailing (pure bracket — natural for mean-reversion)."""
    entry = df['close'].iloc[i]
    risk = atr * sl_m
    if tp_dist is None: tp_dist = atr * TP_M
    sl = entry - risk if side == 'LONG' else entry + risk
    tp = entry + tp_dist if side == 'LONG' else entry - tp_dist
    be_done = False
    for j in range(i+1, min(i+1+MAX_HOLD, len(df))):
        hi, lo = df['high'].iloc[j], df['low'].iloc[j]
        if side == 'LONG':
            if lo <= sl:  exit_p = sl; break
            if hi >= tp:  exit_p = tp; break
            if stages:
                prof = hi - entry
                if prof >= atr*TRAIL_AT:
                    sl = max(sl, hi - atr*TRAIL_D)
                elif not be_done and prof >= atr*BE_AT:
                    sl = max(sl, entry + atr*BE_TO); be_done = True
        else:
            if hi >= sl:  exit_p = sl; break
            if lo <= tp:  exit_p = tp; break
            if stages:
                prof = entry - lo
                if prof >= atr*TRAIL_AT:
                    sl = min(sl, lo + atr*TRAIL_D)
                elif not be_done and prof >= atr*BE_AT:
                    sl = min(sl, entry - atr*BE_TO); be_done = True
    else:
        exit_p = df['close'].iloc[min(i+MAX_HOLD, len(df)-1)]
    gross = (exit_p - entry) if side == 'LONG' else (entry - exit_p)
    fees = (entry + exit_p) * FEE
    return (gross - fees) / risk, j - i

def run_variant(df, scfg, htf_map, variant):
    """variant: 'v30' original | 'v34' +filters+HTF | 'v35' +confirmation"""
    trades = []
    cooldown_until = -1
    i = 210
    while i < len(df) - 1:
        c, p, p2 = df.iloc[i], df.iloc[i-1], df.iloc[i-2]
        i += 1
        if i-1 <= cooldown_until:
            continue
        if any(pd.isna(c.get(f)) for f in ['ema_long','ema_trend','rsi','atr','adx','macd','macd_signal']):
            continue

        if variant.startswith('mr'):
            # Chop-market concept: fade RSI extremes once momentum turns back.
            if c['adx'] > 30:   # skip strong trends — don't fade a freight train
                continue
            side = None
            if p['rsi'] < 28 and c['rsi'] > p['rsi'] and c['close'] > c['open']:
                side = 'LONG'
            elif p['rsi'] > 72 and c['rsi'] < p['rsi'] and c['close'] < c['open']:
                side = 'SHORT'
            if not side:
                continue
            if variant == 'mr_a':      # original: 1.5 ATR SL, 3 ATR TP, stages on
                sl_m, tp_d, stages = SL_M, None, True
            elif variant == 'mr_b':    # target the mean: TP at EMA21 distance
                mean_d = abs(c['ema_long'] - c['close'])
                sl_m, tp_d, stages = 1.5, min(max(mean_d, 1.2*c['atr']), 3*c['atr']), False
            else:                      # mr_c: wide stop, near target (win-rate profile)
                sl_m, tp_d, stages = 2.5, 1.25*c['atr'], False
            if (c['atr'] * sl_m) < (c['close'] * 2 * FEE * 5):
                continue
            r, held = simulate(df, i-1, side, c['atr'], sl_m=sl_m, tp_dist=tp_d, stages=stages)
            trades.append(r)
            cooldown_until = i - 1 + held + (COOLDOWN if r < 0 else 0)
            continue

        if variant == 'pullback':
            # Different concept: in an established 1h trend, buy the dip.
            # Prev candle pierces EMA21 against the trend; current candle
            # closes back beyond EMA9 in trend direction (reversal candle).
            htf = htf_map.get(df['timestamp'].iloc[i-1].floor('h'))
            if htf is None or pd.isna(htf) or htf == 'FLAT':
                continue
            if c['adx'] < 18:
                continue
            side = None
            if (htf == 'UP' and c['close'] > c['ema_trend']
                    and p['low'] <= p['ema_long'] and c['close'] > c['ema_short']
                    and c['close'] > c['open'] and 35 < c['rsi'] < 68):
                side = 'LONG'
            elif (htf == 'DOWN' and c['close'] < c['ema_trend']
                    and p['high'] >= p['ema_long'] and c['close'] < c['ema_short']
                    and c['close'] < c['open'] and 32 < c['rsi'] < 65):
                side = 'SHORT'
            if not side:
                continue
            if (c['atr'] * SL_M) < (c['close'] * 2 * FEE * 5):   # fee filter
                continue
            r, held = simulate(df, i-1, side, c['atr'])
            trades.append(r)
            cooldown_until = i - 1 + held + (COOLDOWN if r < 0 else 0)
            continue
        adx_min = 15 if variant == 'v30' else 20
        if c['adx'] < adx_min: continue
        if c['volume'] <= c['volume_ma'] * 1.2: continue

        if variant in ('v35','v35f'):
            up = p2['ema_short'] <= p2['ema_long'] and p['ema_short'] > p['ema_long'] \
                 and c['close'] > p['high'] and c['close'] > c['open']
            dn = p2['ema_short'] >= p2['ema_long'] and p['ema_short'] < p['ema_long'] \
                 and c['close'] < p['low'] and c['close'] < c['open']
        else:
            up = p['ema_short'] <= p['ema_long'] and c['ema_short'] > c['ema_long']
            dn = p['ema_short'] >= p['ema_long'] and c['ema_short'] < c['ema_long']

        side = None
        if up and c['close'] > c['ema_trend'] and 40 < c['rsi'] < 70 and c['macd'] > c['macd_signal']:
            side = 'LONG'
        elif dn and c['close'] < c['ema_trend'] and 30 < c['rsi'] < 60 and c['macd'] < c['macd_signal']:
            side = 'SHORT'
        if not side: continue

        if variant in ('v34','v35','v35f'):
            ext = (c['close']-c['ema_short']) if side=='LONG' else (c['ema_short']-c['close'])
            if ext > 1.0 * c['atr']: continue
            htf = htf_map.get(df['timestamp'].iloc[i-1].floor('h'))
            if htf is not None and not pd.isna(htf):
                if side == 'LONG' and htf != 'UP': continue
                if side == 'SHORT' and htf != 'DOWN': continue

        # Fee filter: skip when ATR is so small that round-trip fees would
        # eat more than ~20% of the risked amount
        if variant == 'v35f' and (c['atr'] * SL_M) < (c['close'] * 2 * FEE * 5):
            continue

        r, held = simulate(df, i-1, side, c['atr'])
        trades.append(r)
        if r < 0: cooldown_until = i - 1 + held + COOLDOWN
        else: cooldown_until = i - 1 + held

    return trades

def main():
    days = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    max_pairs = int(sys.argv[2]) if len(sys.argv) > 2 else 15
    cfg = yaml.safe_load(open('config.yaml'))
    scfg = cfg['strategy']
    import ccxt
    ex = ccxt.binance({'enableRateLimit': True, 'options': {'defaultType': 'future'}})

    pairs = cfg['trading_pairs'][:max_pairs]
    pair_from = int(sys.argv[3]) if len(sys.argv) > 3 else 0
    offset_days = int(sys.argv[4]) if len(sys.argv) > 4 else 0   # shift window back in time
    pairs = cfg['trading_pairs'][pair_from:pair_from + max_pairs]
    names = {'v30':'crossover','v34':'crossover+filters','pullback':'trend-pullback','mr_a':'MR base','mr_b':'MR exit-at-mean','mr_c':'MR wide-SL near-TP'}
    htf_for = {'5m':'1h', '15m':'1h', '1h':'4h', '4h':'1d'}
    for tf in ['1h', '4h']:
        results = {'v30': [], 'v34': [], 'pullback': [], 'mr_b': []}
        cutoff = pd.Timestamp.utcnow().tz_localize(None) - pd.Timedelta(days=offset_days)
        for pair in pairs:
            try:
                df = fetch_all(ex, pair, tf, days + offset_days)
                df = df[df['timestamp'] < cutoff].reset_index(drop=True)
                if len(df) < 400: continue
                df = Indicators.add_all_indicators(df, scfg)
                htf_tf = htf_for.get(tf, '1h')
                h1 = fetch_all(ex, pair, htf_tf, days + offset_days + 20)
                hmap = htf_series(h1)
                hmap = hmap[~hmap.index.duplicated(keep='last')].sort_index()
                hmap = hmap.resample('1h').ffill().to_dict()   # hourly lookup for any HTF
                for v in results:
                    results[v] += run_variant(df, scfg, hmap, v)
            except Exception as e:
                print(f"  {pair:14s} SKIP: {e}", flush=True)

        print(f"\n=== {tf} | {days}d x {len(pairs)} pairs | fee-net R ===", flush=True)
        print(f"{'variant':22s} {'trades':>7s} {'win%':>6s} {'avgR':>7s} {'netR':>8s}  $/day @ $0.60 risk")
        for v, rs in results.items():
            n = len(rs)
            if not n:
                print(f"{names[v]:22s} {0:>7d}      -       -        -"); continue
            wins = sum(1 for r in rs if r > 0)
            net = sum(rs)
            perday = net * 0.60 / days
            print(f"{names[v]:22s} {n:>7d} {wins/n*100:>5.1f}% {net/n:>+7.3f} {net:>+8.2f}  ${perday:+.2f}")

if __name__ == '__main__':
    main()

