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

Fill-or-cancel (2026-11-21): the limit goes out after the signal bar has
closed, so it either fills at once (price still at or through the level) or
is cancelled on the next cycle - it never rests for price to come back. A
159-day replay of this engine on 78 Gate.io pairs put the whole live loss in
those later fills (the second return to an already-touched zone). Paper
takes entries the same way. Even fill-or-cancel lost on that replay, so real
money was switched off (main.py LIVE_OPT_IN_STRATEGIES); the owner switched
it back on for a live test on 2026-11-23.

Honest status: across ~39 configurations over two 120-day windows this did not
come out positive once fills were required to trade past the order rather than
graze it (best was roughly flat with a wide stop). It runs here in PAPER so
forward data gets a vote on that, at no risk. Do not switch it to real money
on backtest evidence, because there isn't any.
"""
import logging
import math
import pandas as pd
from datetime import datetime, timedelta, timezone

from core.order_constraints import (apply_order_rules, concurrent_stop_risk_dollars,
                                    stop_vs_liquidation)

logger = logging.getLogger(__name__)

TAKER_FEE = 0.0005


def timeframe_hours(timeframe, default=1.0):
    """A config timeframe ('1h', '4h', '15m', '1d') in hours. Unreadable or
    missing -> `default`, the entry timeframe the engine runs."""
    try:
        t = str(timeframe).strip().lower()
        if t.endswith('m'):
            return float(t[:-1]) / 60.0
        if t.endswith('h'):
            return float(t[:-1])
        if t.endswith('d'):
            return float(t[:-1]) * 24.0
    except (TypeError, ValueError):
        pass
    return float(default)


def compute_adx(df, period=14):
    """Wilder's ADX on the frame's LAST CLOSED bar, or None when it cannot be
    read (too few bars or a non-finite value). `df` is the strategy's own
    frame, which the engine already has the in-progress candle dropped from.

    Computed here rather than read from `df['adx']`: the indicator pipeline
    only adds that column when the frame has >= 200 bars (its longest EMA),
    and this filter's rule is to fail CLOSED when there is no usable read -
    never to fall back to trading everything. Same formula either way.
    """
    try:
        p = int(period)
        if p <= 0 or df is None or len(df) < 2 * p:
            return None
        high = df['high'].astype(float)
        low = df['low'].astype(float)
        close = df['close'].astype(float)
        up = high.diff()
        down = low.diff().mul(-1.0)
        plus_dm = ((up > down) & (up > 0)).astype(float) * up
        minus_dm = ((down > up) & (down > 0)).astype(float) * down
        prev = close.shift()
        tr = pd.concat([high - low,
                        (high - prev).abs(),
                        (low - prev).abs()], axis=1).max(axis=1)
        alpha = 1.0 / p
        atr = tr.ewm(alpha=alpha, adjust=False).mean()
        plus = plus_dm.ewm(alpha=alpha, adjust=False).mean()
        minus = minus_dm.ewm(alpha=alpha, adjust=False).mean()
        denom = (plus + minus).replace(0.0, float('nan'))
        dx = ((plus - minus).abs() / denom) * 100.0
        adx = dx.ewm(alpha=alpha, adjust=False).mean()
        out = float(adx.iloc[-1])
        return out if math.isfinite(out) else None
    except (KeyError, IndexError, TypeError, ValueError):
        return None


def _call_takes(check, name):
    """Does this strategy's check_entry accept the optional keyword? V2 and
    Adaptive share the same call site and must keep working unchanged."""
    try:
        import inspect
        return name in inspect.signature(check).parameters
    except (TypeError, ValueError):
        return False


class _ZoneList(list):
    """A plain list with the structure state attached, so `check_entry` can
    hand V2's reused scorer the same structure object V2 builds. Only used
    when the U2 gate is on; otherwise zones_for returns a plain list."""
    structure = None


def venue_of(market, pair, sig=None):
    """The venue that produced this pair's candles.

    `main.py` stamps every pair's market entry with the adapter that fetched
    it, so provenance travels with the data instead of being re-derived from
    a config that another account may have changed. Returns None when it is
    genuinely unknown (an older caller, a synthetic test): an unknown venue is
    recorded as NULL, never guessed.
    """
    m = (market or {}).get(pair) or {}
    ex = m.get('exchange')
    if ex is None and sig:
        ex = sig.get('exchange')
    return ex or None


def record_gate_rejection(db, user_id, pair, strategy_name, payload, reason,
                          m=None, timeframe='1h'):
    """Write a gate rejection (LOW_ZONE_SCORE / LOW_ADX) to `signal_events`
    with the fields an accepted signal carries. Never raises: a telemetry
    write cannot be allowed to break the cycle. Only called when the gate is
    on, so the baseline writes exactly the events it always did."""
    try:
        df = (m or {}).get('df')
        rvol = payload.get('rvol')
        if rvol is None and df is not None and 'rvol' in getattr(df, 'columns', []):
            v = df['rvol'].iloc[-1]
            rvol = None if pd.isna(v) else float(v)
        src = payload.get('source_candle_time')
        if src is None and df is not None and 'timestamp' in getattr(df, 'columns', []):
            src = str(df['timestamp'].iloc[-1])
        db.log_signal_event({
            'user_id': user_id, 'symbol': pair,
            'side': payload.get('side') or 'LONG',
            'strategy': strategy_name, 'timeframe': timeframe,
            'entry_price': payload['entry_price'],
            'stop_loss': payload['stop_loss'],
            'take_profit': payload['take_profit'],
            'rvol': rvol,
            'volume_24h': (m or {}).get('volume_24h'),
            'volume_rank': (m or {}).get('volume_rank'),
            'pair_universe_size': (m or {}).get('pair_universe_size'),
            'zone_low': payload.get('zone_low'),
            'zone_high': payload.get('zone_high'),
            'zone_info': payload.get('zone'),
            'signal_score': payload.get('signal_score'),
            'market_regime': payload.get('market_regime'),
            'signal_status': 'REJECTED',
            'rejection_reason': reason,
            'source_candle_time': src,
            'exchange': (m or {}).get('exchange'),
        })
    except Exception as e:
        logger.warning(f"[user {user_id}][{pair}] gate rejection log failed (continuing): {e}")


class SupplyDemand:
    def __init__(self, config):
        self._config = config or {}
        c = (config or {}).get('supply_demand', {}) or {}
        self.swing_len = int(c.get('swing_len', 15))
        self.min_zone_distance = int(c.get('min_zone_distance', 44))
        self.zone_atr = float(c.get('zone_height_atr', 1.0))
        self.entry_at = c.get('entry_at', 'mid')          # 'mid' | 'near'
        self.stop_buf_atr = float(c.get('stop_buffer_atr', 0.5))
        self.tp_mult = float(c.get('tp_atr_mult', 2.0))
        self.zone_ttl = int(c.get('zone_ttl_bars', 200))
        self.max_zones = int(c.get('max_zones', 40))
        self.paper_start_equity = float(c.get('paper_start_equity', 100.0))
        self.risk_percent = float(c.get('risk_percent', 2.0))
        self.max_fills = int(c.get('max_fills_per_zone', 1))
        self.cooldown_bars = int(c.get('cooldown_bars_after_exit', 3))
        risk_c = (config or {}).get('risk', {})
        self.max_sl_pct = float(risk_c.get('max_stop_loss_percent', 5.0)) / 100.0
        self.long_only = bool(c.get('long_only', False))
        # Trade zones only in the direction of the higher timeframe: buy
        # demand in an uptrend, sell supply in a downtrend. Backtested over
        # both windows, with an against-trend control to prove the filter
        # SELECTS rather than merely trades less ΓÇö against-trend came out at
        # -0.173 out-of-sample against +0.068 for with-trend.
        self.trend_filter = bool(c.get('trend_filter', True))
        self.trend_ema = int(c.get('trend_ema', 50))
        # Entries fill when placed or are cancelled (run_live step 1, and
        # run_paper takes them the same way). Config can turn it off.
        self.entry_fill_or_cancel = bool(c.get('entry_fill_or_cancel', True))
        # ---- V1 upgrades (2026-11-26). All default OFF: with these unset the
        # engine behaves exactly as it did before the upgrade.
        # U1: a second, bar-based TTL. 0 = off; only meaningful with FOC off.
        self.entry_ttl_bars = int(c.get('entry_ttl_bars', 0) or 0)
        # Entry timeframe, so entry_ttl_bars can be turned into hours. The
        # caller (main.py) runs the engine on config['timeframe'].
        self.timeframe_hours = timeframe_hours(
            (config or {}).get('timeframe', '1h'),
            float(c.get('timeframe_hours', 1.0) or 1.0))
        # U2: zone quality gate. 0 = off (no scoring, no extra cost).
        self.min_zone_score = int(c.get('min_zone_score', 0) or 0)
        # U3: chop filter on the entry timeframe. 0 = off.
        self.min_adx = float(c.get('min_adx', 0) or 0)
        self.adx_period = int(c.get('adx_period', 14) or 14)
        # U5: recorded in the upgrade stamp only (Gate 0 stopped the feature
        # before any code - see docs). Kept so a config can be stamped.
        self.partial_tp_r = float(c.get('partial_tp_r', 0) or 0)
        self.partial_tp_pct = float(c.get('partial_tp_pct', 50) or 50)
        # U4's switch lives in risk (one source of truth, main.py passes it to
        # paper; run_live reads it from the exchange config). Read here only
        # so every trade can be stamped with the rule it was opened under.
        self.break_even_r = float(risk_c.get('breakeven_at_r', 0) or 0)
        self._scorer = None      # lazily-built V2 scorer, only when U2 is on
        # All per-user state is keyed by (user_id, ...). One SupplyDemand
        # instance is shared by the whole engine, so a bare `pair` key would
        # let the first user in the cycle consume the bar for everyone else.
        self._last_bar = {}      # (user_id, pair) -> ts of the last bar judged
        self._zone_fills = {}    # (user_id, pair, kind, born_ts) -> fill count
        self._cooldown = {}      # (user_id, pair) -> ts to stay out until

    def _zone_scorer(self):
        """V2's 0-100 zone scorer, reused as-is (never a second formula).
        Built on first use, so with U2 off nothing from V2 is touched."""
        if self._scorer is None:
            from core.supply_demand_v2 import SupplyDemandV2
            # The scorer only needs its config + scoring helpers. The full
            # object is cheap and importing it here cannot create a cycle.
            self._scorer = SupplyDemandV2(self._config)
        return self._scorer

    def upgrades_stamp(self):
        """The new-rule flags active on this strategy, for `signal_metadata`.
        Empty when every upgrade is off - the baseline rows carry no extra
        key, so old and new trades stay separable (§3.4)."""
        up = {}
        if self.entry_at != 'mid':
            up['entry_at'] = self.entry_at
        if self.entry_ttl_bars > 0:
            up['entry_ttl_bars'] = self.entry_ttl_bars
        if self.min_zone_score > 0:
            up['min_zone_score'] = self.min_zone_score
        if self.min_adx > 0:
            up['min_adx'] = self.min_adx
        if self.break_even_r > 0:
            up['be_r'] = self.break_even_r
        if self.partial_tp_r > 0:
            up['partial'] = [self.partial_tp_r, self.partial_tp_pct]
        return up

    # ------------------------------------------------------------ zones

    def zones_for(self, df):
        """Rebuild the zone book from the candles in `df`.

        Deliberately stateless: the engine hands us the same 250-bar window
        every cycle, so recomputing is cheap and cannot drift out of step with
        the data the way a long-lived cache would.

        With the U2 zone-score gate ON, each zone also carries the metadata
        V2's scorer reads (departure strength, volume surge, ATR expansion,
        clean departure, sweep, touches) and the frame's structure state.
        With the gate OFF none of that is computed: the baseline book and its
        cost are unchanged.
        """
        n = len(df)
        self._zone_meta_ok = True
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

        scoring = self.min_zone_score > 0
        scorer = None
        open_px = volume = vol_ma = None
        all_swing_highs, all_swing_lows = [], []
        if scoring:
            try:
                import numpy as np
                open_px = df['open'].to_numpy(dtype=float)
                volume = (df['volume'].to_numpy(dtype=float)
                          if 'volume' in df.columns else np.zeros(n))
                vol_ma = np.empty(n)
                vol_ma[:20] = volume[:20].mean() if volume[:20].sum() > 0 else 1.0
                cumsum = np.cumsum(volume)
                for k in range(20, n):
                    vol_ma[k] = (cumsum[k] - cumsum[k - 20]) / 20.0
                for j in range(self.swing_len, n - self.swing_len):
                    wl2, wr2 = j - self.swing_len, j + self.swing_len + 1
                    if high[j] == high[wl2:wr2].max():
                        all_swing_highs.append((j, high[j]))
                    if low[j] == low[wl2:wr2].min():
                        all_swing_lows.append((j, low[j]))
                scorer = self._zone_scorer()
            except (KeyError, IndexError, ValueError, TypeError) as e:
                # No scorer input, no scored trade: check_entry fails closed.
                logger.warning(f"zone scoring unavailable: {type(e).__name__}: {e}")
                self._zone_meta_ok = False
                scoring = False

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
                    meta = {}
                    if scoring:
                        # Same inputs V2's zones_for computes, so the reused
                        # scorer sees exactly what it would score in V2.
                        check_end = min(p + sl + 1, n)
                        if kind == 'Supply':
                            departure_range = (high[p] - low[p:check_end].min()) / a20
                        else:
                            departure_range = (high[p:check_end].max() - low[p]) / a20
                        vol_at_pivot = volume[p] if p < n else 0
                        vol_avg = vol_ma[p] if p < n else 1.0
                        atr_lb = max(0, p - 50)
                        atr_median = float(pd.Series(atr20[atr_lb:p + 1]).median()) \
                            if p > atr_lb else a20
                        clean_departure = False
                        if p + 1 < n:
                            if kind == 'Supply':
                                clean_departure = (close[p + 1] < open_px[p + 1]
                                                   and close[p + 1] < zbot)
                            else:
                                clean_departure = (close[p + 1] > open_px[p + 1]
                                                   and close[p + 1] > ztop)
                        meta = {
                            'departure_strength': departure_range,
                            'volume_surge': (vol_at_pivot / vol_avg) if vol_avg > 0 else 0,
                            'atr_expansion': (a20 / atr_median) if atr_median > 0 else 1.0,
                            'clean_departure': clean_departure,
                            'sweep': scorer._detect_sweep_at_pivot(
                                kind, p, high, low, close, open_px,
                                all_swing_highs if kind == 'Supply' else all_swing_lows),
                            'touch_count': 0,
                            'first_touch_bar': -1,
                            'last_touch_bar': -1,
                        }
                    merged = False
                    for z in reversed([z for z in zones if not z['broken']]):
                        if z['type'] == kind and not z['broken'] \
                                and ztop >= z['bottom'] and zbot <= z['top']:
                            z['top'] = max(ztop, z['top'])
                            z['bottom'] = min(zbot, z['bottom'])
                            if scoring:
                                # Keep the stronger metadata, as V2 does.
                                if meta['departure_strength'] > z.get('departure_strength', 0):
                                    z['departure_strength'] = meta['departure_strength']
                                if meta['sweep'] and not z.get('sweep'):
                                    z['sweep'] = True
                            merged = True
                            break
                    if not merged:
                        # born_ts is a STABLE identity for the zone: the index
                        # shifts every cycle as the window slides, the bar's
                        # timestamp does not, so per-zone fill counts survive.
                        z = {'top': ztop, 'bottom': zbot, 'type': kind,
                             'broken': False, 'born': i, 'atr20': a20,
                             'born_ts': df['timestamp'].iloc[i],
                             # The pivot bar the zone was confirmed from
                             # (born = p + swing_len). Kept even with the gate
                             # off: it is identity, not extra maths.
                             'pivot_idx': p, 'born_bar': p}
                        if scoring:
                            z.update(meta)
                        zones.append(z)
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
                elif scoring and z['born'] < i:
                    # Touch tracking, exactly V2's rule.
                    touched = False
                    if z['type'] == 'Supply' and high[i] >= z['bottom'] and close[i] <= z['top']:
                        touched = True
                    elif z['type'] == 'Demand' and low[i] <= z['top'] and close[i] >= z['bottom']:
                        touched = True
                    if touched:
                        if z['last_touch_bar'] < i - 1:
                            z['touch_count'] += 1
                            if z['first_touch_bar'] < 0:
                                z['first_touch_bar'] = i
                        z['last_touch_bar'] = i

        active = [z for z in zones
                  if not z['broken'] and (n - 1) - z['born'] <= self.zone_ttl]
        if not scoring:
            return active
        out = _ZoneList(active)
        try:
            out.structure = scorer._analyze_structure(
                all_swing_highs, all_swing_lows, n)
        except Exception as e:
            logger.warning(f"zone structure unavailable: {type(e).__name__}: {e}")
            self._zone_meta_ok = False
        return out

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

    def check_entry(self, user_id, pair, df, htf_df=None, is_paper=False,
                    reject_cb=None):
        """Would a resting order at one of this pair's zones have filled on the
        last CLOSED bar? Returns a trade dict or None.

        Uses the last closed bar only ΓÇö the engine's dataframe already drops
        the bar in progress, so nothing here sees an unfinished candle.

        `reject_cb(payload, reason)` is optional and used only by the upgrade
        gates: it lets the caller record a gate rejection (LOW_ZONE_SCORE /
        LOW_ADX) in `signal_events` with the same fields an accepted signal
        carries. It can never change the decision - an exception in it is
        swallowed.
        """
        zones = self.zones_for(df)
        if not zones:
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

        # ---- U3: ADX(14) on the entry timeframe, once per call ----
        # Pair-level, not zone-level. Computed from the candles rather than
        # read from df['adx'] (the indicator pipeline omits it on short
        # frames); no usable read means no trade.
        adx_value = None
        adx_ok = True
        if self.min_adx > 0:
            adx_value = compute_adx(df, self.adx_period)
            if adx_value is None:
                logger.warning(f"[user {user_id}][{pair}] ADX_UNAVAILABLE "
                               f"(period {self.adx_period}) - no trade")
                return None
            adx_ok = adx_value >= self.min_adx
            if not adx_ok:
                logger.info(f"[user {user_id}][{pair}] LOW_ADX ({adx_value:.2f} < "
                            f"{self.min_adx:g}) - chop filter blocks the pair")

        # ---- U2: the zone scorer is V2's, reused, never a second formula ----
        scoring = self.min_zone_score > 0
        if scoring and not getattr(self, '_zone_meta_ok', True):
            logger.warning(f"[user {user_id}][{pair}] ZONE_SCORE_UNAVAILABLE - no trade")
            return None
        structure = getattr(zones, 'structure', None)

        def _reject(payload, reason):
            if reject_cb is None:
                return
            try:
                reject_cb(payload, reason)
            except Exception as e:
                logger.debug(f"[user {user_id}][{pair}] rejection record failed: {e}")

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
                import logging
                logging.getLogger('SD').info(f"[user {user_id}][{pair}] zone {zkey} at max fills, skipping")
                continue
            zmid = (z['top'] + z['bottom']) / 2.0
            # Only trade supply if long_only is false
            if z['type'] == 'Supply' and self.long_only:
                continue

            if z['type'] == 'Supply':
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

            zone_score = None
            if scoring:
                try:
                    zone_score = int(self._zone_scorer()._score_zone(
                        z, trend, structure, len(df))[0])
                except Exception as e:
                    # A scorer that cannot read this zone must not trade it.
                    logger.warning(f"[user {user_id}][{pair}] zone score failed "
                                   f"({type(e).__name__}) - zone skipped")
                    continue
                if zone_score < self.min_zone_score:
                    _reject({'pair': pair, 'side': side, 'entry_price': limit,
                             'stop_loss': stop, 'take_profit': target,
                             'entry_atr': atr, 'risk': risk,
                             'reward': abs(target - limit),
                             'signal_score': zone_score, 'zone_score': zone_score,
                             'zone': f"{z['type']} {z['bottom']:.6g}-{z['top']:.6g}",
                             'zone_low': float(z['bottom']),
                             'zone_high': float(z['top']),
                             'market_regime': trend,
                             'adx': adx_value,
                             'source_candle_time': str(bar_ts),
                             'upgrades': self.upgrades_stamp()},
                            f'LOW_ZONE_SCORE ({zone_score})')
                    continue

            if not adx_ok:
                # Every zone is blocked (ADX is pair-level), so one record is
                # written for the first zone that would otherwise have traded.
                _reject({'pair': pair, 'side': side, 'entry_price': limit,
                         'stop_loss': stop, 'take_profit': target,
                         'entry_atr': atr, 'risk': risk,
                         'reward': abs(target - limit),
                         'signal_score': zone_score,
                         'zone': f"{z['type']} {z['bottom']:.6g}-{z['top']:.6g}",
                         'zone_low': float(z['bottom']),
                         'zone_high': float(z['top']),
                         'market_regime': trend, 'adx': adx_value,
                         'source_candle_time': str(bar_ts),
                         'upgrades': self.upgrades_stamp()},
                        f'LOW_ADX ({adx_value:.2f})')
                return None

            # The fill happens mid-bar, so the remainder of this same bar can
            # take out the stop. Check it here ΓÇö but never the target, because
            # both levels sit inside one bar's range and price may have reached
            # the target on its way TO the order, before we were in.
            stopped = (side == 'SHORT' and hi >= stop) or \
                      (side == 'LONG' and lo <= stop)

            sig = {'pair': pair, 'side': side, 'entry_price': limit,
                   'stop_loss': stop, 'take_profit': target,
                   'entry_atr': atr, 'stopped_on_entry_bar': stopped,
                   'zone_key': zkey, 'reward': abs(target - limit),
                   'risk': risk,
                   'zone': f"{z['type']} {z['bottom']:.6g}-{z['top']:.6g}",
                   # The bounds as numbers. The text above is for people: at
                   # small prices it is written 1e-05-2e-05 and cannot be read back.
                   'zone_low': float(z['bottom']), 'zone_high': float(z['top']),
                   # V3.1 standardised metadata. signal_score stays None unless
                   # the U2 gate computed a score (so baseline rows are unchanged).
                   'signal_score': zone_score,
                   'entry_reason': (f"S&D {z['type']} zone "
                                    f"{z['bottom']:.6g}-{z['top']:.6g}, "
                                    f"HTF trend {trend or 'N/A'}"
                                    + (f", zone score {zone_score}/100"
                                       if zone_score is not None else "")),
                   'market_regime': trend,          # UP / DOWN from htf_trend()
                   }
            # §3.4 stamping: only when a new rule is actually active, so the
            # baseline metadata is byte-identical with every flag off.
            upgrade_stamp = self.upgrades_stamp()
            if upgrade_stamp:
                sig['upgrades'] = upgrade_stamp
            if adx_value is not None:
                sig['adx'] = adx_value
            return sig
        return None

    def record_fill(self, zone_key):
        self._zone_fills[zone_key] = self._zone_fills.get(zone_key, 0) + 1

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
               'signal_score', 'entry_reason', 'market_regime', 'rr', '_paper_rest'}
               
    meta = {
        "_schema_version": 1,
        "strategy": strategy_name
    }
    
    for key in ['rvol', 'volume_24h', 'volume_rank', 'pair_universe_size', 'zone_low', 'zone_high',
                'adx', 'upgrades', 'zone_score']:
        if key in sig:
            meta[key] = sig[key]
            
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
        out = json.dumps(meta, default=str)
        if len(out) <= 4000:
            return out
        # Still too long: something large sits under a key that is not on
        # the list above. Drop the largest remaining values, largest first,
        # until it fits; the bookkeeping keys and the schema are kept.
        keep = {'_schema_version', 'strategy', '_metadata_truncated',
                '_metadata_original_size', '_metadata_fields_removed'}
        for key in sorted((k for k in meta if k not in keep),
                          key=lambda k: len(json.dumps(meta[k], default=str)), reverse=True):
            del meta[key]
            removed.append(key)
            out = json.dumps(meta, default=str)
            if len(out) <= 4000:
                return out
        return json.dumps({'_schema_version': 1, 'strategy': str(strategy_name)[:64],
                           '_metadata_truncated': True, '_metadata_original_size': len(serialized)})
        
    except Exception as e:
        return json.dumps({
            "_schema_version": 1,
            "strategy": strategy_name,
            "_metadata_error": f"serialization_failed: {str(e)}"
        })

def _bracket_state(info):
    """Normalise fetch_order_status() output to one of
    'open' | 'closed' | 'stale' | 'gone' | 'unknown'. Anything that is not a
    recognisable answer is 'unknown' - never 'missing'."""
    if not isinstance(info, dict):
        return 'unknown'
    st = (info.get('status') or '').lower()
    if st in ('open', 'closed', 'stale', 'gone', 'unknown'):
        return st
    if st in ('canceled', 'cancelled', 'expired', 'rejected'):
        return 'stale'
    return 'unknown'


def _same_level(a, b):
    """Equality for two values already rounded to exchange precision: a
    relative tolerance absorbs float noise, never a whole precision step."""
    import math
    return math.isclose(float(a), float(b), rel_tol=1e-9, abs_tol=1e-12)


# The range the dashboard accepts for an account's "Risk per trade (%)".
USER_RISK_MIN, USER_RISK_MAX = 0.1, 5.0


def user_risk_percent(value):
    """An account's risk_per_trade_percent as a usable sizing figure, or None.

    Only a finite number inside the range the dashboard accepts is used.
    Anything else - unset, text, a bool, NaN, an infinity, out of range - is
    None, and the entry is sized from the strategy's own risk_percent. Never
    raises: a stored value that cannot be read must not cost the account its
    runtime, which is also what manages the positions it already holds.
    """
    if value is None or isinstance(value, bool):
        return None
    try:
        pct = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(pct) or not (USER_RISK_MIN <= pct <= USER_RISK_MAX):
        return None
    return pct


def _sizing_risk_percent(sd, risk_percent):
    """The risk % entries are sized with: the account's own figure when the
    caller passed a usable one, the strategy's otherwise. Checked again here,
    at the point of use, so no caller can size from an unchecked figure. The
    strategy object is shared by every account and is only ever read."""
    pct = user_risk_percent(risk_percent)
    return sd.risk_percent if pct is None else pct


def _amount_usable(amount):
    """A size that may be sent as an order or written as a trade: a finite
    number above zero. NaN compares False with everything, so on its own it
    passes every minimum-notional and margin check."""
    try:
        return math.isfinite(amount) and amount > 0
    except TypeError:
        return False


def slots_within_total_risk(max_open, risk_pct, max_total_stop_risk_pct):
    """Open slots allowed so that every position stopping out at once loses at
    most `max_total_stop_risk_pct` of equity (owner rule 2026-10-28: 10 %).
    3 % per trade -> 3 slots, 2 % -> 5. Never below 1; 0/None turns it off."""
    try:
        if not max_total_stop_risk_pct or max_total_stop_risk_pct <= 0 or not risk_pct or risk_pct <= 0:
            return int(max_open)
        # A NaN risk unit or cap would make the floor division NaN and
        # int(NaN) raise, which used to fall back to the FULL slot count -
        # i.e. a broken config silently disabled the exposure cap. Unusable
        # numbers mean ONE slot, the strictest reading.
        if not (math.isfinite(float(risk_pct)) and math.isfinite(float(max_total_stop_risk_pct))):
            return 1
        return max(1, min(int(max_open), int(max_total_stop_risk_pct // risk_pct)))
    except (TypeError, ValueError):
        return 1


def fit_notional_to_margin(notional, leverage, margin_limit, min_notional):
    """The notional that fits `margin_limit` at `leverage`, or None.

    A signal whose planned size needs more margin than a cap allows used to be
    rejected outright, so a small wallet ($10) could trade almost nothing. It
    is now taken SMALLER - the risk only goes down - as long as what is left
    still meets the exchange minimum."""
    # Fail closed: an unusable input must never return a size, because the
    # caller treats a number as "this is what you may trade". A NaN notional
    # used to flow straight through, and a NaN minimum disabled the floor.
    if not (leverage and margin_limit and margin_limit > 0):
        return None
    for name, value in (('notional', notional), ('leverage', leverage),
                        ('margin_limit', margin_limit),
                        ('min_notional', min_notional)):
        value = float(value)
        if not math.isfinite(value):
            return None
    if notional <= 0:
        return None
    fit = margin_limit / (1 + 2 * TAKER_FEE) * leverage
    if not math.isfinite(fit) or fit < min_notional:
        return None
    return min(notional, fit)


def _reject_invalid_amount(db, sig_evt, user_id, pair, amount, mode):
    """Record and log an entry blocked because its size is not usable.

    INVALID_AMOUNT is its own code: the size was NaN, an infinity, zero or
    negative, which is not the same thing as "under the minimum order size"
    or "worked out to zero". The log line carries the size itself and nothing
    about the account."""
    logger.warning(f"[user {user_id}][SD {mode}] {pair} entry blocked: computed size "
                   f"{amount!r} is not a finite number above zero")
    try:
        if sig_evt:
            db.update_signal_event(sig_evt['id'], 'REJECTED', rejection_reason='INVALID_AMOUNT')
    except Exception:
        pass


def entry_client_id(trade_id):
    """The identity an entry order carries on the exchange. It is made from
    the trade row, which is written BEFORE the order is sent, so an order
    whose reply was lost can be found again - and no other order, however
    alike in side, size and price, can be mistaken for it."""
    return f'vze{int(trade_id)}'


def run_live(sd, user_id, db, market, exchange, equity, notifier=None,
             max_open=3, min_notional=5.0, can_enter=True, strategy_name='supply_demand',
             max_margin_utilization_pct=50.0, max_margin_per_trade_pct=10.0,
             margin_reserve_pct=5.0, entry_hold=None, risk_percent=None,
             liq_stop_buffer=0.2, maintenance_margin_rate=0.005,
             max_same_side_positions=None, max_total_stop_risk_pct=None,
             timeframe_s=3600, cancel_pending_reason=None):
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
    max_open = slots_within_total_risk(max_open, _sizing_risk_percent(sd, risk_percent),
                                       max_total_stop_risk_pct)

    # Initialised once, here, and never reset: every step below can raise it,
    # and the caller (main.py) turns it into a persisted SAFE_MODE. It used to
    # be reset to None after step 1, silently discarding AMBIGUOUS_LOST_ORDER
    # and UNTRACKED_POSITION_FROM_LOST_ORDER. The first reason wins so the one
    # recorded is the earliest fault; every reason is still logged.
    safe_mode_trigger = None
    # Trades emergency-flattened in THIS cycle. Their row stays OPEN until
    # step 0 settles it next cycle, so step 2 must not protect them again.
    flattened = set()
    # SL/TP ids placed during THIS cycle. Binance's algo service can report a
    # just-created order as not found for a moment (seen live: -2013 about
    # 0.3 s after a successful placement, on AGLD/KITE/MAGIC/KAS), so for
    # these ids a 'gone' is propagation lag, not a verdict.
    placed_now = set()
    # Trades whose entry fill was settled in THIS cycle. The position list
    # was read before that, so it cannot be used to resize them.
    promoted_now = set()

    def _notify(send, *args, **kwargs):
        """A report is never allowed to interrupt order management: a card
        that cannot be sent is logged and the cycle carries on."""
        try:
            return send(*args, **kwargs)
        except Exception as e:
            logger.error(f"[user {user_id}][SD LIVE] notification failed - {type(e).__name__}: {str(e)[:150]}")
            errors.append(f'notification failed - {type(e).__name__}')
            return None

    def _place_entry(pair, side, amount, price, trade_id):
        """The limit entry, carrying its row's identity when the adapter can send one."""
        try:
            import inspect
            takes_id = 'client_id' in inspect.signature(exchange.place_limit_entry).parameters
        except (TypeError, ValueError):
            takes_id = False
        if takes_id:
            return exchange.place_limit_entry(pair, side, amount, price, client_id=entry_client_id(trade_id))
        return exchange.place_limit_entry(pair, side, amount, price)

    def _settle_partial(pair, order_id, amt, avg):
        """An entry that is part filled and still open: cancel the rest and say
        what is known. Returns (amount, avg, remainder_may_be_live).

        The filled part is a position whatever happens to the rest, so a
        cancel that fails, times out or cannot be confirmed never holds its
        protection back: the amount returned is at least what was already
        confirmed filled, and the caller records and protects it now. Step
        1.4 keeps cancelling the rest and takes in anything more it fills."""
        known_amt, known_avg = amt, avg
        cancelled = False
        try:
            cancelled = bool(exchange.cancel_entry_order(pair, order_id))
        except Exception as e:
            errors.append(f'{pair}: remainder cancel raised - {type(e).__name__}')
        status2, amt2, avg2 = 'unknown', 0.0, None
        if cancelled:
            try:
                status2, amt2, avg2 = exchange.fetch_entry_order(pair, order_id)
            except Exception as e:
                errors.append(f'{pair}: order re-read raised - {type(e).__name__}')
        if status2 in ('open', 'closed') and amt2 > known_amt:
            known_amt, known_avg = amt2, (avg2 or known_avg)     # more filled while cancelling
        if cancelled and status2 == 'closed':
            return known_amt, known_avg, False
        logger.warning(f"[user {user_id}][SD LIVE] {pair} order {order_id}: {known_amt} filled and the rest "
                       f"could not be confirmed cancelled (cancel {'sent' if cancelled else 'FAILED'}, state "
                       f"'{status2}') - the filled part is recorded and protected now; the rest is retried")
        errors.append(f'{pair}: partial fill {known_amt} protected; remainder of {order_id} not confirmed cancelled')
        return known_amt, known_avg, True


    def _read_positions():
        """{symbol: size} of what is open on the exchange. Raises when the
        list cannot be trusted: a reply that is not a list (None is "could
        not be read", never "nothing open") or a size that is not a number."""
        rows = exchange.fetch_positions_cached(max_age_s=0)
        if not isinstance(rows, (list, tuple)):
            raise ValueError(f'position read returned {type(rows).__name__}, not a list')
        out = {}
        for p in rows:
            size = abs(float(p.get('contracts') or 0))
            if not math.isfinite(size):
                raise ValueError('a position size is not a finite number')
            if size > 0:
                out[exchange.normalize_symbol(p.get('symbol', ''))] = size
        return out

    def _bracket_status(oid, pair):
        """_bracket_state() of an SL/TP id. 'gone' for an id placed in this
        same cycle is reported as 'unknown': nothing is flattened or
        re-placed on it, the id stays stored, and the next cycle's check -
        where 'gone' is definitive again - decides."""
        st = _bracket_state(exchange.fetch_order_status(oid, pair))
        if st == 'gone' and str(oid) in placed_now:
            logger.warning(f"[user {user_id}][SD LIVE] {pair} order {oid} was placed this cycle but is "
                           f"not visible yet (exchange propagation) - unverified, re-checked next cycle")
            return 'unknown'
        return st

    def _lev(pair):
        """Leverage for the trade card. Reporting must never be able to break
        execution, so an unreadable value is simply left off the card."""
        try:
            return exchange.get_leverage(pair)
        except Exception:
            return None

    def _flag_safe(reason):
        nonlocal safe_mode_trigger
        logger.warning(f"[user {user_id}][SD LIVE] SAFE_MODE requested: {reason}")
        errors.append(f'SAFE_MODE: {reason}')
        if safe_mode_trigger is None:
            safe_mode_trigger = reason

    def bracket(trade_row):
        """Attach stop and target to a position that has none, idempotently."""
        try:
            # 1. Check if bracket orders already exist via fetch_order_status,
            #    which handles BOTH regular AND algo orders (the old
            #    fetch_open_orders could never see algo orders on Binance).
            #    Only a DEFINITIVE answer (stale / closed / gone) replaces an
            #    existing order; 'unknown' keeps it - replacing a stop that may
            #    still be live would leave two stops on the book.
            existing_sl = trade_row.get('stop_order_id')
            existing_tp = trade_row.get('tp_order_id')

            for kind in ('SL', 'TP'):
                oid = existing_sl if kind == 'SL' else existing_tp
                if not oid:
                    continue
                st = _bracket_status(oid, trade_row['pair'])
                if st in ('stale', 'closed', 'gone'):
                    if kind == 'SL':
                        existing_sl = None
                    else:
                        existing_tp = None
                elif st == 'unknown':
                    logger.warning(f"[user {user_id}][SD LIVE] trade #{trade_row['id']} {trade_row['pair']} "
                                   f"{kind} {oid}: state could not be verified - kept, no replacement")

            sl_id = existing_sl
            if not sl_id:
                sl = exchange.place_stop_loss_order(
                    trade_row['pair'], trade_row['side'], trade_row['amount'],
                    trade_row['stop_loss'])
                sl_id = sl.get('id') if isinstance(sl, dict) else sl
                if sl_id:
                    placed_now.add(str(sl_id))
                
            # The stop's id is written down the moment it exists - before the
            # target is sent. A crash or a failure while the target is placed
            # must not leave a live stop the bot has no record of.
            db.update_stop_loss(trade_row['id'], trade_row['stop_loss'], sl_id)
            # update_stop_loss swallows write failures by design, so "sent"
            # is not "recorded". Read the id back: a stop the book cannot
            # name is a stop the book cannot manage, renew or cancel - it
            # must be treated exactly like a stop that failed to place.
            read_ok, stored_id = _persisted_stop_order_id(db, trade_row['id'])
            if sl_id and read_ok and stored_id != str(sl_id):
                raise Exception(
                    f"stop order id {sl_id} could not be persisted to the book")

            # Journal the protection identity before the target is sent. If
            # the journal cannot be written, the in-memory book and the venue
            # may disagree after a restart, so this cycle stops adding risk and
            # requests safe mode. The stop id is already persisted above, so
            # the next cycle adopts it instead of placing a duplicate.
            if sl_id:
                try:
                    acct = None
                    get_acct = getattr(exchange, 'fetch_venue_account_id', None)
                    if get_acct is not None:
                        acct = get_acct()
                    journal = getattr(db, 'record_venue_events', None)
                    if journal is not None:
                        journal(
                            trade_row['id'], acct,
                            getattr(exchange, 'exchange_id', None),
                            trade_row['pair'], 'protection',
                            {f'stop:{sl_id}': {'order': str(sl_id), 'kind': 'stop',
                                               'pair': trade_row['pair']}},
                        )
                except Exception as e:
                    logger.error(f"[user {user_id}][SD LIVE] {trade_row['pair']} "
                                 f"protection journal failed: {type(e).__name__}: {e}")
                    _flag_safe('PROTECTION_UNVERIFIED')
                    errors.append(f"{trade_row['pair']}: protection journal failed "
                                  f"({type(e).__name__}) - safe mode")
                    return {'status': 'error', 'reason': 'protection_unverified'}

            tp_id = existing_tp
            if not tp_id:
                try:
                    tp = exchange.place_take_profit_order(
                        trade_row['pair'], trade_row['side'], trade_row['amount'],
                        trade_row['take_profit'])
                    tp_id = tp.get('id') if isinstance(tp, dict) else tp
                    if tp_id:
                        placed_now.add(str(tp_id))
                except Exception as e:
                    errors.append(f"{trade_row['pair']}: target failed — {e}")
                    
            if tp_id and hasattr(db, 'set_tp_order_id'):
                db.set_tp_order_id(trade_row['id'], tp_id)
                
            # Post-bracket verification using fetch_order_status (algo-aware).
            # The old code used fetch_open_orders which NEVER returns algo
            # orders, causing every SL verification to fail.
            sl_state = _bracket_status(sl_id, trade_row['pair']) if sl_id else 'missing'
            # The target is read on its own. A failure to read the TARGET says
            # nothing about the STOP: inside the same try, a target lookup that
            # timed out was reported as a failed stop and a position with a
            # verified live stop was emergency-closed.
            try:
                tp_state = _bracket_status(tp_id, trade_row['pair']) if tp_id else 'missing'
            except Exception as e:
                tp_state = 'unknown'
                logger.warning(f"[user {user_id}][SD LIVE] trade #{trade_row['id']} {trade_row['pair']} "
                               f"TP {tp_id}: state read failed ({type(e).__name__}) - treated as unverified")

            if sl_state == 'unknown':
                # The exchange gave this stop an id, but reading it back
                # failed: it is not proven missing, so do NOT flatten. The id
                # is stored; step 1.5 re-checks it next cycle and only a
                # definitive stale/closed/gone answer leads to re-placement.
                logger.warning(f"[user {user_id}][SD LIVE] trade #{trade_row['id']} {trade_row['pair']} "
                               f"SL {sl_id} placed but state could not be verified - not flattening, "
                               f"re-checked next cycle")
                errors.append(f"{trade_row['pair']}: SL {sl_id} unverified - re-checked next cycle")
                return 'sl_unverified'
            if sl_state != 'open':
                raise Exception(f"Post-bracket verification failed: SL {sl_state} on exchange.")
            if trade_row.get('take_profit') and tp_state != 'open':
                if tp_state == 'unknown':
                    # Stop verified; the target has an id but could not be
                    # read back. Keep it - step 1.5 re-checks next cycle.
                    logger.warning(f"[user {user_id}][SD LIVE] trade #{trade_row['id']} {trade_row['pair']} "
                                   f"TP {tp_id} state could not be verified - kept, re-checked next cycle")
                    errors.append(f"{trade_row['pair']}: TP {tp_id} unverified - re-checked next cycle")
                    return 'tp_unverified'
                # The stop is live and verified, so the position is protected;
                # only the target is missing. Step 2 retries it every cycle.
                logger.error(f"[user {user_id}][SD LIVE] {trade_row['pair']} "
                             f"stop verified but TARGET missing - will retry")
                errors.append(f"{trade_row['pair']}: TP missing (SL verified) - retrying next cycle")
                return 'tp_failed'

            bracketed.append(trade_row['pair'])
            logger.info(f"[user {user_id}][SD LIVE] bracketed "
                        f"{trade_row['pair']} sl {trade_row['stop_loss']:.6g} "
                        f"tp {trade_row['take_profit']:.6g} (verified)")
            return 'ok'
        except Exception as e:
            logger.critical(f"[user {user_id}][SD LIVE] {trade_row['pair']} IS "
                            f"OPEN WITHOUT A STOP — bracket failed: {e}")
            errors.append(f"CRITICAL: {trade_row['pair']} STOP FAILED — {e}")
            return 'sl_failed'

    def protect(trade_row):
        """bracket(), and if the STOP could not be placed and verified, never
        leave the position naked: flatten it with the existing reduceOnly
        close_position() and raise SAFE_MODE.

        If the flatten works, step 0 of the next cycle sees the position gone
        and closes the row from the real fill (and cancels any half-bracket),
        the same path as an exchange-side stop. If it fails, SAFE_MODE blocks
        new entries while step 2 keeps retrying the stop every cycle, and the
        SAFE alert tells the operator a position is exposed.
        """
        result = bracket(trade_row)
        if result != 'sl_failed':
            return result
        pair = trade_row['pair']
        closed = False
        try:
            closed = bool(exchange.close_position(pair, trade_row['side'],
                                                  trade_row['amount']))
        except Exception as e:
            errors.append(f'CRITICAL: {pair} emergency close raised - {e}')
        if closed:
            logger.critical(f"[user {user_id}][SD LIVE] {pair} had no verified "
                            f"stop - EMERGENCY CLOSED (reduceOnly)")
            _flag_safe('UNPROTECTED_POSITION_FLATTENED')
            flattened.add(trade_row['id'])
        else:
            logger.critical(f"[user {user_id}][SD LIVE] {pair} has no verified "
                            f"stop AND the emergency close failed - EXPOSED")
            _flag_safe('UNPROTECTED_POSITION_CLOSE_FAILED')
        return result

    # ---- -1. finish cancelled-bracket cleanup left by an earlier cycle ----
    try:
        for row in (db.get_pending_cleanup(user_id=user_id) or []):
            ok = True
            for oid in (row.stop_order_id, row.tp_order_id,
                        getattr(row, 'be_stop_order_id', None)):
                if not oid:
                    continue
                try:
                    if exchange.cancel_order(oid, row.pair) is False:
                        st = None
                        try:
                            st = _bracket_state(
                                exchange.fetch_order_status(oid, row.pair))
                        except Exception:
                            pass
                        if st not in ('gone', 'closed'):
                            raise RuntimeError('venue refused cancellation')
                except Exception as e:
                    ok = False
                    errors.append(f'{row.pair}: leftover order {oid} cancel failed - check the exchange')
                    logger.error(f"[user {user_id}][SD LIVE] cleanup retry {oid} failed - {type(e).__name__}")
                    break
            if ok:
                db.complete_cleanup(row.id)
    except Exception as e:
        errors.append(f'cleanup queue unreadable - {type(e).__name__}')

    # ---- 0. positions that closed on the exchange ----
    # The bracket lives on Binance, so a stop or target fills without the bot
    # doing anything ΓÇö and nothing else reconciles these. `reconcile_open_trades`
    # runs through _ScopedDB, which yields mean-reversion rows only, so a
    # supply/demand row would otherwise sit OPEN for ever: blocking new trades
    # on that pair and counting against max_open. Seen live on the first real
    # trade (PAXG stopped out, row still OPEN an hour later).
    try:
        live_syms = _read_positions()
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
            fees = None
            d = 1.0 if t.side == 'LONG' else -1.0
            fills_gross = fills_fees = None
            exact_fills = exact_opened = exact_closed = None
            try:
                # Futures fills live under the settled contract symbol
                # ('BTC/USDT:USDT'), not the bare pair: querying the raw
                # pair silently resolved to the SPOT market, returned no
                # fills, and the row was then closed on the stop price
                # instead of the real exit (a fabricated loss).
                closing = 'sell' if t.side == 'LONG' else 'buy'
                entry_ms = None
                et = getattr(t, 'entry_time', None)
                if et is not None:
                    if getattr(et, 'tzinfo', None) is None:
                        et = et.replace(tzinfo=timezone.utc)
                    entry_ms = int(et.timestamp() * 1000)
                _symbol = t.pair
                try:
                    _symbol = exchange.get_exchange_symbol(t.pair) or t.pair
                except Exception:
                    pass
                # Ask for the fills of THIS position's life. Without `since`
                # ccxt returns the OLDEST page of the account's history, so
                # the closing fill was never in the window and the row was
                # closed on the stop price instead of the real exit.
                _since = max(0, entry_ms - 60000) if entry_ms else None
                fills = (exchange.exchange.fetch_my_trades(_symbol, _since, 200)
                         or [])
                outs = [f for f in fills if f.get('side') == closing
                        and (entry_ms is None or f.get('timestamp') is None
                             or int(f.get('timestamp') or 0) >= entry_ms - 1000)]
                if not outs:
                    # The venue says the position is gone but published no
                    # closing fill for it. Closestop, TP or a reduced fill is
                    # not evidence that the stop was hit; finalise nothing and
                    # retry when the history can answer. (A guessed stop exit
                    # is a fabricated loss.)
                    errors.append(
                        f'{t.pair}: position gone but no closing fill in the '
                        'venue history - row stays OPEN, retried next cycle')
                    continue
                if outs:
                    # A position can leave in several fills at different
                    # prices. The LAST fill's price is not the position's
                    # exit: the realised exit is the volume-weighted average
                    # of the closing fills, and the realised cost is the fees
                    # those fills actually charged - not an estimate.
                    amounts = [float(f.get('amount') or 0.0) for f in outs]
                    total = sum(amounts)
                    if len(outs) == 1:
                        exit_px = float(outs[0]['price'])
                    elif total > 0:
                        exit_px = sum(float(f['price']) * a
                                      for f, a in zip(outs, amounts)) / total
                    # The closing fills are the ledger's evidence: the
                    # lifecycle P&L is booked from what the fills say closed,
                    # not from the row's (possibly reduced) amount. Fees are
                    # the round-trip taker estimate over the FILLS' own
                    # quantities - a row whose amount was reduced during its
                    # life (partial management) must not shrink the lifecycle
                    # P&L or its fee basis.
                    fills_gross = sum((float(f['price']) - float(t.entry_price))
                                      * a for f, a in zip(outs, amounts)) * d
                    close_notional = sum(float(f['price']) * a
                                         for f, a in zip(outs, amounts))
                    fills_fees = (float(t.entry_price) * total
                                  + close_notional) * TAKER_FEE
                    # Exact evidence: when both the entry order and a
                    # protective order are known and every assigned fill is
                    # still in the venue history, settle from the fills
                    # themselves (actual entry/exit fees, true VWAP). If the
                    # history is incomplete, keep the conservative estimate
                    # above rather than guessing or stranding the row.
                    ids = {str(x) for x in (getattr(t, 'entry_order_id', None),
                                            getattr(t, 'stop_order_id', None),
                                            getattr(t, 'tp_order_id', None),
                                            getattr(t, 'be_stop_order_id', None))
                           if x}
                    has_entry_fill = any(
                        str(f.get('order')) == str(t.entry_order_id)
                        for f in fills if t.entry_order_id
                    )
                    # Binance turns a protective conditional order into a NEW
                    # child market order, so the closing fill never carries the
                    # algo id held on the row. Requiring an id match here made
                    # this branch unreachable on the real venue and left every
                    # stop/target settled on estimated fees. Bind the child
                    # fills to this row by quantity instead: take them in time
                    # order (deduplicated by event id) until the row's amount
                    # is accounted for, so unrelated fills are not pulled in.
                    target_qty = abs(float(t.amount or 0))
                    seen_ids, picked, cum = set(), [], 0.0
                    for f in sorted(outs, key=lambda x: int(x.get('timestamp') or 0)):
                        fid = str(f.get('id'))
                        if fid in seen_ids:
                            continue
                        seen_ids.add(fid)
                        picked.append(f)
                        cum += float(f.get('amount') or 0)
                        if target_qty and cum >= target_qty - 1e-12:
                            break
                    child_ids = {str(f.get('order')) for f in picked if f.get('order')}
                    has_exit_fill = bool(child_ids)
                    if ids and has_entry_fill and has_exit_fill:
                        assigned = ids | child_ids
                        try:
                            from core.execution_settlement import (IncompleteSettlement,
                                                                   executions,
                                                                   summarize)
                            quote = t.pair.split('/')[-1]
                            exact_fills = executions(fills, assigned, quote)
                            exact = summarize(exact_fills, t.side)
                            exit_px, fills_gross, fills_fees = (
                                float(exact[0]), float(exact[1]), float(exact[2]))
                            exact_opened, exact_closed = exact[3], exact[4]
                            acct = None
                            get_acct = getattr(exchange, 'fetch_venue_account_id', None)
                            if get_acct is not None:
                                acct = get_acct()
                            journal = getattr(db, 'record_venue_events', None)
                            if journal is not None:
                                journal(
                                    t.id, acct, getattr(exchange, 'exchange_id', None),
                                    t.pair, 'fill',
                                    {f.event_id: {'order': f.order_id,
                                                  'timestamp': f.timestamp,
                                                  'side': f.side,
                                                  'quantity': str(f.quantity),
                                                  'price': str(f.price),
                                                  'fee': str(f.fee)}
                                     for f in exact_fills},
                                )
                            logger.info(f"[user {user_id}][SD LIVE] {t.pair} "
                                        'settled from exact assigned fills')
                        except IncompleteSettlement as e:
                            db.mark_settlement_unsettled(t.id)
                            errors.append(f'{t.pair}: settlement evidence '
                                          f'incomplete ({e}) - row stays OPEN')
                            continue
                        except Exception:
                            pass
            except Exception as e:
                # A history outage must not finalise the P&L on a guessed
                # price: the row stays OPEN and the read is retried next
                # cycle, when the exchange can answer again.
                errors.append(f'{t.pair}: could not read the closing fill - '
                              f'{e}; row stays OPEN, retried next cycle')
                continue
            if t.take_profit and t.stop_loss:
                # Name it by which level it landed nearer.
                reason = ('Take Profit'
                          if abs(exit_px - t.take_profit) < abs(exit_px - t.stop_loss)
                          else 'Stop Loss')
            if fills_gross is not None:
                # The closing fills are the ledger's evidence: book what they
                # actually did, not what the (possibly reduced) row claims.
                gross, fees = fills_gross, fills_fees
            else:
                gross = (exit_px - t.entry_price) * t.amount * d
                fees = (t.entry_price + exit_px) * t.amount * TAKER_FEE
            # Settled funding belongs to the trade's realized result: the
            # wallet already paid it, so a ledger that books only price and
            # fees overstates every carrying cost's absence. Signed amounts
            # (negative = paid) are imported once per event id, scoped to the
            # trade's symbol, quote currency and entry window.
            funding_cash = 0.0
            events = []
            quote = t.pair.split('/')[-1] if '/' in t.pair else None
            entry_ms = None
            entry_time = getattr(t, 'entry_time', None)
            if entry_time is not None:
                dt = entry_time
                if getattr(dt, 'tzinfo', None) is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                entry_ms = int(dt.timestamp() * 1000)
            if exact_opened is not None:
                entry_ms = exact_opened
            try:
                exit_ms = int(exact_closed) if exact_closed is not None else int(
                    datetime.now(timezone.utc).timestamp() * 1000)
            except (TypeError, ValueError):
                exit_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
            fetch_funding = (getattr(exchange, 'fetch_funding_history', None)
                             or getattr(getattr(exchange, 'exchange', None),
                                        'fetch_funding_history', None))
            if fetch_funding is not None:
                try:
                    # V14 (audit H1, related-module variant): the call had no
                    # arguments, so an adapter whose signature requires
                    # (symbol, since, limit) - the Gate handler - raised
                    # TypeError on every close and its funding was silently
                    # dropped. Ask for the trade's own window with whatever
                    # the adapter accepts.
                    import inspect as _inspect
                    try:
                        _params = _inspect.signature(fetch_funding).parameters
                    except (TypeError, ValueError):
                        _params = {}
                    _now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
                    _since = entry_ms if entry_ms is not None else (
                        _now_ms - 7 * 24 * 3600 * 1000)
                    _kwargs = {}
                    if 'symbol' in _params:
                        _kwargs['symbol'] = t.pair
                    if 'since' in _params:
                        _kwargs['since'] = _since
                    if 'limit' in _params:
                        _kwargs['limit'] = 200
                    events = fetch_funding(**_kwargs) or []
                except Exception as e:
                    # Best effort: a venue whose funding endpoint cannot be
                    # read must still settle - stranding an exchange-closed
                    # position on a supplementary cashflow read would leave
                    # its remaining bracket resting for ever. The omission is
                    # logged loudly every time it happens.
                    errors.append(f'{t.pair}: funding history unreadable '
                                  f'({type(e).__name__}) - booked without '
                                  'funding cashflow')
                    events = []
                seen_ids = set()
                for ev in events:
                    if not isinstance(ev, dict):
                        continue
                    if (ev.get('symbol')
                            and str(ev['symbol']).split(':', 1)[0] != t.pair):
                        continue
                    if ev.get('currency') and quote and ev['currency'] != quote:
                        continue
                    eid = ev.get('id')
                    if eid is not None:
                        if eid in seen_ids:
                            continue
                        seen_ids.add(eid)
                    ts = ev.get('timestamp')
                    if ts is not None and entry_ms is not None and int(ts) < entry_ms:
                        continue
                    if ts is not None and exit_ms is not None and int(ts) > exit_ms:
                        # A settlement that happened after the position was
                        # closed is not this trade's carrying cost.
                        continue
                    amt = ev.get('amount')
                    if amt is None:
                        continue
                    amt = float(amt)
                    if not math.isfinite(amt):
                        errors.append(f'{t.pair}: non-finite funding event '
                                      'ignored - row stays OPEN, retried next cycle')
                        funding_cash = None
                        break
                    funding_cash += amt
                if funding_cash is None:
                    continue
            schedule_fn = getattr(exchange, 'fetch_settlement_schedule', None)
            if schedule_fn is not None and exact_fills:
                try:
                    from core.execution_settlement import (IncompleteSettlement,
                                                           funding_events,
                                                           require_funding)
                    quote = t.pair.split('/')[-1]
                    schedule = schedule_fn(t.pair)
                    cash = funding_events(events, t.pair, exact_opened,
                                          exact_closed, quote)
                    require_funding(schedule, cash, exact_fills, t.side,
                                    exact_opened, exact_closed)
                except IncompleteSettlement as e:
                    db.mark_settlement_unsettled(t.id)
                    errors.append(f'{t.pair}: funding evidence incomplete '
                                  f'({e}) - row stays OPEN')
                    continue
            realized = gross - fees + funding_cash
            # The close is the destructive bookkeeping step: everything after
            # it (cancelling the surviving bracket half, cooldown) must only
            # run once the close is actually recorded. If it fails, the row
            # stays OPEN and is RETRIED next cycle - cancelling the stop on a
            # failed close would leave the position's protection gone and its
            # record still open, with no way back.
            try:
                closed_row = db.close_trade(t.id, exit_px, realized, reason,
                                        fees=fees)
            except Exception as e:
                errors.append(f'{t.pair}: close failed ({type(e).__name__}) - '
                              'row stays OPEN, retried next cycle')
                continue
            if not closed_row:
                errors.append(f'{t.pair}: close did not record - row stays OPEN, '
                              'retried next cycle')
                continue
            # The protective order that fired is the closing order. It is
            # already consumed, so cleanup must not try to cancel it; the other
            # half of the bracket is the one still resting.
            exit_oid = t.stop_order_id if reason == 'Stop Loss' else t.tp_order_id
            already_closed = bool(closed_row.get('already_closed'))
            if notifier and closed_row and not already_closed:
                # The protective order that fired is the id worth reporting;
                # a close from anywhere else has none.
                _notify(notifier.notify_trade_close, closed_row, realized, reason,
                                            'LIVE', db=db, balance=equity,
                                            exchange=exchange, fee=fees, order_id=exit_oid)
            # Whichever half of the bracket did not fire is still resting and
            # would trigger against the NEXT position on this symbol. The
            # break-even stop, if one was mid-swap, is in the same position.
            cleanup_ok = True
            for oid in (t.stop_order_id, t.tp_order_id, getattr(t, 'be_stop_order_id', None)):
                if oid:
                    try:
                        if exchange.cancel_order(oid, t.pair) is False:
                            st = None
                            try:
                                st = _bracket_state(
                                    exchange.fetch_order_status(oid, t.pair))
                            except Exception:
                                pass
                            if st not in ('gone', 'closed'):
                                raise RuntimeError('venue refused cancellation')
                    except Exception as e:
                        # Not silent: an order left resting would fire against the
                        # next position on this symbol. Stop here and retry the
                        # whole cleanup next cycle instead of skipping to the
                        # other half and leaving the first order unverified.
                        cleanup_ok = False
                        logger.error(f"[user {user_id}][SD LIVE] {t.pair} leftover order {oid} "
                                     f"could not be cancelled - {type(e).__name__}: {str(e)[:150]}")
                        errors.append(f'{t.pair}: leftover order {oid} cancel failed - check the exchange')
                        break
            if cleanup_ok:
                db.complete_cleanup(t.id)
            sd.start_cooldown(user_id, t.pair,
                              (market.get(t.pair) or {}).get('df'))
            reconciled.append(t.pair)
            logger.info(f"[user {user_id}][SD LIVE] {t.pair} closed on the "
                        f"exchange - {reason} @ {exit_px:.6g}, "
                        f"PnL ${realized:+.4f} (funding {funding_cash:+.4f})")

    # ---- 1. settle resting orders ----
    pending = [t for t in db.get_pending_trades(user_id=user_id, strategy=strategy_name)
               if not getattr(t, 'is_paper', False)]
    for t in pending:
        status = None
        # By identity first. The order was sent carrying this row's own id
        # (entry_client_id), so the exchange can say whether it exists - open,
        # filled or cancelled - without guessing from side, size and price.
        #   owned is None      the adapter cannot look an order up by identity
        #   'found'            it is ours: adopted, then settled like any order
        #   'absent'           no such order: nothing below may be adopted
        #   anything else      could not be determined: nothing is settled
        owned = None
        if not t.entry_order_id and live_syms is not None:
            finder = getattr(exchange, 'find_entry_by_client_id', None)
            if finder is not None:
                found_id = None
                try:
                    owned, found_id = finder(t.pair, entry_client_id(t.id))
                except Exception as e:
                    owned = 'unknown'
                    errors.append(f'{t.pair}: lost order lookup raised - {type(e).__name__}')
                if owned == 'found' and found_id:
                    logger.info(f"[user {user_id}][SD LIVE] {t.pair} lost order recovered by its client id: {found_id}")
                    db.set_entry_order_id(t.id, found_id)
                    t.entry_order_id = str(found_id)
                elif owned != 'absent':
                    owned = 'unknown'
                    logger.warning(f"[user {user_id}][SD LIVE] trade #{t.id} {t.pair}: its order could not be looked "
                                   f"up by client id - nothing settled, row stays PENDING, retried next cycle")
                    errors.append(f'{t.pair}: lost order lookup unverified - row stays PENDING')
                    continue

        if cancel_pending_reason and t.entry_order_id:
            # Lifecycle suspension/rejection: an entry is only an intention.
            # Cancel and confirm it; never leave it resting to open a position
            # after the strategy lost permission. A fill that landed first is
            # promoted and protected like any other open position.
            try:
                requested = exchange.cancel_entry_order(t.pair, t.entry_order_id)
            except Exception as e:
                requested = False
                errors.append(f'{t.pair}: suspension cancel raised {type(e).__name__}')
            if requested:
                c_status, c_amt, c_avg = exchange.fetch_entry_order(t.pair, t.entry_order_id)
                if c_status == 'gone':
                    db.cancel_pending(t.id, cancel_pending_reason)
                    dropped.append(t.pair)
                    logger.info(f"[user {user_id}][SD LIVE] {t.pair} pending entry "
                                f"cancelled - {cancel_pending_reason}")
                    continue
                if c_status == 'closed' and c_amt > 0:
                    # It filled before the cancel landed. Do not duplicate the
                    # common promote/protect/notify path below.
                    status, amt, avg = c_status, c_amt, c_avg
                else:
                    errors.append(f'{t.pair}: suspension cancel unconfirmed '
                                  f'({c_status}) - kept PENDING')
                    continue
            else:
                errors.append(f'{t.pair}: suspension cancel failed - kept PENDING')
                continue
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
                
                # The order went out through rules.format_amount/format_price,
                # so the row (raw sizing output) and the resting order differ
                # by rounding alone. Compare both in the exchange's own
                # representation; a raw 1e-6 compare almost never matched and
                # the row was then cancelled while the real order still rested.
                want_amt = exchange.rules.format_amount(t.pair, t.amount)
                want_px = exchange.rules.format_price(t.pair, t.entry_price)
                same_side_limits = []
                for o in open_orders:
                    if o.get('side') != ccxt_side: continue
                    if (o.get('type') or '').lower() != 'limit': continue
                    same_side_limits.append(o.get('id'))
                    o_amt = exchange.rules.format_amount(t.pair, float(o.get('amount') or 0))
                    o_px = exchange.rules.format_price(t.pair, float(o.get('price') or 0))
                    if not _same_level(o_amt, want_amt): continue
                    if not _same_level(o_px, want_px): continue
                    candidates.append(o.get('id'))

                if len(candidates) == 1 and owned is None:
                    adopted_id = candidates[0]
                elif candidates and owned == 'absent':
                    # It looks like our order, but the exchange has no order with
                    # this row's id: it is someone else's (a manual order, another
                    # strategy). It is never adopted.
                    ambiguous = True
                elif len(candidates) > 1:
                    ambiguous = True
                    
                if adopted_id:
                    logger.info(f"[user {user_id}][SD LIVE] {t.pair} ADOPTED lost order {adopted_id}")
                    db.set_entry_order_id(t.id, adopted_id)
                    t.entry_order_id = adopted_id
                    # Continue normal lifecycle
                elif ambiguous:
                    logger.warning(f"[user {user_id}][SD LIVE] {t.pair} ambiguous multiple lost orders! SAFE MODE.")
                    _flag_safe('AMBIGUOUS_LOST_ORDER')
                    continue
                elif same_side_limits:
                    # A resting limit on this pair and side that does not match
                    # the row. It may be ours: never cancel the row on a guess.
                    logger.warning(f"[user {user_id}][SD LIVE] {t.pair} unmatched resting "
                                   f"limit(s) {same_side_limits} - keeping PENDING, SAFE MODE.")
                    _flag_safe('AMBIGUOUS_LOST_ORDER')
                    continue
                else:
                    # Not found. Check if it already filled to become a position.
                    has_position = t.pair in live_syms
                    if has_position:
                        logger.warning(f"[user {user_id}][SD LIVE] {t.pair} lost order became a position! SAFE MODE.")
                        _flag_safe('UNTRACKED_POSITION_FROM_LOST_ORDER')
                        continue
                    else:
                        db.cancel_pending(t.id, 'Order never placed (Confirmed absent)')
                        dropped.append(t.pair)
                        continue
            except Exception as e:
                errors.append(f'{t.pair}: could not search exchange for lost order ΓÇö {e}')
                continue
        if status is None:
            status, amt, avg = exchange.fetch_entry_order(t.pair, t.entry_order_id)
        if status == 'unknown':
            # The order could not be read (timeout, network, rate limit, auth,
            # malformed reply ...), so its real state is unknown. Settle
            # nothing: the row stays PENDING - which also keeps the pair busy,
            # so no replacement entry is placed - and the lookup is retried
            # next cycle.
            logger.warning(f"[user {user_id}][SD LIVE] trade #{t.id} {t.pair} order {t.entry_order_id}: "
                           f"order state could not be verified - settlement skipped this cycle, row stays PENDING")
            errors.append(f'{t.pair}: order {t.entry_order_id} state unverified - settlement skipped')
            continue

        is_partial_lock = False
        if status == 'open' and amt > 0:
            logger.info(f"[{t.pair}] Partial entry {amt}/{t.amount} detected; cancelling the remainder; protecting the fill.")
            amt, avg, _remainder_live = _settle_partial(t.pair, t.entry_order_id, amt, avg)
            status, is_partial_lock = 'closed', True
                
        if status == 'closed' and amt > 0:
            row = db.promote_pending(t.id, avg or t.entry_price, amt)
            if not row:
                # CRITICAL (2026-12-05): the exchange position exists with no
                # stop and the DB could not record it. Protect the exposure
                # from the pending row's own intent instead of leaving it
                # naked until the DB recovers; the row stays PENDING and the
                # normal promote/reconcile path finishes the bookkeeping when
                # the database is back.
                intent_row = {'id': t.id, 'pair': t.pair, 'side': t.side,
                              'amount': amt,
                              'entry_price': avg or t.entry_price,
                              'stop_loss': t.stop_loss,
                              'take_profit': t.take_profit}
                if not intent_row['stop_loss']:
                    try:
                        exchange.close_position(t.pair, t.side, amt)
                        errors.append(f'{t.pair}: promotion failed with no stop '
                                      'on the row - position emergency-closed')
                        _flag_safe('PROMOTION_FAILED_NO_STOP')
                    except Exception as e:
                        errors.append(f'{t.pair}: promotion failed, no stop on row, '
                                      f'emergency close failed ({type(e).__name__})')
                        _flag_safe('PROMOTION_FAILED_UNPROTECTED')
                else:
                    guard = protect(intent_row)
                    errors.append(f'{t.pair}: filled but promotion failed - exposure '
                                  f'protected from the row intent (guard={guard}); '
                                  'reconciles when the DB recovers')
            if row:
                promoted_now.add(t.id)
                filled_now.append(t.pair)
                if row.get('zone_key'): sd.record_fill(row['zone_key'])
                if is_partial_lock:
                    logger.info(f"[user {user_id}][SD LIVE] {t.pair} PARTIAL FILLED {amt} @ {avg or t.entry_price} (remainder cancelled)")
                else:
                    logger.info(f"[user {user_id}][SD LIVE] {t.pair} FILLED "
                                f"{amt} @ {avg or t.entry_price}")
                guard = protect(row)
                # The fill is the moment a position exists ΓÇö the resting order
                # that preceded it was only an intention, so this is the card
                # that matters, and it goes out after `bracket` so it can carry
                # the stop and target the position is actually protected by.
                if notifier:
                    _notify(notifier.notify_trade_open, row, 'LIVE', db=db, balance=equity,
                                               exchange=exchange, leverage=_lev(t.pair),
                                               order_id=t.entry_order_id, protection=guard)
        elif status == 'gone':
            db.cancel_pending(t.id, 'Order no longer on the exchange')
            dropped.append(t.pair)
        elif status == 'open':
            # Still resting: drop it if its zone has gone or price left it far
            # behind, otherwise leave it to wait.
            
            # 1. TTL Check
            ttl_hours = float(getattr(exchange, 'config', {}).get('risk', {}).get('max_resting_hours', 0) or 0)
            # A strategy whose entries are levels, not zones (Adaptive: a
            # breakout level, a moving average) lives by the TTL alone. The
            # zone check below asks for a zone of the order's side around its
            # price, which such an entry almost never has - on a replay 65 of
            # 70 Adaptive orders were cancelled the cycle after they were
            # placed. With no TTL configured the strategy's own default is
            # used, so such an order still cannot rest for ever.
            ttl_only = getattr(sd, 'resting_orders_ttl_only', False) is True
            if ttl_only and ttl_hours <= 0:
                ttl_hours = float(getattr(sd, 'default_resting_hours', 0) or 0)
            # U1 (§3.2): ONE effective TTL - the smallest positive of the
            # configured hours and entry_ttl_bars x the entry timeframe. Two
            # independent TTLs would be two sources of truth; a cancel only
            # ever states 'TTL Expired'.
            bar_ttl_hours = 0.0
            ttl_bars = int(getattr(sd, 'entry_ttl_bars', 0) or 0)
            if ttl_bars > 0:
                tf_hours = float(getattr(sd, 'timeframe_hours', 0) or 0)
                if tf_hours <= 0:
                    tf_hours = float(timeframe_s) / 3600.0
                bar_ttl_hours = ttl_bars * tf_hours
            positives = [h for h in (ttl_hours, bar_ttl_hours) if h and h > 0]
            ttl_hours = min(positives) if positives else 0.0
            is_expired = False
            if ttl_hours > 0 and t.entry_time:
                now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
                if (now_utc - t.entry_time).total_seconds() >= ttl_hours * 3600:
                    is_expired = True

            # Fill-or-cancel strategies (SD V1 and V2 since 2026-11-21): an entry
            # that did not fill when it was placed is not left to wait for
            # price to come back. On a 159-day Gate replay those later fills
            # - the second return to a zone that had already been touched -
            # were the whole loss: 864 trades at -0.20R each, against +0.03R
            # for the entries that filled on placement.
            fill_or_cancel = getattr(sd, 'entry_fill_or_cancel', False) is True

            m = market.get(t.pair)
            if m is not None or is_expired or fill_or_cancel:
                try:
                    should_cancel = is_expired or fill_or_cancel
                    if not should_cancel and m is not None and not ttl_only:
                        # The order's OWN zone must still be there: a zone of its
                        # side that still holds its entry price. Another zone on
                        # the pair says nothing about this order.
                        kind = 'Demand' if t.side == 'LONG' else 'Supply'
                        tol = abs(float(t.entry_price)) * 1e-9
                        zs = sd.zones_for(m['df'])
                        if all(isinstance(z, dict) and 'top' in z and 'bottom' in z for z in zs):
                            should_cancel = not any(
                                z.get('type') == kind and z['bottom'] - tol <= t.entry_price <= z['top'] + tol
                                for z in zs)
                        else:
                            # zones in a form this cannot read: the earlier rule, no zone at all
                            should_cancel = not zs

                    if should_cancel:
                        # CANCELLED only once the exchange confirms the order
                        # is gone with nothing filled. A failed or uncertain
                        # cancel, or a fill that slipped in first, keeps the
                        # row PENDING: the pair stays busy (no replacement
                        # entry) and the next cycle settles it.
                        if not exchange.cancel_entry_order(t.pair, t.entry_order_id):
                            logger.warning(f"[user {user_id}][SD LIVE] trade #{t.id} {t.pair} order {t.entry_order_id}: "
                                           f"cancel FAILED - row stays PENDING, retry next cycle")
                            errors.append(f'{t.pair}: zone-drop cancel failed - kept PENDING')
                        else:
                            c_status, _c_amt, _c_avg = exchange.fetch_entry_order(t.pair, t.entry_order_id)
                            if c_status == 'gone':
                                cancel_reason = ('Not filled on placement' if fill_or_cancel else
                                                 'TTL Expired' if is_expired else
                                                 'Zone no longer valid')
                                db.cancel_pending(t.id, cancel_reason)
                                dropped.append(t.pair)
                            else:
                                logger.warning(f"[user {user_id}][SD LIVE] trade #{t.id} {t.pair} order {t.entry_order_id}: "
                                               f"cancel sent but order state is '{c_status}' (not confirmed cancelled "
                                               f"with nothing filled) - row stays PENDING, settled next cycle")
                                errors.append(f'{t.pair}: zone-drop cancel unconfirmed ({c_status}) - kept PENDING')
                except Exception as e:
                    errors.append(f'{t.pair}: zone recheck failed ΓÇö {e}')
        else:
            # 'closed' with nothing filled, or any other unexpected state:
            # never guess. The row stays PENDING and is looked at next cycle.
            logger.warning(f"[user {user_id}][SD LIVE] trade #{t.id} {t.pair} order {t.entry_order_id}: "
                           f"unexpected order state '{status}' (filled {amt}) - row stays PENDING")

    # ---- 1.4. the entry order behind each open position ----
    # A position recorded from a PART fill may still have the rest of its
    # entry order resting. That rest is cancelled here, every cycle until the
    # exchange says the order is over, and anything more it filled meanwhile is
    # taken into the position: the stop is sized for the earlier amount, so it
    # is cancelled and step 2 places one for the whole position in this cycle.
    # Each order is asked about until it is seen finished (once per position
    # in the normal case, and again after a restart).
    settled_entries = getattr(sd, '_entry_orders_settled', None)
    if settled_entries is None:
        settled_entries = set()
        try:
            sd._entry_orders_settled = settled_entries
        except Exception:
            pass
    for t in [x for x in db.get_open_trades(user_id=user_id)
              if getattr(x, 'strategy', None) == strategy_name
              and not getattr(x, 'is_paper', False)]:
        oid = getattr(t, 'entry_order_id', None)
        if not oid or str(oid) == 'dryrun' or (user_id, t.id) in settled_entries or t.id in flattened:
            continue
        try:
            e_status, e_amt, _e_avg = exchange.fetch_entry_order(t.pair, oid)
        except Exception as e:
            errors.append(f'{t.pair}: entry order {oid} read raised - {type(e).__name__}')
            continue
        if e_status == 'unknown':
            continue                              # asked again next cycle
        if e_status == 'open':
            cancelled = False
            try:
                cancelled = bool(exchange.cancel_entry_order(t.pair, oid))
            except Exception as e:
                errors.append(f'{t.pair}: entry remainder cancel raised - {type(e).__name__}')
            if not cancelled:
                logger.warning(f"[user {user_id}][SD LIVE] trade #{t.id} {t.pair}: the rest of entry order {oid} is "
                               f"still resting and its cancel FAILED - retried next cycle")
                errors.append(f'{t.pair}: entry remainder {oid} cancel failed - retried')
        try:
            e_amt = float(e_amt or 0)
        except (TypeError, ValueError):
            continue
        grew = math.isfinite(e_amt) and e_amt > float(t.amount) * (1 + 1e-9) + 1e-12
        if grew:
            # More of OUR order filled after the position was recorded.
            stop_gone = True
            if t.stop_order_id:
                try:
                    stop_gone = bool(exchange.cancel_entry_order(t.pair, t.stop_order_id))
                except Exception:
                    stop_gone = False
            if not stop_gone:
                # The smaller stop stays in place - never no stop at all - and the
                # size is corrected on a later cycle. Step 1.5 raises SAFE on the
                # difference meanwhile, so nothing is added to the account.
                logger.warning(f"[user {user_id}][SD LIVE] trade #{t.id} {t.pair}: position grew to {e_amt} "
                               f"(recorded {t.amount}) but its stop could not be cancelled to re-size it - retried")
                errors.append(f'{t.pair}: stop re-size pending (filled {e_amt}, protected {t.amount})')
                continue
            if t.stop_order_id:
                if getattr(t, 'be_stop_order_id', None):
                    try:
                        exchange.cancel_entry_order(t.pair, t.be_stop_order_id)
                    except Exception:
                        pass
                    db.set_be_stop_order_id(t.id, None)
                    t.be_stop_order_id = None
                db.clear_bracket_ids(t.id, clear_sl=True, clear_tp=False)
                t.stop_order_id = None
            if t.tp_order_id:
                try:
                    tp_gone = bool(exchange.cancel_entry_order(t.pair, t.tp_order_id))
                except Exception:
                    tp_gone = False
                if tp_gone:
                    db.clear_bracket_ids(t.id, clear_sl=False, clear_tp=True)
                    t.tp_order_id = None
            logger.info(f"[user {user_id}][SD LIVE] trade #{t.id} {t.pair}: entry order {oid} filled further - "
                        f"position {t.amount} -> {e_amt}; stop re-placed for the whole position")
            db.update_open_amount(t.id, e_amt)
            t.amount = e_amt
        if e_status in ('closed', 'gone'):
            settled_entries.add((user_id, t.id))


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
                    _flag_safe('ORPHAN_POSITION_SIZE_INCREASE')
                else:
                    # Shrinking a position's record and its stop is destructive, so
                    # it is never done from the list read at the top of the cycle:
                    # a fill settled since then is newer than that list. It needs a
                    # fresh read that still shows less than the record.
                    resize_to = None
                    if t.id in promoted_now:
                        logger.info(f"[user {user_id}][SD LIVE] {t.pair} filled this cycle - the position list "
                                    f"({exch_amt}) is older than the fill ({t.amount}); size not changed")
                    else:
                        try:
                            fresh = _read_positions().get(t.pair, 0.0)
                        except Exception as e:
                            fresh = None
                            logger.warning(f"[user {user_id}][SD LIVE] {t.pair} size differs (DB {t.amount}, EXCH {exch_amt}) "
                                           f"but positions could not be re-read ({type(e).__name__}) - size not changed")
                            errors.append(f'{t.pair}: size mismatch not confirmed - left as it is')
                        if fresh is not None:
                            if fresh <= 0 or fresh >= t.amount - 1e-6:
                                # flat now (step 0 settles it next cycle) or not smaller after all
                                logger.info(f"[user {user_id}][SD LIVE] {t.pair} size mismatch not confirmed by a fresh "
                                            f"read (DB {t.amount}, was {exch_amt}, now {fresh}) - size not changed")
                            else:
                                resize_to = fresh
                    if resize_to is not None:
                        exch_amt = resize_to
                        logger.info(f"[user {user_id}][SD LIVE] {t.pair} Size mismatch (DB {t.amount}, EXCH {exch_amt}). Realigning downward.")
                        db.update_open_amount(t.id, exch_amt)
                        t.amount = exch_amt
                        if getattr(t, 'be_stop_order_id', None):
                            if exchange.cancel_entry_order(t.pair, t.be_stop_order_id):
                                db.set_be_stop_order_id(t.id, None)
                                t.be_stop_order_id = None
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
                    # Use fetch_order_status which handles BOTH regular and
                    # algo orders. The old fetch_entry_order always returned
                    # 'gone' for algo order IDs, causing an infinite
                    # delete-and-recreate loop.
                    b_st = _bracket_status(b_id, t.pair)
                    # Only a DEFINITIVE answer clears the id: 'stale' =
                    # cancelled/expired/rejected, 'closed' = fired, 'gone' =
                    # unknown to the exchange. Step 2 then re-places it.
                    # 'unknown' (read failed / unparseable) keeps the id:
                    # re-placing a stop that may still be live duplicates it.
                    if b_st in ('stale', 'closed', 'gone'):
                        db.clear_bracket_ids(t.id, clear_sl=(b_type=='SL'), clear_tp=(b_type=='TP'))
                        if b_type == 'SL': t.stop_order_id = None
                        if b_type == 'TP': t.tp_order_id = None
                    elif b_st == 'unknown':
                        logger.warning(f"[user {user_id}][SD LIVE] trade #{t.id} {t.pair} {b_type} {b_id}: "
                                       f"state could not be verified - id kept, no replacement, re-checked next cycle")
                        errors.append(f'{t.pair}: {b_type} {b_id} unverified - kept')

    # ---- 1.6. break-even at 1R (U4), live ----
    # One config key (risk.breakeven_at_r), read from the exchange config the
    # same way the TTL is, so paper and live share a single source of truth.
    # Inert at 0; shipped disabled.
    #
    # The new stop is PLACED AND VERIFIED before the old one is cancelled, so
    # the position is never left unprotected. The new id is written down the
    # moment the order exists; a crash before the swap is finished on the next
    # cycle from that id. Every step is idempotent: once stop_order_id is the
    # new stop and stop_loss is the entry, `needs_move` is False.
    be_r = 0.0
    try:
        be_r = float((getattr(exchange, 'config', {}) or {}).get('risk', {}).get(
            'breakeven_at_r', 0) or 0)
    except (TypeError, ValueError):
        be_r = 0.0
    if (be_r > 0 and live_syms is not None
            and strategy_name in ('supply_demand', 'supply_demand_v2')):
        from datetime import timedelta

        def _be_best_fav(df, t):
            """Best favourable price since ENTRY, from candles - the entry bar
            excluded, exactly as manage_paper does it. Returns None when no
            bar after the entry has closed yet."""
            et = getattr(t, 'entry_time', None)
            if et is not None and et.tzinfo:
                et = et.replace(tzinfo=None)
            best = None
            for j in range(len(df)):
                bar_ts = df['timestamp'].iloc[j]
                bar_close = bar_ts + timedelta(seconds=timeframe_s)
                if getattr(bar_close, 'tzinfo', None) is not None:
                    bar_close = bar_close.replace(tzinfo=None)
                if et is not None and bar_close <= et:
                    continue
                hi = float(df['high'].iloc[j])
                lo = float(df['low'].iloc[j])
                if t.side == 'LONG':
                    best = hi if best is None else max(best, hi)
                else:
                    best = lo if best is None else min(best, lo)
            return best

        def _be_finish(t, new_id, entry_px, old_stop_px):
            """Verify the new stop, then retire the old one. Called in the same
            cycle it was placed and again after a restart while be_stop_order_id
            is still set."""
            st = _bracket_status(new_id, t.pair)
            if st == 'unknown':
                # F7: a state that cannot be read is not a missing order. Keep
                # BOTH ids; the old stop still protects and the new one is
                # re-checked next cycle. No duplicate is placed.
                logger.warning(f"[user {user_id}][SD LIVE] trade #{t.id} {t.pair} break-even stop "
                               f"{new_id} could not be verified - old stop kept, re-checked next cycle")
                errors.append(f'{t.pair}: break-even stop {new_id} unverified - kept both stops')
                return
            if st in ('stale', 'gone'):
                # The new stop is not on the book. The old one still is; put
                # the recorded stop price back and retry next cycle.
                try:
                    db.set_be_stop_order_id(t.id, None)
                    db.update_stop_loss(t.id, old_stop_px, getattr(t, 'stop_order_id', None))
                except Exception as e:
                    errors.append(f'{t.pair}: break-even rollback failed - {type(e).__name__}')
                t.be_stop_order_id = None
                t.stop_loss = old_stop_px
                logger.warning(f"[user {user_id}][SD LIVE] trade #{t.id} {t.pair} break-even stop "
                               f"{new_id} is {st} - original stop kept, retried next cycle")
                errors.append(f'{t.pair}: break-even stop {new_id} {st} - original stop kept')
                return
            old_id = getattr(t, 'stop_order_id', None)
            if old_id and str(old_id) != str(new_id):
                cancelled = False
                try:
                    cancelled = bool(exchange.cancel_order(old_id, t.pair))
                except Exception as e:
                    errors.append(f'{t.pair}: old stop cancel raised - {type(e).__name__}')
                if not cancelled:
                    logger.warning(f"[user {user_id}][SD LIVE] trade #{t.id} {t.pair}: break-even stop is "
                                   f"live but old stop {old_id} cancel FAILED - both kept, retried next cycle")
                    errors.append(f'{t.pair}: break-even old stop {old_id} cancel failed - retried')
                    return
                old_st = _bracket_status(old_id, t.pair)
                if old_st in ('open', 'unknown'):
                    logger.warning(f"[user {user_id}][SD LIVE] trade #{t.id} {t.pair}: old stop {old_id} "
                                   f"state '{old_st}' after cancel - both kept, retried next cycle")
                    errors.append(f'{t.pair}: break-even old stop {old_id} still {old_st}')
                    return
            # New stop verified open (or it fired, st == 'closed'), old stop
            # confirmed gone. One transaction moves the row's stop to it.
            try:
                db.finalize_break_even(t.id, entry_px, new_id)
            except Exception as e:
                errors.append(f'{t.pair}: break-even finalize failed - {type(e).__name__}')
                return
            t.stop_loss = entry_px
            t.stop_order_id = new_id
            t.be_stop_order_id = None
            logger.info(f"[user {user_id}][SD LIVE] {t.pair} stop moved to break-even @ {entry_px:.6g} "
                        f"(new stop {new_id}, old {old_id} retired)")

        for t in open_rows:
            try:
                if getattr(t, 'is_paper', False) or t.pair not in live_syms:
                    continue
                entry_px = float(t.entry_price)
                old_stop_px = float(t.stop_loss) if t.stop_loss else None
                stop0 = getattr(t, 'original_stop_loss', None) or t.stop_loss
                if not stop0:
                    continue
                risk0 = abs(entry_px - float(stop0))
                if not (risk0 > 0):
                    continue

                be_id = getattr(t, 'be_stop_order_id', None)
                if be_id:
                    # A previous cycle placed the new stop but did not finish
                    # the swap (crash / unverified read): finish it now. If it
                    # turns out to be gone, roll back to the ORIGINAL stop,
                    # not the entry price recorded as the intent.
                    _be_finish(t, be_id, entry_px, float(stop0))
                    continue

                if not getattr(t, 'stop_order_id', None):
                    # Step 2 will put the original stop on. A break-even move
                    # waits for the next cycle when the old stop is verified.
                    continue
                m = market.get(t.pair)
                df = (m or {}).get('df')
                if df is None or not len(df):
                    continue
                best = _be_best_fav(df, t)
                if best is None:
                    continue
                fav_r = ((best - entry_px) if t.side == 'LONG'
                         else (entry_px - best)) / risk0
                needs_move = ((t.side == 'LONG' and float(t.stop_loss or 0) < entry_px) or
                              (t.side == 'SHORT' and float(t.stop_loss or entry_px) > entry_px))
                if fav_r < be_r or not needs_move:
                    continue

                # 1) Record the intent (new price) but keep the OLD stop id:
                # the DB still points at the only verified protection.
                db.update_stop_loss(t.id, entry_px)
                # 2) Place the new stop at the entry price.
                new_id = None
                try:
                    sl = exchange.place_stop_loss_order(t.pair, t.side, t.amount, entry_px)
                    new_id = sl.get('id') if isinstance(sl, dict) else sl
                except Exception as e:
                    errors.append(f'{t.pair}: break-even stop placement raised - {type(e).__name__}')
                if not new_id:
                    # U4.7: the old stop is untouched and still protects. Put
                    # the recorded price back and retry next cycle - NOT a
                    # SAFE_MODE event.
                    try:
                        db.update_stop_loss(t.id, old_stop_px, getattr(t, 'stop_order_id', None))
                    except Exception:
                        pass
                    if old_stop_px is not None:
                        t.stop_loss = old_stop_px
                    logger.warning(f"[user {user_id}][SD LIVE] trade #{t.id} {t.pair}: break-even stop "
                                   f"could not be placed - original stop kept, retried next cycle")
                    errors.append(f'{t.pair}: break-even placement failed - original stop kept')
                    continue
                placed_now.add(str(new_id))
                # 3) Write the new id down before touching the old stop.
                stored = True
                try:
                    stored = db.set_be_stop_order_id(t.id, new_id)
                except Exception:
                    stored = False
                if not stored:
                    # Never leave an unrecorded live stop around: withdraw it
                    # and keep the original.
                    try:
                        exchange.cancel_order(new_id, t.pair)
                    except Exception:
                        errors.append(f'{t.pair}: unrecorded break-even stop {new_id} could not be cancelled')
                    try:
                        db.update_stop_loss(t.id, old_stop_px, getattr(t, 'stop_order_id', None))
                    except Exception:
                        pass
                    if old_stop_px is not None:
                        t.stop_loss = old_stop_px
                    errors.append(f'{t.pair}: break-even id not recorded - original stop kept')
                    continue
                t.be_stop_order_id = new_id
                _be_finish(t, new_id, entry_px, old_stop_px if old_stop_px is not None else float(stop0))
            except Exception as e:
                errors.append(f'{t.pair}: break-even step failed - {type(e).__name__}: {str(e)[:120]}')
                logger.warning(f"[user {user_id}][SD LIVE] trade #{getattr(t, 'id', '?')} break-even step "
                               f"failed - {type(e).__name__}: {str(e)[:150]}")

    # ---- 2. any open position missing its stop ----
    open_rows = [t for t in db.get_open_trades(user_id=user_id)
                 if getattr(t, 'strategy', None) == strategy_name
                 and not getattr(t, 'is_paper', False)]
    # A missing target is retried too: bracket() keeps a live stop and only
    # re-places what is gone, so a TP-only failure is no longer permanent.
    for t in open_rows:
        if t.id in flattened:
            logger.info(f"[user {user_id}][SD LIVE] trade #{t.id} {t.pair} was emergency-flattened "
                        f"this cycle - no protection retry; step 0 settles it next cycle")
            continue
        if getattr(t, 'be_stop_order_id', None):
            # A break-even swap is unresolved (new stop unverified). The old
            # stop may be gone from the book, but placing a SECOND stop at the
            # recorded price would duplicate the one that may still be live.
            # The step above (1.6) owns this transition and resolves it next
            # cycle; F7's rule is never to double-place on an unknown read.
            logger.warning(f"[user {user_id}][SD LIVE] trade #{t.id} {t.pair} break-even swap "
                           f"unresolved (stop {t.be_stop_order_id}) - no second stop placed")
            continue
        if (not t.stop_order_id and t.stop_loss) or (t.take_profit and not t.tp_order_id):
            protect({'id': t.id, 'pair': t.pair, 'side': t.side,
                     'amount': t.amount, 'stop_loss': t.stop_loss,
                     'take_profit': t.take_profit,
                     'stop_order_id': t.stop_order_id,
                     'tp_order_id': t.tp_order_id})

    # ---- 3/4. new orders ----
    # entry_hold is asked HERE, after everything above has been settled, and
    # not only by the caller before this call: step 0 may just have booked the
    # loss that reaches the account's daily limit. Only when entries are
    # otherwise allowed; it holds new orders and nothing else.
    if not can_enter or safe_mode_trigger or (entry_hold is not None and entry_hold()):
        return {'placed': [], 'filled': filled_now, 'bracketed': bracketed,
                'dropped': dropped, 'reconciled': reconciled, 'errors': errors,
                'safe_mode_trigger': safe_mode_trigger}

    # The open positions could not be read this cycle: what is held is
    # unknown, so nothing is added to it. Everything above still ran.
    if live_syms is None:
        logger.warning(f"[user {user_id}][SD LIVE] positions could not be read - no new entries this cycle")
        errors.append('positions unreadable - no new entries this cycle')
        return {'placed': [], 'filled': filled_now, 'bracketed': bracketed,
                'dropped': dropped, 'reconciled': reconciled, 'errors': errors,
                'safe_mode_trigger': safe_mode_trigger}

    # ---- V3.3.6 DRY_RUN guard ----
    # When the exchange is in dry-run mode, reconciliation and health checks
    # above still execute (read-only), but we must NOT proceed into candidate
    # evaluation / order placement.  Doing so would create is_paper=0 PENDING
    # rows with entry_order_id='dryrun' that are immediately CANCELLED on the
    # next cycle — polluting trades, signal_events, and shadow_signals with
    # synthetic records indistinguishable from real ones.
    if getattr(exchange, 'dry_run', False):
        logger.info(f"[user {user_id}][SD LIVE] LIVE execution skipped: "
                    f"exchange dry_run=True")
        return {'placed': [], 'filled': filled_now, 'bracketed': bracketed,
                'dropped': dropped, 'reconciled': reconciled, 'errors': errors,
                'safe_mode_trigger': safe_mode_trigger}

    import time
    import hashlib

    still_pending = [t for t in
                     db.get_pending_trades(user_id=user_id, strategy=strategy_name)
                     if not getattr(t, 'is_paper', False)]
    busy = {t.pair for t in open_rows} | {t.pair for t in still_pending}
    room = max_open - len(busy)

    # Correlation guard, heuristic: correlated alts tend to move together, so
    # one side of the book is capped at half the slots (min 2). A same-side
    # candidate beyond the cap is shadowed, not silently dropped. None keeps
    # the derived cap; 0 or a negative disables the guard.
    if max_same_side_positions is None:
        same_side_cap = max(2, (max_open + 1) // 2)
    else:
        same_side_cap = int(max_same_side_positions)
    side_counts = {'LONG': 0, 'SHORT': 0}
    if same_side_cap > 0:
        for t in list(open_rows) + list(still_pending):
            s = (getattr(t, 'side', '') or '').upper()
            if s in side_counts:
                side_counts[s] += 1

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

    # ---- Single check_entry pass (V3.3.5 fix: was called twice, second
    #      always returned None due to _last_bar dedup) ----
    _start_eval = time.time()
    # A strategy that reads the market as a whole (Adaptive's leader-trend
    # filter) is handed this account's own market first - its exchange's
    # candles, so a Gate account is judged on Gate's leader and a Binance
    # account on Binance's.
    _prepare = getattr(sd, 'prepare_market', None)
    if callable(_prepare):
        try:
            _prepare(user_id, market)
        except Exception as e:
            logger.warning(f"[user {user_id}] market preparation failed: {type(e).__name__}: {e}")
    all_candidates = []
    # Cross-strategy pair ownership (2026-12-05): the exchange nets a symbol
    # in one-way mode, so an order here against ANOTHER strategy's live
    # position or resting entry on the same account+pair would shrink, flip or
    # duplicate that exposure instead of opening its own. This is enforced at
    # the engine boundary for EVERY strategy, not arranged pairwise by the
    # orchestrator: a special case for one strategy left every other pair of
    # strategies free to collide. Pending rows count - a resting entry is an
    # intention that holds the pair.
    foreign_owned = set()
    try:
        for t in db.get_open_trades(user_id=user_id, include_paper=False):
            if getattr(t, 'strategy', None) != strategy_name:
                foreign_owned.add(t.pair)
        for t in db.get_pending_trades(user_id=user_id):
            # Paper rows are a separate book: they do not touch the exchange,
            # so they cannot own a live symbol.
            if (getattr(t, 'strategy', None) != strategy_name
                    and not getattr(t, 'is_paper', False)):
                foreign_owned.add(t.pair)
    except Exception as e:
        # Cannot read what the account already holds: nothing is added to it.
        logger.warning(f"[user {user_id}][SD LIVE] open/pending rows unreadable "
                       f"({type(e).__name__}) - no new entries this cycle")
        foreign_owned = None
    if foreign_owned is None:
        return {'placed': [], 'filled': filled_now, 'bracketed': bracketed,
                'dropped': dropped, 'reconciled': reconciled, 'errors': errors,
                'safe_mode_trigger': safe_mode_trigger}
    _takes_reject = _call_takes(sd.check_entry, 'reject_cb')
    for pair, m in market.items():
        if pair in foreign_owned:
            logger.info(f"[user {user_id}][SD LIVE] {pair} owned by another "
                        "strategy on this account - entry refused")
            continue
        try:
            if _takes_reject:
                sig = sd.check_entry(
                    user_id, pair, m['df'], htf_df=m.get('htf'),
                    reject_cb=lambda payload, reason, _m=m, _p=pair:
                        record_gate_rejection(db, user_id, _p, strategy_name,
                                              payload, reason, m=_m))
            else:
                sig = sd.check_entry(user_id, pair, m['df'], htf_df=m.get('htf'))
        except Exception as e:
            errors.append(f'{pair}: entry check failed \u2014 {e}')
            continue
        if sig:
            df = m['df']
            # Keep the strategy's own setup-bar RVOL: on the paper path the last bar
            # is the FILL bar, so overwriting it recorded a different number for paper
            # than for live (that mismatch misled the 2026-10 Adaptive RVOL study).
            if sig.get('rvol') is None:
                sig['rvol'] = float(df['rvol'].iloc[-1]) if 'rvol' in df.columns and not pd.isna(df['rvol'].iloc[-1]) else None
            sig['volume_24h'] = m.get('volume_24h')
            sig['volume_rank'] = m.get('volume_rank')
            sig['pair_universe_size'] = m.get('pair_universe_size')
            if 'zone' in sig and not ('zone_low' in sig and 'zone_high' in sig):
                import re
                nums = re.findall(r"[\d.]+", sig['zone'])
                if len(nums) >= 2:
                    sig['zone_low'] = float(min(float(nums[-2]), float(nums[-1])))
                    sig['zone_high'] = float(max(float(nums[-2]), float(nums[-1])))
            
            if sig.get('stopped_on_entry_bar', False):
                _create_shadow(pair, sig, 'STOPPED_ON_ENTRY')
                continue
            
            if sig.get('reward', 0) <= 0 or sig.get('risk', 0) <= 0:
                _create_shadow(pair, sig, 'NO_REWARD_OR_RISK')
                continue
                
            all_candidates.append((pair, sig))

    _end_eval = time.time()
    logger.info(f"[user {user_id}] V3.3.5 Phase B Check Entry Time: {(_end_eval - _start_eval)*1000:.2f}ms")
    logger.info(f"[user {user_id}] V3.3.5 raw candidates: {len(all_candidates)}")

    available_candidates = []
    _start_shadows = time.time()

    for pair, sig in all_candidates:
        if pair in busy:
            _create_shadow(pair, sig, 'BUSY_PAIR')
            continue
        available_candidates.append((pair, sig))

    available_candidates.sort(key=lambda c: c[1]['reward'] / max(c[1]['risk'], 1e-9), reverse=True)

    # The same-side cap is applied in rank order and counts what this cycle
    # itself accepts: checked only against the book as it stood before the
    # cycle, three same-side signals on one bar all passed a cap of three.
    if same_side_cap > 0:
        kept = []
        for pair, sig in available_candidates:
            side = (sig.get('side') or '').upper()
            if side_counts.get(side, 0) >= same_side_cap:
                _create_shadow(pair, sig, 'SAME_SIDE_CAP')
                continue
            if len(kept) < room and side in side_counts:
                side_counts[side] += 1
            kept.append((pair, sig))
        available_candidates = kept

    executable_candidates = available_candidates[:room] if room > 0 else []
    rejected_candidates = available_candidates[room:] if room > 0 else available_candidates
    
    ranking_cutoff_rr = executable_candidates[-1][1]['reward'] / max(executable_candidates[-1][1]['risk'], 1e-9) if executable_candidates else None
    
    for rank, (pair, sig) in enumerate(rejected_candidates, start=len(executable_candidates) + 1):
        if room <= 0:
            _create_shadow(pair, sig, 'MAX_OPEN')
        else:
            _create_shadow(pair, sig, 'RR_RANKING', rank=rank, total_count=len(available_candidates), rr_floor=ranking_cutoff_rr)
            
    _end_shadows = time.time()
    logger.info(f"[user {user_id}] V3.3.5 Phase B Shadow Write Time: {(_end_shadows - _start_shadows)*1000:.2f}ms")

    # ---- live margin budget (account level, read once per call) ----
    # Sizing is unchanged; this only decides whether an entry may be SENT.
    # The figures come from Binance itself, so margin used by anything else
    # on the account (another strategy, a manual trade) counts too. If they
    # cannot be read, no entry is sent this cycle (fail closed); management
    # and protection above have already run.
    budget = {}

    def _margin_budget():
        if not budget:
            try:
                snap = exchange.get_margin_snapshot()
                w = snap['wallet']
                used = snap['position_margin'] + snap['order_margin']
                # NaN compares False with everything: one in these figures and
                # every limit below would let the order through.
                for _name in ('wallet', 'available', 'position_margin', 'order_margin'):
                    _v = snap[_name]
                    if isinstance(_v, bool) or not isinstance(_v, (int, float)) or not math.isfinite(_v):
                        raise ValueError(f'{_name} is not a finite number')
                if w <= 0 or snap['position_margin'] < 0 or snap['order_margin'] < 0:
                    raise ValueError('margin figures out of range')
                budget.update({
                    'ok': True,
                    'cap_left': w * max_margin_utilization_pct / 100.0 - used,
                    'spendable': snap['available'] - w * margin_reserve_pct / 100.0,
                    'per_trade': w * max_margin_per_trade_pct / 100.0,
                })
                logger.info(f"[user {user_id}][SD LIVE] margin budget: wallet ${w:.2f}, used ${used:.2f}, "
                            f"cap left ${budget['cap_left']:.2f}, spendable ${budget['spendable']:.2f}, "
                            f"per-trade max ${budget['per_trade']:.2f}")
            except Exception as e:
                budget.update({'ok': False, 'error': f'{type(e).__name__}: {str(e)[:150]}'})
                logger.warning(f"[user {user_id}][SD LIVE] margin snapshot unavailable - "
                               f"no new entries this cycle: {budget['error']}")
        return budget

    def _settle_fresh_entry(trade_id, pair, entry_price, order_id, intent=None):
        """An entry priced through the market fills the moment it is placed.
        Settle it now - the same promote + protect as step 1 - instead of
        leaving the position without a stop until the next cycle. Anything
        not definitively filled (resting, unknown, gone) is left PENDING for
        step 1 of the next cycle, exactly as before."""
        status, amt, avg = exchange.fetch_entry_order(pair, order_id)
        partial = False
        if status == 'open' and amt > 0:
            amt, avg, _remainder_live = _settle_partial(pair, order_id, amt, avg)
            status, partial = 'closed', True
        if status != 'closed' or amt <= 0:
            return
        row = db.promote_pending(trade_id, avg or entry_price, amt)
        if not row:
            # CRITICAL (2026-12-05): the exchange position EXISTS now, with no
            # stop, and the database could not record it. 'Settled next cycle'
            # used to leave it naked for as long as the DB stayed down. The
            # intent (side, size, stop, target) is already in hand, so protect
            # the exposure directly: bracket() places the stop on the exchange,
            # and if even that fails protect() emergency-closes and latches
            # SAFE. The row stays PENDING; when the DB recovers, step 1
            # promotes it and step 0 reconciles it against the real position.
            intent_row = {'id': trade_id, 'pair': pair,
                          'side': (intent or {}).get('side'),
                          'amount': amt,
                          'entry_price': avg or entry_price,
                          'stop_loss': (intent or {}).get('stop_loss'),
                          'take_profit': (intent or {}).get('take_profit')}
            if not intent_row['stop_loss']:
                # No stop in the intent either: the only safe action is to
                # remove the exposure and hold the rest of the cycle.
                try:
                    exchange.close_position(pair, intent_row['side'], amt)
                    errors.append(f'{pair}: promotion failed with no stop in the '
                                  'intent - position emergency-closed')
                    _flag_safe('PROMOTION_FAILED_NO_STOP')
                except Exception as e:
                    errors.append(f'{pair}: promotion failed, no stop in intent, '
                                  f'emergency close failed ({type(e).__name__})')
                    _flag_safe('PROMOTION_FAILED_UNPROTECTED')
                return
            guard = protect(intent_row)
            errors.append(f'{pair}: filled on placement but promotion failed - '
                          f'exchange exposure protected from the intent '
                          f'(guard={guard}); reconciles when the DB recovers')
            return
        filled_now.append(pair)
        if pair in placed:
            placed.remove(pair)            # a position now, not a resting order
        if row.get('zone_key'):
            sd.record_fill(row['zone_key'])
        logger.info(f"[user {user_id}][SD LIVE] {pair} {'PARTIALLY ' if partial else ''}FILLED ON PLACEMENT "
                    f"{amt} @ {avg or entry_price} - protecting in the same cycle")
        guard = protect(row)
        if notifier:
            _notify(notifier.notify_trade_open, row, 'LIVE', db=db, balance=equity,
                                       exchange=exchange, leverage=_lev(pair),
                                       order_id=order_id, protection=guard)

    # The account's own risk % when the caller passed a usable one, the
    # strategy's otherwise. A local: nothing is stored on the shared strategy.
    risk_pct = _sizing_risk_percent(sd, risk_percent)

    for pair, sig in executable_candidates:
        if safe_mode_trigger:
            # An instant fill above raised SAFE (e.g. its stop could not be
            # placed): send nothing more this cycle.
            logger.warning(f"[user {user_id}][SD LIVE] SAFE requested during entries - "
                           f"remaining candidates not placed this cycle")
            break
        # V3.3.5: Log live signal events (parity with run_paper telemetry)
        sig_evt = None
        try:
            source_candle = None
            m = market.get(pair)
            if m and 'df' in m and 'timestamp' in m['df'].columns:
                source_candle = str(m['df'].iloc[-1]['timestamp'])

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
                'source_candle_time': source_candle,
                'exchange': (m or {}).get('exchange'),
            })
        except Exception as e:
            logger.warning(f"[user {user_id}][SD LIVE] {pair} signal event logging failed (continuing): {e}")

        risk_unit = abs(sig['entry_price'] - sig['stop_loss'])
        if risk_unit <= 0:
            _create_shadow(pair, sig, 'RISK_REJECTED')
            try:
                if sig_evt:
                    db.update_signal_event(sig_evt['id'], 'REJECTED', rejection_reason='ZERO_RISK')
            except Exception:
                pass
            continue
        amount = (equity * risk_pct / 100.0) / risk_unit
        notional = amount * sig['entry_price']
        # First check on the size, before it is measured against anything and
        # before anything reaches the exchange or the trades table: a size
        # that is not a finite number above zero is never sent. Left to the
        # checks below, NaN passes them all (it compares False with
        # everything) and zero or a negative reads as "under the minimum".
        # After this point the size only ever SHRINKS (the margin fit below),
        # and never under the exchange minimum.
        if not (_amount_usable(amount) and math.isfinite(notional)):
            _create_shadow(pair, sig, 'RISK_REJECTED')
            errors.append(f'{pair}: computed size is not a usable number - not placed')
            _reject_invalid_amount(db, sig_evt, user_id, pair, amount, 'LIVE')
            continue
        # Dynamic total stop-risk (owner rule 2026-10-28: every stop firing at
        # once must lose at most max_total_stop_risk_pct of CURRENT equity).
        # The static slot cap cannot see that a position opened before a
        # drawdown still risks its ORIGINAL dollars. If the cap cannot be
        # proven - including because an open position has no measurable stop -
        # the entry is not placed. Open positions and resting entries keep
        # being managed either way.
        if max_total_stop_risk_pct:
            live_open = [x for x in db.get_open_trades(user_id=user_id)
                         if getattr(x, 'strategy', None) == strategy_name
                         and not getattr(x, 'is_paper', False)]
            open_risk, unmeasurable = concurrent_stop_risk_dollars(
                list(live_open) + list(pending))
            cap_dollars = equity * float(max_total_stop_risk_pct) / 100.0
            planned_risk = equity * risk_pct / 100.0
            if unmeasurable or open_risk + planned_risk > cap_dollars * (1 + 1e-9):
                why = (f'{unmeasurable} open position(s) without a measurable stop'
                       if unmeasurable else
                       f'open stop risk ${open_risk:.2f} + ${planned_risk:.2f} '
                       f'would breach the {max_total_stop_risk_pct:g}% cap '
                       f'(${cap_dollars:.2f})')
                _create_shadow(pair, sig, 'RISK_REJECTED')
                errors.append(f'{pair}: total stop-risk cap - {why} - not placed')
                try:
                    if sig_evt:
                        db.update_signal_event(sig_evt['id'], 'REJECTED',
                                               rejection_reason='TOTAL_STOP_RISK'
                                               if not unmeasurable
                                               else 'TOTAL_STOP_RISK_UNKNOWN')
                except Exception:
                    pass
                continue
        if notional < min_notional:
            _create_shadow(pair, sig, 'MIN_NOTIONAL')
            errors.append(f'{pair}: ${notional:.2f} is under the '
                          f'${min_notional:.2f} exchange minimum')
            try:
                if sig_evt:
                    db.update_signal_event(sig_evt['id'], 'REJECTED', rejection_reason=f'MIN_NOTIONAL ({min_notional})')
            except Exception:
                pass
            continue
        # ---- margin protection: before any exchange side effect ----
        b = _margin_budget()
        margin_needed = None
        if not b.get('ok'):
            margin_reason = 'MARGIN_SNAPSHOT_UNAVAILABLE'
        else:
            try:
                leverage = max(float(exchange._calculate_dynamic_leverage(None)), 1.0)
            except Exception:
                leverage = 1.0                 # unknown -> assume the strictest
            if not math.isfinite(leverage):
                leverage = 1.0                 # not a number -> assume the strictest
            margin_needed = notional / leverage * (1 + 2 * TAKER_FEE)
            limit = min(b['per_trade'], b['cap_left'], b['spendable'])
            if math.isfinite(margin_needed) and margin_needed > limit:
                # Too big for a cap: take it smaller instead of not at all.
                fit = fit_notional_to_margin(notional, leverage, limit, min_notional)
                if fit is not None and _amount_usable(fit / sig['entry_price']):
                    logger.info(f"[user {user_id}][SD LIVE] {pair} size cut to fit margin: "
                                f"${notional:.2f} -> ${fit:.2f} notional (margin limit ${limit:.2f})")
                    notional = fit
                    amount = fit / sig['entry_price']
                    margin_needed = notional / leverage * (1 + 2 * TAKER_FEE)
            if not math.isfinite(margin_needed) or margin_needed < 0:
                margin_needed = None
                margin_reason = 'MARGIN_SNAPSHOT_UNAVAILABLE'
            elif margin_needed > b['per_trade'] * (1 + 1e-9):
                margin_reason = 'MARGIN_PER_TRADE_CAP'
            elif margin_needed > b['cap_left'] * (1 + 1e-9):
                margin_reason = 'MARGIN_CAP'
            elif margin_needed > b['spendable'] * (1 + 1e-9):
                margin_reason = 'INSUFFICIENT_AVAILABLE_MARGIN'
            else:
                margin_reason = None
        if margin_reason:
            _create_shadow(pair, sig, margin_reason)
            need = f' (needs ${margin_needed:.2f})' if margin_needed is not None else ''
            errors.append(f'{pair}: {margin_reason}{need} - not placed')
            try:
                if sig_evt:
                    db.update_signal_event(sig_evt['id'], 'REJECTED', rejection_reason=f'{margin_reason}{need}')
            except Exception:
                pass
            continue
        # ---- liquidation distance: the stop must fire well before liq ----
        # Isolated one-way estimate: entry - liq = entry * (1/L - mmr) for a
        # LONG (mirrored for a SHORT). The stop is required to sit inside a
        # buffer of that distance (default: stop distance <= 80% of the way
        # to liq). Skipped when leverage is 1x or less (the estimate
        # degenerates) or the buffer is configured off (0). The same leverage
        # expression the margin block just used, so the two checks cannot
        # disagree about what L is.
        if liq_stop_buffer and liq_stop_buffer > 0:
            try:
                liq_lev = max(float(exchange._calculate_dynamic_leverage(None)), 1.0)
            except Exception:
                liq_lev = 1.0
            if liq_lev > 1.0 and math.isfinite(liq_lev):
                mmr = maintenance_margin_rate if (
                    isinstance(maintenance_margin_rate, (int, float))
                    and math.isfinite(maintenance_margin_rate) and maintenance_margin_rate >= 0) else 0.005
                ok_liq, liq_why = stop_vs_liquidation(
                    sig['entry_price'], sig['stop_loss'], sig['side'], liq_lev,
                    mmr=mmr, buffer=liq_stop_buffer)
                if not ok_liq:
                        _create_shadow(pair, sig, 'LIQ_TOO_CLOSE')
                        errors.append(f'{pair}: stop within the liquidation buffer - not placed ({liq_why})')
                        try:
                            if sig_evt:
                                db.update_signal_event(sig_evt['id'], 'REJECTED',
                                                       rejection_reason='LIQ_TOO_CLOSE')
                        except Exception:
                            pass
                        continue
        if not exchange.setup_futures_symbol(pair, None):
            errors.append(f'{pair}: leverage setup failed')
            try:
                if sig_evt:
                    db.update_signal_event(sig_evt['id'], 'REJECTED', rejection_reason='LEVERAGE_SETUP_FAILED')
            except Exception:
                pass
            continue

        # Row BEFORE order. If the order lands and the process dies before
        # the id is saved, step 1 next cycle finds a pending row with no id
        # and cancels it — a stale row, not a naked position.
        row = db.create_pending({
            'user_id': user_id, 'pair': pair, 'side': sig['side'],
            'amount': amount, 'entry_price': sig['entry_price'],
            'stop_loss': sig['stop_loss'], 'take_profit': sig['take_profit'],
            'entry_atr': sig['entry_atr'], 'strategy': strategy_name,
            'exchange': venue_of(market, pair, sig),
            'is_paper': False, 'zone_key': sig.get('zone_key'),
            # V3.1 intelligence metadata
            'signal_score': sig.get('signal_score'),
            'entry_reason': sig.get('entry_reason'),
            'market_regime': sig.get('market_regime'),
            # V3.3.2 Metadata Persistence
            'signal_metadata': _serialize_metadata(sig, strategy_name),
        })
        if not row:
            errors.append(f'{pair}: could not record the pending order')
            try:
                if sig_evt:
                    db.update_signal_event(sig_evt['id'], 'REJECTED', rejection_reason='DB_CREATE_PENDING_FAILED')
            except Exception:
                pass
            continue

        order = _place_entry(pair, sig['side'], amount, sig['entry_price'], row['id'])
        if order and 'error' in order:
            if order['error'] == 'rejected':
                db.cancel_pending(row['id'], f"Exchange rejected: {order.get('message')}")
                errors.append(f'{pair}: limit order rejected')
            else:
                errors.append(f"{pair}: limit order placement status unknown (left PENDING for recovery)")
                b['cap_left'] -= margin_needed           # it may exist: count it
                b['spendable'] -= margin_needed
                # V3.2.4: Do NOT cancel pending! Let Fetch & Adopt handle it on the next cycle!
            try:
                if sig_evt:
                    db.update_signal_event(sig_evt['id'], 'REJECTED', rejection_reason=f"EXCHANGE_REJECTED: {order.get('message', order.get('error', ''))}")
            except Exception:
                pass
            continue
        elif not order:
            db.cancel_pending(row['id'], 'Exchange rejected the order')
            errors.append(f'{pair}: limit order returned None')
            try:
                if sig_evt:
                    db.update_signal_event(sig_evt['id'], 'REJECTED', rejection_reason='ORDER_RETURNED_NONE')
            except Exception:
                pass
            continue

        db.set_entry_order_id(row['id'], order.get('id'))
        placed.append(pair)
        b['cap_left'] -= margin_needed
        b['spendable'] -= margin_needed
        # Signal accepted — order placed successfully
        try:
            if sig_evt:
                db.update_signal_event(sig_evt['id'], 'ACCEPTED', trade_id=row.get('id'))
        except Exception:
            pass
        logger.info(f"[user {user_id}][SD LIVE] resting {sig['side']} "
                    f"{pair} {amount:.6g} @ {sig['entry_price']:.6g} "
                    f"(${notional:.2f}) sl {sig['stop_loss']:.6g} "
                    f"tp {sig['take_profit']:.6g} — {sig['zone']}")

        _settle_fresh_entry(row['id'], pair, sig['entry_price'], order.get('id'),
                            intent=row)

    if errors:
        logger.warning(f"[user {user_id}][SD LIVE] problems: {errors}")
    # Fills send their own trade card above, so this one covers only the
    # orders now waiting at a zone ΓÇö a resting order is not a position, and
    # reporting it twice would make the book look busier than it is.
    if notifier and placed:
        _notify(notifier.notify_sd_cycle, db, user_id, placed=placed, paper=False)
    return {'placed': placed, 'filled': filled_now, 'bracketed': bracketed,
            'dropped': dropped, 'reconciled': reconciled, 'errors': errors,
            'safe_mode_trigger': safe_mode_trigger}


