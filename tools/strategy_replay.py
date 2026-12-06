"""Supply & Demand replay lab — the ACTUAL strategy code, historical candles.

This is not a second strategy. Every signal comes from
`core.supply_demand.SupplyDemand.check_entry()` with the shipped config, on a
rolling 250-bar window, exactly the frame the engine hands it each cycle.
Fills follow the shipped rule (`entry_fill_or_cancel`):

  * the entry exists only when the signal bar CLOSED at or through the level;
  * the next contiguous opening print is the simulated execution;
  * opening stop and target events precede stop-first intrabar handling;
  * break-even is applied chronologically, from the bar AFTER the one that
    reached `risk.breakeven_at_r` (the parity bug fixed 2026-12).

Costs: `--fee` per side (default 0.07% = 0.05% Gate taker + 0.02% slippage)
plus every 8h funding settlement the trade was held across (`--no-funding`
turns that off for a like-for-like comparison with the earlier runs).
Results are in R, where R = |entry - original stop| * size.

Data: Gate.io public futures candles (no key), cached under /tmp/ve-replay.
Nothing here places an order, imports main.py, or reads .env.

Run:
    venv/bin/python tools/strategy_replay.py --pairs 12 --bars 5000
    venv/bin/python tools/strategy_replay.py --cached --pairs BTC ETH SOL
"""
import argparse
import json
import math
import os
import sys
import time
from datetime import datetime, timezone

import ccxt
import pandas as pd
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.indicators import Indicators          # noqa: E402
from core.supply_demand import SupplyDemand     # noqa: E402

CACHE = '/tmp/ve-replay'

# Liquid Gate.io USDT perpetuals. The ranking is by the 24h volume the live
# PairManager sees; this is a fixed subset so a re-run compares like for like.
DEFAULT_PAIRS = [
    'BTC/USDT:USDT', 'ETH/USDT:USDT', 'SOL/USDT:USDT', 'XRP/USDT:USDT',
    'DOGE/USDT:USDT', 'ADA/USDT:USDT', 'BNB/USDT:USDT', 'LTC/USDT:USDT',
    'AVAX/USDT:USDT', 'LINK/USDT:USDT', 'DOT/USDT:USDT', 'BCH/USDT:USDT',
    'TRX/USDT:USDT', 'NEAR/USDT:USDT', 'APT/USDT:USDT', 'ARB/USDT:USDT',
    'OP/USDT:USDT', 'SUI/USDT:USDT', 'INJ/USDT:USDT', 'ATOM/USDT:USDT',
]
TIMEFRAMES = {'1m': 60, '5m': 300, '15m': 900, '30m': 1800,
              '1h': 3600, '4h': 14400, '1d': 86400}


def fetch_paged(ex, symbol, timeframe, bars):
    """The last `bars` closed candles, oldest first."""
    step_ms = ex.parse_timeframe(timeframe) * 1000
    now = ex.milliseconds()
    since = now - (bars + 10) * step_ms
    rows = {}
    while since < now:
        batch = ex.fetch_ohlcv(symbol, timeframe, since=since, limit=1000)
        if not batch:
            break
        for b in batch:
            rows[b[0]] = b
        nxt = batch[-1][0] + step_ms
        if nxt <= since:
            break
        since = nxt
        time.sleep(ex.rateLimit / 1000.0)
    df = pd.DataFrame(sorted(rows.values()),
                      columns=['ts', 'open', 'high', 'low', 'close', 'volume'])
    return df.tail(bars).reset_index(drop=True)


def load_cached(pair, timeframe, bars, refresh=False):
    os.makedirs(CACHE, exist_ok=True)
    tag = f"{pair.replace('/', '_').replace(':', '-')}_{timeframe}_{bars}.csv"
    path = os.path.join(CACHE, tag)
    if os.path.exists(path) and not refresh:
        return pd.read_csv(path)
    ex = (getattr(ccxt, 'gateio', None) or ccxt.gate)({'enableRateLimit': True, 'timeout': 30000})
    ex.load_markets()
    df = fetch_paged(ex, pair, timeframe, bars)
    df.to_csv(path, index=False)
    return df


