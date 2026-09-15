"""Strategy laboratory — historical data only, never places an order.

Answers two questions the live account cannot answer safely:

  1. Does widening the coin universe past the current 70 actually make money?
     Tested per liquidity tier, then again with tighter filters in case the
     thin tiers are salvageable rather than simply bad.

  2. Does a trend-following strategy complement mean reversion? MR refuses
     to trade when ADX > 30, which right now is nearly the whole market, so
     a second strategy would have to earn its keep in exactly those hours.

Candles are cached on disk, so the first `fetch` is slow and every variant
sweep afterwards is free.

Usage:
    ./venv/bin/python lab.py fetch [min_vol_musd]   # build cache (slow, once)
    ./venv/bin/python lab.py tiers
    ./venv/bin/python lab.py filters
    ./venv/bin/python lab.py trend
"""
import os
import pickle
import sys
import time

import ccxt
import pandas as pd
import yaml

from core.indicators import Indicators

CACHE = 'scratch/lab_cache'
FEE = 0.0005            # taker, per leg
SL_M = 1.5              # stop = 1.5 ATR, same as live
MAX_HOLD = 24 * 14      # 14 days of hourly candles
COOLDOWN = 3
DAYS = 120
TF = '1h'
HTF = '4h'
TRADFI = {'EQUITY', 'HK_EQUITY', 'KR_EQUITY', 'CN_EQUITY',
          'COMMODITY', 'INDEX', 'PREMARKET'}


# ----------------------------------------------------------------- universe

def crypto_universe(ex, min_vol_usd):
    """Real crypto perps only. Binance also lists tokenized equities and
    commodities as perpetuals; those keep stock-market hours and gap at the
    open, so they are excluded by underlyingType rather than by ticker name."""
    markets = ex.load_markets()
    perps = [m for m in markets.values()
             if m.get('swap') and m.get('linear') and m.get('quote') == 'USDT'
             and m.get('active') and m.get('info', {}).get('status') == 'TRADING'
             and m.get('info', {}).get('contractType') == 'PERPETUAL'
             and m.get('info', {}).get('underlyingType') not in TRADFI]

    tickers = ex.fetch_tickers([m['symbol'] for m in perps])
    out = []
    for m in perps:
        vol = (tickers.get(m['symbol']) or {}).get('quoteVolume') or 0
        if vol >= min_vol_usd:
            out.append({'symbol': f"{m['base']}/{m['quote']}", 'vol': float(vol)})
    out.sort(key=lambda r: -r['vol'])
    return out


# -------------------------------------------------------------------- cache

def _path(pair, tf, tag=''):
    d = os.path.join(CACHE, tag) if tag else CACHE
    return os.path.join(d, f"{pair.replace('/', '_')}_{tf}.pkl")