def paper_r_multiple(t, pnl):
    """`pnl` in units of what the trade risked when it opened: the distance
    from its entry to the stop it opened with, times its size. None when that
    cannot be worked out. Reporting only - nothing is sized or decided from it."""
    try:
        stop0 = getattr(t, 'original_stop_loss', None) or t.stop_loss
        risk = abs(float(t.entry_price) - float(stop0)) * float(t.amount)
        if not (risk > 0):
            return None
        r = float(pnl) / risk
        return r if math.isfinite(r) else None
    except Exception:
        return None


def _paper_r_text(t, pnl):
    r = paper_r_multiple(t, pnl)
    return '' if r is None else f" ({r:+.2f}R)"


def _settle_paper_entries(sd, user_id, db, market, timeframe_s=3600,
                          fill_through_atr=0.05, strategy_name='supply_demand'):
    """U1 for the paper book: resting paper entries fill on trade-through, or
    expire after `entry_ttl_bars` bars - the same rule live's effective TTL
    applies, with honest fills (no fill unless price traded THROUGH the level
    by fill_through_atr of ATR). Inert unless entry_ttl_bars > 0.

    Returns [(pair, reason)] for anything filled or expired this cycle.
    """
    ttl_bars = int(getattr(sd, 'entry_ttl_bars', 0) or 0)
    if ttl_bars <= 0:
        return []
    out = []
    from datetime import timedelta
    try:
        pending = [t for t in db.get_pending_trades(user_id=user_id,
                                                    strategy=strategy_name)
                   if getattr(t, 'is_paper', False)]
    except Exception:
        return []
    for t in pending:
        m = market.get(t.pair)
        if not m or 'df' not in m:
            continue
        df = m['df']
        if df is None or not len(df):
            continue
        et = getattr(t, 'entry_time', None)
        if et is not None and getattr(et, 'tzinfo', None):
            et = et.replace(tzinfo=None)
        ep = float(t.entry_price)
        side = (t.side or '').upper()
        fill = None
        fill_bar_close = None
        stopped = False
        for j in range(len(df)):
            bar_ts = df['timestamp'].iloc[j]
            bar_close = bar_ts + timedelta(seconds=timeframe_s)
            if getattr(bar_close, 'tzinfo', None) is not None:
                bar_close = bar_close.replace(tzinfo=None)
            if et is not None and bar_close <= et:
                continue                      # never judge the entry bar
            atr_v = 0.0
            try:
                if 'atr' in df.columns and pd.notna(df['atr'].iloc[j]):
                    atr_v = float(df['atr'].iloc[j])
            except (KeyError, TypeError, ValueError):
                atr_v = 0.0
            buf = max(float(fill_through_atr) * atr_v, 0.0)
            lo_b = float(df['low'].iloc[j])
            hi_b = float(df['high'].iloc[j])
            if side == 'LONG' and lo_b <= ep - buf:
                fill, fill_bar_close = ep, bar_close
                stopped = bool(t.stop_loss) and lo_b <= float(t.stop_loss)
                break
            if side == 'SHORT' and hi_b >= ep + buf:
                fill, fill_bar_close = ep, bar_close
                stopped = bool(t.stop_loss) and hi_b >= float(t.stop_loss)
                break

        if fill is not None:
            # The fill is effective when its bar CLOSED - the moment the
            # trade-through was observable - so the candles after it are
            # replayed in order instead of being skipped as pre-entry.
            row = db.promote_pending(t.id, fill, t.amount,
                                     entry_time=fill_bar_close)
            if not row:
                continue
            if stopped:
                # The fill bar reached the stop too: book the loss now rather
                # than letting manage_paper's entry-bar guard skip it (the
                # same asymmetry live would pay).
                d = 1.0 if side == 'LONG' else -1.0
                exit_p = float(t.stop_loss)
                gross = (exit_p - ep) * float(t.amount) * d
                fees = (ep + exit_p) * float(t.amount) * TAKER_FEE
                db.close_trade(t.id, exit_p, gross - fees, 'Stop Loss', fees=fees)
                out.append((t.pair, 'Stop Loss'))
                logger.info(f"[user {user_id}][SD PAPER] {t.pair} resting entry filled and "
                            f"stopped on its fill bar @ {exit_p:.6g}")
            else:
                if t.zone_key:
                    sd.record_fill(t.zone_key)
                out.append((t.pair, 'filled'))
                logger.info(f"[user {user_id}][SD PAPER] {t.pair} resting entry filled @ {ep:.6g}")
            continue

        # Expiry: count CLOSED bars after the row was written.
        if et is None:
            continue
        try:
            bars_after = int((df['timestamp'] > et).sum())
        except Exception:
            bars_after = 0
        if bars_after >= ttl_bars:
            db.cancel_pending(t.id, 'TTL Expired')
            out.append((t.pair, 'TTL Expired'))
            logger.info(f"[user {user_id}][SD PAPER] {t.pair} resting entry expired after "
                        f"{bars_after} bars - cancelled")
    return out