def htf_frame(df1h, timeframe):
    """OHLCV on the entry frame resampled up. The last row is dropped: it is
    the bar still forming, which htf_trend() must never read."""
    d = df1h.copy()
    d['dt'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
    d = d.set_index('dt')
    o = pd.DataFrame({
        'open': d['open'].resample(timeframe).first(),
        'high': d['high'].resample(timeframe).max(),
        'low': d['low'].resample(timeframe).min(),
        'close': d['close'].resample(timeframe).last(),
        'volume': d['volume'].resample(timeframe).sum(),
    }).dropna()
    return o.iloc[:-1].reset_index()


def load_funding(pair, since_ms, until_ms, refresh=False, venue='gateio'):
    """Funding events for a perp between two times, cached beside the candles.

    Gate.io publishes the settled rate every 8h. Returns a sorted list of
    (timestamp_ms, rate) or [] when the venue has no history. Funding is a
    real cost the earlier replay omitted; the caller subtracts it per trade.
    """
    os.makedirs(CACHE, exist_ok=True)
    xs = str(venue or "gateio").lower()
    tag = f"funding_{xs}_{pair.replace('/', '_').replace(':', '-')}.csv"
    path = os.path.join(CACHE, tag)
    if os.path.exists(path) and not refresh:
        try:
            f = pd.read_csv(path)
            rows = [(int(r.ts), float(r.rate)) for r in f.itertuples()
                    if since_ms <= int(r.ts) <= until_ms]
            if rows:
                return sorted(rows)
        except Exception:
            pass
    rows = {}
    try:
        Ex = getattr(ccxt, xs, None) or getattr(ccxt, 'gateio', None) or ccxt.gate
        ex = Ex({'enableRateLimit': True, 'timeout': 30000,
                 'options': {'defaultType': 'future'}})
        ex.load_markets()
        since = int(since_ms)
        while since < until_ms:
            batch = ex.fetch_funding_rate_history(pair, since=since, limit=1000)
            if not batch:
                break
            for r in batch:
                ts = int(r['timestamp'])
                if since_ms <= ts <= until_ms and r.get('fundingRate') is not None:
                    rows[ts] = float(r['fundingRate'])
            nxt = int(batch[-1]['timestamp']) + 1
            if nxt <= since:
                break
            since = nxt
            time.sleep(ex.rateLimit / 1000.0)
        if rows:
            pd.DataFrame(sorted(rows.items()), columns=['ts', 'rate']).to_csv(
                path, index=False)
    except Exception as e:
        print(f'funding data unavailable for {pair}: {type(e).__name__}: {str(e)[:100]}')
    return sorted(rows.items())


def funding_cost_r(side, entry, risk0, entry_ms, exit_ms, funding):
    """Funding paid/received, in R, for a trade held across settlements.

    Positive rate: longs pay, shorts receive. A row exactly at entry or exit
    belongs to the trade only if it settles strictly after entry and no later
    than exit, matching the engine's fill-at-close convention.
    """
    if not funding or not risk0 or entry <= 0:
        return 0.0
    # A non-finite rate, entry or risk unit would poison the trade's R and,
    # through it, the book's equity - a NaN loss later drops out of the equity
    # curve entirely (SQLite stores NaN as NULL), so the book would silently
    # overstate its own equity. Fail closed instead: the caller's funding
    # audit already refuses implausible rates; this is the last line.
    for name, value in (('entry', entry), ('risk0', risk0)):
        value = float(value)
        if not math.isfinite(value):
            raise ValueError(f'funding_cost_r: unusable {name} {value!r}')
    # Canonicalise by settlement timestamp: a duplicated row would be summed
    # twice (double debit or credit), and two different rates for one
    # settlement mean the series itself is untrustworthy.
    canonical = {}
    for ts, rate in funding:
        rate = float(rate)
        if not math.isfinite(rate):
            raise ValueError(f'funding_cost_r: non-finite funding rate {rate!r}')
        if ts in canonical and canonical[ts] != rate:
            raise ValueError(
                f'funding_cost_r: conflicting rates at settlement {ts}')
        canonical[ts] = rate
    total = 0.0
    for ts in canonical:
        if entry_ms < ts <= exit_ms:
            total += canonical[ts]
    sign = 1.0 if str(side).upper() == 'LONG' else -1.0
    out = sign * entry * total / risk0
    if not math.isfinite(out):
        raise ValueError(f'funding_cost_r: non-finite result {out!r}')
    return out


def prepare(df, config):
    """Indicators once over the whole series. EMAs/ATRs are causal, so the
    value at bar i is the one the engine would compute at that bar."""
    d = df.copy()
    d['timestamp'] = pd.to_datetime(d['ts'], unit='ms', utc=True)
    d = Indicators.add_all_indicators(d, config['strategy'])
    return d


def simulate_pair(sd, df, htf, config, fee, strategy='supply_demand',
                  fill_through_atr=0.05, verbose=False, funding=None):
    """Replay one pair. Returns (closed trades, still-open count)."""
    sd.entry_at = config['supply_demand'].get('entry_at', 'mid')
    sd.stop_buf_atr = float(config['supply_demand'].get('stop_buffer_atr', 1.0))
    sd.tp_mult = float(config['supply_demand'].get('tp_atr_mult', 2.5))
    sd.zone_ttl = int(config['supply_demand'].get('zone_ttl_bars', 200))
    sd.zone_atr = float(config['supply_demand'].get('zone_height_atr', 1.0))
    sd.swing_len = int(config['supply_demand'].get('swing_len', 15))
    sd.min_zone_distance = int(config['supply_demand'].get('min_zone_distance', 44))
    sd.max_zones = int(config['supply_demand'].get('max_zones', 40))
    sd.long_only = bool(config['supply_demand'].get('long_only', False))
    sd.trend_filter = bool(config['supply_demand'].get('trend_filter', True))
    sd.trend_ema = int(config['supply_demand'].get('trend_ema', 50))
    sd.entry_fill_or_cancel = bool(config['supply_demand'].get('entry_fill_or_cancel', True))
    be_r = float((config.get('risk') or {}).get('breakeven_at_r', 0) or 0)
    # A pure strategy object: no stored per-user state bleeding between pairs.
    sd._last_bar.clear()
    sd._zone_fills.clear()
    sd._cooldown.clear()

    tf_s = TIMEFRAME_HOURS(config.get('timeframe', '1h')) * 3600
    warm = 250
    n = len(df)
    if n <= warm + 20:
        return [], 0

    htf_ts = htf['dt'] if 'dt' in htf.columns else htf['timestamp']
    # Causal regime read for the report: price vs its own 200-bar EMA, with
    # the EMA's 50-bar slope. Computed once, never from future rows.
    e200 = df['close'].ewm(span=200, adjust=False).mean()
    reg_up = (df['close'] > e200) & (e200 >= e200.shift(50))
    reg_dn = (df['close'] < e200) & (e200 <= e200.shift(50))
    regimes = ['up' if u else ('down' if d else 'flat')
               for u, d in zip(reg_up, reg_dn)]

    trades, open_pos, cooldown_until = [], None, -1
    for i in range(warm, n):
        bar = df.iloc[i]
        close, hi, lo = float(bar['close']), float(bar['high']), float(bar['low'])

        # ---- manage an open position on this bar ----
        if open_pos is not None:
            p = open_pos
            if p['be_pending']:
                p['stop'] = p['entry']
                p['be_moved'], p['be_pending'] = True, False
            d = 1.0 if p['side'] == 'LONG' else -1.0
            op = float(bar['open'])
            exit_px = reason = None
            # Gap-at-open fills at the open (see strategy_matrix.replay_pair).
            if (p['side'] == 'LONG' and op <= p['stop']) or \
                    (p['side'] == 'SHORT' and op >= p['stop']):
                exit_px, reason = op, 'Stop Loss'
            elif (p['side'] == 'LONG' and op >= p['tp']) or (
                    p['side'] == 'SHORT' and op <= p['tp']):
                exit_px, reason = op, 'Take Profit'
            elif (p['side'] == 'LONG' and lo <= p['stop']) or \
                    (p['side'] == 'SHORT' and hi >= p['stop']):
                exit_px, reason = p['stop'], 'Stop Loss'
            elif (p['side'] == 'LONG' and hi >= p['tp']) or \
                    (p['side'] == 'SHORT' and lo <= p['tp']):
                exit_px, reason = p['tp'], 'Take Profit'
            if exit_px is not None:
                gross = (exit_px - p['entry']) * d
                fees = (p['entry'] + exit_px) * fee
                exit_avail = pd.Timestamp(bar['timestamp']) + pd.Timedelta(seconds=tf_s)
                funding_r = funding_cost_r(
                    p['side'], p['entry'], p['risk0'],
                    int(pd.Timestamp(p['entry_dt']).timestamp() * 1000),
                    int(exit_avail.timestamp() * 1000),
                    funding)
                r = (gross - fees) / p['risk0'] - funding_r
                trades.append({'pair': p['pair'], 'side': p['side'], 'r': r,
                               'reason': reason, 'bars': i - p['entry_i'],
                               'dt': bar['timestamp'],
                               'exit_available_dt': str(exit_avail),
                               'exit_bar_dt': str(bar['timestamp']),
                               'entry_dt': p['entry_dt'],
                               'funding_r': funding_r,
                               'be': p['be_moved'], 'regime': p['regime'],
                               'entry': p['entry'], 'exit': exit_px})
                cooldown_until = i + int(
                    config['supply_demand'].get('cooldown_bars_after_exit', 3))
                open_pos = None
            else:
                best = hi if p['side'] == 'LONG' else lo
                p['best'] = best if p['best'] is None else (
                    max(p['best'], best) if p['side'] == 'LONG' else min(p['best'], best))
                if be_r > 0 and not p['be_moved'] and p['risk0'] > 0:
                    fav_r = ((p['best'] - p['entry']) if p['side'] == 'LONG'
                             else (p['entry'] - p['best'])) / p['risk0']
                    if fav_r >= be_r:
                        p['be_pending'] = True
                continue

        if i <= cooldown_until:
            continue

        # ---- look for a new signal, on the engine's 250-bar frame ----
        window = df.iloc[max(0, i - warm + 1):i + 1].reset_index(drop=True)
        # htf rows CLOSED by this bar's close: the engine drops the forming bar.
        cut = bar['timestamp'] + pd.Timedelta(seconds=tf_s)
        h = htf[htf_ts + pd.Timedelta(hours=TIMEFRAME_HOURS(config.get('htf_timeframe', '4h')))
                <= cut]
        if not len(h):
            continue
        hh = h.copy()
        hh['timestamp'] = hh['dt'] if 'dt' in hh.columns else hh['timestamp']
        try:
            sig = sd.check_entry(1, 'PAIR', window, htf_df=hh)
        except Exception:
            sig = None
        if not sig:
            continue
        # The shipped fill-or-cancel rule: only a close at/through the level.
        ep = float(sig['entry_price'])
        through = (close <= ep) if sig['side'] == 'LONG' else (close >= ep)
        if not through or sig.get('stopped_on_entry_bar'):
            continue
        if i + 1 >= n:
            continue
        opening = df.iloc[i + 1]
        entry_dt = bar['timestamp'] + pd.Timedelta(seconds=tf_s)
        entry = float(opening['open'])
        if opening['timestamp'] != entry_dt or not math.isfinite(entry) or entry <= 0:
            continue
        stop0 = float(sig['stop_loss'])
        risk0 = abs(entry - stop0)
        if risk0 <= 0:
            continue
        # Sizing is not modelled in R; the risk distance is the denominator.
        open_pos = {'pair': 'PAIR', 'side': sig['side'], 'entry': entry,
                    'stop': stop0, 'stop0': stop0, 'tp': float(sig['take_profit']),
                    'risk0': risk0, 'entry_i': i + 1,
                    'entry_dt': entry_dt,
                    'best': None,
                    'regime': regimes[i],
                    'be_moved': False, 'be_pending': False}
    return trades, (0 if open_pos is None else 1)


def TIMEFRAME_HOURS(tf):
    tf = str(tf or '1h').strip().lower()
    if tf.endswith('m'):
        return float(tf[:-1]) / 60.0
    if tf.endswith('h'):
        return float(tf[:-1])
    if tf.endswith('d'):
        return float(tf[:-1]) * 24.0
    return 1.0


def metrics(trades):
    if not trades:
        return None
    t = pd.DataFrame(trades)
    eq = t['r'].cumsum()
    dd = (eq - eq.cummax()).min()
    neg = abs(t.loc[t.r < 0, 'r'].sum())
    pf = t.loc[t.r > 0, 'r'].sum() / neg if neg else float('inf')
    return {'n': len(t), 'win': float((t.r > 0).mean() * 100),
            'exp': float(t.r.mean()), 'tot': float(t.r.sum()),
            'pf': float(pf), 'maxdd': float(dd),
            'avg_bars': float(t['bars'].mean())}


def regime_label(df, i, period=200):
    """A simple, causal market-regime read for the report: price vs its own
    200-bar EMA and the EMA's slope over 50 bars."""
    try:
        e = df['close'].ewm(span=period, adjust=False).mean()
        p, now, prev = float(df['close'].iloc[i]), float(e.iloc[i]), float(e.iloc[i - 50])
        if p > now and now >= prev:
            return 'up'
        if p < now and now <= prev:
            return 'down'
        return 'flat'
    except Exception:
        return 'flat'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pairs', nargs='*', default=None,
                    help='symbols or a count (e.g. 12)')
    ap.add_argument('--bars', type=int, default=4000,
                    help='1h candles per pair (default 4000 ~ 166 days)')
    ap.add_argument('--fee', type=float, default=0.0007, help='per side')
    ap.add_argument('--no-funding', action='store_true',
                    help='omit funding settlements (default: include them)')
    ap.add_argument('--cached', action='store_true')
    ap.add_argument('--refresh', action='store_true')
    ap.add_argument('--json', default=None, help='write the full result JSON here')
    args = ap.parse_args()

    with open(os.path.join(ROOT, 'config.yaml')) as f:
        config = yaml.safe_load(f)
    if args.pairs is None:
        pairs = DEFAULT_PAIRS[:20]
    elif len(args.pairs) == 1 and args.pairs[0].isdigit():
        pairs = DEFAULT_PAIRS[:int(args.pairs[0])]
    else:
        pairs = [p if ':' in p else p + ':USDT' for p in args.pairs]

    sd = SupplyDemand(config)
    results, all_trades = {}, []
    for pair in pairs:
        try:
            df = load_cached(pair, '1h', args.bars, refresh=args.refresh)
        except Exception as e:
            print(f'{pair:18} data unavailable: {type(e).__name__}: {str(e)[:80]}')
            continue
        if len(df) < 300:
            print(f'{pair:18} only {len(df)} bars - skipped')
            continue
        try:
            d = prepare(df, config)
            htf = htf_frame(df, config.get('htf_timeframe', '4h'))
            funding = [] if args.no_funding else load_funding(
                pair, int(pd.Timestamp(d['timestamp'].iloc[0]).timestamp() * 1000),
                int(pd.Timestamp(d['timestamp'].iloc[-1]).timestamp() * 1000),
                refresh=args.refresh)
            if not args.no_funding and not funding:
                print(f'{pair:18} funding unavailable — pair excluded')
                continue
            t0 = time.time()
            trades, still_open = simulate_pair(sd, d, htf, config, args.fee,
                                               funding=funding)
        except Exception as e:
            print(f'{pair:18} replay failed: {type(e).__name__}: {str(e)[:100]}')
            continue
        m = metrics(trades)
        results[pair] = {'metrics': m, 'open': still_open,
                         'from': str(d['timestamp'].iloc[0].date()),
                         'to': str(d['timestamp'].iloc[-1].date()),
                         'trades': trades}
        if m:
            print(f"{pair:18} {m['n']:3d} trades win={m['win']:4.1f}% "
                  f"exp={m['exp']:+.3f}R tot={m['tot']:+7.1f}R pf={m['pf']:4.2f} "
                  f"dd={m['maxdd']:6.1f}R  ({time.time()-t0:.1f}s)")
            all_trades.extend(trades)
        else:
            print(f"{pair:18} no closed trades ({still_open} open)")

    m = metrics(all_trades)
    print('\n=== POOLED ===')
    if m:
        print(f"trades={m['n']} win={m['win']:.1f}% exp={m['exp']:+.3f}R "
              f"tot={m['tot']:+.1f}R pf={m['pf']:.2f} maxDD={m['maxdd']:.1f}R")
        t = pd.DataFrame(all_trades)
        t['y'] = pd.to_datetime(t['dt'], utc=True).dt.year
        for y, g in t.groupby('y'):
            print(f"  {y}: n={len(g):3d} win={(g.r > 0).mean()*100:5.1f}% "
                  f"tot={g.r.sum():+7.1f}R")
        if 'regime' in t:
            for reg, g in t.groupby('regime'):
                print(f"  regime {reg:5}: n={len(g):3d} win={(g.r > 0).mean()*100:5.1f}% "
                      f"exp={g.r.mean():+.3f}R tot={g.r.sum():+7.1f}R")
        print(f"  break-even exits (BE): {int(t['be'].sum()) if 'be' in t else 0}")
    else:
        print('no closed trades at all')

    if args.json:
        with open(args.json, 'w') as f:
            json.dump({'generated': datetime.now(timezone.utc).isoformat(),
                       'config': {'bars': args.bars, 'fee': args.fee,
                                  'funding': not args.no_funding,
                                  'pairs': pairs},
                       'results': results, 'pooled': m}, f, default=str)
        print(f"\nwritten: {args.json}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
