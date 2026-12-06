"""Supply & Demand zones ΓÇö the user's own strategy, ported from their Pine
indicator "Supply Demand Pro" and run forward on live data.

What the Pine script actually trades (only one block in its 1816 lines places
a trade; the VuManChu and LuxAlgo sections are drawings): a confirmed
pivot(swing_len) high or low creates a zone spanning that bar's range, resized
to one ATR20, spaced at least `min_zone_distance` bars from the last zone of
the same type, merged into an overlapping unbroken zone, and killed once a
close pushes through it.

Two deliberate departures from the script, both because a bot cannot do what a
chart annotation does:

  entry price   The script marks entry at `close[1]` ΓÇö the bar BEFORE the one
                that confirms the signal. On a chart that label prints right at
                the turn and looks perfect; a bot only learns of the signal at
                the confirming bar's close and could never fill there. In the
                backtest that single bar of hindsight was the entire edge
                (+0.34R with it, -0.06R without). So this places a resting
                LIMIT order at the zone instead, which is both honest and how
                supply/demand is normally traded: the level is known ahead of
                time and price either returns to it or the trade never happens.

  entry bar     A limit order fills partway through a bar and the rest of that
                same bar can run through the stop. The fill bar is therefore
                checked for the stop, never for the target.

Honest status: across ~39 configurations over two 120-day windows this did not
come out positive once fills were required to trade past the order rather than
graze it (best was roughly flat with a wide stop). It runs here in PAPER so
forward data gets a vote on that, at no risk. Do not switch it to real money
on backtest evidence, because there isn't any.
"""
import logging
import pandas as pd

# The same provenance helper the S&D engine uses: the venue that fetched a
# pair's candles, stamped into the market entry by main.py.
from core.supply_demand import venue_of

logger = logging.getLogger(__name__)

TAKER_FEE = 0.0005