def _persisted_stop_order_id(db, trade_id):
    """(read_ok, id) for the stop order id stored on the trade row.

    Read straight from the engine, bypassing any swallowed write error, so a
    bracket can verify the id it just tried to record is really on the row.
    read_ok False means the store could not be read at all (a test double, or
    a database outage) - the caller then cannot verify and must not treat
    that as a failed write.
    """
    try:
        # Only a real SQLAlchemy engine can answer. Test doubles expose a
        # recorder for any attribute, so an isinstance gate keeps the check
        # honest where it can be, and absent where it cannot.
        from sqlalchemy.engine import Engine
        engine = getattr(db, 'engine', None)
        if not isinstance(engine, Engine):
            return False, None
        from sqlalchemy import text as _text
        with engine.begin() as conn:
            row = conn.execute(_text(
                'SELECT stop_order_id FROM trades WHERE id = :i'),
                {'i': trade_id}).fetchone()
        return True, (str(row[0]) if row and row[0] is not None else None)
    except Exception:
        return False, None


def _be_trigger_from_row(t):
    """When the break-even stop became effective, as a naive UTC datetime.

    Read from the stamp written when the move was first recorded
    (signal_metadata.be_trigger_close_ms), or from the in-memory attribute a
    previous cycle in this process set. None when the row carries no stamp -
    the caller then falls back to recomputing the trigger from the visible
    bars.
    """
    close = getattr(t, 'be_trigger_close', None)
    if close is not None:
        return close
    meta = getattr(t, 'signal_metadata', None)
    if isinstance(meta, str):
        try:
            meta = json.loads(meta)
        except ValueError:
            return None
    if not isinstance(meta, dict):
        return None
    ms = meta.get('be_trigger_close_ms')
    if not isinstance(ms, (int, float)) or not math.isfinite(ms):
        return None
    return datetime(1970, 1, 1) + timedelta(milliseconds=int(ms))