def fetch_raw(ex, pair, tf, days, offset_days=0):
    """Candles for the window [now-(offset+days), now-offset].

    offset_days shifts the whole window back in time, which is how the
    out-of-sample test gets a stretch of history the filters were never
    chosen on."""
    ms = ex.parse_timeframe(tf) * 1000
    until = ex.milliseconds() - offset_days * 86400_000
    since = until - days * 86400_000
    rows = []
    while True:
        batch = ex.fetch_ohlcv(pair, tf, since=since, limit=1500)
        if not batch:
            break
        rows += batch
        nxt = batch[-1][0] + ms
        if nxt <= since or nxt > until:
            break
        since = nxt
        time.sleep(ex.rateLimit / 1000)
    df = pd.DataFrame(rows, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
    df = df.drop_duplicates('timestamp').reset_index(drop=True)
    df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
    return df[df['timestamp'] < pd.to_datetime(until, unit='ms')].reset_index(drop=True)


def cached(pair, tf, tag=''):
    p = _path(pair, tf, tag)
    if not os.path.exists(p):
        return None
    with open(p, 'rb') as f:
        return pickle.load(f)


def do_fetch(min_vol_musd, offset_days=0, tag=''):
    d = os.path.join(CACHE, tag) if tag else CACHE
    os.makedirs(d, exist_ok=True)
    ex = ccxt.binance({'enableRateLimit': True, 'options': {'defaultType': 'future'}})
    uni = crypto_universe(ex, min_vol_musd * 1e6)
    print(f'crypto perps with 24h volume >= ${min_vol_musd:.0f}M : {len(uni)}', flush=True)
    if offset_days:
        print(f'window: {offset_days + DAYS} to {offset_days} days ago '
              f'(out of sample)', flush=True)

    with open(os.path.join(d, 'universe.pkl'), 'wb') as f:
        pickle.dump(uni, f)

    done = skipped = 0
    for n, r in enumerate(uni, 1):
        pair = r['symbol']
        if os.path.exists(_path(pair, TF, tag)) and os.path.exists(_path(pair, HTF, tag)):
            skipped += 1
            continue
        try:
            for tf, extra in ((TF, 0), (HTF, 20)):
                df = fetch_raw(ex, pair, tf, DAYS + extra, offset_days)
                with open(_path(pair, tf, tag), 'wb') as f:
                    pickle.dump(df, f)
            done += 1
            if n % 20 == 0:
                print(f'  [{n}/{len(uni)}] cached {done}, reused {skipped}', flush=True)
        except Exception as e:
            print(f'  {pair:18} skip: {str(e)[:60]}', flush=True)
    print(f'\ncache ready: {done} fetched, {skipped} already present', flush=True)


def load_universe(tag=''):
    d = os.path.join(CACHE, tag) if tag else CACHE
    with open(os.path.join(d, 'universe.pkl'), 'rb') as f:
        return pickle.load(f)


def prepared(pair, scfg, tag=''):
    """Indicator-loaded 1h frame, or None if there is not enough history."""
    df = cached(pair, TF, tag)
    if df is None or len(df) < 260:
        return None
    return Indicators.add_all_indicators(df, scfg)


def htf_map(pair, tag=''):
    """4h trend per hour. The tag MUST match the window being replayed. An
    untagged map used against the out-of-sample frame returns None for almost
    every lookup, and the caller reads that as "no signal" rather than as the
    mistake it is — the variant just quietly reports a handful of trades."""
    h = cached(pair, HTF, tag)
    if h is None or len(h) < 60:
        return None
    ema = h['close'].ewm(span=50, adjust=False).mean()
    tr = pd.Series('FLAT', index=h.index)
    tr[(h['close'] > ema) & (ema >= ema.shift(2))] = 'UP'
    tr[(h['close'] < ema) & (ema <= ema.shift(2))] = 'DOWN'
    # shift(1) so an hourly candle only ever sees a CLOSED 4h candle
    s = pd.Series(tr.values, index=h['timestamp']).shift(1)
    s = s[~s.index.duplicated(keep='last')].sort_index()
    return s.resample('1h').ffill().to_dict()


# ---------------------------------------------------------------- execution

def walk(df, i, side, atr, tp_dist, max_hold=MAX_HOLD):
    """Bracket exit from the close of candle i. Returns (fee-net R, candles held).
    No trailing — the live mean-reversion path uses a fixed bracket."""
    entry = float(df['close'].iloc[i])
    risk = atr * SL_M
    sl = entry - risk if side == 'LONG' else entry + risk
    tp = entry + tp_dist if side == 'LONG' else entry - tp_dist
    MAX_HOLD = max_hold
    for j in range(i + 1, min(i + 1 + MAX_HOLD, len(df))):
        hi, lo = float(df['high'].iloc[j]), float(df['low'].iloc[j])
        if side == 'LONG':
            if lo <= sl:
                exit_p = sl
                break
            if hi >= tp:
                exit_p = tp
                break
        else:
            if hi >= sl:
                exit_p = sl
                break
            if lo <= tp:
                exit_p = tp
                break
    else:
        j = min(i + MAX_HOLD, len(df) - 1)
        exit_p = float(df['close'].iloc[j])
    gross = (exit_p - entry) if side == 'LONG' else (entry - exit_p)
    return (gross - (entry + exit_p) * FEE) / risk, j - i


NEED = ('adx', 'atr', 'rsi', 'ema_long', 'ema_short', 'ema_trend')


def replay_mr(df, adx_max=30, rsi_os=28, rsi_ob=72, fee_mult=5, max_hold=MAX_HOLD):
    """Exactly the live mean-reversion rules, with the filters parameterised."""
    trades, cooldown = [], -1
    for i in range(210, len(df) - 1):
        if i <= cooldown:
            continue
        c, p = df.iloc[i], df.iloc[i - 1]
        if any(pd.isna(c.get(k)) for k in NEED):
            continue
        if c['adx'] > adx_max:
            continue
        if (c['atr'] * SL_M) < (c['close'] * 2 * FEE * fee_mult):
            continue
        side = None
        if p['rsi'] < rsi_os and c['rsi'] > p['rsi'] and c['close'] > c['open']:
            side = 'LONG'
        elif p['rsi'] > rsi_ob and c['rsi'] < p['rsi'] and c['close'] < c['open']:
            side = 'SHORT'
        if not side:
            continue
        tp_dist = min(max(abs(c['ema_long'] - c['close']), 1.2 * c['atr']), 3.0 * c['atr'])
        r, held = walk(df, i, side, c['atr'], tp_dist, max_hold=max_hold)
        trades.append((df['timestamp'].iloc[i], side, r))
        cooldown = i + held + (COOLDOWN if r < 0 else 0)
    return trades


def _walk_custom_stop(df, i, side, entry, sl, tp, max_hold=MAX_HOLD,
                      include_entry_bar=False, entry_fee=None, exit_fee=None):
    """Exit walk for a strategy that sets its own stop and target in price
    terms rather than as ATR multiples. Returns (fee-net R, candles held),
    where R is measured against this trade's own risk.

    entry_fee / exit_fee let the two legs be charged differently. That is not
    a discount — it is what this strategy actually pays: the entry is a
    RESTING LIMIT order, which is maker, while the stop and target are market
    exits, which are taker. Charging taker on both overstates the cost of
    every trade. Default to FEE on both when not given.

    include_entry_bar matters for limit fills. A resting order fills partway
    through a bar, and the REST of that same bar can run straight through the
    stop — which is likely when the stop is only half a zone away. Skipping
    the entry bar silently grants every such trade a free escape. With no
    intrabar data the honest assumption is the pessimistic one: if the entry
    bar's range reaches the stop, treat it as stopped.
    """
    risk = abs(entry - sl)
    if risk <= 0:
        return 0.0, 0
    ef = FEE if entry_fee is None else entry_fee
    xf = FEE if exit_fee is None else exit_fee

    if include_entry_bar:
        # Only the STOP is checked on the fill bar, never the target. Both
        # levels sit inside one bar's range with no way to know which came
        # first, and awarding the target would mean assuming price moved in
        # our favour after filling — when it may well have hit that level on
        # the way UP to the order, before we were even in.
        hi, lo = float(df['high'].iloc[i]), float(df['low'].iloc[i])
        if (side == 'LONG' and lo <= sl) or (side == 'SHORT' and hi >= sl):
            exit_p = sl
            gross = (exit_p - entry) if side == 'LONG' else (entry - exit_p)
            return (gross - entry * ef - exit_p * xf) / risk, 0

    for j in range(i + 1, min(i + 1 + max_hold, len(df))):
        hi, lo = float(df['high'].iloc[j]), float(df['low'].iloc[j])
        if side == 'LONG':
            if lo <= sl:
                exit_p = sl
                break
            if hi >= tp:
                exit_p = tp
                break
        else:
            if hi >= sl:
                exit_p = sl
                break
            if lo <= tp:
                exit_p = tp
                break
    else:
        j = min(i + max_hold, len(df) - 1)
        exit_p = float(df['close'].iloc[j])
    gross = (exit_p - entry) if side == 'LONG' else (entry - exit_p)
    return (gross - entry * ef - exit_p * xf) / risk, j - i


def replay_sd(df, swing_len=15, len_z=10, min_zone_distance=44,
              force_atr=1.0, max_atr=1.0, min_atr=1.0, tp_mult=2.0,
              fee_mult=5, max_hold=MAX_HOLD, require_fee_edge=True,
              entry_mode='realistic', stats=None):
    """The user's 'Supply Demand Pro' Pine indicator, as a tradeable rule.

    The script is 1816 lines but only one block places a trade; the VuManChu
    and LuxAlgo sections are drawings and alerts. The rule is:

      zones   a confirmed pivot high/low (swing_len each side) creates a
              Supply/Demand zone spanning that bar's high..low, then resized
              to atr20 * force/max/min (all 1.0 by default, so every zone ends
              up exactly one ATR20 tall), refused if a same-type zone was made
              within min_zone_distance bars, merged into an overlapping
              unbroken same-type zone, and marked broken once a close pushes
              through it.

      entry   SELL when the previous bar was the highest of the last len_z and
              this bar's high is lower — a local top — AND that top sits
              inside an unbroken Supply zone. BUY is the mirror in Demand.

      bracket entry at the previous close, stop at the previous bar's extreme,
              target tp_mult * ATR(14) away.

    Faithfulness notes: Pine evaluates bar by bar, so zones are built forward
    here rather than vectorised, and a pivot is only known swing_len bars after
    it happened — which is how the indicator behaves on a live chart too.
    """
    n = len(df)
    high = df['high'].to_numpy(dtype=float)
    low = df['low'].to_numpy(dtype=float)
    close = df['close'].to_numpy(dtype=float)
    atr14 = df['atr'].to_numpy(dtype=float)
    # atr20 drives zone geometry; the strategy's own ATR(14) drives the target
    tr = pd.concat([
        df['high'] - df['low'],
        (df['high'] - df['close'].shift()).abs(),
        (df['low'] - df['close'].shift()).abs()], axis=1).max(axis=1)
    atr20 = tr.ewm(alpha=1 / 20, adjust=False).mean().to_numpy(dtype=float)

    roll_hi = df['high'].rolling(len_z).max().to_numpy(dtype=float)
    roll_lo = df['low'].rolling(len_z).min().to_numpy(dtype=float)

    zones = []          # dicts: top, bottom, type, broken
    last_supply_bar = last_demand_bar = -10 ** 9
    trades, cooldown = [], -1

    for i in range(210, n - 1):
        a20 = atr20[i]
        if not (a20 > 0):
            continue

        # ---- zone creation: the pivot at i-swing_len is confirmed now ----
        p = i - swing_len
        if p - swing_len >= 0:
            wl, wr = p - swing_len, p + swing_len + 1
            is_ph = high[p] == high[wl:wr].max()
            is_pl = low[p] == low[wl:wr].min()
            for kind, is_piv in (('Supply', is_ph), ('Demand', is_pl)):
                if not is_piv:
                    continue
                last_bar = last_supply_bar if kind == 'Supply' else last_demand_bar
                if i - last_bar < min_zone_distance:
                    continue
                ztop, zbot = high[p], low[p]
                mid = (ztop + zbot) / 2.0
                h = ztop - zbot
                if h < a20 * force_atr:
                    h = a20 * force_atr
                    ztop, zbot = mid + h / 2, mid - h / 2
                if h > a20 * max_atr:
                    h = a20 * max_atr
                    ztop, zbot = mid + h / 2, mid - h / 2
                if h < a20 * min_atr:
                    continue
                merged = False
                for z in reversed(zones[-10:]):
                    if z['type'] == kind and not z['broken'] \
                            and ztop >= z['bottom'] and zbot <= z['top']:
                        z['top'] = max(ztop, z['top'])
                        z['bottom'] = min(zbot, z['bottom'])
                        merged = True
                        break
                if not merged:
                    zones.append({'top': ztop, 'bottom': zbot,
                                  'type': kind, 'broken': False})
                    if kind == 'Supply':
                        last_supply_bar = i
                    else:
                        last_demand_bar = i
                    if len(zones) > 40:
                        zones.pop(0)

        # ---- invalidation on this bar's close ----
        for z in zones:
            if z['broken']:
                continue
            if z['type'] == 'Supply' and close[i] > z['top']:
                z['broken'] = True
            elif z['type'] == 'Demand' and close[i] < z['bottom']:
                z['broken'] = True

        if i <= cooldown:
            continue

        # ---- entry ----
        h_now, h_prev = roll_hi[i], roll_hi[i - 1]
        l_now, l_prev = roll_lo[i], roll_lo[i - 1]
        if any(pd.isna(x) for x in (h_now, h_prev, l_now, l_prev)) \
                or pd.isna(atr14[i]):
            continue

        side = sl = None
        if high[i - 1] == h_prev and high[i] < h_now \
                and any(not z['broken'] and z['type'] == 'Supply'
                        and z['bottom'] <= h_now <= z['top'] for z in zones):
            side, sl = 'SHORT', high[i - 1]
        elif low[i - 1] == l_prev and low[i] > l_now \
                and any(not z['broken'] and z['type'] == 'Demand'
                        and z['bottom'] <= l_now <= z['top'] for z in zones):
            side, sl = 'LONG', low[i - 1]
        if side is None:
            continue

        # The Pine script annotates the chart with entryPrice = close[1], the
        # bar BEFORE the one that confirms the signal. On a chart that is a
        # label drawn in hindsight; a bot cannot trade it, because the signal
        # does not exist until bar i has closed. 'pine' reproduces the script's
        # own number so the difference can be measured; 'realistic' enters
        # where a live order would actually fill.
        entry = close[i - 1] if entry_mode == 'pine' else close[i]

        risk = abs(entry - sl)
        if risk <= 0:
            continue
        # The stop sits at the previous bar's extreme, which can be a hair from
        # the entry. Without this the "risk" denominator collapses and a trade
        # that fees alone would sink reports a huge R.
        if require_fee_edge and risk < (entry * 2 * FEE * fee_mult):
            continue

        tp = entry - tp_mult * atr14[i] if side == 'SHORT' \
            else entry + tp_mult * atr14[i]
        if stats is not None:
            stats['risk_pct'].append(risk / entry * 100)
            stats['rr'].append(abs(tp - entry) / risk)
        r, held = _walk_custom_stop(df, i, side, entry, sl, tp, max_hold=max_hold)
        trades.append((df['timestamp'].iloc[i], side, r))
        cooldown = i + held + (COOLDOWN if r < 0 else 0)

    return trades


def replay_sd_limit(df, swing_len=15, min_zone_distance=44,
                    force_atr=1.0, max_atr=1.0, min_atr=1.0,
                    tp_mult=2.0, stop_buf=0.0, entry_at='near',
                    zone_ttl=200, max_fills=1, fee_mult=5,
                    fill_margin=0.0, max_hold=MAX_HOLD, stats=None,
                    hmap=None, htf_mode=None, adx_max=None, adx_min=None,
                    min_zone_age=0, tp_atr20=False,
                    entry_fee=None, exit_fee=None):
    """Supply/Demand traded the way the zones are meant to be traded.

    The market-order version fails because the signal only exists after the
    confirming bar, by which point the good price is gone. A resting limit
    order does not have that problem: the zone is known in advance, the order
    sits at its edge, and price either comes back to it or the trade never
    happens. Nothing here looks forward — a zone is only armed on bars AFTER
    the pivot that created it was confirmed.

      entry   sell limit at a supply zone's lower edge / buy limit at a demand
              zone's upper edge ('near'), or at the zone midpoint ('mid').
      stop    the far side of the zone, plus stop_buf * ATR20 of room.
      target  tp_mult * ATR(14) from the fill.

    A zone stops accepting orders once price closes through it, after
    `max_fills` fills, or `zone_ttl` bars after it formed.

    Upgrade filters, all off by default so the base rule is unchanged:
      htf_mode      'with'    only buy demand in a 4h uptrend / sell supply in
                              a downtrend — trade the zone WITH the bigger tide
                    'against' the opposite: fade into the higher-timeframe trend
      adx_max/min   require a calm / a trending market
      min_zone_age  ignore a zone until it has survived this many bars; a level
                    price came straight back to may just be noise
      tp_atr20      size the target off ATR20 (the zone's own scale) instead of
                    ATR14, so target and zone are measured the same way
    """
    n = len(df)
    high = df['high'].to_numpy(dtype=float)
    low = df['low'].to_numpy(dtype=float)
    close = df['close'].to_numpy(dtype=float)
    atr14 = df['atr'].to_numpy(dtype=float)
    tr = pd.concat([
        df['high'] - df['low'],
        (df['high'] - df['close'].shift()).abs(),
        (df['low'] - df['close'].shift()).abs()], axis=1).max(axis=1)
    atr20 = tr.ewm(alpha=1 / 20, adjust=False).mean().to_numpy(dtype=float)

    zones = []
    last_supply_bar = last_demand_bar = -10 ** 9
    trades, cooldown = [], -1

    for i in range(210, n - 1):
        a20 = atr20[i]
        if not (a20 > 0):
            continue

        # ---- zone creation from the pivot confirmed on this bar ----
        p = i - swing_len
        if p - swing_len >= 0:
            wl, wr = p - swing_len, p + swing_len + 1
            for kind, is_piv in (('Supply', high[p] == high[wl:wr].max()),
                                 ('Demand', low[p] == low[wl:wr].min())):
                if not is_piv:
                    continue
                last_bar = last_supply_bar if kind == 'Supply' else last_demand_bar
                if i - last_bar < min_zone_distance:
                    continue
                ztop, zbot = high[p], low[p]
                mid = (ztop + zbot) / 2.0
                h = ztop - zbot
                if h < a20 * force_atr:
                    h = a20 * force_atr
                    ztop, zbot = mid + h / 2, mid - h / 2
                if h > a20 * max_atr:
                    h = a20 * max_atr
                    ztop, zbot = mid + h / 2, mid - h / 2
                if h < a20 * min_atr:
                    continue
                merged = False
                for z in reversed(zones[-10:]):
                    if z['type'] == kind and not z['broken'] \
                            and ztop >= z['bottom'] and zbot <= z['top']:
                        z['top'] = max(ztop, z['top'])
                        z['bottom'] = min(zbot, z['bottom'])
                        merged = True
                        break
                if not merged:
                    zones.append({'top': ztop, 'bottom': zbot, 'type': kind,
                                  'broken': False, 'born': i, 'fills': 0,
                                  'atr20': a20})
                    if kind == 'Supply':
                        last_supply_bar = i
                    else:
                        last_demand_bar = i
                    if len(zones) > 40:
                        zones.pop(0)

        # ---- invalidation ----
        for z in zones:
            if not z['broken']:
                if z['type'] == 'Supply' and close[i] > z['top']:
                    z['broken'] = True
                elif z['type'] == 'Demand' and close[i] < z['bottom']:
                    z['broken'] = True

        if i <= cooldown:
            continue

        # ---- resting limit orders ----
        # Zones created ON this bar are skipped: the order could only have been
        # placed once the pivot was confirmed, which is this bar's close.
        # ---- market-regime filters, evaluated once per bar ----
        if adx_max is not None or adx_min is not None:
            adx_now = df['adx'].iloc[i]
            if pd.isna(adx_now):
                continue
            if adx_max is not None and adx_now > adx_max:
                continue
            if adx_min is not None and adx_now < adx_min:
                continue
        trend = None
        if htf_mode is not None:
            if hmap is None:
                continue
            trend = hmap.get(df['timestamp'].iloc[i].floor('h'))
            if trend is None or pd.isna(trend) or trend == 'FLAT':
                continue

        for z in zones:
            if z['broken'] or z['born'] >= i or z['fills'] >= max_fills:
                continue
            if i - z['born'] > zone_ttl or i - z['born'] < min_zone_age:
                continue
            if htf_mode is not None:
                want_long = z['type'] == 'Demand'
                aligned = (trend == 'UP') == want_long
                if htf_mode == 'with' and not aligned:
                    continue
                if htf_mode == 'against' and aligned:
                    continue

            # fill_margin models a queue: touching the limit price is not the
            # same as being filled, because everyone else's order sits there
            # too. Requiring price to trade PAST the level by this much ATR
            # before counting a fill — while still filling at the limit — is
            # the pessimistic reading of a wick that just grazes the order.
            zmid = (z['top'] + z['bottom']) / 2.0
            margin = fill_margin * z['atr20']
            if z['type'] == 'Supply':
                limit = z['bottom'] if entry_at == 'near' else zmid
                if high[i] < limit + margin:     # order not reached
                    continue
                side, entry = 'SHORT', limit
                sl = z['top'] + stop_buf * z['atr20']
            else:
                limit = z['top'] if entry_at == 'near' else zmid
                if low[i] > limit - margin:
                    continue
                side, entry = 'LONG', limit
                sl = z['bottom'] - stop_buf * z['atr20']

            risk = abs(entry - sl)
            if risk <= 0 or risk < (entry * 2 * FEE * fee_mult):
                continue
            tp_base = z['atr20'] if tp_atr20 else atr14[i]
            if pd.isna(tp_base):
                continue
            tp = entry - tp_mult * tp_base if side == 'SHORT' \
                else entry + tp_mult * tp_base

            if stats is not None:
                stats['risk_pct'].append(risk / entry * 100)
                stats['rr'].append(abs(tp - entry) / risk)

            r, held = _walk_custom_stop(df, i, side, entry, sl, tp,
                                        max_hold=max_hold,
                                        include_entry_bar=True,
                                        entry_fee=entry_fee, exit_fee=exit_fee)
            trades.append((df['timestamp'].iloc[i], side, r))
            z['fills'] += 1
            cooldown = i + held + (COOLDOWN if r < 0 else 0)
            break        # one entry per bar

    return trades


def exp_sd_limit(scfg, live_pairs):
    print('\n=== SUPPLY & DEMAND — resting limit orders at the zone ===')
    print(f'    {len(live_pairs)} live pairs, {DAYS}-day windows, fee-net\n')
    print(f'  {"":<34} {"IN-SAMPLE":>25}   {"OUT-OF-SAMPLE":>25}')
    print(f'  {"":<34} {"trades":>7} {"win%":>6} {"avgR":>6}   '
          f'{"trades":>7} {"win%":>6} {"avgR":>6}')
    print('  ' + '-' * 86)

    variants = [
        ('near edge, stop at far edge', dict()),
        ('near edge, stop +0.5 ATR', dict(stop_buf=0.5)),
        ('mid zone, stop at far edge', dict(entry_at='mid')),
        ('mid zone, stop +0.5 ATR', dict(entry_at='mid', stop_buf=0.5)),
        ('near edge, TP 3.5 ATR', dict(tp_mult=3.5)),
        ('near edge, TP 1.0 ATR', dict(tp_mult=1.0)),
        ('near edge, up to 3 retests', dict(max_fills=3)),
        ('near edge, swing 20', dict(swing_len=20)),
        ('near edge, zone gap 20', dict(min_zone_distance=20)),
    ]
    diag = {}
    for label, kw in variants:
        cells = []
        for tag in ('', 'oos'):
            trades = []
            st = {'risk_pct': [], 'rr': []}
            for pair in live_pairs:
                df = prepared(pair, scfg, tag)
                if df is not None:
                    trades += replay_sd_limit(df, stats=st, **kw)
            n = len(trades)
            if n:
                rs = [t[2] for t in trades]
                w = sum(1 for r in rs if r > 0) / n * 100
                cells.append(f'{n:>7} {w:>5.1f}% {sum(rs) / n:>+6.3f}')
            else:
                cells.append(f'{0:>7} {"-":>6} {"-":>6}')
            if tag == '':
                diag[label] = st
        print(f'  {label:<34} {cells[0]}   {cells[1]}', flush=True)

    print('\n  --- risk geometry (in-sample) ---')
    print(f'  {"variant":<34} {"median stop":>12} {"median R:R":>12}')
    for label, st in diag.items():
        if st['risk_pct']:
            print(f'  {label:<34} {pd.Series(st["risk_pct"]).median():>11.2f}% '
                  f'{"1:" + format(pd.Series(st["rr"]).median(), ".1f"):>12}')

    print('\n  Fills are taken at the limit price, never better, and a zone is')
    print('  only armed on bars AFTER its pivot was confirmed — so nothing here')
    print('  depends on knowing the bar it is trading on.')


def exp_sd_timeframes(scfg, live_pairs):
    """Does the zone strategy work better on 15m or 5m than on 1h?

    Lower timeframes give far more zones and far more retests, but the fee is
    unchanged while the moves being captured shrink — the drag per trade rises
    in proportion. That trade-off is the whole question, so it is measured
    rather than argued.

    Fetches its own candles (60-day windows, top-30 pairs by volume) because
    5m over 120 days on 70 pairs is tens of thousands of requests for no extra
    statistical power — 60 days of 5m is already 17k bars per pair.
    """
    days = 60
    uni = [r['symbol'] for r in load_universe()]
    pairs = [p for p in uni if p in set(live_pairs)][:30]
    ex = ccxt.binance({'enableRateLimit': True, 'options': {'defaultType': 'future'}})

    # candles equal to a 7-day maximum hold at each timeframe
    tfs = [('5m', 12 * 24 * 7), ('15m', 4 * 24 * 7), ('1h', 24 * 7)]

    print('\n=== YOUR ZONE STRATEGY ON 5m / 15m / 1h ===')
    print(f'    {len(pairs)} pairs, {days}-day windows, fee-net')
    print(f'    honest settings: mid-zone limit, price must trade 0.10 ATR past')
    print(f'    the order, stop checked on the fill bar\n')
    print(f'  {"":<8} {"IN-SAMPLE":>27}   {"OUT-OF-SAMPLE":>27}')
    print(f'  {"":<8} {"trades":>7} {"win%":>6} {"avgR":>7}   '
          f'{"trades":>7} {"win%":>6} {"avgR":>7}')
    print('  ' + '-' * 70)

    geometry = {}
    for tf, hold in tfs:
        cells = []
        for offset, suffix in ((0, ''), (days, '_oos')):
            tag = f'sdtf_{tf}{suffix}'
            os.makedirs(os.path.join(CACHE, tag), exist_ok=True)
            trades = []
            st = {'risk_pct': [], 'rr': []}
            for pair in pairs:
                try:
                    df = cached(pair, tf, tag)
                    if df is None:
                        df = fetch_raw(ex, pair, tf, days, offset)
                        with open(_path(pair, tf, tag), 'wb') as f:
                            pickle.dump(df, f)
                    if len(df) < 400:
                        continue
                    df = Indicators.add_all_indicators(df, scfg)
                    trades += replay_sd_limit(
                        df, entry_at='mid', fill_margin=0.10,
                        max_hold=hold, stats=st)
                except Exception as e:
                    print(f'    {pair} {tf}: {str(e)[:50]}', flush=True)
                    continue
            n = len(trades)
            if n:
                rs = [t[2] for t in trades]
                w = sum(1 for r in rs if r > 0) / n * 100
                cells.append(f'{n:>7} {w:>5.1f}% {sum(rs) / n:>+7.3f}')
            else:
                cells.append(f'{0:>7} {"-":>6} {"-":>7}')
            if not suffix:
                geometry[tf] = st
        print(f'  {tf:<8} {cells[0]}   {cells[1]}', flush=True)

    print('\n  --- why (in-sample) ---')
    print(f'  {"tf":<8} {"median stop":>12} {"median R:R":>12} '
          f'{"fee as % of risk":>18}')
    for tf, st in geometry.items():
        if not st['risk_pct']:
            continue
        rp = pd.Series(st['risk_pct']).median()
        rr = pd.Series(st['rr']).median()
        # round-trip taker cost measured against the money actually at risk
        drag = (2 * FEE * 100) / rp * 100
        print(f'  {tf:<8} {rp:>11.2f}% {"1:" + format(rr, ".1f"):>12} '
              f'{drag:>17.1f}%')
    print('\n  The last column is the point: the stop shrinks with the')
    print('  timeframe but the fee does not, so each trade starts further')
    print('  behind. Both windows must still be positive to matter.')


def trend_map(pair, tag='', tf=HTF, span=50, mode='ema'):
    """Higher-timeframe direction per hour, as {hour -> 'UP'|'DOWN'|'FLAT'}.

    Several definitions, because "the trend" is not one thing:
      ema    price above/below an EMA that is itself rising/falling
      slope  the EMA's own direction only, ignoring where price sits
      cross  a fast EMA above/below a slow one
    Always shifted one bar so an hourly candle can only see a CLOSED
    higher-timeframe candle — without that the filter reads the future.
    """
    h = cached(pair, tf, tag)
    if h is None or len(h) < span + 10:
        return None
    c = h['close']
    ema = c.ewm(span=span, adjust=False).mean()
    tr = pd.Series('FLAT', index=h.index)
    if mode == 'ema':
        tr[(c > ema) & (ema >= ema.shift(2))] = 'UP'
        tr[(c < ema) & (ema <= ema.shift(2))] = 'DOWN'
    elif mode == 'slope':
        tr[ema > ema.shift(3)] = 'UP'
        tr[ema < ema.shift(3)] = 'DOWN'
    else:  # cross
        fast = c.ewm(span=max(2, span // 4), adjust=False).mean()
        tr[fast > ema] = 'UP'
        tr[fast < ema] = 'DOWN'
    s = pd.Series(tr.values, index=h['timestamp']).shift(1)
    s = s[~s.index.duplicated(keep='last')].sort_index()
    return s.resample('1h').ffill().to_dict()


def exp_sd_trend(scfg, live_pairs):
    """The user's read: these zones work when you trade WITH the trend.

    The first sweep hinted at it — a 4h trend filter moved the out-of-sample
    number from -0.101 to -0.039 while every other filter made it worse. Worth
    pushing on properly: several definitions of trend, several timeframes, and
    the honest fill assumption throughout.
    """
    base = dict(entry_at='mid', fill_margin=0.10)

    print('\n=== SUPPLY & DEMAND: trading WITH the higher-timeframe trend ===')
    print('    baseline mid-zone limit, price must trade 0.10 ATR past the order')
    print(f'    {len(live_pairs)} pairs, {DAYS}-day windows, fee-net\n')
    print(f'  {"":<34} {"IN-SAMPLE":>25}   {"OUT-OF-SAMPLE":>25}')
    print(f'  {"":<34} {"trades":>7} {"win%":>6} {"avgR":>6}   '
          f'{"trades":>7} {"win%":>6} {"avgR":>6}')
    print('  ' + '-' * 86)

    variants = [
        ('no trend filter (baseline)', None, {}),
        ('4h EMA50, with trend',      ('4h', 50, 'ema'),   dict(htf_mode='with')),
        ('4h EMA50, slope only',      ('4h', 50, 'slope'), dict(htf_mode='with')),
        ('4h EMA50, fast/slow cross', ('4h', 50, 'cross'), dict(htf_mode='with')),
        ('4h EMA100, with trend',     ('4h', 100, 'ema'),  dict(htf_mode='with')),
        ('4h EMA20, with trend',      ('4h', 20, 'ema'),   dict(htf_mode='with')),
        ('1h EMA200, with trend',     ('1h', 200, 'ema'),  dict(htf_mode='with')),
        ('1h EMA100, with trend',     ('1h', 100, 'ema'),  dict(htf_mode='with')),
        ('1h EMA50, with trend',      ('1h', 50, 'ema'),   dict(htf_mode='with')),
        ('4h EMA50 + stop 1.0 ATR',   ('4h', 50, 'ema'),
         dict(htf_mode='with', stop_buf=1.0)),
        ('4h EMA50 + TP 3.5 ATR',     ('4h', 50, 'ema'),
         dict(htf_mode='with', tp_mult=3.5)),
        ('4h EMA50 + near edge entry', ('4h', 50, 'ema'),
         dict(htf_mode='with', entry_at='near')),
        ('4h EMA50, AGAINST trend',   ('4h', 50, 'ema'),   dict(htf_mode='against')),
    ]

    for label, tspec, extra in variants:
        kw = dict(base, **extra)
        cells = []
        for tag in ('', 'oos'):
            trades = []
            for pair in live_pairs:
                df = prepared(pair, scfg, tag)
                if df is None:
                    continue
                hm = None
                if tspec:
                    hm = trend_map(pair, tag, tspec[0], tspec[1], tspec[2])
                    if hm is None:
                        continue
                trades += replay_sd_limit(df, hmap=hm, **kw)
            n = len(trades)
            if n:
                rs = [t[2] for t in trades]
                w = sum(1 for r in rs if r > 0) / n * 100
                cells.append(f'{n:>7} {w:>5.1f}% {sum(rs) / n:>+6.3f}')
            else:
                cells.append(f'{0:>7} {"-":>6} {"-":>6}')
        print(f'  {label:<34} {cells[0]}   {cells[1]}', flush=True)

    print('\n  "AGAINST trend" is the control: if the with-trend rows are real,')
    print('  that one should be clearly WORSE. If both improve, the filter is')
    print('  only cutting trade count, not selecting better trades.')


def exp_sd_trend_stress(scfg, live_pairs):
    """Try to break `4h trend + 1.0 ATR stop buffer`, the first S/D setting
    positive on both windows.

    Three ways it could be an artefact:
      cliff   only THAT stop width works — a fitted number rather than a
              mechanism. A real effect shows a gradient.
      fills   the profit lives in orders price only grazed.
      cost    it survives at 0.05% but not at anything realistic.
    """
    base = dict(entry_at='mid', htf_mode='with')

    def run(tag, **kw):
        global FEE
        fee = kw.pop('fee', None)
        keep = FEE
        if fee is not None:
            FEE = fee
        try:
            trades = []
            for pair in live_pairs:
                df = prepared(pair, scfg, tag)
                if df is None:
                    continue
                hm = trend_map(pair, tag, '4h', 50, 'ema')
                if hm is None:
                    continue
                trades += replay_sd_limit(df, hmap=hm, **dict(base, **kw))
        finally:
            FEE = keep
        if not trades:
            return None
        rs = [t[2] for t in trades]
        return len(rs), sum(1 for r in rs if r > 0) / len(rs) * 100, sum(rs) / len(rs)

    def row(label, **kw):
        cells = []
        for tag in ('', 'oos'):
            r = run(tag, **dict(kw))
            cells.append(f'{r[0]:>7} {r[1]:>5.1f}% {r[2]:>+7.3f}' if r
                         else f'{0:>7} {"-":>6} {"-":>7}')
        print(f'  {label:<18} {cells[0]}   {cells[1]}', flush=True)

    print('\n=== S&D trend + wide stop — stress test ===\n')
    hdr = f'  {"":<18} {"IN-SAMPLE":>22}   {"OUT-OF-SAMPLE":>22}'

    print('  --- 1. is the stop width a gradient, or a cliff at 1.0? ---')
    print(hdr)
    for buf in (0.0, 0.25, 0.5, 0.75, 1.0, 1.5, 2.0):
        row(f'stop +{buf:.2f} ATR', stop_buf=buf, fill_margin=0.10)

    print('\n  --- 2. does it need bare-touch fills? ---')
    print(hdr)
    for fm in (0.0, 0.10, 0.25, 0.50):
        row(f'fill +{fm:.2f} ATR', stop_buf=1.0, fill_margin=fm)

    print('\n  --- 3. how much cost does it absorb? (taker on BOTH legs) ---')
    print(hdr)
    for fee, lbl in ((0.0002, '0.02% maker'), (0.0005, '0.05% taker'),
                     (0.0010, '0.10%'), (0.0015, '0.15%')):
        row(lbl, stop_buf=1.0, fill_margin=0.10, fee=fee)

    print('\n  --- 4. the fee schedule this strategy ACTUALLY pays ---')
    print('      The entry is a resting LIMIT order, which is MAKER. Only the')
    print('      stop and target are market exits, and those are taker.')
    print('      Charging taker on both legs, as section 3 does, overstates')
    print('      the cost of every single trade.')
    print(hdr)
    for ef, xf, lbl in ((0.0002, 0.0005, 'maker in/taker out'),
                        (0.0000, 0.0005, 'zero in/taker out'),
                        (0.0002, 0.0004, 'VIP-1 tier'),
                        (0.0005, 0.0005, 'taker both (ctrl)')):
        for fm in (0.10, 0.25):
            row(f'{lbl} @{fm:.2f}', stop_buf=1.0, fill_margin=fm,
                entry_fee=ef, exit_fee=xf)


def exp_sd_upgrade(scfg, live_pairs):
    """Can anything rescue the zone strategy under honest fill assumptions?

    Baseline is mid-zone limit entry with fill_margin 0.10 ATR — the version
    that requires price to actually trade past the order rather than graze it.
    That reads about -0.10R, so a filter has to be worth more than that before
    it is interesting, and it has to earn it on BOTH windows."""
    base = dict(entry_at='mid', fill_margin=0.10)

    print('\n=== SUPPLY & DEMAND — hunting for a real upgrade ===')
    print(f'    baseline: mid-zone limit, price must trade 0.10 ATR past the order')
    print(f'    {len(live_pairs)} pairs, {DAYS}-day windows, fee-net\n')
    print(f'  {"":<34} {"IN-SAMPLE":>25}   {"OUT-OF-SAMPLE":>25}')
    print(f'  {"":<34} {"trades":>7} {"win%":>6} {"avgR":>6}   '
          f'{"trades":>7} {"win%":>6} {"avgR":>6}')
    print('  ' + '-' * 86)

    variants = [
        ('baseline', dict()),
        ('+ 4h trend, trade WITH it', dict(htf_mode='with')),
        ('+ 4h trend, fade INTO it', dict(htf_mode='against')),
        ('+ calm only (ADX < 25)', dict(adx_max=25)),
        ('+ trending only (ADX > 25)', dict(adx_min=25)),
        ('+ zone must age 24 bars', dict(min_zone_age=24)),
        ('+ zone must age 72 bars', dict(min_zone_age=72)),
        ('+ stop +0.5 ATR', dict(stop_buf=0.5)),
        ('+ stop +1.0 ATR', dict(stop_buf=1.0)),
        ('+ target on ATR20 scale', dict(tp_atr20=True)),
        ('+ TP 3.5 ATR', dict(tp_mult=3.5)),
        ('+ TP 5.0 ATR', dict(tp_mult=5.0)),
        ('WITH-trend + aged 24 + stop 0.5',
         dict(htf_mode='with', min_zone_age=24, stop_buf=0.5)),
        ('WITH-trend + TP 3.5', dict(htf_mode='with', tp_mult=3.5)),
    ]
    for label, extra in variants:
        kw = dict(base, **extra)
        cells = []
        for tag in ('', 'oos'):
            trades = []
            for pair in live_pairs:
                df = prepared(pair, scfg, tag)
                if df is None:
                    continue
                hm = htf_map(pair, tag) if kw.get('htf_mode') else None
                if kw.get('htf_mode') and hm is None:
                    continue
                trades += replay_sd_limit(df, hmap=hm, **kw)
            n = len(trades)
            if n:
                rs = [t[2] for t in trades]
                w = sum(1 for r in rs if r > 0) / n * 100
                cells.append(f'{n:>7} {w:>5.1f}% {sum(rs) / n:>+6.3f}')
            else:
                cells.append(f'{0:>7} {"-":>6} {"-":>6}')
        print(f'  {label:<34} {cells[0]}   {cells[1]}', flush=True)

    print('\n  A filter only counts if BOTH columns are positive on a trade')
    print('  count worth trading. Anything that only fixes one window is the')
    print('  ADX mistake again.')


def exp_sd_stress(scfg, live_pairs):
    """Try to break the two mid-zone variants that survived.

    Both remaining questions are about execution, not about the idea:
    whether a resting order really fills where the backtest says, and how much
    cost the edge can absorb before it is gone."""
    global FEE
    base = {'mid, stop far edge': dict(entry_at='mid'),
            'mid, stop +0.5 ATR': dict(entry_at='mid', stop_buf=0.5)}

    def run(kw, tag, fee):
        global FEE
        keep, FEE = FEE, fee
        try:
            trades = []
            for pair in live_pairs:
                df = prepared(pair, scfg, tag)
                if df is not None:
                    trades += replay_sd_limit(df, **kw)
        finally:
            FEE = keep
        if not trades:
            return None, 0
        rs = [t[2] for t in trades]
        return sum(rs) / len(rs), len(rs)

    print('\n=== SUPPLY & DEMAND — stress test on the survivors ===\n')

    print('  --- 1. does the order actually fill? (price must trade PAST it) ---')
    print(f'  {"variant":<22} {"fill margin":<14} {"in-sample":>18} '
          f'{"out-of-sample":>20}')
    for name, kw in base.items():
        for fm, lbl in ((0.0, 'touch (as run)'), (0.10, '+0.10 ATR'),
                        (0.25, '+0.25 ATR')):
            k = dict(kw, fill_margin=fm)
            ai, ni = run(k, '', 0.0005)
            ao, no = run(k, 'oos', 0.0005)
            si = f'{ai:+.3f} ({ni})' if ai is not None else '-'
            so = f'{ao:+.3f} ({no})' if ao is not None else '-'
            print(f'  {name:<22} {lbl:<14} {si:>18} {so:>20}', flush=True)

    print('\n  --- 2. how much cost kills it? ---')
    print(f'  {"variant":<22} {"per-leg fee":<14} {"in-sample":>18} '
          f'{"out-of-sample":>20}')
    for name, kw in base.items():
        for fee, lbl in ((0.0002, '0.02% maker'), (0.0005, '0.05% taker'),
                         (0.0010, '0.10%'), (0.0020, '0.20%')):
            ai, ni = run(kw, '', fee)
            ao, no = run(kw, 'oos', fee)
            si = f'{ai:+.3f}' if ai is not None else '-'
            so = f'{ao:+.3f}' if ao is not None else '-'
            print(f'  {name:<22} {lbl:<14} {si:>18} {so:>20}', flush=True)

    print('\n  The entry is a LIMIT order, so in practice it earns the maker')
    print('  fee — but the stop and target are market exits and pay taker.')


def exp_sd(scfg, live_pairs):
    print('\n=== SUPPLY & DEMAND PRO (the user\'s Pine strategy) ===')
    print(f'    {len(live_pairs)} live pairs, {DAYS}-day windows, fee-net\n')
    print(f'  {"":<30} {"IN-SAMPLE":>25}   {"OUT-OF-SAMPLE":>25}')
    print(f'  {"":<30} {"trades":>7} {"win%":>6} {"avgR":>6}   '
          f'{"trades":>7} {"win%":>6} {"avgR":>6}')
    print('  ' + '-' * 82)

    variants = [
        ('PINE entry (close[1]) — n/a live', dict(entry_mode='pine')),
        ('REALISTIC entry (close[0])', dict()),
        ('realistic, TP2 3.5 ATR', dict(tp_mult=3.5)),
        ('realistic, TP 1.0 ATR', dict(tp_mult=1.0)),
        ('realistic, swing 10', dict(swing_len=10)),
        ('realistic, swing 20', dict(swing_len=20)),
        ('realistic, zone gap 20', dict(min_zone_distance=20)),
        ('realistic, no fee-edge filter', dict(require_fee_edge=False)),
    ]
    diag = {}
    for label, kw in variants:
        cells = []
        for tag in ('', 'oos'):
            trades = []
            st = {'risk_pct': [], 'rr': []}
            for pair in live_pairs:
                df = prepared(pair, scfg, tag)
                if df is not None:
                    trades += replay_sd(df, stats=st, **kw)
            n = len(trades)
            if n:
                rs = [t[2] for t in trades]
                w = sum(1 for r in rs if r > 0) / n * 100
                cells.append(f'{n:>7} {w:>5.1f}% {sum(rs) / n:>+6.3f}')
            else:
                cells.append(f'{0:>7} {"-":>6} {"-":>6}')
            if tag == '':
                diag[label] = st
        print(f'  {label:<32} {cells[0]}   {cells[1]}', flush=True)

    print('\n  --- how big is the risk this R is measured against? ---')
    print(f'  {"variant":<32} {"median stop":>12} {"median R:R":>12}')
    for label, st in diag.items():
        if not st['risk_pct']:
            continue
        rp = pd.Series(st['risk_pct']).median()
        rr = pd.Series(st['rr']).median()
        print(f'  {label:<32} {rp:>11.2f}% {"1:" + format(rr, ".1f"):>12}')
    print('\n  A stop worth a fraction of a percent is why avgR looks large:')
    print('  R is a ratio, and a tiny denominator flatters it. What matters')
    print('  for a real account is whether that stop survives normal noise.')


def replay_trend(df, hmap, adx_min=25):
    """Trend pullback: in an established 4h trend, enter when price pokes back
    through EMA21 against the trend and the candle closes back in trend
    direction. Deliberately requires ADX >= adx_min — the regime where mean
    reversion refuses to trade."""
    trades, cooldown = [], -1
    for i in range(210, len(df) - 1):
        if i <= cooldown:
            continue
        c, p = df.iloc[i], df.iloc[i - 1]
        if any(pd.isna(c.get(k)) for k in NEED):
            continue
        if c['adx'] < adx_min:
            continue
        trend = hmap.get(df['timestamp'].iloc[i].floor('h'))
        if trend is None or pd.isna(trend) or trend == 'FLAT':
            continue
        if (c['atr'] * SL_M) < (c['close'] * 2 * FEE * 5):
            continue
        side = None
        if (trend == 'UP' and c['close'] > c['ema_trend']
                and p['low'] <= p['ema_long'] and c['close'] > c['ema_short']
                and c['close'] > c['open'] and 35 < c['rsi'] < 68):
            side = 'LONG'
        elif (trend == 'DOWN' and c['close'] < c['ema_trend']
              and p['high'] >= p['ema_long'] and c['close'] < c['ema_short']
              and c['close'] < c['open'] and 32 < c['rsi'] < 65):
            side = 'SHORT'
        if not side:
            continue
        r, held = walk(df, i, side, c['atr'], 3.0 * c['atr'])
        trades.append((df['timestamp'].iloc[i], side, r))
        cooldown = i + held + (COOLDOWN if r < 0 else 0)
    return trades


# -------------------------------------------------------------------- report

def summarise(label, trades, width=26):
    n = len(trades)
    if not n:
        print(f'{label:<{width}} {0:>7}       -       -        -        -')
        return 0.0
    rs = [t[2] for t in trades]
    wins = sum(1 for r in rs if r > 0)
    net = sum(rs)
    print(f'{label:<{width}} {n:>7} {wins / n * 100:>6.1f}% {net / n:>+7.3f} '
          f'{net:>+8.1f} {net / DAYS:>+8.2f}')
    return net


def header(width=26):
    print(f'{"":<{width}} {"trades":>7} {"win%":>7} {"avgR":>7} {"netR":>8} {"R/day":>8}')
    print('-' * (width + 40))


# --------------------------------------------------------------- experiments

def exp_tiers(scfg, live_pairs):
    uni = load_universe()
    tiers = [('>$500M', 500e6, 1e18), ('$100-500M', 100e6, 500e6),
             ('$50-100M', 50e6, 100e6), ('$20-50M', 20e6, 50e6),
             ('$5-20M', 5e6, 20e6)]

    print('\n=== EXPERIMENT 1: does a wider coin universe make money? ===')
    print(f'    {DAYS} days of {TF} candles, live mean-reversion rules, fee-net\n')
    header()

    live_trades, tier_rows = [], []
    for name, lo, hi in tiers:
        pairs = [r['symbol'] for r in uni if lo <= r['vol'] < hi]
        trades = []
        for pair in pairs:
            df = prepared(pair, scfg)
            if df is None:
                continue
            trades += replay_mr(df)
        net = summarise(f'  {name} ({len(pairs)} pairs)', trades)
        tier_rows.append((name, len(pairs), len(trades), net))

    for pair in live_pairs:
        df = prepared(pair, scfg)
        if df is not None:
            live_trades += replay_mr(df)
    print()
    summarise(f'  LIVE 70 (what we run)', live_trades)

    print('\n  read: a tier only earns a place if its avgR is clearly positive.')
    print('  Adding pairs that lose slowly still drains the account, because')
    print('  they consume the same margin and open-trade slots as the good ones.')
    return tier_rows


def exp_filters(scfg, live_pairs):
    """If the thin tiers lose, is it the coins or the filters? Re-test the
    widest universe under stricter entry rules before writing it off."""
    uni = load_universe()
    wide = [r['symbol'] for r in uni]
    frames = []
    for pair in wide:
        df = prepared(pair, scfg)
        if df is not None:
            frames.append((pair, df))

    print(f'\n=== EXPERIMENT 2: can tighter filters rescue the wide universe? ===')
    print(f'    {len(frames)} pairs, {DAYS} days, fee-net\n')
    header(width=34)

    variants = [
        ('live rules (ADX30 RSI28/72 fee5)', dict()),
        ('ADX ceiling 25',                   dict(adx_max=25)),
        ('ADX ceiling 20',                   dict(adx_max=20)),
        ('RSI 25/75 (more extreme)',         dict(rsi_os=25, rsi_ob=75)),
        ('RSI 22/78 (very extreme)',         dict(rsi_os=22, rsi_ob=78)),
        ('fee filter 8x (fatter ATR)',       dict(fee_mult=8)),
        ('fee filter 12x',                   dict(fee_mult=12)),
        ('ADX25 + RSI25/75',                 dict(adx_max=25, rsi_os=25, rsi_ob=75)),
        ('ADX25 + RSI25/75 + fee8',          dict(adx_max=25, rsi_os=25, rsi_ob=75, fee_mult=8)),
        ('ADX20 + RSI22/78 + fee8',          dict(adx_max=20, rsi_os=22, rsi_ob=78, fee_mult=8)),
    ]
    for label, kw in variants:
        trades = []
        for _, df in frames:
            trades += replay_mr(df, **kw)
        summarise(f'  {label}', trades, width=34)

    print('\n  A variant is only interesting if it is positive AND still takes')
    print('  enough trades to matter. Squeezing the filters until 12 trades')
    print('  remain proves nothing — that is curve-fitting, not an edge.')


def exp_trend(scfg, live_pairs):
    print(f'\n=== EXPERIMENT 3: does a trend strategy cover MR\'s idle hours? ===')
    print(f'    {len(live_pairs)} live pairs, {DAYS} days, fee-net\n')

    mr_all, tr_all = [], []
    for pair in live_pairs:
        df = prepared(pair, scfg)
        if df is None:
            continue
        hm = htf_map(pair)
        if hm is None:
            continue
        mr_all += replay_mr(df)
        tr_all += replay_trend(df, hm)

    header()
    summarise('  mean reversion (live)', mr_all)
    for adx_min in (20, 25, 30):
        trades = []
        for pair in live_pairs:
            df = prepared(pair, scfg)
            hm = htf_map(pair) if df is not None else None
            if df is None or hm is None:
                continue
            trades += replay_trend(df, hm, adx_min=adx_min)
        summarise(f'  trend pullback ADX>{adx_min}', trades)

    combined = mr_all + tr_all
    print()
    summarise('  BOTH combined', combined)

    # Do they actually trade at different times? If the trend strategy fires in
    # the same hours as MR it adds correlation, not coverage.
    mr_hours = {t[0].floor('D') for t in mr_all}
    tr_hours = {t[0].floor('D') for t in tr_all}
    both = mr_hours & tr_hours
    print(f'\n  days MR traded            : {len(mr_hours)}')
    print(f'  days trend traded         : {len(tr_hours)}')
    print(f'  days only trend traded    : {len(tr_hours - mr_hours)}  '
          f'<- the coverage MR cannot give you')
    print(f'  days both traded          : {len(both)}')


def exp_oos(scfg, live_pairs):
    """The honest test of the ADX finding.

    Experiment 2 picked ADX 20 after looking at ten variants on one window,
    which is exactly how a fluke gets mistaken for an edge. Here the same
    ceilings are run on an EARLIER, non-overlapping stretch of history. A real
    effect survives the move; a fitted one does not."""
    print('\n=== OUT-OF-SAMPLE: does the ADX ceiling finding hold up? ===')
    print(f'    in-sample  : last {DAYS} days')
    print(f'    out-sample : the {DAYS} days before that (never looked at)\n')

    for scope, pairs in (('LIVE 70 pairs', live_pairs),
                         ('WIDE universe', [r['symbol'] for r in load_universe()])):
        print(f'  --- {scope} ---')
        print(f'  {"":<20} {"IN-SAMPLE":>26}   {"OUT-OF-SAMPLE":>26}')
        print(f'  {"":<20} {"trades":>7} {"win%":>6} {"avgR":>6} '
              f'  {"trades":>7} {"win%":>6} {"avgR":>6}')
        print('  ' + '-' * 70)

        for label, adx_max in (('ADX 30 (live now)', 30), ('ADX 25', 25), ('ADX 20', 20)):
            cells = []
            for tag in ('', 'oos'):
                trades = []
                for pair in pairs:
                    df = prepared(pair, scfg, tag)
                    if df is not None:
                        trades += replay_mr(df, adx_max=adx_max)
                n = len(trades)
                if n:
                    rs = [t[2] for t in trades]
                    w = sum(1 for r in rs if r > 0) / n * 100
                    cells.append(f'{n:>7} {w:>5.1f}% {sum(rs) / n:>+6.3f}')
                else:
                    cells.append(f'{0:>7} {"-":>6} {"-":>6}')
            print(f'  {label:<20} {cells[0]}   {cells[1]}')
        print()

    print('  A ceiling only earns a deploy if BOTH columns are positive.')
    print('  Positive in-sample and negative out-of-sample means the number')
    print('  was fitted to the recent past, not to how the market behaves.')


def replay_breakout(df, lookback=48, adx_min=20, tp_atr=3.0, max_hold=MAX_HOLD):
    """Donchian breakout — the opposite bet to mean reversion.

    MR assumes an extreme snaps back. This assumes a range break keeps going.
    If the market is genuinely trending (which the last 120 days plainly were),
    this is the side of the trade that should have been paying."""
    hh = df['high'].rolling(lookback).max().shift(1)
    ll = df['low'].rolling(lookback).min().shift(1)
    trades, cooldown = [], -1
    for i in range(210, len(df) - 1):
        if i <= cooldown:
            continue
        c = df.iloc[i]
        if pd.isna(c.get('atr')) or pd.isna(c.get('adx')) or pd.isna(hh.iloc[i]):
            continue
        if c['adx'] < adx_min:
            continue
        if (c['atr'] * SL_M) < (c['close'] * 2 * FEE * 5):
            continue
        side = None
        if c['close'] > hh.iloc[i]:
            side = 'LONG'
        elif c['close'] < ll.iloc[i]:
            side = 'SHORT'
        if not side:
            continue
        r, held = walk(df, i, side, c['atr'], tp_atr * c['atr'], max_hold=max_hold)
        trades.append((df['timestamp'].iloc[i], side, r))
        cooldown = i + held + (COOLDOWN if r < 0 else 0)
    return trades


def exp_breakout(scfg, live_pairs):
    print('\n=== BREAKOUT: the opposite bet to mean reversion ===')
    print(f'    {len(live_pairs)} live pairs, {DAYS}-day windows, fee-net\n')
    print(f'  {"":<22} {"IN-SAMPLE":>25}   {"OUT-OF-SAMPLE":>25}')
    print(f'  {"":<22} {"trades":>7} {"win%":>6} {"avgR":>6}   '
          f'{"trades":>7} {"win%":>6} {"avgR":>6}')
    print('  ' + '-' * 74)

    for lb in (24, 48, 96):
        for adx_min in (0, 20):
            cells = []
            for tag in ('', 'oos'):
                trades = []
                for pair in live_pairs:
                    df = prepared(pair, scfg, tag)
                    if df is not None:
                        trades += replay_breakout(df, lookback=lb, adx_min=adx_min)
                n = len(trades)
                if n:
                    rs = [t[2] for t in trades]
                    w = sum(1 for r in rs if r > 0) / n * 100
                    cells.append(f'{n:>7} {w:>5.1f}% {sum(rs) / n:>+6.3f}')
                else:
                    cells.append(f'{0:>7} {"-":>6} {"-":>6}')
            label = f'{lb}h break, ADX>{adx_min}'
            print(f'  {label:<22} {cells[0]}   {cells[1]}', flush=True)


def exp_xmom(scfg, live_pairs):
    """Cross-sectional momentum — a portfolio bet, not a per-pair signal.

    Rank every coin by its recent return, go long the strongest basket and
    short the weakest, rebalance on a fixed clock. This is structurally
    different from everything tested so far: it never asks whether one coin is
    'extended', only how it ranks against the others, so it does not care that
    the whole market is trending."""
    print('\n=== CROSS-SECTIONAL MOMENTUM: long the strong, short the weak ===')
    print(f'    {len(live_pairs)} live pairs, {DAYS}-day windows, fee-net\n')
    print(f'  {"":<26} {"IN-SAMPLE":>22}   {"OUT-OF-SAMPLE":>22}')
    print(f'  {"":<26} {"rebals":>7} {"win%":>6} {"net%":>7}   '
          f'{"rebals":>7} {"win%":>6} {"net%":>7}')
    print('  ' + '-' * 76)

    panels = {}
    for tag in ('', 'oos'):
        cols = {}
        for pair in live_pairs:
            df = cached(pair, TF, tag)
            if df is None or len(df) < 300:
                continue
            cols[pair] = df.set_index('timestamp')['close']
        panels[tag] = pd.DataFrame(cols).sort_index().ffill()

    for lookback, hold, basket in ((24, 24, 5), (48, 24, 5), (72, 24, 5),
                                   (168, 24, 5), (168, 168, 5), (72, 24, 10)):
        cells = []
        for tag in ('', 'oos'):
            px = panels[tag]
            if px.empty or len(px) < lookback + hold + 2:
                cells.append(f'{0:>7} {"-":>6} {"-":>7}')
                continue
            past = px.pct_change(lookback)
            fwd = px.shift(-hold) / px - 1.0
            rets = []
            for t in range(lookback, len(px) - hold, hold):
                row = past.iloc[t].dropna()
                fut = fwd.iloc[t].dropna()
                common = row.index.intersection(fut.index)
                if len(common) < basket * 2 + 2:
                    continue
                row = row[common].sort_values()
                shorts, longs = row.index[:basket], row.index[-basket:]
                # equal weight both legs; fees charged on entry and exit of each
                leg = fut[longs].mean() - fut[shorts].mean()
                rets.append(leg / 2 - 2 * FEE * 2)
            n = len(rets)
            if n:
                wins = sum(1 for r in rets if r > 0) / n * 100
                cells.append(f'{n:>7} {wins:>5.1f}% {sum(rets) * 100:>+6.2f}%')
            else:
                cells.append(f'{0:>7} {"-":>6} {"-":>7}')
        label = f'{lookback}h rank, {hold}h hold, top{basket}'
        print(f'  {label:<26} {cells[0]}   {cells[1]}', flush=True)

    print('\n  net% is the total return on the strategy over the whole window,')
    print('  not per trade. Both columns positive is still the only bar.')


def exp_xmom_stress(scfg, live_pairs):
    """Try to break the momentum result before believing it.

    Three ways it could be fake:
      beta   — the long basket just rode a rising market, and there is no
               ranking skill at all. Shown by splitting the legs out and
               printing what simply holding everything would have paid.
      luck   — one explosive stretch carries the whole window. Shown by
               breaking each window into quarters.
      fees   — daily rebalancing of ten positions is expensive. Shown by
               re-charging at several cost levels."""
    lookback, hold, basket = 72, 24, 5

    panels = {}
    for tag in ('', 'oos'):
        cols = {}
        for pair in live_pairs:
            df = cached(pair, TF, tag)
            if df is None or len(df) < 300:
                continue
            cols[pair] = df.set_index('timestamp')['close']
        panels[tag] = pd.DataFrame(cols).sort_index().ffill()

    def legs(px, fee, lo=None, hi=None):
        """Returns (long leg, short leg, combined, market) summed over the slice."""
        past = px.pct_change(lookback)
        fwd = px.shift(-hold) / px - 1.0
        L, S, C, M = [], [], [], []
        for t in range(lookback, len(px) - hold, hold):
            if lo is not None and not (lo <= t < hi):
                continue
            row, fut = past.iloc[t].dropna(), fwd.iloc[t].dropna()
            common = row.index.intersection(fut.index)
            if len(common) < basket * 2 + 2:
                continue
            row = row[common].sort_values()
            sh, ln = row.index[:basket], row.index[-basket:]
            lr, sr = fut[ln].mean(), fut[sh].mean()
            L.append(lr - 2 * fee)
            S.append(-sr - 2 * fee)
            C.append((lr - sr) / 2 - 2 * fee * 2)
            M.append(fut[common].mean())
        return L, S, C, M

    print('\n=== STRESS TEST: is the momentum result real? ===')
    print(f'    {lookback}h rank / {hold}h hold / top{basket}, {len(live_pairs)} pairs\n')

    print('  --- 1. beta check: where does the return actually come from? ---')
    print(f'  {"":<16} {"long leg":>10} {"short leg":>11} {"combined":>10} '
          f'{"just hold all":>14}')
    for tag, name in (('', 'in-sample'), ('oos', 'out-of-sample')):
        L, S, C, M = legs(panels[tag], FEE)
        print(f'  {name:<16} {sum(L) * 100:>+9.1f}% {sum(S) * 100:>+10.1f}% '
              f'{sum(C) * 100:>+9.1f}% {sum(M) * 100:>+13.1f}%')
    print('  If "just hold all" explains the combined column, there is no skill —')
    print('  and the short leg should be NEGATIVE in a rising market if the')
    print('  ranking is doing nothing.')

    print('\n  --- 2. consistency: is it one lucky stretch? ---')
    for tag, name in (('', 'in-sample'), ('oos', 'out-of-sample')):
        px = panels[tag]
        span = len(px)
        print(f'  {name}:', end=' ')
        for q in range(4):
            lo, hi = span * q // 4, span * (q + 1) // 4
            _, _, C, _ = legs(px, FEE, lo, hi)
            print(f'Q{q + 1} {sum(C) * 100:>+6.1f}%', end='   ')
        print()

    print('\n  --- 3. cost sensitivity: how much fee kills it? ---')
    print(f'  {"per-leg fee":<16} {"in-sample":>12} {"out-of-sample":>15}')
    for fee, label in ((0.0002, '0.02% (maker)'), (0.0005, '0.05% (taker)'),
                       (0.0010, '0.10%'), (0.0020, '0.20% (slippage)')):
        _, _, Ci, _ = legs(panels[''], fee)
        _, _, Co, _ = legs(panels['oos'], fee)
        print(f'  {label:<16} {sum(Ci) * 100:>+11.1f}% {sum(Co) * 100:>+14.1f}%')


def exp_small(scfg, live_pairs):
    """What can actually be done with a ~$10 account?

    Two candidates, because both work at any size:
      A. run mean reversion on ONLY the most liquid coins — the >$500M tier
         was the one clearly positive tier in Experiment 1, but that was
         in-sample, so it is untested until it clears the OOS column too.
      B. shrink cross-sectional momentum to 1-3 positions. The full version
         needs ten simultaneous positions and several hundred dollars; a
         top-1 or top-2 basket fits a small account, if the effect survives
         being concentrated into so few names."""
    uni = load_universe()
    ranked = [r['symbol'] for r in uni if r['symbol'] in set(live_pairs)]

    print('\n=== WHAT WORKS ON A ~$10 ACCOUNT ===\n')
    print('  A. mean reversion, restricted to the most liquid pairs')
    print(f'  {"":<22} {"IN-SAMPLE":>25}   {"OUT-OF-SAMPLE":>25}')
    print(f'  {"":<22} {"trades":>7} {"win%":>6} {"avgR":>6}   '
          f'{"trades":>7} {"win%":>6} {"avgR":>6}')
    print('  ' + '-' * 74)
    for topn in (5, 10, 20, 40, len(ranked)):
        pairs = ranked[:topn]
        cells = []
        for tag in ('', 'oos'):
            trades = []
            for pair in pairs:
                df = prepared(pair, scfg, tag)
                if df is not None:
                    trades += replay_mr(df)
            n = len(trades)
            if n:
                rs = [t[2] for t in trades]
                w = sum(1 for r in rs if r > 0) / n * 100
                cells.append(f'{n:>7} {w:>5.1f}% {sum(rs) / n:>+6.3f}')
            else:
                cells.append(f'{0:>7} {"-":>6} {"-":>6}')
        label = f'top {topn} by volume'
        print(f'  {label:<22} {cells[0]}   {cells[1]}', flush=True)

    print('\n  B. cross-sectional momentum shrunk to a small account')
    print(f'  {"":<26} {"IN-SAMPLE":>22}   {"OUT-OF-SAMPLE":>22}')
    print(f'  {"":<26} {"rebals":>7} {"win%":>6} {"net%":>7}   '
          f'{"rebals":>7} {"win%":>6} {"net%":>7}')
    print('  ' + '-' * 76)

    panels = {}
    for tag in ('', 'oos'):
        cols = {}
        for pair in live_pairs:
            df = cached(pair, TF, tag)
            if df is None or len(df) < 300:
                continue
            cols[pair] = df.set_index('timestamp')['close']
        panels[tag] = pd.DataFrame(cols).sort_index().ffill()

    lookback, hold = 72, 24
    for basket, longonly in ((1, True), (2, True), (3, True),
                             (1, False), (2, False), (3, False)):
        cells = []
        for tag in ('', 'oos'):
            px = panels[tag]
            past = px.pct_change(lookback)
            fwd = px.shift(-hold) / px - 1.0
            rets = []
            for t in range(lookback, len(px) - hold, hold):
                row, fut = past.iloc[t].dropna(), fwd.iloc[t].dropna()
                common = row.index.intersection(fut.index)
                if len(common) < basket * 2 + 2:
                    continue
                row = row[common].sort_values()
                ln = row.index[-basket:]
                if longonly:
                    rets.append(fut[ln].mean() - 2 * FEE)
                else:
                    sh = row.index[:basket]
                    rets.append((fut[ln].mean() - fut[sh].mean()) / 2 - 4 * FEE)
            n = len(rets)
            if n:
                w = sum(1 for r in rets if r > 0) / n * 100
                cells.append(f'{n:>7} {w:>5.1f}% {sum(rets) * 100:>+6.2f}%')
            else:
                cells.append(f'{0:>7} {"-":>6} {"-":>7}')
        kind = 'long only' if longonly else 'long+short'
        label = f'top{basket} {kind}'
        print(f'  {label:<26} {cells[0]}   {cells[1]}', flush=True)

    print('\n  A top-1 long-only book is ONE position at a time — that is the')
    print('  only version of this a $10 account can actually hold.')


def exp_surv(scfg, live_pairs):
    """How much of the momentum result is survivorship?

    Two separate biases hide in "rank today's coins over past history":

      new listings — a coin listed mid-window has no early prices, and new
        perps often launch into a pump. Momentum buys exactly that. Testable:
        drop every pair whose data does not cover the whole window.

      delistings   — coins that died are absent from today's universe
        entirely, so the backtest never buys the ones that went to zero.
        NOT testable from current market data, because Binance does not
        serve candles for symbols it has removed. This is the reason a
        forward paper-trading run, not another backtest, is the real proof.

    Also re-runs on the widest cached universe, since a 70-name list picked
    on today's volume is itself a selection."""
    lookback, hold = 72, 24
    wide = [r['symbol'] for r in load_universe()]

    def run(pairs, tag, full_only, basket, longonly):
        cols = {}
        for pair in pairs:
            df = cached(pair, TF, tag)
            if df is None or len(df) < 300:
                continue
            cols[pair] = df.set_index('timestamp')['close']
        if not cols:
            return None, 0
        px = pd.DataFrame(cols).sort_index()
        if full_only:
            # keep only pairs already trading at the very start of the window
            first = px.iloc[0]
            px = px[[c for c in px.columns if pd.notna(first[c])]]
        n_pairs = px.shape[1]
        px = px.ffill()
        past = px.pct_change(lookback)
        fwd = px.shift(-hold) / px - 1.0
        rets = []
        for t in range(lookback, len(px) - hold, hold):
            row, fut = past.iloc[t].dropna(), fwd.iloc[t].dropna()
            common = row.index.intersection(fut.index)
            if len(common) < basket * 2 + 2:
                continue
            row = row[common].sort_values()
            ln = row.index[-basket:]
            if longonly:
                rets.append(fut[ln].mean() - 2 * FEE)
            else:
                sh = row.index[:basket]
                rets.append((fut[ln].mean() - fut[sh].mean()) / 2 - 4 * FEE)
        return (sum(rets) * 100 if rets else None), n_pairs

    print('\n=== SURVIVORSHIP: how much of the momentum edge is an artifact? ===\n')
    for basket, longonly in ((1, True), (2, True), (3, False)):
        kind = 'long only' if longonly else 'long+short'
        print(f'  --- top{basket} {kind} ---')
        print(f'  {"universe":<34} {"pairs":>6} {"in-sample":>11} '
              f'{"out-of-sample":>14}')
        for label, pairs, full_only in (
                ('live 70, as tested', live_pairs, False),
                ('live 70, listed the whole window', live_pairs, True),
                (f'wide {len(wide)}, as tested', wide, False),
                (f'wide {len(wide)}, listed the whole window', wide, True)):
            i_ret, npi = run(pairs, '', full_only, basket, longonly)
            o_ret, npo = run(pairs, 'oos', full_only, basket, longonly)
            fi = f'{i_ret:+10.1f}%' if i_ret is not None else f'{"-":>11}'
            fo = f'{o_ret:+13.1f}%' if o_ret is not None else f'{"-":>14}'
            print(f'  {label:<34} {npo:>6} {fi} {fo}', flush=True)
        print()

    print('  If the "listed the whole window" rows collapse, the edge was')
    print('  new-listing pumps. If they hold, new listings were not the story —')
    print('  but delisting bias is still untested and can only be settled by')
    print('  running the strategy forward on live data.')


def exp_mom_exits(scfg, live_pairs):
    """Should momentum take profit instead of riding the full 24 hours?

    The validated version holds to the clock and exits at the next rebalance
    whatever happened in between — so a leg that spikes +9% intraday and gives
    it all back books nothing. The obvious fix is a target, or a trailing stop,
    or a hard stop. Each of those is a DIFFERENT strategy from the one that was
    tested, so they get measured before anything is deployed.

    Walks the hourly candles inside each holding period, which the original
    close-to-close panel could not see.
    """
    lookback, hold, basket = 72, 24, 2
    start_equity = 100.0

    print('\n=== MOMENTUM: does an intraday exit beat holding the clock? ===')
    print(f'    {len(live_pairs)} pairs, {DAYS}-day windows, top{basket} '
          f'long-only, fee-net\n')
    print(f'  {"":<30} {"IN-SAMPLE":>22}   {"OUT-OF-SAMPLE":>22}')
    print(f'  {"":<30} {"legs":>6} {"win%":>6} {"final$":>8}   '
          f'{"legs":>6} {"win%":>6} {"final$":>8}')
    print('  ' + '-' * 78)

    frames = {}
    for tag in ('', 'oos'):
        d = {}
        for pair in live_pairs:
            df = cached(pair, TF, tag)
            if df is not None and len(df) >= 300:
                d[pair] = df.reset_index(drop=True)
        frames[tag] = d

    def run(tag, tp=None, sl=None, trail=None):
        """tp/sl/trail are fractions of the entry price. None disables."""
        d = frames[tag]
        if not d:
            return None
        # shared timeline
        px = pd.DataFrame({p: f.set_index('timestamp')['close']
                           for p, f in d.items()}).sort_index().ffill()
        highs = pd.DataFrame({p: f.set_index('timestamp')['high']
                              for p, f in d.items()}).reindex(px.index).ffill()
        lows = pd.DataFrame({p: f.set_index('timestamp')['low']
                             for p, f in d.items()}).reindex(px.index).ffill()
        past = px.pct_change(lookback)

        equity, legs, wins = start_equity, 0, 0
        for t in range(lookback, len(px) - hold, hold):
            row = past.iloc[t].dropna()
            if len(row) < basket * 2 + 2:
                continue
            picks = row.sort_values().index[-basket:]
            per_leg = equity / basket
            for pair in picks:
                entry = float(px[pair].iloc[t])
                if not (entry > 0):
                    continue
                tp_px = entry * (1 + tp) if tp else None
                sl_px = entry * (1 - sl) if sl else None
                peak, exit_px = entry, None
                for j in range(t + 1, min(t + 1 + hold, len(px))):
                    hi, lo = float(highs[pair].iloc[j]), float(lows[pair].iloc[j])
                    if pd.isna(hi) or pd.isna(lo):
                        continue
                    # stop is checked first: within one candle we cannot know
                    # the order, and the pessimistic read is the honest one
                    if sl_px and lo <= sl_px:
                        exit_px = sl_px
                        break
                    if tp_px and hi >= tp_px:
                        exit_px = tp_px
                        break
                    if trail:
                        peak = max(peak, hi)
                        give = peak * (1 - trail)
                        if give > entry and lo <= give:
                            exit_px = give
                            break
                if exit_px is None:
                    exit_px = float(px[pair].iloc[min(t + hold, len(px) - 1)])
                r = (exit_px - entry) / entry - 2 * FEE
                equity += per_leg * r
                legs += 1
                wins += 1 if r > 0 else 0
                if equity <= 0:
                    return (legs, wins, 0.0)
        return (legs, wins, equity)

    variants = [
        ('hold the clock (as deployed)', dict()),
        ('take profit at +5%', dict(tp=0.05)),
        ('take profit at +10%', dict(tp=0.10)),
        ('take profit at +15%', dict(tp=0.15)),
        ('stop loss at -5%', dict(sl=0.05)),
        ('stop loss at -10%', dict(sl=0.10)),
        ('trail 5% from the peak', dict(trail=0.05)),
        ('trail 10% from the peak', dict(trail=0.10)),
        ('TP +10% and SL -10%', dict(tp=0.10, sl=0.10)),
        ('TP +15% and SL -10%', dict(tp=0.15, sl=0.10)),
        ('trail 5% and SL -10%', dict(trail=0.05, sl=0.10)),
        ('take profit at +20%', dict(tp=0.20)),
        ('take profit at +25%', dict(tp=0.25)),
        ('take profit at +35%', dict(tp=0.35)),
        ('TP +25% and SL -15%', dict(tp=0.25, sl=0.15)),
    ]
    for label, kw in variants:
        cells = []
        for tag in ('', 'oos'):
            res = run(tag, **kw)
            if not res or not res[0]:
                cells.append(f'{0:>6} {"-":>6} {"-":>8}')
                continue
            legs, wins, eq = res
            cells.append(f'{legs:>6} {wins / legs * 100:>5.1f}% {eq:>8.2f}')
        print(f'  {label:<30} {cells[0]}   {cells[1]}', flush=True)

    print(f'\n  final$ starts from ${start_equity:.0f} and compounds. The clock')
    print('  version is the one already deployed — a change only earns a')
    print('  deploy if it beats that on BOTH windows, not just the recent one.')


def exp_xdist(scfg, live_pairs):
    """The numbers a person actually has to live with.

    Summed simple returns flatter a strategy: one +80% rebalance can carry a
    whole column while the equity curve underneath was unholdable. This
    compounds instead, and reports the worst drawdown, the biggest single
    period, and what the account would be worth — because a 45% win rate on
    one concentrated position is a rough ride, however good the total looks."""
    lookback, hold = 72, 24
    start_equity = 9.93

    for basket in (1, 2):
        print(f'\n=== top{basket} long-only — compounded, from ${start_equity:.2f} ===')
        for tag, name in (('', 'in-sample'), ('oos', 'out-of-sample')):
            cols = {}
            for pair in live_pairs:
                df = cached(pair, TF, tag)
                if df is None or len(df) < 300:
                    continue
                cols[pair] = df.set_index('timestamp')['close']
            px = pd.DataFrame(cols).sort_index().ffill()
            past = px.pct_change(lookback)
            fwd = px.shift(-hold) / px - 1.0

            rets = []
            for t in range(lookback, len(px) - hold, hold):
                row, fut = past.iloc[t].dropna(), fwd.iloc[t].dropna()
                common = row.index.intersection(fut.index)
                if len(common) < basket * 2 + 2:
                    continue
                ln = row[common].sort_values().index[-basket:]
                rets.append(fut[ln].mean() - 2 * FEE)
            if not rets:
                continue

            eq, peak, mdd = start_equity, start_equity, 0.0
            curve = []
            for r in rets:
                eq *= (1 + r)
                peak = max(peak, eq)
                mdd = max(mdd, (peak - eq) / peak)
                curve.append(eq)
            s = pd.Series(rets)
            top3 = s.nlargest(3).sum()
            print(f'  {name}:')
            print(f'    rebalances       : {len(rets)}   '
                  f'win rate {(s > 0).mean() * 100:.1f}%')
            print(f'    median rebalance : {s.median() * 100:+.2f}%   '
                  f'best {s.max() * 100:+.1f}%   worst {s.min() * 100:+.1f}%')
            print(f'    final equity     : ${eq:.2f}   '
                  f'(from ${start_equity:.2f})')
            print(f'    max drawdown     : -{mdd * 100:.1f}%')
            print(f'    top 3 periods    : {top3 * 100:+.1f}% of return — '
                  f'{"CONCENTRATED" if top3 > s.sum() * 0.6 else "spread out"}')


def exp_tf(scfg, live_pairs):
    """Is 1h simply the wrong timeframe for fading extremes?

    Every result so far has been on 1h. A faster chart gives more reversals to
    trade but a worse fee-to-move ratio; a slower one gives cleaner swings but
    far fewer of them. Both windows are shown, because a timeframe that only
    works on the recent one is the same trap the ADX ceiling fell into."""
    # candles equivalent to a 14-day maximum hold, per timeframe
    tfs = [('30m', 48 * 14), ('1h', 24 * 14), ('4h', 6 * 14)]
    ex = ccxt.binance({'enableRateLimit': True, 'options': {'defaultType': 'future'}})

    print('\n=== TIMEFRAME SWEEP: mean reversion on 30m / 1h / 4h ===')
    print(f'    {len(live_pairs)} live pairs, {DAYS}-day windows, fee-net\n')
    print(f'  {"":<10} {"IN-SAMPLE":>25}   {"OUT-OF-SAMPLE":>25}')
    print(f'  {"":<10} {"trades":>7} {"win%":>6} {"avgR":>6}   '
          f'{"trades":>7} {"win%":>6} {"avgR":>6}')
    print('  ' + '-' * 62)

    for tf, hold in tfs:
        cells = []
        for offset, suffix in ((0, ''), (DAYS, '_oos')):
            tag = f'tf_{tf}{suffix}'
            os.makedirs(os.path.join(CACHE, tag), exist_ok=True)
            trades = []
            for pair in live_pairs:
                try:
                    df = cached(pair, tf, tag)
                    if df is None:
                        df = fetch_raw(ex, pair, tf, DAYS, offset)
                        with open(_path(pair, tf, tag), 'wb') as f:
                            pickle.dump(df, f)
                    if len(df) < 260:
                        continue
                    df = Indicators.add_all_indicators(df, scfg)
                    trades += replay_mr(df, max_hold=hold)
                except Exception:
                    continue
            n = len(trades)
            if n:
                rs = [t[2] for t in trades]
                w = sum(1 for r in rs if r > 0) / n * 100
                cells.append(f'{n:>7} {w:>5.1f}% {sum(rs) / n:>+6.3f}')
            else:
                cells.append(f'{0:>7} {"-":>6} {"-":>6}')
        print(f'  {tf:<10} {cells[0]}   {cells[1]}', flush=True)

    print('\n  Same bar as before: both columns must be positive to be worth')
    print('  deploying. One good column is a coincidence, not an edge.')


def exp_report(scfg, live_pairs):
    """Regenerate the head-to-head the dashboard shows.

    One place produces the dashboard's numbers, and it produces them by
    actually re-running the strategies, so the page cannot drift into showing
    a result nobody can reproduce. Written to scratch/lab_results.json.
    """
    import json
    from datetime import datetime, timezone as _tz

    def measure(fn):
        out = {}
        for tag, key in (('', 'in_sample'), ('oos', 'out_of_sample')):
            trades = []
            for pair in live_pairs:
                df = prepared(pair, scfg, tag)
                if df is not None:
                    trades += fn(df)
            n = len(trades)
            if n:
                rs = [t[2] for t in trades]
                out[key] = {'trades': n,
                            'win': round(sum(1 for r in rs if r > 0) / n * 100, 1),
                            'avg_r': round(sum(rs) / n, 3),
                            'net_r': round(sum(rs), 1)}
            else:
                out[key] = {'trades': 0, 'win': None, 'avg_r': None, 'net_r': None}
        return out

    rows = []
    print('measuring mean reversion...', flush=True)
    rows.append({'name': 'Mean reversion — LIVE, real money',
                 'note': 'the rules trading on the real account today',
                 'status': 'live',
                 **measure(lambda df: replay_mr(df))})

    print('measuring supply & demand...', flush=True)
    rows.append({'name': 'Supply & Demand — as the Pine script computes it',
                 'note': 'entry at close[1], the bar BEFORE the signal exists. '
                         'A chart annotation, not a price a bot can fill.',
                 'status': 'not tradeable',
                 **measure(lambda df: replay_sd(df, entry_mode='pine'))})
    rows.append({'name': 'Supply & Demand — market entry on the signal',
                 'note': 'same rule, entered where a bot actually could',
                 'status': 'tested',
                 **measure(lambda df: replay_sd(df))})
    rows.append({'name': 'Supply & Demand — limit order at the zone',
                 'note': 'resting order at the zone midpoint, assuming a touch fills',
                 'status': 'tested',
                 **measure(lambda df: replay_sd_limit(df, entry_at='mid'))})
    rows.append({'name': 'Supply & Demand — limit order, realistic fills',
                 'note': 'price must trade 0.10 ATR past the order before it counts '
                         'as filled. This is the version now running on paper.',
                 'status': 'paper',
                 **measure(lambda df: replay_sd_limit(
                     df, entry_at='mid', stop_buf=0.5, fill_margin=0.10))})

    print('measuring cross-sectional momentum...', flush=True)
    mom = {}
    for tag, key in (('', 'in_sample'), ('oos', 'out_of_sample')):
        cols = {}
        for pair in live_pairs:
            df = cached(pair, TF, tag)
            if df is not None and len(df) >= 300:
                cols[pair] = df.set_index('timestamp')['close']
        px = pd.DataFrame(cols).sort_index().ffill()
        lookback, hold, basket = 72, 24, 2
        past, fwd = px.pct_change(lookback), px.shift(-hold) / px - 1.0
        rets = []
        for t in range(lookback, len(px) - hold, hold):
            row, fut = past.iloc[t].dropna(), fwd.iloc[t].dropna()
            common = row.index.intersection(fut.index)
            if len(common) < basket * 2 + 2:
                continue
            ln = row[common].sort_values().index[-basket:]
            rets.append(fut[ln].mean() - 2 * FEE)
        eq = peak = 100.0
        mdd = 0.0
        for r in rets:
            eq *= (1 + r)
            peak = max(peak, eq)
            mdd = max(mdd, (peak - eq) / peak)
        mom[key] = {
            'trades': len(rets),
            'win': round(sum(1 for r in rets if r > 0) / len(rets) * 100, 1)
            if rets else None,
            'avg_r': None, 'net_r': None,
            'equity_from_100': round(eq, 2), 'max_drawdown': round(mdd * 100, 1)}
    rows.append({'name': 'Cross-sectional momentum (top2) — PAPER',
                 'note': 'a portfolio strategy, so it is measured as compounded '
                         'equity from $100 rather than R per trade',
                 'status': 'paper', **mom})

    payload = {'generated': datetime.now(_tz.utc).isoformat(),
               'days_per_window': DAYS, 'pairs': len(live_pairs),
               'timeframe': TF, 'fee_per_leg_pct': FEE * 100, 'rows': rows}
    os.makedirs('scratch', exist_ok=True)
    with open('scratch/lab_results.json', 'w') as f:
        json.dump(payload, f, indent=2)
    print(f'\nwrote scratch/lab_results.json ({len(rows)} strategies)')
    for r in rows:
        i, o = r['in_sample'], r['out_of_sample']
        print(f"  {r['name'][:50]:<52} in {str(i.get('avg_r')):>7}   "
              f"out {str(o.get('avg_r')):>7}")


def _close_panel(live_pairs, tag):
    """One wide frame of closes, hour by hour, for every pair."""
    cols = {}
    for pair in live_pairs:
        df = cached(pair, TF, tag)
        if df is None or len(df) < 300:
            continue
        cols[pair] = df.set_index('timestamp')['close']
    return pd.DataFrame(cols).sort_index().ffill()


def _compound(period_returns, start=100.0):
    """Equity and peak-to-trough drawdown.

    Summed simple returns lie: a top1 basket once showed +393% summed while
    compounding it went $9.93 -> $9.43. Nothing here reports a return that
    has not been compounded, or one without its drawdown beside it.
    """
    eq = peak = start
    worst_dd = 0.0
    for r in period_returns:
        eq *= (1.0 + r)
        peak = max(peak, eq)
        if peak > 0:
            worst_dd = min(worst_dd, (eq - peak) / peak * 100.0)
    return eq, worst_dd


def _mom_periods(px, lookback, hold, basket, weight='equal', vol=None,
                 breadth=None, breadth_min=None, short_leg=False):
    """Returns of one momentum configuration, period by period.

    `weight='invvol'` sizes each leg by the inverse of its recent volatility,
    so one wild name cannot dominate a two-coin basket — the failure the live
    paper run showed on its second day, when a -42% leg halved the book.

    `breadth` is the share of the universe above its own trailing average.
    Gating on it is the one lever aimed at momentum's actual problem: it is
    long-only, so its -74% backtested drawdown comes from holding longs
    through a falling market.
    """
    past = px.pct_change(lookback)
    fwd = px.shift(-hold) / px - 1.0
    out = []
    fired = skipped = 0
    for t in range(lookback, len(px) - hold, hold):
        if breadth_min is not None and breadth is not None:
            b = breadth.iloc[t]
            if pd.isna(b) or b < breadth_min:
                skipped += 1
                out.append(0.0)      # in cash — a real period, not a gap
                continue
        row = past.iloc[t].dropna()
        fut = fwd.iloc[t].dropna()
        common = row.index.intersection(fut.index)
        if len(common) < basket * (2 if short_leg else 1) + 2:
            continue
        row = row[common].sort_values()
        longs = row.index[-basket:]

        if weight == 'invvol' and vol is not None:
            v = vol.iloc[t][longs].dropna()
            v = v[v > 0]
            if len(v) == len(longs):
                w = (1.0 / v) / (1.0 / v).sum()
                long_ret = float((fut[longs] * w).sum())
            else:
                long_ret = float(fut[longs].mean())
        else:
            long_ret = float(fut[longs].mean())

        if short_leg:
            shorts = row.index[:basket]
            ret = (long_ret - float(fut[shorts].mean())) / 2 - 2 * FEE * 2
        else:
            ret = long_ret - 2 * FEE
        out.append(ret)
        fired += 1
    return out, fired, skipped


def exp_mom_upgrade(scfg, live_pairs):
    """Can momentum be improved without changing what it is?

    Exits were already swept and rejected — holding the clock beat almost
    every take-profit, because the return lives in a few big runners and a
    target caps exactly those. So this sweeps what was NOT tested: how many
    names it holds, how far back it ranks, how long it holds, how the legs
    are weighted, and whether standing aside in a falling market helps.
    """
    print('\n=== MOMENTUM UPGRADES: basket, lookback, hold, weighting, regime ===')
    print(f'    {len(live_pairs)} pairs, {DAYS}-day windows, long-only as')
    print('    deployed, fee-net, compounded from $100\n')
    print(f'  {"":<34} {"IN-SAMPLE":>24}   {"OUT-OF-SAMPLE":>24}')
    print(f'  {"":<34} {"periods":>7} {"$100->":>8} {"maxDD":>7}   '
          f'{"periods":>7} {"$100->":>8} {"maxDD":>7}')
    print('  ' + '-' * 88)

    panels, vols, breadths = {}, {}, {}
    for tag in ('', 'oos'):
        px = _close_panel(live_pairs, tag)
        panels[tag] = px
        vols[tag] = px.pct_change().rolling(72).std()
        breadths[tag] = ((px > px.rolling(72).mean()).sum(axis=1) /
                         px.notna().sum(axis=1).replace(0, pd.NA))

    def row(label, **kw):
        cells, aside = [], []
        for tag in ('', 'oos'):
            px = panels[tag]
            if px.empty:
                cells.append(f'{0:>7} {"-":>8} {"-":>7}')
                aside.append(0)
                continue
            rets, fired, skipped = _mom_periods(
                px, vol=vols[tag], breadth=breadths[tag], **kw)
            aside.append(skipped)
            if not rets:
                cells.append(f'{0:>7} {"-":>8} {"-":>7}')
                continue
            eq, dd = _compound(rets)
            cells.append(f'{len(rets):>7} {eq:>8.2f} {dd:>6.1f}%')
        note = f'   in cash {aside[0]}/{aside[1]}' if any(aside) else ''
        print(f'  {label:<34} {cells[0]}   {cells[1]}{note}', flush=True)

    base = dict(lookback=72, hold=24)
    print('  -- basket size (top2 is live) --')
    for b in (1, 2, 3, 4, 5):
        row(f'top{b}', basket=b, **base)

    print('  -- ranking lookback, top2 --')
    for lb in (24, 48, 72, 96, 168):
        row(f'{lb}h rank', basket=2, lookback=lb, hold=24)

    print('  -- hold length, top2 / 72h rank --')
    for h in (12, 24, 48, 72):
        row(f'{h}h hold', basket=2, lookback=72, hold=h)

    print('  -- leg weighting --')
    row('equal weight (live)', basket=2, weight='equal', **base)
    row('inverse volatility', basket=2, weight='invvol', **base)
    row('top3, inverse volatility', basket=3, weight='invvol', **base)

    print('  -- stand aside when the market is falling --')
    for bm in (0.3, 0.4, 0.5, 0.6):
        row(f'only when breadth >= {bm:.0%}', basket=2, breadth_min=bm, **base)

    print('  -- long AND short (market neutral) --')
    row('top2 long / bottom2 short', basket=2, short_leg=True, **base)

    print('\n  A row only counts if BOTH windows end above $100 AND its')
    print('  drawdown is one a person could sit through. "in cash" is how many')
    print('  periods the regime filter sat out — if that is most of them, the')
    print('  filter is avoiding the market rather than timing it.')


def exp_mom_combo(scfg, live_pairs):
    """Combine the changes that won their own sweep — then try to break it.

    Picking the best row from each of three separate sweeps and stacking them
    is exactly how a curve fit is built, so the combination is not believed
    until it survives:
      * both windows, as always;
      * a doubled and quadrupled fee, since a shorter lookback trades more;
      * each half of the pair universe on its own, which catches a result
        that rests on a handful of coins;
      * each half of each window, which catches one lucky fortnight.
    """
    print('\n=== MOMENTUM: the combination, and four ways to break it ===')
    print(f'    {len(live_pairs)} pairs, {DAYS}-day windows, compounded from $100\n')

    half = len(live_pairs) // 2
    universes = {
        'all pairs': live_pairs,
        'first half': live_pairs[:half],
        'second half': live_pairs[half:],
    }

    configs = [
        ('live today: top2, 72h, equal', dict(basket=2, lookback=72, weight='equal')),
        ('+ inverse volatility', dict(basket=2, lookback=72, weight='invvol')),
        ('+ top4', dict(basket=4, lookback=72, weight='invvol')),
        ('+ 48h rank  (combination)', dict(basket=4, lookback=48, weight='invvol')),
        ('  same, top3', dict(basket=3, lookback=48, weight='invvol')),
        ('  same, equal weight', dict(basket=4, lookback=48, weight='equal')),
    ]

    def measure(cfg_kw, pairs, tag, fee_mult=1.0, part=None):
        global FEE
        old, FEE = FEE, FEE * fee_mult
        try:
            px = _close_panel(pairs, tag)
            if px.empty:
                return None
            if part == 'first':
                px = px.iloc[:len(px) // 2]
            elif part == 'second':
                px = px.iloc[len(px) // 2:]
            vol = px.pct_change().rolling(72).std()
            rets, _, _ = _mom_periods(px, hold=24, vol=vol, **cfg_kw)
            if not rets:
                return None
            return _compound(rets)
        finally:
            FEE = old

    print(f'  {"":<30} {"IN-SAMPLE":>17}   {"OUT-OF-SAMPLE":>17}')
    print(f'  {"":<30} {"$100->":>8} {"maxDD":>8}   {"$100->":>8} {"maxDD":>8}')
    print('  ' + '-' * 72)
    for label, kw in configs:
        cells = []
        for tag in ('', 'oos'):
            r = measure(kw, live_pairs, tag)
            cells.append(f'{r[0]:>8.2f} {r[1]:>7.1f}%' if r else f'{"-":>8} {"-":>8}')
        print(f'  {label:<30} {cells[0]}   {cells[1]}', flush=True)

    # NOT the 48h row: it won its own sweep and then got worse once stacked on
    # the other two changes, which is the whole reason this section exists.
    combo = dict(basket=4, lookback=72, weight='invvol')
    live = dict(basket=2, lookback=72, weight='equal')

    print('\n  -- the candidate under stress (out-of-sample column only) --')
    print('     candidate = top4, 72h rank, inverse volatility')
    print(f'  {"":<30} {"candidate":>14}   {"live today":>14}')
    print('  ' + '-' * 62)

    def stress(label, pairs=None, **kw):
        # Both sides must be measured on the SAME universe and slice or the
        # comparison is not a comparison. An earlier version popped `pairs`
        # before the second call, so every split row quietly measured the live
        # setting on the full universe and it always looked unaffected.
        use = pairs or live_pairs
        a = measure(combo, use, 'oos', **kw)
        b = measure(live, use, 'oos', **kw)
        fa = f'{a[0]:>8.2f} {a[1]:>5.0f}%' if a else f'{"-":>14}'
        fb = f'{b[0]:>8.2f} {b[1]:>5.0f}%' if b else f'{"-":>14}'
        flag = '  <-- worse' if (a and b and a[0] < b[0]) else ''
        print(f'  {label:<30} {fa}   {fb}{flag}', flush=True)

    stress('as measured')
    stress('fee x2', fee_mult=2.0)
    stress('fee x4', fee_mult=4.0)
    for name, pairs in universes.items():
        if name != 'all pairs':
            stress(f'{name} of the universe', pairs=pairs)
    stress('first half of the window', part='first')
    stress('second half of the window', part='second')

    print('\n  The combination has to beat the live setting in MOST of these,')
    print('  not just on the headline row. One stress it fails is a reason to')
    print('  look harder, not a reason to average it away.')


def _rank_map(px, pair, lookback=72, top_frac=0.3):
    """Where ONE pair stands in the cross-section, hour by hour.

    'UP' when it is among the strongest `top_frac` of the universe over the
    last `lookback` hours, 'DOWN' when among the weakest, 'FLAT' between.
    Deliberately shaped like `trend_map` so it drops into the zone replay's
    existing filter — the question being asked is whether momentum's ranking
    can pick WHICH zones are worth trading.
    """
    if pair not in px.columns:
        return None
    ranks = px.pct_change(lookback).rank(axis=1, pct=True)
    if pair not in ranks:
        return None
    s = ranks[pair]
    out = pd.Series('FLAT', index=s.index)
    out[s >= 1.0 - top_frac] = 'UP'
    out[s <= top_frac] = 'DOWN'
    # One bar of lag: an hourly bar may only act on a ranking that was already
    # complete when it opened.
    out = out.shift(1)
    out = out[~out.index.duplicated(keep='last')].sort_index()
    return out.to_dict()


def exp_sd_rank(scfg, live_pairs):
    """A fourth strategy: zones, but only on coins momentum already likes.

    The two surviving strategies fail in opposite ways. Supply/demand knows
    WHERE to enter but has no opinion on which coin is worth entering.
    Momentum knows WHICH coin but enters wherever the clock lands, with no
    stop at all. Pairing them is the one combination available that is not
    another parameter sweep: take a demand zone only in a coin ranked
    strongest in the cross-section, a supply zone only in one ranked weakest.

    The against-rank row is the control. If it is not clearly worse, the
    filter is only cutting trade count and the result means nothing.
    """
    print('\n=== 4th STRATEGY: supply/demand zones filtered by momentum rank ===')
    print('    mid-zone limit, 1.0 ATR stop, 0.10 ATR fill margin — the honest')
    print(f'    settings. {len(live_pairs)} pairs, {DAYS}-day windows, fee-net.\n')
    print(f'  {"":<38} {"IN-SAMPLE":>23}   {"OUT-OF-SAMPLE":>23}')
    print(f'  {"":<38} {"trades":>7} {"win%":>6} {"avgR":>7}   '
          f'{"trades":>7} {"win%":>6} {"avgR":>7}')
    print('  ' + '-' * 88)

    # The deployed configuration is what any upgrade has to beat. Entry is a
    # resting limit order (maker), only the exits are market.
    base = dict(entry_at='mid', fill_margin=0.10, stop_buf=1.0,
                entry_fee=0.0002, exit_fee=FEE)

    panels = {tag: _close_panel(live_pairs, tag) for tag in ('', 'oos')}

    variants = [
        ('deployed: 4h trend filter only', 'trend', dict(htf_mode='with')),
        ('rank 72h, top/bottom 30%', ('rank', 72, 0.30), dict(htf_mode='with')),
        ('rank 72h, top/bottom 20%', ('rank', 72, 0.20), dict(htf_mode='with')),
        ('rank 72h, top/bottom 10%', ('rank', 72, 0.10), dict(htf_mode='with')),
        ('rank 168h, top/bottom 30%', ('rank', 168, 0.30), dict(htf_mode='with')),
        ('rank 24h, top/bottom 30%', ('rank', 24, 0.30), dict(htf_mode='with')),
        ('rank 72h 30% + TP 3.5 ATR', ('rank', 72, 0.30),
         dict(htf_mode='with', tp_mult=3.5)),
        ('rank 72h 30%, AGAINST rank (control)', ('rank', 72, 0.30),
         dict(htf_mode='against')),
    ]

    for label, spec, extra in variants:
        kw = dict(base, **extra)
        cells = []
        for tag in ('', 'oos'):
            trades = []
            for pair in live_pairs:
                df = prepared(pair, scfg, tag)
                if df is None:
                    continue
                if spec == 'trend':
                    hm = trend_map(pair, tag, '4h', 50, 'ema')
                else:
                    hm = _rank_map(panels[tag], pair, spec[1], spec[2])
                if hm is None:
                    continue
                trades += replay_sd_limit(df, hmap=hm, **kw)
            n = len(trades)
            if n:
                rs = [t[2] for t in trades]
                w = sum(1 for r in rs if r > 0) / n * 100
                cells.append(f'{n:>7} {w:>5.1f}% {sum(rs) / n:>+7.3f}')
            else:
                cells.append(f'{0:>7} {"-":>6} {"-":>7}')
        print(f'  {label:<38} {cells[0]}   {cells[1]}', flush=True)

    print('\n  The control must be clearly worse for the filter to mean')
    print('  anything. And a row with very few trades has not been tested,')
    print('  however good its average looks.')


def main():
    global FEE
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'tiers'
    cfg = yaml.safe_load(open('config.yaml'))
    scfg = cfg['strategy']
    live_pairs = cfg['trading_pairs']

    # FEE=<per-leg fraction> overrides the taker cost. FEE=0 is the upper
    # bound on any possible execution improvement: if the strategy still
    # loses out-of-sample when trading is free, then fees are not what is
    # wrong with it and no amount of maker-order work will rescue it.
    fee_env = os.environ.get('FEE')
    if fee_env is not None:
        FEE = float(fee_env)
        print(f'\n*** fee override: {FEE * 100:.3f}% per leg '
              f'({FEE * 2 * 100:.3f}% round trip) ***')

    if cmd == 'fetch':
        do_fetch(float(sys.argv[2]) if len(sys.argv) > 2 else 5.0)
    elif cmd == 'fetchoos':
        do_fetch(float(sys.argv[2]) if len(sys.argv) > 2 else 5.0,
                 offset_days=DAYS, tag='oos')
    elif cmd == 'tiers':
        exp_tiers(scfg, live_pairs)
    elif cmd == 'filters':
        exp_filters(scfg, live_pairs)
    elif cmd == 'trend':
        exp_trend(scfg, live_pairs)
    elif cmd == 'oos':
        exp_oos(scfg, live_pairs)
    elif cmd == 'tf':
        exp_tf(scfg, live_pairs)
    elif cmd == 'breakout':
        exp_breakout(scfg, live_pairs)
    elif cmd == 'report':
        exp_report(scfg, live_pairs)
    elif cmd == 'sdtf':
        exp_sd_timeframes(scfg, live_pairs)
    elif cmd == 'sdtrendstress':
        exp_sd_trend_stress(scfg, live_pairs)
    elif cmd == 'sdtrend':
        exp_sd_trend(scfg, live_pairs)
    elif cmd == 'sdup':
        exp_sd_upgrade(scfg, live_pairs)
    elif cmd == 'sdstress':
        exp_sd_stress(scfg, live_pairs)
    elif cmd == 'sdlimit':
        exp_sd_limit(scfg, live_pairs)
    elif cmd == 'sd':
        exp_sd(scfg, live_pairs)
    elif cmd == 'momexit':
        exp_mom_exits(scfg, live_pairs)
    elif cmd == 'xdist':
        exp_xdist(scfg, live_pairs)
    elif cmd == 'surv':
        exp_surv(scfg, live_pairs)
    elif cmd == 'small':
        exp_small(scfg, live_pairs)
    elif cmd == 'xstress':
        exp_xmom_stress(scfg, live_pairs)
    elif cmd == 'xmom':
        exp_xmom(scfg, live_pairs)
    elif cmd == 'momup':
        exp_mom_upgrade(scfg, live_pairs)
    elif cmd == 'momcombo':
        exp_mom_combo(scfg, live_pairs)
    elif cmd == 'sdrank':
        exp_sd_rank(scfg, live_pairs)
    else:
        print(__doc__)


if __name__ == '__main__':
    main()