class SupplyDemandPro:
    def __init__(self, config):
        c = (config or {}).get('supply_demand_pro', {}) or {}
        # UT Bot settings
        self.a_buy = float(c.get('a_buy', 2.0))
        self.c_buy = int(c.get('c_buy', 1))
        self.a_sell = float(c.get('a_sell', 2.0))
        self.c_sell = int(c.get('c_sell', 1))
        # TP multipliers
        self.tpMultiplier1 = float(c.get('tpMultiplier1', 2.0))
        self.tpMultiplier2 = float(c.get('tpMultiplier2', 3.5))
        self.swing_len = int(c.get('swing_len', 15))
        self.min_zone_distance = int(c.get('min_zone_distance', 44))
        self.zone_atr = float(c.get('zone_height_atr', 1.0))
        self.entry_at = c.get('entry_at', 'mid')          # 'mid' | 'near'
        self.stop_buf_atr = float(c.get('stop_buffer_atr', 0.5))
        # Target, in ATR from the entry. 3.0 since 2026-10-18: on the live path,
        # with the 2% stop floor, every target from 2.5 to 4.0 ATR beat 2.0 in
        # both halves of a 30-pair replay after costs (2.0: +0.12R / +0.11R per
        # trade; 3.0: +0.22R / +0.21R). Set tp_atr_mult to go back.
        self.tp_mult = float(c.get('tp_atr_mult', 3.0))
        self.zone_ttl = int(c.get('zone_ttl_bars', 200))
        self.max_zones = int(c.get('max_zones', 40))
        self.paper_start_equity = float(c.get('paper_start_equity', 100.0))
        self.risk_percent = float(c.get('risk_percent', 2.0))
        self.max_fills = int(c.get('max_fills_per_zone', 1))
        self.cooldown_bars = int(c.get('cooldown_bars_after_exit', 3))
        risk_c = (config or {}).get('risk', {})
        self.max_sl_pct = float(risk_c.get('max_stop_loss_percent', 5.0)) / 100.0
        # No entry whose stop sits closer than this to its entry price. The
        # stop distance is the zone's own height plus the buffer, so this
        # keeps the strategy out of the narrowest zones, where the fee is a
        # large part of what is risked and ordinary noise reaches the stop.
        # Measured on the live path (30 pairs, 14 months, costs included):
        # +0.12R per trade in sample and +0.11R out of sample with it, against
        # -0.08R and -0.10R without; on the account's own real trades +0.10R
        # (28) against -1.2R (the 7 with a closer stop). 0 switches it off.
        self.min_sl_pct = float(c.get('min_stop_loss_percent', 2.0)) / 100.0
        # How long a paper entry order rests, in bars: the live engine's own
        # risk.max_resting_hours (24 hours when that is unset).
        self.resting_bars = self._order_bars(config)
        # Trade zones only in the direction of the higher timeframe: buy
        # demand in an uptrend, sell supply in a downtrend. Backtested over
        # both windows, with an against-trend control to prove the filter
        # SELECTS rather than merely trades less ΓÇö against-trend came out at
        # -0.173 out-of-sample against +0.068 for with-trend.
        self.trend_filter = bool(c.get('trend_filter', True))
        self.trend_ema = int(c.get('trend_ema', 50))
        # All per-user state is keyed by (user_id, ...). One SupplyDemand
        # instance is shared by the whole engine, so a bare `pair` key would
        # let the first user in the cycle consume the bar for everyone else.
        self._last_bar = {}      # (user_id, pair) -> ts of the last bar judged
        self._zone_fills = {}    # (user_id, pair, kind, born_ts) -> fill count
        self._cooldown = {}      # (user_id, pair) -> ts to stay out until
        # One trade per zone has to mean one trade per LEVEL. A zone's identity
        # is the time it was confirmed, and zones_for() rebuilds the book from
        # a sliding window: a merge that comes apart, or a spacing chain that
        # shifts, brings the same level back confirmed at another time - and
        # it was then traded again. So the prices actually traded are kept as
        # well, per account, pair, side and mode.
        self._pending_levels = {}   # zone_key -> (user_id, pair, side, is_paper, price, bar_ts)
        self._traded_levels = {}    # (user_id, pair, side, is_paper) -> [(price, ts), ...]

    # ------------------------------------------------------------ zones

    def zones_for(self, df):
        """Rebuild the zone book from the candles in `df`.

        Deliberately stateless: the engine hands us the same 250-bar window
        every cycle, so recomputing is cheap and cannot drift out of step with
        the data the way a long-lived cache would.
        """
        n = len(df)
        if n < self.swing_len * 2 + 30:
            return []
        high = df['high'].to_numpy(dtype=float)
        low = df['low'].to_numpy(dtype=float)
        close = df['close'].to_numpy(dtype=float)

        prev_close = df['close'].shift()
        tr = (df['high'] - df['low']).combine(
            (df['high'] - prev_close).abs(), max).combine(
            (df['low'] - prev_close).abs(), max)
        atr20 = tr.ewm(alpha=1 / 20, adjust=False).mean().to_numpy(dtype=float)

        zones = []
        last_bar = {'Supply': -10 ** 9, 'Demand': -10 ** 9}
        sl = self.swing_len

        for i in range(sl * 2, n):
            a20 = atr20[i]
            if not (a20 > 0):
                continue
            p = i - sl
            if p - sl >= 0:
                wl, wr = p - sl, p + sl + 1
                for kind, is_piv in (('Supply', high[p] == high[wl:wr].max()),
                                     ('Demand', low[p] == low[wl:wr].min())):
                    if not is_piv or (p - last_bar[kind]) < self.min_zone_distance:
                        continue
                    mid = (high[p] + low[p]) / 2.0
                    h = a20 * self.zone_atr
                    ztop, zbot = mid + h / 2, mid - h / 2
                    merged = False
                    for z in reversed([z for z in zones if not z['broken']]):
                        if z['type'] == kind and not z['broken'] \
                                and ztop >= z['bottom'] and zbot <= z['top']:
                            z['top'] = max(ztop, z['top'])
                            z['bottom'] = min(zbot, z['bottom'])
                            merged = True
                            break
                    if not merged:
                        # born_ts is a STABLE identity for the zone: the index
                        # shifts every cycle as the window slides, the bar's
                        # timestamp does not, so per-zone fill counts survive.
                        zones.append({'top': ztop, 'bottom': zbot, 'type': kind,
                                      'broken': False, 'born': i, 'atr20': a20,
                                      'born_ts': df['timestamp'].iloc[i]})
                        last_bar[kind] = p
                        if len([z for z in zones if not z['broken']]) > self.max_zones:
                            # Prune the oldest active zone to make room
                            for old_z in zones:
                                if not old_z['broken']:
                                    old_z['broken'] = True
                                    break

            for z in zones:
                if z['broken']:
                    continue
                if z['type'] == 'Supply' and close[i] > z['top']:
                    z['broken'] = True
                elif z['type'] == 'Demand' and close[i] < z['bottom']:
                    z['broken'] = True

        return [z for z in zones
                if not z['broken'] and (n - 1) - z['born'] <= self.zone_ttl]

    # ------------------------------------------------------- trend

    def htf_trend(self, htf_df):
        """'UP' / 'DOWN' / 'FLAT' from the higher-timeframe frame the engine
        already fetches. Reads the LAST CLOSED bar only ΓÇö the engine drops the
        bar in progress, so this cannot see into the current candle.
        """
        if htf_df is None or len(htf_df) < self.trend_ema + 5:
            return None
        try:
            c = htf_df['close']
            ema = c.ewm(span=self.trend_ema, adjust=False).mean()
            price, e_now, e_prev = float(c.iloc[-1]), float(ema.iloc[-1]), float(ema.iloc[-3])
        except (KeyError, IndexError, ValueError):
            return None
        if price > e_now and e_now >= e_prev:
            return 'UP'
        if price < e_now and e_now <= e_prev:
            return 'DOWN'
        return 'FLAT'

    # ------------------------------------------------------- entry check

    def check_entry(self, user_id, pair, df, htf_df=None, is_paper=False):
        """Would a resting order at one of this pair's zones have filled on the
        last CLOSED bar? Returns a trade dict or None.

        Uses the last closed bar only ΓÇö the engine's dataframe already drops
        the bar in progress, so nothing here sees an unfinished candle.
        """
        zones = None if is_paper else self.zones_for(df)
        if not is_paper and not zones:
            return None

        i = len(df) - 1
        bar_ts = df['timestamp'].iloc[i]
        key = (user_id, pair)
        if self._last_bar.get(key) == bar_ts:
            return None                      # already judged this bar
        self._last_bar[key] = bar_ts

        # A pair that has just exited stays out for a few bars. Without this the
        # bar that stopped a trade out re-arms the very same zone: the high that
        # reached the stop (beyond the zone) necessarily also reached the limit
        # inside it, so the book would re-enter at the same level on the same
        # bar, over and over.
        until = self._cooldown.get(key)
        if until is not None and bar_ts <= until:
            return None

        # Live: the signal of the bar that just closed; the engine rests a
        # limit order at its level. Paper has no resting orders - it fills
        # what it is handed, at once - so it is handed the order the live
        # path would have had filled on this bar, and nothing else.
        if is_paper:
            sig = self._paper_entry(user_id, pair, df, htf_df, until)
        else:
            sig = self._live_setup(user_id, pair, df, htf_df, is_paper, zones)
        if sig is not None:
            # What record_fill() will remember if this signal becomes a trade.
            self._pending_levels[sig['zone_key']] = (user_id, pair, sig['side'], bool(is_paper),
                                                     float(sig.get('limit_price', sig['entry_price'])), bar_ts)
        return sig

    def _live_setup(self, user_id, pair, df, htf_df, is_paper, zones, quiet=False):
        """The signal formed on the LAST bar of `df`, from `zones` (the book
        at that bar's close) - the live rule, exactly. No memory of the bar
        or of a cooldown is read or written here, so the paper replay can ask
        about an earlier bar and get the answer live had when that bar was
        the newest one. `quiet` only keeps a replay out of the log."""
        i = len(df) - 1

        hi = float(df['high'].iloc[i])
        lo = float(df['low'].iloc[i])
        atr = float(df['atr'].iloc[i])
        if not (atr > 0):
            return None

        trend = None
        if self.trend_filter:
            trend = self.htf_trend(htf_df)
            # No usable trend read means no trade. Falling back to "trade
            # anything" would quietly run the configuration that tested
            # NEGATIVE whenever the higher-timeframe data was thin.
            if trend not in ('UP', 'DOWN'):
                return None

        for z in zones:
            if z['born'] >= i:               # armed only after it was confirmed
                continue
            if trend is not None:
                # demand is a long, supply is a short
                if (z['type'] == 'Demand') != (trend == 'UP'):
                    continue
            # One trade per zone, as in the backtest this was validated against.
            zkey_raw = f"{user_id}_{pair}_SD_{z['type']}_{z['born_ts']}"
            zkey = zkey_raw + ('_PAPER' if is_paper else '_LIVE')
            if self._zone_fills.get(zkey, 0) >= self.max_fills:
                if not quiet:
                    import logging
                    logging.getLogger('SD').info(f"[user {user_id}][{pair}] zone {zkey} at max fills, skipping")
                continue
            # ...nor a level already traded under another identity.
            if self._level_fills(user_id, pair, z, is_paper, df, i) >= self.max_fills:
                if not quiet:
                    import logging
                    logging.getLogger('SD').info(f"[user {user_id}][{pair}] zone {zkey}: its level was already traded, skipping")
                continue
            zmid = (z['top'] + z['bottom']) / 2.0
            is_buy_signal = df['buy_signal'].iloc[-1] if 'buy_signal' in df.columns else True
            is_sell_signal = df['sell_signal'].iloc[-1] if 'sell_signal' in df.columns else True

            if z['type'] == 'Supply':
                if not is_sell_signal:
                    continue
                limit = zmid if self.entry_at == 'mid' else z['bottom']
                if hi < limit:
                    continue
                side = 'SHORT'
                stop = z['top'] + self.stop_buf_atr * z['atr20']
                target = limit - self.tp_mult * atr
            else:
                limit = zmid if self.entry_at == 'mid' else z['top']
                if lo > limit:
                    continue
                side = 'LONG'
                stop = z['bottom'] - self.stop_buf_atr * z['atr20']
                target = limit + self.tp_mult * atr

            risk = abs(limit - stop)
            if risk <= 0 or risk < limit * 2 * TAKER_FEE * 5:
                continue

            if risk / limit > self.max_sl_pct:
                continue

            # Nor one whose stop is too close to matter (see __init__).
            if risk / limit < self.min_sl_pct:
                continue

            # The fill happens mid-bar, so the remainder of this same bar can
            # take out the stop. Check it here ΓÇö but never the target, because
            # both levels sit inside one bar's range and price may have reached
            # the target on its way TO the order, before we were in.
            stopped = (side == 'SHORT' and hi >= stop) or \
                      (side == 'LONG' and lo <= stop)

            return {'pair': pair, 'side': side, 'entry_price': limit,
                    'stop_loss': stop, 'take_profit': target,
                    'entry_atr': atr, 'stopped_on_entry_bar': stopped,
                    'zone_key': zkey, 'reward': abs(target - limit),
                    'risk': risk,
                    'zone': f"{z['type']} {z['bottom']:.6g}-{z['top']:.6g}",
                    # V3.1 standardised metadata
                    'signal_score': None,           # V1 has no scoring engine
                    'entry_reason': (f"S&D {z['type']} zone "
                                     f"{z['bottom']:.6g}-{z['top']:.6g}, "
                                     f"HTF trend {trend or 'N/A'}"),
                    'market_regime': trend,          # UP / DOWN from htf_trend()
                    }
        return None

    @staticmethod
    def _order_bars(config):
        """risk.max_resting_hours, in bars of the engine's timeframe."""
        config = config or {}
        tf_s = {'1m': 60, '5m': 300, '15m': 900, '30m': 1800,
                '1h': 3600, '4h': 14400, '1d': 86400}.get(str(config.get('timeframe', '1h')), 3600)
        try:
            hours = float((config.get('risk') or {}).get('max_resting_hours') or 0)
        except (TypeError, ValueError):
            hours = 0.0
        if not (0 < hours < float('inf')):
            hours = 24.0
        return max(1, int(hours * 3600 // tf_s))

    def _zone_books(self, df, first):
        """{bar: zones_for(df up to and including that bar)} for every bar from
        `first` on, in ONE pass over the frame.

        zones_for() walks the frame bar by bar and nothing it does at a bar
        reads a later one, so the book it would return for a shorter frame is
        the state of the same walk at that frame's last bar. These are the
        statements of zones_for(), with the book copied out after each bar
        (copied: a later merge widens a zone in place). A test holds the two
        equal on every bar; calling zones_for() once per bar instead costs
        twenty-five times as much, on every pair, every hour.
        """
        n = len(df)
        if n < self.swing_len * 2 + 30:
            return {}
        high = df['high'].to_numpy(dtype=float)
        low = df['low'].to_numpy(dtype=float)
        close = df['close'].to_numpy(dtype=float)

        prev_close = df['close'].shift()
        tr = (df['high'] - df['low']).combine(
            (df['high'] - prev_close).abs(), max).combine(
            (df['low'] - prev_close).abs(), max)
        atr20 = tr.ewm(alpha=1 / 20, adjust=False).mean().to_numpy(dtype=float)

        zones = []
        last_bar = {'Supply': -10 ** 9, 'Demand': -10 ** 9}
        sl = self.swing_len
        books = {}

        def walk(i):
            a20 = atr20[i]
            if not (a20 > 0):
                return
            p = i - sl
            if p - sl >= 0:
                wl, wr = p - sl, p + sl + 1
                for kind, is_piv in (('Supply', high[p] == high[wl:wr].max()),
                                     ('Demand', low[p] == low[wl:wr].min())):
                    if not is_piv or (p - last_bar[kind]) < self.min_zone_distance:
                        continue
                    mid = (high[p] + low[p]) / 2.0
                    h = a20 * self.zone_atr
                    ztop, zbot = mid + h / 2, mid - h / 2
                    merged = False
                    for z in reversed([z for z in zones if not z['broken']]):
                        if z['type'] == kind and not z['broken'] \
                                and ztop >= z['bottom'] and zbot <= z['top']:
                            z['top'] = max(ztop, z['top'])
                            z['bottom'] = min(zbot, z['bottom'])
                            merged = True
                            break
                    if not merged:
                        zones.append({'top': ztop, 'bottom': zbot, 'type': kind,
                                      'broken': False, 'born': i, 'atr20': a20,
                                      'born_ts': df['timestamp'].iloc[i]})
                        last_bar[kind] = p
                        if len([z for z in zones if not z['broken']]) > self.max_zones:
                            for old_z in zones:
                                if not old_z['broken']:
                                    old_z['broken'] = True
                                    break

            for z in zones:
                if z['broken']:
                    continue
                if z['type'] == 'Supply' and close[i] > z['top']:
                    z['broken'] = True
                elif z['type'] == 'Demand' and close[i] < z['bottom']:
                    z['broken'] = True

        for i in range(sl * 2, n):
            walk(i)
            if i >= first and i + 1 >= sl * 2 + 30:
                books[i] = [dict(z) for z in zones
                            if not z['broken'] and i - z['born'] <= self.zone_ttl]
        return books

    def _paper_entry(self, user_id, pair, df, htf_df, until):
        """The live path's resting order that fills on the last closed bar,
        as a signal - or None.

        The frame is replayed as the live engine ran it over the life of a
        resting order (`resting_bars`): the earliest live signal rests a limit
        order at its level from the next bar and owns the pair until that
        order fills or is dropped; a later signal is passed over meanwhile.
        The order fills at the open of its first bar when price is already
        through it, otherwise on the first bar that trades at its level; it
        is dropped once no zone of its side holds its price any more (the
        engine's own rule), and one resting since before this window has
        expired. Every step reads bars at or before the one it judges.

        What comes back is the live signal with the price the order filled
        at. The rest of the fill bar can run the stop: that is said on the
        signal and booked by the engine. An order that opened beyond its own
        stop is passed over.
        """
        i = len(df) - 1
        first = max(i - self.resting_bars, self.swing_len * 2 + 30)
        if first >= i:
            return None
        ts = df['timestamp']
        high = df['high'].to_numpy(dtype=float)
        low = df['low'].to_numpy(dtype=float)
        opened = df['open'].to_numpy(dtype=float)
        books = self._zone_books(df, first)

        def book(e):
            return books.get(e, [])

        def higher_at(e):
            """The higher-timeframe bars that had closed by the close of bar e."""
            if e == i or htf_df is None:
                return htf_df
            try:
                step, h_step = ts.iloc[1] - ts.iloc[0], htf_df['timestamp'].iloc[1] - htf_df['timestamp'].iloc[0]
                return htf_df[htf_df['timestamp'] + h_step <= ts.iloc[e] + step]
            except Exception:
                return None                      # no usable trend read: no signal on that bar

        def reaches(j, side, price):
            return bool(low[j] <= price) if side == 'LONG' else bool(high[j] >= price)

        k = first
        while k < i:
            if until is not None and ts.iloc[k] <= until:
                k += 1
                continue
            setup = self._live_setup(user_id, pair, df.iloc[:k + 1], higher_at(k), True, book(k), quiet=True)
            # live drops a signal whose own bar already ran the stop
            if setup is None or setup['stopped_on_entry_bar']:
                k += 1
                continue
            side, limit, stop = setup['side'], setup['entry_price'], setup['stop_loss']
            kind = 'Demand' if side == 'LONG' else 'Supply'
            filled = dropped = None
            for m in range(k + 1, i + 1):
                if m > k + 1 and not any(z['type'] == kind and z['bottom'] <= limit <= z['top'] for z in book(m - 1)):
                    dropped = m
                    break
                if m == k + 1 and ((side == 'LONG' and opened[m] <= limit) or (side == 'SHORT' and opened[m] >= limit)):
                    filled = (m, float(opened[m]))
                    break
                if reaches(m, side, limit):
                    filled = (m, float(limit))
                    break
            if filled is None:
                if dropped is None:
                    return None                  # still resting, and still holding the pair
                k = dropped
                continue
            m, price = filled
            if m < i or (side == 'LONG' and price <= stop) or (side == 'SHORT' and price >= stop):
                k = m + 1                        # filled on an earlier bar: that was its moment
                continue
            stopped = reaches(i, side, stop)
            sig = dict(setup)
            sig.update({'entry_price': price, 'limit_price': float(limit), 'stopped_on_entry_bar': stopped,
                        # when the signal formed, how long its order waited, and whether the fill
                        # bar ran the stop - kept on the row, where the engine and an audit read them
                        'setup_time': str(ts.iloc[k]), 'bars_to_fill': int(i - k),
                        'stop_hit_on_fill_bar': bool(stopped), 'filled_on_placement': bool(price != limit)})
            return sig
        return None

    def record_fill(self, zone_key):
        self._zone_fills[zone_key] = self._zone_fills.get(zone_key, 0) + 1
        level = (getattr(self, '_pending_levels', None) or {}).pop(zone_key, None)
        if level is not None:
            self._traded_levels.setdefault(level[:4], []).append((level[4], level[5]))

    def _level_fills(self, user_id, pair, z, is_paper, df, i):
        """How many times this account has already traded a price inside zone
        `z`, on this pair, side and mode, within a zone's lifetime (zone_ttl
        bars before bar `i`). Anything that cannot be compared counts as 0."""
        side = 'LONG' if z['type'] == 'Demand' else 'SHORT'
        levels = self._traded_levels.get((user_id, pair, side, bool(is_paper)))
        if not levels:
            return 0
        try:
            oldest = df['timestamp'].iloc[max(0, i - self.zone_ttl)]
        except Exception:
            return 0
        n = 0
        for price, ts in levels:
            try:
                if ts >= oldest and z['bottom'] <= price <= z['top']:
                    n += 1
            except TypeError:
                continue
        return n

    # ---------------------------------------------- after a restart
    # Everything above is held in memory. These three put it back from the
    # trades table when the engine starts; each returns how many it loaded
    # and passes over a row it cannot use.

    def restore_fills(self, rows):
        """`rows` are (is_paper, zone_key, count) of THIS strategy's trades
        that became positions (OPEN or CLOSED) - what record_fill() counted."""
        loaded = 0
        for row in rows or ():
            try:
                is_paper, zone_key, count = row
                if not zone_key:
                    continue
                suffix = '_PAPER' if is_paper else '_LIVE'
                key = zone_key if str(zone_key).endswith(suffix) else str(zone_key) + suffix
                self._zone_fills[key] = int(count or 0)
                loaded += 1
            except Exception:
                continue
        return loaded

    def restore_cooldowns(self, rows, timeframe='1h'):
        """`rows` are (user_id, pair, exit_time): each pair's latest exit, UTC.
        start_cooldown() blocks a pair until `cooldown_bars` bars after the
        last candle that had closed when the exit was booked; that candle is
        worked out again here from the exit time."""
        n = self.cooldown_bars
        if n <= 0:
            return 0
        tf_s = {'1m': 60, '5m': 300, '15m': 900, '30m': 1800,
                '1h': 3600, '4h': 14400, '1d': 86400}.get(str(timeframe), 3600)
        loaded = 0
        for row in rows or ():
            try:
                user_id, pair, exit_time = row
                t = pd.Timestamp(exit_time)
                if pd.isna(t) or not pair:
                    continue
                if t.tzinfo is not None:
                    t = t.tz_convert('UTC').tz_localize(None)
                until = t.floor(f'{tf_s}s') - pd.Timedelta(seconds=tf_s) + pd.Timedelta(seconds=tf_s * n)
            except Exception:
                continue
            key = (user_id, pair)
            held = self._cooldown.get(key)
            if held is None or until > held:
                self._cooldown[key] = until
                loaded += 1
        return loaded

    def restore_levels(self, rows):
        """`rows` are (user_id, pair, side, is_paper, entry_price, entry_time)
        of THIS strategy's trades that became positions."""
        loaded = 0
        for row in rows or ():
            try:
                user_id, pair, side, is_paper, price, when = row
                t = pd.Timestamp(when)
                price = float(price)
                if pd.isna(t) or not pair or side not in ('LONG', 'SHORT') or not (price > 0):
                    continue
                if t.tzinfo is not None:
                    t = t.tz_convert('UTC').tz_localize(None)
            except Exception:
                continue
            self._traded_levels.setdefault((user_id, pair, side, bool(is_paper)), []).append((price, t))
            loaded += 1
        return loaded

    def start_cooldown(self, user_id, pair, df, bars=None):
        """Block this pair until `bars` more candles have printed."""
        n = self.cooldown_bars if bars is None else bars
        if n <= 0 or df is None or df.empty:
            return
        step = None
        if len(df) >= 2:
            step = df['timestamp'].iloc[-1] - df['timestamp'].iloc[-2]
        if step is None:
            return
        self._cooldown[(user_id, pair)] = df['timestamp'].iloc[-1] + step * n


import json
import math

def _serialize_metadata(sig, strategy_name):
    if not sig:
        return None
        
    exclude = {'pair', 'side', 'entry_price', 'stop_loss', 'take_profit', 
               'entry_atr', 'stopped_on_entry_bar', 'zone_key', 'reward', 'risk',
               'signal_score', 'entry_reason', 'market_regime', 'rr'}
               
    meta = {
        "_schema_version": 1,
        "strategy": strategy_name
    }
    
    def sanitize(v, memo=None):
        if memo is None:
            memo = set()
            
        if v is None or isinstance(v, (bool, int, str)):
            return v
            
        if isinstance(v, float):
            if math.isnan(v) or math.isinf(v):
                return None
            return v
            
        v_id = id(v)
        if v_id in memo:
            return "<CircularReference>"
        memo.add(v_id)
        
        if isinstance(v, dict):
            res = {k: sanitize(val, memo) for k, val in v.items()}
            memo.remove(v_id)
            return res
            
        if isinstance(v, list) or isinstance(v, tuple):
            res = [sanitize(val, memo) for val in v]
            memo.remove(v_id)
            return res
            
        memo.remove(v_id)
        return v
        
    for k, v in sig.items():
        if k not in exclude:
            meta[k] = sanitize(v)
            
    try:
        serialized = json.dumps(meta, default=str)
        if len(serialized) <= 4000:
            return serialized
            
        removed = []
        for large_field in ['zone_reasons', 'confluence_reasons', 'zone', 'risk_plan', 'confluence']:
            if large_field in meta:
                del meta[large_field]
                removed.append(large_field)
                if len(json.dumps(meta, default=str)) <= 4000:
                    break
                    
        meta['_metadata_truncated'] = True
        meta['_metadata_original_size'] = len(serialized)
        meta['_metadata_fields_removed'] = removed
        
        return json.dumps(meta, default=str)
        
    except Exception as e:
        return json.dumps({
            "_schema_version": 1,
            "strategy": strategy_name,
            "_metadata_error": f"serialization_failed: {str(e)}"
        })

def run_live(sd, user_id, db, market, exchange, equity, notifier=None,
             max_open=3, min_notional=5.0, can_enter=True, strategy_name='supply_demand'):
    """Real-money Supply & Demand, on resting limit orders.

    The backtest models an order WAITING at the zone ΓÇö price either comes back
    to it or the trade never happens. That waiting is the whole edge, so this
    places real limit orders rather than market-buying when a candle closes
    inside a zone, which would fill at the close and be a different, worse
    strategy.

    Ordered so a crash at any point is recoverable, because every step is
    written down before it is taken:

      1. settle resting orders  ΓÇö filled -> OPEN + bracket; gone -> cancelled
      2. bracket anything open without a stop (the dangerous state)
      3. drop orders whose zone has gone
      4. place new orders, DB row first, order second
    """
    placed, filled_now, bracketed, dropped, errors = [], [], [], [], []
    reconciled = []

    def bracket(trade_row):
        """Attach stop and target to a position that has none, idempotently."""
        try:
            # 1. Check if orders already exist to prevent duplicate brackets
            open_orders = exchange.exchange.fetch_open_orders(trade_row['pair']) or []
            existing_sl = None
            existing_tp = None
            close_side = 'sell' if trade_row['side'] == 'LONG' else 'buy'
            
            for o in open_orders:
                if o.get('side') != close_side: continue
                
                o_amt = float(o.get('amount') or 0)
                is_wrong_size = abs(o_amt - trade_row['amount']) > 1e-6
                
                o_type = o.get('type', '').lower()
                if 'take_profit' in o_type or o_type in ('limit', 'take_profit_market'):
                    if is_wrong_size:
                        logger.warning(f"[{trade_row['pair']}] TP size mismatch ({o_amt} != {trade_row['amount']}). Cancelling.")
                        try: exchange.cancel_order(o.get('id'), trade_row['pair'])
                        except: pass
                    else:
                        existing_tp = o.get('id')
                elif 'stop' in o_type or o.get('stopPrice'):
                    if is_wrong_size:
                        logger.warning(f"[{trade_row['pair']}] SL size mismatch ({o_amt} != {trade_row['amount']}). Cancelling.")
                        try: exchange.cancel_order(o.get('id'), trade_row['pair'])
                        except: pass
                    else:
                        existing_sl = o.get('id')

            sl_id = existing_sl
            if not sl_id:
                sl = exchange.place_stop_loss_order(
                    trade_row['pair'], trade_row['side'], trade_row['amount'],
                    trade_row['stop_loss'])
                sl_id = sl.get('id') if isinstance(sl, dict) else sl
                
            tp_id = existing_tp
            if not tp_id:
                try:
                    tp = exchange.place_take_profit_order(
                        trade_row['pair'], trade_row['side'], trade_row['amount'],
                        trade_row['take_profit'])
                    tp_id = tp.get('id') if isinstance(tp, dict) else tp
                except Exception as e:
                    errors.append(f"{trade_row['pair']}: target failed — {e}")
                    
            db.update_stop_loss(trade_row['id'], trade_row['stop_loss'], sl_id)
            if tp_id and hasattr(db, 'set_tp_order_id'):
                db.set_tp_order_id(trade_row['id'], tp_id)
                
            # Post-bracket verification
            final_open = exchange.exchange.fetch_open_orders(trade_row['pair']) or []
            verified_sl = verified_tp = False
            for o in final_open:
                if o.get('side') != close_side: continue
                o_amt = float(o.get('amount') or 0)
                if abs(o_amt - trade_row['amount']) > 1e-6: continue
                o_id = str(o.get('id'))
                if sl_id and str(sl_id) == o_id: verified_sl = True
                if tp_id and str(tp_id) == o_id: verified_tp = True
                
            if not verified_sl:
                raise Exception("Post-bracket verification failed: SL not found or wrong size on exchange.")
            if trade_row.get('take_profit') and not verified_tp:
                raise Exception("Post-bracket verification failed: TP not found or wrong size on exchange.")
                
            bracketed.append(trade_row['pair'])
            logger.info(f"[user {user_id}][SD LIVE] bracketed "
                        f"{trade_row['pair']} sl {trade_row['stop_loss']:.6g} "
                        f"tp {trade_row['take_profit']:.6g} (verified)")
            return True
        except Exception as e:
            logger.critical(f"[user {user_id}][SD LIVE] {trade_row['pair']} IS "
                            f"OPEN WITHOUT A STOP — bracket failed: {e}")
            errors.append(f"CRITICAL: {trade_row['pair']} STOP FAILED — {e}")
            return False

    # ---- 0. positions that closed on the exchange ----
    # The bracket lives on Binance, so a stop or target fills without the bot
    # doing anything ΓÇö and nothing else reconciles these. `reconcile_open_trades`
    # runs through _ScopedDB, which yields mean-reversion rows only, so a
    # supply/demand row would otherwise sit OPEN for ever: blocking new trades
    # on that pair and counting against max_open. Seen live on the first real
    # trade (PAXG stopped out, row still OPEN an hour later).
    try:
        live_syms = {exchange.normalize_symbol(p.get('symbol', '')): abs(float(p.get('contracts') or 0))
                     for p in (exchange.fetch_positions_cached(max_age_s=0) or [])
                     if abs(float(p.get('contracts') or 0)) > 0}
    except Exception as e:
        live_syms = None
        errors.append(f'position read failed ΓÇö skipping reconcile: {e}')

    if live_syms is not None:
        for t in [x for x in db.get_open_trades(user_id=user_id)
                  if getattr(x, 'strategy', None) == strategy_name
                  and not getattr(x, 'is_paper', False)]:
            if t.pair in live_syms:
                continue
            # Gone from the exchange: work out where it actually left, rather
            # than assuming the stop price ΓÇö a market stop can slip.
            exit_px, reason = t.stop_loss, 'Stop Loss'
            try:
                # Futures fills live under the settled contract symbol
                # ('BTC/USDT:USDT'), not the bare pair: querying the raw
                # pair silently resolved to the SPOT market, returned no
                # fills, and the row was then closed on the stop price
                # instead of the real exit (a fabricated loss).
                _symbol = t.pair
                try:
                    _symbol = exchange.get_exchange_symbol(t.pair) or t.pair
                except Exception:
                    pass
                closing = 'sell' if t.side == 'LONG' else 'buy'
                _et = getattr(t, 'entry_time', None)
                _entry_ms = None
                if _et is not None:
                    if getattr(_et, 'tzinfo', None) is None:
                        _et = _et.replace(tzinfo=timezone.utc)
                    _entry_ms = int(_et.timestamp() * 1000)
                # Without `since` ccxt returns the OLDEST page of history, so
                # the closing fill was never in the window.
                _since = max(0, _entry_ms - 60000) if _entry_ms else None
                fills = (exchange.exchange.fetch_my_trades(_symbol, _since, 200)
                         or [])
                outs = [f for f in fills if f.get('side') == closing
                        and (_entry_ms is None or f.get('timestamp') is None
                             or int(f.get('timestamp') or 0) >= _entry_ms - 1000)]
                if outs:
                    exit_px = float(outs[-1]['price'])
            except Exception as e:
                errors.append(f'{t.pair}: could not read the closing fill ΓÇö {e}')
            if t.take_profit and t.stop_loss:
                # Name it by which level it landed nearer.
                reason = ('Take Profit'
                          if abs(exit_px - t.take_profit) < abs(exit_px - t.stop_loss)
                          else 'Stop Loss')
            d = 1.0 if t.side == 'LONG' else -1.0
            gross = (exit_px - t.entry_price) * t.amount * d
            fees = (t.entry_price + exit_px) * t.amount * TAKER_FEE
            closed_row = db.close_trade(t.id, exit_px, gross - fees, reason, fees=fees)
            if notifier and closed_row:
                notifier.notify_trade_close(closed_row, gross - fees, reason,
                                            'LIVE', db=db, balance=equity)
            # Whichever half of the bracket did not fire is still resting and
            # would trigger against the NEXT position on this symbol.
            for oid in (t.stop_order_id, t.tp_order_id):
                if oid:
                    try:
                        exchange.cancel_order(oid, t.pair)
                    except Exception:
                        pass
            sd.start_cooldown(user_id, t.pair,
                              (market.get(t.pair) or {}).get('df'))
            reconciled.append(t.pair)
            logger.info(f"[user {user_id}][SD LIVE] {t.pair} closed on the "
                        f"exchange ΓÇö {reason} @ {exit_px:.6g}, "
                        f"PnL ${gross - fees:+.4f}")

    # ---- 1. settle resting orders ----
    pending = db.get_pending_trades(user_id=user_id, strategy=strategy_name)
    for t in pending:
        if not t.entry_order_id:
            # V3.2.4: Fetch & Adopt (Search exchange for unknown/timeout orders)
            if live_syms is None:
                errors.append(f'{t.pair}: API error, skipping lost order recovery')
                continue
            try:
                open_orders = exchange.exchange.fetch_open_orders(t.pair) or []
                adopted_id = None
                ambiguous = False
                candidates = []
                ccxt_side = 'buy' if t.side == 'LONG' else 'sell'
                
                for o in open_orders:
                    if o.get('side') != ccxt_side: continue
                    if o.get('type', '').lower() != 'limit': continue
                    o_amt = float(o.get('amount') or 0)
                    if abs(o_amt - t.amount) > 1e-6: continue
                    o_price = float(o.get('price') or 0)
                    if abs(o_price - t.entry_price) > 1e-6: continue
                    candidates.append(o.get('id'))
                    
                if len(candidates) == 1:
                    adopted_id = candidates[0]
                elif len(candidates) > 1:
                    ambiguous = True
                    
                if adopted_id:
                    logger.info(f"[user {user_id}][SD LIVE] {t.pair} ADOPTED lost order {adopted_id}")
                    db.set_entry_order_id(t.id, adopted_id)
                    t.entry_order_id = adopted_id
                    # Continue normal lifecycle
                elif ambiguous:
                    logger.warning(f"[user {user_id}][SD LIVE] {t.pair} ambiguous multiple lost orders! SAFE MODE.")
                    safe_mode_trigger = 'AMBIGUOUS_LOST_ORDER'
                    continue
                else:
                    # Not found. Check if it already filled to become a position.
                    has_position = t.pair in live_syms
                    if has_position:
                        logger.warning(f"[user {user_id}][SD LIVE] {t.pair} lost order became a position! SAFE MODE.")
                        safe_mode_trigger = 'UNTRACKED_POSITION_FROM_LOST_ORDER'
                        continue
                    else:
                        db.cancel_pending(t.id, 'Order never placed (Confirmed absent)')
                        dropped.append(t.pair)
                        continue
            except Exception as e:
                errors.append(f'{t.pair}: could not search exchange for lost order ΓÇö {e}')
                continue
        status, amt, avg = exchange.fetch_entry_order(t.pair, t.entry_order_id)
        
        is_partial_lock = False
        if status == 'open' and amt > 0:
            logger.info(f"[{t.pair}] Partial entry {amt}/{t.amount} detected; remainder cancelled; protecting {amt}.")
            if exchange.cancel_entry_order(t.pair, t.entry_order_id):
                status, amt, avg = exchange.fetch_entry_order(t.pair, t.entry_order_id)
                if status == 'open':
                    logger.warning(f"[{t.pair}] Order still open after cancel. Deferring promotion.")
                    continue
                is_partial_lock = True
            else:
                logger.warning(f"[{t.pair}] Cancel failed on partial fill. Deferring promotion.")
                continue
                
        if status == 'closed' and amt > 0:
            row = db.promote_pending(t.id, avg or t.entry_price, amt)
            if row:
                filled_now.append(t.pair)
                if row.get('zone_key'): sd.record_fill(row['zone_key'])
                if is_partial_lock:
                    logger.info(f"[user {user_id}][SD LIVE] {t.pair} PARTIAL FILLED {amt} @ {avg or t.entry_price} (remainder cancelled)")
                else:
                    logger.info(f"[user {user_id}][SD LIVE] {t.pair} FILLED "
                                f"{amt} @ {avg or t.entry_price}")
                bracket(row)
                # The fill is the moment a position exists ΓÇö the resting order
                # that preceded it was only an intention, so this is the card
                # that matters, and it goes out after `bracket` so it can carry
                # the stop and target the position is actually protected by.
                if notifier:
                    notifier.notify_trade_open(row, 'LIVE', db=db, balance=equity)
        elif status == 'gone':
            db.cancel_pending(t.id, 'Order no longer on the exchange')
            dropped.append(t.pair)
        else:
            # Still resting: drop it if its zone has gone or price left it far
            # behind, otherwise leave it to wait.
            m = market.get(t.pair)
            if m is not None:
                try:
                    if not sd.zones_for(m['df']):
                        exchange.cancel_entry_order(t.pair, t.entry_order_id)
                        db.cancel_pending(t.id, 'Zone no longer valid')
                        dropped.append(t.pair)
                except Exception as e:
                    errors.append(f'{t.pair}: zone recheck failed ΓÇö {e}')

    safe_mode_trigger = None

    # ---- 1.5. reconcile active positions & brackets ----
    open_rows = [t for t in db.get_open_trades(user_id=user_id)
                 if getattr(t, 'strategy', None) == strategy_name
                 and not getattr(t, 'is_paper', False)]
                 
    if live_syms is not None:
        for t in open_rows:
            exch_amt = live_syms.get(t.pair)
            if exch_amt is None:
                continue
                
            if abs(exch_amt - t.amount) > 1e-6:
                if exch_amt > t.amount:
                    logger.warning(f"[user {user_id}][SD LIVE] {t.pair} DANGER: Exchange amount {exch_amt} > DB {t.amount}. Triggering SAFE MODE.")
                    safe_mode_trigger = 'ORPHAN_POSITION_SIZE_INCREASE'
                else:
                    logger.info(f"[user {user_id}][SD LIVE] {t.pair} Size mismatch (DB {t.amount}, EXCH {exch_amt}). Realigning downward.")
                    db.update_open_amount(t.id, exch_amt)
                    t.amount = exch_amt
                    if t.stop_order_id:
                        if exchange.cancel_entry_order(t.pair, t.stop_order_id):
                            db.clear_bracket_ids(t.id, clear_sl=True, clear_tp=False)
                            t.stop_order_id = None
                    if t.tp_order_id:
                        if exchange.cancel_entry_order(t.pair, t.tp_order_id):
                            db.clear_bracket_ids(t.id, clear_sl=False, clear_tp=True)
                            t.tp_order_id = None

            for b_type, b_id in [('SL', t.stop_order_id), ('TP', t.tp_order_id)]:
                if b_id:
                    st, b_amt, _ = exchange.fetch_entry_order(t.pair, b_id)
                    if st == 'gone' or (st == 'closed' and b_amt == 0):
                        db.clear_bracket_ids(t.id, clear_sl=(b_type=='SL'), clear_tp=(b_type=='TP'))
                        if b_type == 'SL': t.stop_order_id = None
                        if b_type == 'TP': t.tp_order_id = None

    # ---- 2. any open position missing its stop ----
    open_rows = [t for t in db.get_open_trades(user_id=user_id)
                 if getattr(t, 'strategy', None) == strategy_name
                 and not getattr(t, 'is_paper', False)]
    for t in open_rows:
        if not t.stop_order_id and t.stop_loss:
            bracket({'id': t.id, 'pair': t.pair, 'side': t.side,
                     'amount': t.amount, 'stop_loss': t.stop_loss,
                     'take_profit': t.take_profit})

    # ---- 3/4. new orders ----
    if not can_enter:
        return {'placed': [], 'filled': filled_now, 'bracketed': bracketed,
                'dropped': dropped, 'reconciled': reconciled, 'errors': errors,
                'safe_mode_trigger': safe_mode_trigger}

    import time
    import hashlib
    from datetime import datetime, timezone
    _start_eval = time.time()
    logger.info(f"[DEBUG USER {user_id}] RUN_LIVE REACHED EVAL BLOCK! can_enter={can_enter}, market_len={len(market)}")

    all_candidates = []
    for pair, m in market.items():
        try:
            sig = sd.check_entry(user_id, pair, m['df'], htf_df=m.get('htf'))
            if sig:
                all_candidates.append((pair, sig))
        except Exception as e:
            errors.append(f'{pair}: entry check failed \u2014 {e}')
            continue

    _end_eval = time.time()
    logger.info(f"[user {user_id}] V3.3.4 Phase B Check Entry Time: {(_end_eval - _start_eval)*1000:.2f}ms")

    still_pending = [t for t in
                     db.get_pending_trades(user_id=user_id, strategy=strategy_name)]
    busy = {t.pair for t in open_rows} | {t.pair for t in still_pending}
    room = max_open - len(busy)

    available_candidates = []
    _start_shadows = time.time()
    
    def _create_shadow(pair, sig, reason, rank=None, total_count=None, rr_floor=None):
        try:
            now = datetime.now(timezone.utc)
            gen_candle_ts = now.replace(second=0, microsecond=0)
            key_str = f"{user_id}_{pair}_{strategy_name}_{sig['side']}_{gen_candle_ts.isoformat()}"
            signal_key = hashlib.sha256(key_str.encode()).hexdigest()
            
            db.create_shadow_signal({
                'signal_key': signal_key,
                'user_id': user_id,
                'pair': pair,
                'strategy': strategy_name,
                'side': sig['side'],
                'generation_candle_timestamp': gen_candle_ts,
                'entry_price': sig['entry_price'],
                'stop_loss': sig['stop_loss'],
                'take_profit': sig['take_profit'],
                'entry_atr': sig.get('entry_atr'),
                'signal_score': sig.get('signal_score'),
                'market_regime': sig.get('market_regime'),
                'signal_metadata': _serialize_metadata(sig, strategy_name),
                'discard_reason': reason,
                'candidate_rank': rank,
                'candidate_count': total_count,
                'room': room,
                'open_count': len(open_rows),
                'busy_state': pair in busy,
                'selected_rr_floor': rr_floor,
                'observation_expiry_bars': 24
            })
        except Exception as e:
            logger.error(f"Shadow generation failed for {pair}: {e}")

    for pair, sig in all_candidates:
        if pair in busy:
            _create_shadow(pair, sig, 'BUSY_PAIR')
            continue
        available_candidates.append((pair, sig))

    available_candidates.sort(key=lambda c: c[1]['reward'] / max(c[1]['risk'], 1e-9), reverse=True)
    
    executable_candidates = available_candidates[:room] if room > 0 else []
    rejected_candidates = available_candidates[room:] if room > 0 else available_candidates
    
    ranking_cutoff_rr = executable_candidates[-1][1]['reward'] / max(executable_candidates[-1][1]['risk'], 1e-9) if executable_candidates else None
    
    for rank, (pair, sig) in enumerate(rejected_candidates, start=len(executable_candidates) + 1):
        if room <= 0:
            _create_shadow(pair, sig, 'MAX_OPEN')
        else:
            _create_shadow(pair, sig, 'RR_RANKING', rank=rank, total_count=len(available_candidates), rr_floor=ranking_cutoff_rr)
            
    _end_shadows = time.time()
    logger.info(f"[user {user_id}] V3.3.4 Phase B Shadow Write Time: {(_end_shadows - _start_shadows)*1000:.2f}ms")

    for pair, sig in executable_candidates:
        risk_unit = abs(sig['entry_price'] - sig['stop_loss'])
        if risk_unit <= 0:
            _create_shadow(pair, sig, 'RISK_REJECTED')
            continue
        amount = (equity * sd.risk_percent / 100.0) / risk_unit
        notional = amount * sig['entry_price']
        if notional < min_notional:
            _create_shadow(pair, sig, 'MIN_NOTIONAL')
            errors.append(f'{pair}: ${notional:.2f} is under the '
                          f'${min_notional:.2f} exchange minimum')
            continue
        if not exchange.setup_futures_symbol(pair, None):
            errors.append(f'{pair}: leverage setup failed')
            continue

        # Row BEFORE order. If the order lands and the process dies before
        # the id is saved, step 1 next cycle finds a pending row with no id
        # and cancels it ΓÇö a stale row, not a naked position.
        row = db.create_pending({
            'user_id': user_id, 'pair': pair, 'side': sig['side'],
            'amount': amount, 'entry_price': sig['entry_price'],
            'stop_loss': sig['stop_loss'], 'take_profit': sig['take_profit'],
            'entry_atr': sig['entry_atr'], 'strategy': strategy_name,
            'is_paper': False, 'zone_key': sig.get('zone_key'),
            'exchange': venue_of(market, pair, sig),
            # V3.1 intelligence metadata
            'signal_score': sig.get('signal_score'),
            'entry_reason': sig.get('entry_reason'),
            'market_regime': sig.get('market_regime'),
            # V3.3.2 Metadata Persistence
            'signal_metadata': _serialize_metadata(sig, strategy_name),
        })
        if not row:
            errors.append(f'{pair}: could not record the pending order')
            continue

        order = exchange.place_limit_entry(pair, sig['side'], amount,
                                           sig['entry_price'])
        if order and 'error' in order:
            if order['error'] == 'rejected':
                db.cancel_pending(row['id'], f"Exchange rejected: {order.get('message')}")
                errors.append(f'{pair}: limit order rejected')
            else:
                errors.append(f"{pair}: limit order placement status unknown (left PENDING for recovery)")
                # V3.2.4: Do NOT cancel pending! Let Fetch & Adopt handle it on the next cycle!
            continue
        elif not order:
            db.cancel_pending(row['id'], 'Exchange rejected the order')
            errors.append(f'{pair}: limit order returned None')
            continue

        db.set_entry_order_id(row['id'], order.get('id'))
        placed.append(pair)
        logger.info(f"[user {user_id}][SD LIVE] resting {sig['side']} "
                    f"{pair} {amount:.6g} @ {sig['entry_price']:.6g} "
                    f"(${notional:.2f}) sl {sig['stop_loss']:.6g} "
                    f"tp {sig['take_profit']:.6g} ΓÇö {sig['zone']}")

    if errors:
        logger.warning(f"[user {user_id}][SD LIVE] problems: {errors}")
    # Fills send their own trade card above, so this one covers only the
    # orders now waiting at a zone ΓÇö a resting order is not a position, and
    # reporting it twice would make the book look busier than it is.
    if notifier and placed:
        notifier.notify_sd_cycle(db, user_id, placed=placed, paper=False)
    return {'placed': placed, 'filled': filled_now, 'bracketed': bracketed,
            'dropped': dropped, 'reconciled': reconciled, 'errors': errors,
            'safe_mode_trigger': safe_mode_trigger}


def manage_paper(sd, user_id, db, market, notifier=None, timeframe_s=3600, strategy_name='supply_demand'):
    """Close paper supply/demand positions whose stop or target has printed.

    The bar a trade was entered from must never be judged here. The engine
    cycles every 60s while a 1h candle stays "the last closed candle" for a
    full hour, so without this guard the next cycle re-examines the SAME bar
    the entry came from and hands it the target — the exact lookahead
    `check_entry` refuses to grant, arriving through the back door. (It showed
    up as trades opening and closing 60 seconds apart at a full win.)

    The test uses only what is stored on the row, so it survives a restart:
    if the candle in hand had already closed by the time the trade was
    written, that candle IS the entry bar.
    """
    from datetime import timedelta
    closed = []
    for t in db.get_open_trades(user_id=user_id, include_paper=True):
        if getattr(t, 'strategy', None) != strategy_name or not getattr(t, 'is_paper', False):
            continue
        m = market.get(t.pair)
        if not m:
            continue
        df = m['df']
        et = t.entry_time
        if et is not None and et.tzinfo:
            et = et.replace(tzinfo=None)

        # Examine EVERY bar since the entry, not just the newest one. A single
        # missed cycle ΓÇö a restart across an hour boundary, or one failed fetch
        # for this pair ΓÇö would otherwise skip a bar entirely, and a stop that
        # printed inside it is lost while the trade runs on. That error is not
        # symmetric: a missed stop keeps a loser alive, a missed target only
        # defers a win, so ignoring it biases the paper book upward.
        exit_p = reason = None
        for j in range(len(df)):
            bar_ts = df['timestamp'].iloc[j]
            bar_close = bar_ts + timedelta(seconds=timeframe_s)
            if getattr(bar_close, 'tzinfo', None) is not None:
                bar_close = bar_close.replace(tzinfo=None)
            # Skip the bar the trade was entered from, and everything before
            # it: if the candle had already closed when the row was written,
            # that candle IS the entry bar.
            if et is not None and bar_close <= et:
                continue

            hi = float(df['high'].iloc[j])
            lo = float(df['low'].iloc[j])
            if t.side == 'LONG':
                if t.stop_loss and lo <= t.stop_loss:
                    exit_p, reason = t.stop_loss, 'Stop Loss'
                elif t.take_profit and hi >= t.take_profit:
                    exit_p, reason = t.take_profit, 'Take Profit'
            else:
                if t.stop_loss and hi >= t.stop_loss:
                    exit_p, reason = t.stop_loss, 'Stop Loss'
                elif t.take_profit and lo <= t.take_profit:
                    exit_p, reason = t.take_profit, 'Take Profit'
            if exit_p is not None:
                break
        if exit_p is None:
            continue

        direction = 1.0 if t.side == 'LONG' else -1.0
        gross = (exit_p - t.entry_price) * t.amount * direction
        fees = (t.entry_price + exit_p) * t.amount * TAKER_FEE
        row = db.close_trade(t.id, exit_p, gross - fees, reason, fees=fees)
        sd.start_cooldown(user_id, t.pair, df)
        closed.append((t.pair, reason, gross - fees))
        logger.info(f"[user {user_id}][SD PAPER] {t.pair} closed {reason} "
                    f"@ {exit_p:.6g}, PnL ${gross - fees:+.4f}")
        # One card per closed trade, the same shape a real close sends. A
        # simulated result is only useful if it is read as carefully as a real
        # one, and a batched "closed X, Y" line is not read at all.
        if notifier and row:
            notifier.notify_trade_close(row, gross - fees, reason, 'PAPER', db=db)
    return closed


def run_paper(sd, user_id, db, market, equity, notifier=None, max_open=3,
              timeframe_s=3600, closed=None, min_notional=5.0, max_margin_usage_percent=10.0, strategy_name='supply_demand'):
    """Open new supply/demand paper positions.

    Exits are NOT run here. `manage_paper` is called by the engine before its
    permission checks, so the book keeps closing even when the account may no
    longer open anything; `closed` is just what that call reported, so this
    can include it in the notification.
    """
    closed = closed or []

    held = [t for t in db.get_open_trades(user_id=user_id, include_paper=True)
            if getattr(t, 'strategy', None) == strategy_name
            and getattr(t, 'is_paper', False)]
    held_pairs = {t.pair for t in held}

    # Every pair is evaluated before any is taken. Opening as we walked the
    # dict meant capacity was always filled by whatever came first in
    # config order ΓÇö i.e. alphabetically ΓÇö so pairs late in the list could only
    # ever trade when the book happened to be empty. Rank by reward-to-risk
    # instead, which at least selects on something the strategy cares about.
    candidates = []
    for pair, m in market.items():
        if pair in held_pairs:
            continue
        try:
            sig = sd.check_entry(user_id, pair, m['df'], htf_df=m.get('htf'), is_paper=True)
        except Exception as e:
            logger.error(f"[user {user_id}][SD] {pair} entry check failed: {e}")
            continue
        if sig:
            # Metadata enrichment — wrapped so failures never kill the signal
            try:
                df = m['df']
                # Keep the strategy's own setup-bar RVOL: on the paper path the last bar
                # is the FILL bar, so overwriting it recorded a different number for paper
                # than for live (that mismatch misled the 2026-10 Adaptive RVOL study).
                if sig.get('rvol') is None:
                    sig['rvol'] = float(df['rvol'].iloc[-1]) if 'rvol' in df.columns and not pd.isna(df['rvol'].iloc[-1]) else None
                sig['volume_24h'] = m.get('volume_24h')
                sig['volume_rank'] = m.get('volume_rank')
                sig['pair_universe_size'] = m.get('pair_universe_size')
                if 'zone' in sig:
                    import re
                    nums = re.findall(r"[\d.]+", sig['zone'])
                    if len(nums) >= 2:
                        sig['zone_low'] = float(min(float(nums[-2]), float(nums[-1])))
                        sig['zone_high'] = float(max(float(nums[-2]), float(nums[-1])))
            except Exception as e:
                logger.warning(f"[user {user_id}][SDP] {pair} metadata enrichment failed (signal preserved): {e}")
            candidates.append((pair, sig))
    candidates.sort(key=lambda c: c[1]['reward'] / c[1]['risk'], reverse=True)

    opened = []
    live = len(held_pairs)
    for pair, sig in candidates:
        # Log the signal event BEFORE any execution decisions
        sig_evt = None
        try:
            sig_evt = db.log_signal_event({
                'user_id': user_id, 'symbol': pair, 'side': sig['side'],
                'strategy': strategy_name, 'timeframe': '1h',
                'entry_price': sig['entry_price'],
                'stop_loss': sig['stop_loss'], 'take_profit': sig['take_profit'],
                'rvol': sig.get('rvol'), 'volume_24h': sig.get('volume_24h'),
                'volume_rank': sig.get('volume_rank'),
                'pair_universe_size': sig.get('pair_universe_size'),
                'zone_low': sig.get('zone_low'), 'zone_high': sig.get('zone_high'),
                'zone_info': sig.get('zone'),
                'signal_score': sig.get('signal_score'),
                'market_regime': sig.get('market_regime'),
                'signal_status': 'DETECTED',
            })
        except Exception as e:
            logger.warning(f"[user {user_id}][SD] {pair} signal event logging failed (continuing): {e}")

        if live >= max_open:
            # Reject: max open reached
            try:
                if sig_evt:
                    db.update_signal_event(sig_evt['id'], 'REJECTED', rejection_reason=f'MAX_OPEN ({max_open})')
            except Exception:
                pass
            break

        risk_dollars = equity * (sd.risk_percent / 100.0)
        risk_per_unit = abs(sig['entry_price'] - sig['stop_loss'])
        if risk_per_unit <= 0:
            try:
                if sig_evt:
                    db.update_signal_event(sig_evt['id'], 'REJECTED', rejection_reason='ZERO_RISK')
            except Exception:
                pass
            continue
        amount = risk_dollars / risk_per_unit
        
        # Enforce execution constraints (Paper Parity)
        notional = amount * sig['entry_price']
        if notional < min_notional:
            try:
                if sig_evt:
                    db.update_signal_event(sig_evt['id'], 'REJECTED', rejection_reason=f'MIN_NOTIONAL ({min_notional})')
            except Exception:
                pass
            continue
            
        max_margin = equity * (max_margin_usage_percent / 100.0)
        # Using a conservative 1x leverage estimation for margin checks
        if notional > max_margin:
            amount = max_margin / sig['entry_price']
            notional = amount * sig['entry_price']

        # Re-check minimum notional after margin cap may have reduced size
        if notional < min_notional:
            try:
                if sig_evt:
                    db.update_signal_event(sig_evt['id'], 'REJECTED', rejection_reason='MIN_NOTIONAL_AFTER_MARGIN_CAP')
            except Exception:
                pass
            continue

        if amount <= 0:
            try:
                if sig_evt:
                    db.update_signal_event(sig_evt['id'], 'REJECTED', rejection_reason='ZERO_AMOUNT')
            except Exception:
                pass
            continue

        trade = db.log_trade({
            'user_id': user_id, 'pair': pair, 'side': sig['side'],
            'amount': amount, 'entry_price': sig['entry_price'],
            'stop_loss': sig['stop_loss'], 'take_profit': sig['take_profit'],
            'entry_atr': sig['entry_atr'], 'zone_key': sig.get('zone_key'),
            'strategy': strategy_name, 'is_paper': True,
            'exchange': venue_of(market, pair, sig),
            # V3.1 intelligence metadata
            'signal_score': sig.get('signal_score'),
            'entry_reason': sig.get('entry_reason'),
            'market_regime': sig.get('market_regime'),
            # V3.3.2 Metadata Persistence
            'signal_metadata': _serialize_metadata(sig, strategy_name),
        })
        if not trade:
            try:
                if sig_evt:
                    db.update_signal_event(sig_evt['id'], 'REJECTED', rejection_reason='DB_LOG_TRADE_FAILED')
            except Exception:
                pass
            continue

        # Signal accepted and trade created
        try:
            if sig_evt:
                db.update_signal_event(sig_evt['id'], 'ACCEPTED', trade_id=trade['id'])
        except Exception:
            pass

        sd.record_fill(sig['zone_key'])
        opened.append(pair)
        logger.info(f"[user {user_id}][SD PAPER] {sig['side']} {pair} @ "
                    f"{sig['entry_price']:.6g} sl {sig['stop_loss']:.6g} "
                    f"tp {sig['take_profit']:.6g} ({sig['zone']})")

        live += 1
        if notifier:
            notifier.notify_trade_open(trade, 'PAPER', db=db)

    return {'opened': opened, 'closed': closed}