def manage_paper(sd, user_id, db, market, notifier=None, timeframe_s=3600, strategy_name='supply_demand',
                 report_r=False, breakeven_at_r=0.0, fill_through_atr=0.05):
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
    # U1: resting paper entries fill/expire before the open book is judged,
    # so a fill made this cycle is then managed like any other position.
    _settle_paper_entries(sd, user_id, db, market, timeframe_s=timeframe_s,
                          fill_through_atr=fill_through_atr,
                          strategy_name=strategy_name)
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
        best_fav = None                    # best favourable price since entry
        # Break-even is applied CHRONOLOGICALLY: once a bar has moved
        # breakeven_at_r in the trade's favour, the stop is at entry from the
        # NEXT bar on. Moving it only after the whole scan (the old code) let
        # a later bar be judged against the original stop: a trade that reached
        # 1R, returned THROUGH entry and then ran to target was booked as a
        # full win, while live - whose exchange stop had already moved to
        # entry - was stopped out at about 0R. That is the paper book reading
        # better than the book it is meant to predict.
        stop0 = getattr(t, 'original_stop_loss', None) or t.stop_loss
        risk0 = (abs(float(t.entry_price) - float(stop0))
                 if stop0 and t.entry_price else 0.0)
        already_at_be = (t.stop_loss is not None and t.entry_price is not None
                         and float(t.stop_loss) == float(t.entry_price))
        # Break-even (2026-10-28): once a bar CLOSE having moved
        # breakeven_at_r in the trade's favour, the stop moves to the entry
        # price. The trigger is recomputed deterministically from the bars
        # every cycle instead of being carried in memory: the moved stop is
        # live only from the trigger bar's CLOSE - the same moment the live
        # bot amends the exchange stop - so the trigger bar itself can never
        # be stopped by the level it created, on this cycle or on a resumed
        # one. (Carrying the state in memory made a restart re-judge the
        # trigger bar against the moved stop and book a loss the live account
        # never took.) 0 disables.
        # The trigger is known two ways: recomputed from the bars in this
        # cycle's window (exact while the trigger bar is still visible), or
        # read back from the stamp written when the move was first recorded
        # (exact after a restart, when the trigger bar may have scrolled out
        # of the window).
        candidate_close = None
        best_fav = None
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
            fav = hi if t.side == 'LONG' else lo
            best_fav = fav if best_fav is None else (
                max(best_fav, fav) if t.side == 'LONG' else min(best_fav, fav))
            if (candidate_close is None and breakeven_at_r > 0 and risk0 > 0
                    and best_fav is not None):
                fav_r = ((best_fav - float(t.entry_price)) if t.side == 'LONG'
                         else (float(t.entry_price) - best_fav)) / risk0
                if fav_r >= breakeven_at_r:
                    candidate_close = bar_close
        persisted_close = _be_trigger_from_row(t)
        if persisted_close is not None:
            trigger_close = persisted_close
        elif candidate_close is not None:
            trigger_close = candidate_close
        else:
            trigger_close = None
        # The stop is already at entry but no trigger bar is visible: the
        # move happened before this window, so every bar in it is judged
        # against the moved stop.
        moved_everywhere = already_at_be and trigger_close is None
        for j in range(len(df)):
            bar_ts = df['timestamp'].iloc[j]
            bar_close = bar_ts + timedelta(seconds=timeframe_s)
            if getattr(bar_close, 'tzinfo', None) is not None:
                bar_close = bar_close.replace(tzinfo=None)
            if et is not None and bar_close <= et:
                continue
            hi = float(df['high'].iloc[j])
            lo = float(df['low'].iloc[j])
            # The stop this bar is judged against: the moved entry stop from
            # the tick after the trigger bar's close, the pre-move stop
            # before it. The trigger bar itself keeps the pre-move stop -
            # reaching the threshold on a bar is what moved the stop at that
            # bar's CLOSE, and a restart must not re-judge that bar against
            # the level it created.
            crossed_here = False
            if trigger_close is not None and bar_close == trigger_close:
                fav = hi if t.side == 'LONG' else lo
                run_fav = fav if best_fav is None else (
                    max(best_fav, fav) if t.side == 'LONG' else min(best_fav, fav))
                # best_fav is the whole-window extreme; a bar at the trigger
                # close that itself reached the threshold is the trigger bar.
                crossed_here = ((run_fav - float(t.entry_price)
                                 if t.side == 'LONG'
                                 else float(t.entry_price) - run_fav) / risk0
                                >= breakeven_at_r) if risk0 > 0 else False
            if (moved_everywhere
                    or (trigger_close is not None
                        and (bar_close > trigger_close
                             or (bar_close == trigger_close and not crossed_here)))):
                stop_cur = float(t.entry_price)
            else:
                stop_cur = (float(stop0) if stop0
                            else (float(t.stop_loss) if t.stop_loss else None))
            # The stop is checked before the target, as it always is: both can
            # print in one bar and the stop is the conservative assumption.
            if t.side == 'LONG':
                if stop_cur and lo <= stop_cur:
                    exit_p, reason = stop_cur, 'Stop Loss'
                elif t.take_profit and hi >= t.take_profit:
                    exit_p, reason = t.take_profit, 'Take Profit'
            else:
                if stop_cur and hi >= stop_cur:
                    exit_p, reason = stop_cur, 'Stop Loss'
                elif t.take_profit and lo <= t.take_profit:
                    exit_p, reason = t.take_profit, 'Take Profit'
            if exit_p is not None:
                break
        if trigger_close is not None and not already_at_be and exit_p is None:
            # Record the moved stop now so the row matches what live would
            # hold, even if no later bar printed yet - and stamp WHEN it
            # became effective, so a restart cannot re-judge the trigger bar.
            trigger_ms = int((trigger_close - datetime(1970, 1, 1))
                             .total_seconds() * 1000)
            db.update_stop_loss(t.id, t.entry_price, be_trigger_ms=trigger_ms)
            t.stop_loss = t.entry_price
            t.be_trigger_close = trigger_close
            logger.info(f"[user {user_id}][SD PAPER] {t.pair} stop moved to break-even")
        if exit_p is None:
            continue

        direction = 1.0 if t.side == 'LONG' else -1.0
        gross = (exit_p - t.entry_price) * t.amount * direction
        fees = (t.entry_price + exit_p) * t.amount * TAKER_FEE
        row = db.close_trade(t.id, exit_p, gross - fees, reason, fees=fees)
        sd.start_cooldown(user_id, t.pair, df)
        closed.append((t.pair, reason, gross - fees))
        # report_r (the engine asks for it for Adaptive only): the same result
        # in units of what the trade risked, so the dollar book can be read
        # against R.
        r_txt = _paper_r_text(t, gross - fees) if report_r else ''
        logger.info(f"[user {user_id}][SD PAPER] {t.pair} closed {reason} "
                    f"@ {exit_p:.6g}, PnL ${gross - fees:+.4f}{r_txt}")
        # One card per closed trade, the same shape a real close sends. A
        # simulated result is only useful if it is read as carefully as a real
        # one, and a batched "closed X, Y" line is not read at all.
        if notifier and row:
            notifier.notify_trade_close(row, gross - fees, reason, 'PAPER', db=db)
    return closed


def run_paper(sd, user_id, db, market, equity, notifier=None, max_open=3,
              timeframe_s=3600, closed=None, min_notional=5.0, max_margin_usage_percent=10.0, strategy_name='supply_demand',
              risk_percent=None, margin_leverage=None, honest_fills=True, fill_through_atr=0.05,
              max_margin_per_trade_pct=None, max_total_stop_risk_pct=None,
              max_same_side_positions=None, market_rules=None,
              liq_stop_buffer=0.2, maintenance_margin_rate=0.005):
    """Open new supply/demand paper positions.

    Exits are NOT run here. `manage_paper` is called by the engine before its
    permission checks, so the book keeps closing even when the account may no
    longer open anything; `closed` is just what that call reported, so this
    can include it in the notification.
    """
    closed = closed or []
    max_open = slots_within_total_risk(max_open, _sizing_risk_percent(sd, risk_percent),
                                       max_total_stop_risk_pct)

    held = [t for t in db.get_open_trades(user_id=user_id, include_paper=True)
            if getattr(t, 'strategy', None) == strategy_name
            and getattr(t, 'is_paper', False)]
    # U1: a resting PAPER entry is an intention, exactly as a live resting
    # order is - it holds its pair, its slot and its side. Only created when
    # entry_ttl_bars > 0 with fill-or-cancel off, so the baseline book is
    # unchanged.
    pend_paper = []
    if (int(getattr(sd, 'entry_ttl_bars', 0) or 0) > 0
            and getattr(sd, 'entry_fill_or_cancel', False) is not True):
        try:
            pend_paper = [t for t in db.get_pending_trades(user_id=user_id,
                                                           strategy=strategy_name)
                          if getattr(t, 'is_paper', False)]
        except Exception:
            pend_paper = []
    held_pairs = {t.pair for t in held} | {t.pair for t in pend_paper}
    # margin_leverage is given by the engine for every strategy (2026-10-28;
    # before, Adaptive only). Without it everything below is as it always was.
    # With it, the paper book follows the live margin rules:
    #   - margin is the position's value at that leverage (the figure, and the
    #     fee allowance, the live path uses for its own margin check);
    #   - the total cap is on ALL of this account's open positions of the
    #     strategy together, and `max_margin_per_trade_pct` caps each one;
    #   - an entry too big for a cap is taken SMALLER, exactly as live does
    #     (fit_notional_to_margin), and not at all if that leaves it under the
    #     exchange minimum.
    used_margin = 0.0
    if margin_leverage:
        used_margin = sum(float(t.amount) * float(t.entry_price) / margin_leverage * (1 + 2 * TAKER_FEE)
                          for t in list(held) + list(pend_paper))

    # Every pair is evaluated before any is taken. Opening as we walked the
    # dict meant capacity was always filled by whatever came first in
    # config order ΓÇö i.e. alphabetically ΓÇö so pairs late in the list could only
    # ever trade when the book happened to be empty. Rank by reward-to-risk
    # instead, which at least selects on something the strategy cares about.
    candidates = []
    # A strategy that reads the market as a whole (Adaptive's leader-trend
    # filter) is handed this account's own market first - its exchange's
    # candles, so a Gate account is judged on Gate's leader and a Binance
    # account on Binance's.
    _takes_reject = _call_takes(sd.check_entry, 'reject_cb')
    _prepare = getattr(sd, 'prepare_market', None)
    if callable(_prepare):
        try:
            _prepare(user_id, market)
        except Exception as e:
            logger.warning(f"[user {user_id}] market preparation failed: {type(e).__name__}: {e}")
    for pair, m in market.items():
        if pair in held_pairs:
            continue
        try:
            if _takes_reject:
                sig = sd.check_entry(
                    user_id, pair, m['df'], htf_df=m.get('htf'), is_paper=True,
                    reject_cb=lambda payload, reason, _m=m, _p=pair:
                        record_gate_rejection(db, user_id, _p, strategy_name,
                                              payload, reason, m=_m))
            else:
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
                if 'zone' in sig and not ('zone_low' in sig and 'zone_high' in sig):
                    import re
                    nums = re.findall(r"[\d.]+", sig['zone'])
                    if len(nums) >= 2:
                        sig['zone_low'] = float(min(float(nums[-2]), float(nums[-1])))
                        sig['zone_high'] = float(max(float(nums[-2]), float(nums[-1])))
            except Exception as e:
                logger.warning(f"[user {user_id}][SD] {pair} metadata enrichment failed (signal preserved): {e}")
                
            # Deduplication
            source_candle = m['df'].iloc[-1]['timestamp'] if 'df' in m and 'timestamp' in m['df'].columns else None
            # ensure string for DB consistency if not None
            if source_candle:
                source_candle = str(source_candle)
            if source_candle and db.has_signal_for_candle(user_id, pair, strategy_name, sig['side'], source_candle):
                continue
            sig['source_candle_time'] = source_candle

            # Quality Gate (SHADOW MODE)
            try:
                from core.quality_gate import evaluate_signal_quality
                q = evaluate_signal_quality(sig, m, strategy_name, user_id)
                sig.update(q)
            except Exception as e:
                logger.error(f"[user {user_id}][SD] Quality gate eval failed for {pair}: {e}")

            candidates.append((pair, sig))
    # Honest paper fills (2026-10-28): live, this entry rests as a limit and
    # fills only when price trades THROUGH the level. The paper book used to
    # open at the signal price the moment the signal printed - fills the live
    # book could never all get, which is most of the paper-vs-live gap.
    # Require the last closed bar to have pushed through the entry by
    # fill_through_atr of ATR; otherwise the live order would still be
    # resting, so paper waits with it.
    skipped_resting = 0
    fill_or_cancel = getattr(sd, 'entry_fill_or_cancel', False) is True
    if fill_or_cancel:
        # Paper = live for a fill-or-cancel strategy. Live, the limit goes out
        # after the signal bar has CLOSED and fills only if price is still at
        # or through its level then - at the market, about that close - or it
        # is cancelled. So paper takes the entry only when the bar closed at
        # or through the level, at the close, and never when the bar already
        # ran the stop (live never sends those). Size stays on the limit, as
        # live sizes it; nothing rests.
        kept = []
        for pair, sig in candidates:
            try:
                last_bar = (market.get(pair) or {})['df'].iloc[-1]
                close_b = float(last_bar['close'])
                ep = float(sig['entry_price'])
                through = (close_b <= ep) if sig['side'] == 'LONG' else (close_b >= ep)
            except Exception:
                through = False
            if through and not sig.get('stopped_on_entry_bar'):
                sig['fill_price'] = close_b
                kept.append((pair, sig))
            else:
                skipped_resting += 1
        candidates = kept
    elif honest_fills:
        # U1: with entry_ttl_bars > 0 (and FOC off) a candidate that has not
        # traded through yet is recorded as a RESTING paper entry and settled
        # by _settle_paper_entries on later cycles, instead of being dropped
        # on this bar. With the flag off (the baseline) nothing changes.
        may_rest = (int(getattr(sd, 'entry_ttl_bars', 0) or 0) > 0
                    and not fill_or_cancel)
        kept = []
        for pair, sig in candidates:
            try:
                df_c = m_ = market.get(pair) or {}
                last_bar = df_c['df'].iloc[-1]
                atr_v = float(last_bar['atr']) if ('atr' in df_c['df'].columns and pd.notna(last_bar.get('atr'))) else 0.0
                buf = max(fill_through_atr * atr_v, 0.0)
                lo_b, hi_b = float(last_bar['low']), float(last_bar['high'])
                ep = float(sig['entry_price'])
                through = (lo_b <= ep - buf) if sig['side'] == 'LONG' else (hi_b >= ep + buf)
                if through:
                    kept.append((pair, sig))
                elif may_rest:
                    sig['_paper_rest'] = True
                    kept.append((pair, sig))
                else:
                    skipped_resting += 1
            except Exception:
                kept.append((pair, sig))
        candidates = kept
    if skipped_resting:
        logger.info(f"[user {user_id}][SD PAPER] {skipped_resting} candidate(s) not filled - "
                    + ("bar did not close at or through the level (fill-or-cancel)" if fill_or_cancel
                       else "entry level not traded through yet"))
    candidates.sort(key=lambda c: c[1]['reward'] / c[1]['risk'], reverse=True)

    # The account's own risk % when the caller passed a usable one, the
    # strategy's otherwise. A local: nothing is stored on the shared strategy.
    risk_pct = _sizing_risk_percent(sd, risk_percent)

    opened = []
    resting = []
    live = len(held_pairs)
    # Paper = live: the same one-side cap run_live applies (half the slots,
    # at least 2; max_same_side_positions overrides, 0 or less turns it off).
    # Without it the paper book could hold three shorts where live holds two.
    same_side_cap = (max(2, (max_open + 1) // 2) if max_same_side_positions is None
                     else int(max_same_side_positions))
    side_counts = {'LONG': 0, 'SHORT': 0}
    for t in list(held) + list(pend_paper):
        s_ = (getattr(t, 'side', '') or '').upper()
        if s_ in side_counts:
            side_counts[s_] += 1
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
                'source_candle_time': sig.get('source_candle_time'),
                'shadow_quality_score': sig.get('shadow_quality_score'),
                'shadow_quality_status': sig.get('shadow_quality_status'),
                'shadow_reject_reason': sig.get('shadow_reject_reason'),
                'exchange': venue_of(market, pair, sig),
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

        side_u = (sig.get('side') or '').upper()
        if same_side_cap > 0 and side_counts.get(side_u, 0) >= same_side_cap:
            try:
                if sig_evt:
                    db.update_signal_event(sig_evt['id'], 'REJECTED',
                                           rejection_reason=f'SAME_SIDE_CAP ({same_side_cap})')
            except Exception:
                pass
            continue

        risk_dollars = equity * (risk_pct / 100.0)
        # Dynamic total stop-risk (owner rule 2026-10-28). The static slot cap
        # above assumes every open position still risks exactly risk_pct of
        # CURRENT equity, but a position opened before a drawdown risks its
        # ORIGINAL dollars - a larger share of the smaller equity. The research
        # simulator has always enforced this dynamically; the engine now does
        # too, so paper and research measure the same exposure.
        if max_total_stop_risk_pct:
            open_risk, unmeasurable = concurrent_stop_risk_dollars(
                list(held) + list(pend_paper))
            cap_dollars = equity * float(max_total_stop_risk_pct) / 100.0
            if unmeasurable:
                try:
                    if sig_evt:
                        db.update_signal_event(sig_evt['id'], 'REJECTED',
                                               rejection_reason='TOTAL_STOP_RISK_UNKNOWN')
                except Exception:
                    pass
                logger.info(f"[user {user_id}][SD PAPER] {pair} not taken: "
                            f"{unmeasurable} open position(s) have no measurable stop - "
                            "the total-risk cap cannot be proven, new risk refused")
                continue
            if open_risk + risk_dollars > cap_dollars * (1 + 1e-9):
                try:
                    if sig_evt:
                        db.update_signal_event(sig_evt['id'], 'REJECTED',
                                               rejection_reason=f'TOTAL_STOP_RISK '
                                               f'(${open_risk + risk_dollars:.2f} > ${cap_dollars:.2f})')
                except Exception:
                    pass
                logger.info(f"[user {user_id}][SD PAPER] {pair} not taken: open stop risk "
                            f"${open_risk:.2f} + ${risk_dollars:.2f} would breach the "
                            f"{max_total_stop_risk_pct:g}% cap (${cap_dollars:.2f})")
                continue
        risk_per_unit = abs(sig['entry_price'] - sig['stop_loss'])
        if risk_per_unit <= 0:
            try:
                if sig_evt:
                    db.update_signal_event(sig_evt['id'], 'REJECTED', rejection_reason='ZERO_RISK')
            except Exception:
                pass
            continue
        amount = risk_dollars / risk_per_unit
        # First check on the size, as in run_live: one that is not a finite
        # number above zero opens nothing. Left to the checks below, NaN
        # passes them all, an infinity is shrunk to the margin cap as if it
        # were a plan, and zero or a negative reads as "under the minimum".
        if not _amount_usable(amount):
            _reject_invalid_amount(db, sig_evt, user_id, pair, amount, 'PAPER')
            continue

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
        margin = None
        if margin_leverage:
            margin = notional / margin_leverage * (1 + 2 * TAKER_FEE)
            limit = max_margin - used_margin
            if max_margin_per_trade_pct:
                limit = min(limit, equity * max_margin_per_trade_pct / 100.0)
            if math.isfinite(margin) and margin > limit:
                fit = fit_notional_to_margin(notional, margin_leverage, limit, min_notional)
                if fit is not None and _amount_usable(fit / sig['entry_price']):
                    notional = fit
                    amount = fit / sig['entry_price']
                    margin = notional / margin_leverage * (1 + 2 * TAKER_FEE)
            if not math.isfinite(margin) or margin > limit * (1 + 1e-9):
                left = max(max_margin - used_margin, 0.0)
                logger.info(f"[user {user_id}][SD PAPER] {pair} not taken: margin ${margin:.2f} at "
                            f"{margin_leverage:g}x does not fit under the cap (${left:.2f} left of "
                            f"${max_margin:.2f} for all positions)")
                try:
                    if sig_evt:
                        db.update_signal_event(sig_evt['id'], 'REJECTED',
                                               rejection_reason=f'PAPER_MARGIN_CAP (needs ${margin:.2f}, ${left:.2f} left)')
                except Exception:
                    pass
                continue
        # Using a conservative 1x leverage estimation for margin checks
        elif notional > max_margin:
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

        # Last gate before the trade row. The margin cap above is the one
        # step that rewrites the size; if what it left is not a finite number
        # above zero, nothing is written. A size the cap cut to exactly zero
        # is the ZERO_AMOUNT below - the one case where zero is what it was.
        if amount != 0 and not _amount_usable(amount):
            _reject_invalid_amount(db, sig_evt, user_id, pair, amount, 'PAPER')
            continue

        if amount <= 0:
            try:
                if sig_evt:
                    db.update_signal_event(sig_evt['id'], 'REJECTED', rejection_reason='ZERO_AMOUNT')
            except Exception:
                pass
            continue

        # Exchange execution rules (2026-12-04): the paper book must not open a
        # size the venue would refuse. The amount is floored to the venue step
        # and then checked against its minimum amount/cost, with contract size
        # applied (one Gate BTC contract is 0.0001 BTC). A size that a floor
        # pushes under a minimum is dropped, never bumped back up - bumping is
        # how a small book silently over-risks. `market_rules` is optional so
        # the exchange-free callers and legacy tests are unchanged.
        if market_rules is not None:
            rules = market_rules.get(pair) if isinstance(market_rules, dict) else None
            if rules is None:
                try:
                    if sig_evt:
                        db.update_signal_event(sig_evt['id'], 'REJECTED',
                                               rejection_reason='NO_MARKET_RULES')
                except Exception:
                    pass
                continue
            # The sizing above is in BASE units; the venue's step/minimum
            # are in CONTRACTS (one Gate BTC contract is 0.0001 BTC).
            # Validating a base amount against contract rules rejected valid
            # orders (0.4 base = 4 contracts of 0.1 read as "0 contracts").
            # Convert at the validator boundary in both directions.
            contract_size = float(rules.get('contract_size') or 1.0)
            if not math.isfinite(contract_size) or contract_size <= 0:
                contract_size = 1.0
            amount_c, rules_ok, rules_why = apply_order_rules(
                amount / contract_size, sig['entry_price'], rules)
            if rules_ok:
                amount = amount_c * contract_size
            if not rules_ok:
                try:
                    if sig_evt:
                        db.update_signal_event(sig_evt['id'], 'REJECTED',
                                               rejection_reason='ORDER_RULES (' +
                                               '; '.join(rules_why)[:120] + ')')
                except Exception:
                    pass
                continue
            notional = amount * sig['entry_price']
            if margin_leverage:
                margin = notional / margin_leverage * (1 + 2 * TAKER_FEE)
                if (not math.isfinite(margin)
                        or margin > (max_margin - used_margin) * (1 + 1e-9)):
                    try:
                        if sig_evt:
                            db.update_signal_event(sig_evt['id'], 'REJECTED',
                                                   rejection_reason='PAPER_MARGIN_CAP_AFTER_RULES')
                    except Exception:
                        pass
                    continue

        # Liquidation distance (2026-12-04): live refuses a stop that sits
        # inside the liquidation buffer. Paper did not, so with 10x and a wide
        # stop it could open a position the live account would have refused -
        # the exact class of paper-vs-live divergence this book exists to avoid.
        # Same helper, same defaults; skipped below 2x exactly as live is.
        if margin_leverage and liq_stop_buffer and liq_stop_buffer > 0:
            ok_liq, liq_why = stop_vs_liquidation(
                sig['entry_price'], sig['stop_loss'], sig['side'],
                margin_leverage, mmr=maintenance_margin_rate,
                buffer=liq_stop_buffer)
            if not ok_liq:
                try:
                    if sig_evt:
                        db.update_signal_event(sig_evt['id'], 'REJECTED',
                                               rejection_reason='LIQ_TOO_CLOSE')
                except Exception:
                    pass
                logger.info(f"[user {user_id}][SD PAPER] {pair} not taken: {liq_why}")
                continue

        if sig.get('_paper_rest'):
            # U1: the level was not traded through on this bar, so the order
            # rests (a PENDING paper row) instead of being dropped. It fills
            # or expires in _settle_paper_entries.
            rest = db.create_pending({
                'user_id': user_id, 'pair': pair, 'side': sig['side'],
                'amount': amount, 'entry_price': sig['entry_price'],
                'stop_loss': sig['stop_loss'], 'take_profit': sig['take_profit'],
                'entry_atr': sig['entry_atr'], 'zone_key': sig.get('zone_key'),
                'strategy': strategy_name, 'is_paper': True,
                'signal_score': sig.get('signal_score'),
                'entry_reason': sig.get('entry_reason'),
                'market_regime': sig.get('market_regime'),
                'signal_metadata': _serialize_metadata(sig, strategy_name),
            })
            if not rest:
                try:
                    if sig_evt:
                        db.update_signal_event(sig_evt['id'], 'REJECTED',
                                               rejection_reason='DB_CREATE_PENDING_FAILED')
                except Exception:
                    pass
                continue
            try:
                if sig_evt:
                    db.update_signal_event(sig_evt['id'], 'ACCEPTED', trade_id=rest['id'])
            except Exception:
                pass
            resting.append(pair)
            live += 1
            if side_u in side_counts:
                side_counts[side_u] += 1
            if margin is not None:
                used_margin += margin
            logger.info(f"[user {user_id}][SD PAPER] resting {sig['side']} {pair} @ "
                        f"{sig['entry_price']:.6g} (TTL {getattr(sd, 'entry_ttl_bars', 0)} bars)")
            continue

        trade = db.log_trade({
            'user_id': user_id, 'pair': pair, 'side': sig['side'],
            # the price the entry actually filled at (fill-or-cancel: the close)
            'amount': amount, 'entry_price': sig.get('fill_price', sig['entry_price']),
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
        if side_u in side_counts:
            side_counts[side_u] += 1
        logger.info(f"[user {user_id}][SD PAPER] {sig['side']} {pair} @ "
                    f"{sig.get('fill_price', sig['entry_price']):.6g} sl {sig['stop_loss']:.6g} "
                    f"tp {sig['take_profit']:.6g} ({sig['zone']})")

        if margin is not None:
            used_margin += margin
            logger.info(f"[user {user_id}][SD PAPER] {pair} risk ${amount * risk_per_unit:.4f} "
                        f"({risk_pct:g}% of ${equity:.2f}), margin ${margin:.2f} at {margin_leverage:g}x, "
                        f"all positions ${used_margin:.2f} of ${max_margin:.2f}")
        live += 1
        if notifier:
            notifier.notify_trade_open(trade, 'PAPER', db=db)

    return {'opened': opened, 'closed': closed, 'resting': resting}

