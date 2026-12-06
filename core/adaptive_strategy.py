"""VIZHI EDGE ADAPTIVE strategy.

A fourth, regime-aware strategy that is intentionally separate from the three
existing Supply & Demand engines.  It keeps the execution contract used by
``core.supply_demand`` (zones_for/check_entry/record_fill/start_cooldown), so
existing live/paper order-management and safety code can be reused without
being rewritten.

The strategy is deterministic: it detects regime, liquidity sweep, structure,
momentum, volume and risk/reward quality, then trades only when the combined
score clears a configurable gate.

When a signal is handed to the engine
-------------------------------------
A SETUP is judged on a closed bar, from that bar and the bars before it only.
What happens next differs by mode, because the two engine paths differ:

  live    The setup on the last closed bar is returned at once. The engine
          rests a limit order at its level; the order then fills, or the
          engine's own resting-order TTL cancels it.

  paper   The paper path has no resting orders - it fills whatever it is
          handed, immediately, at the signal's price. So a setup is returned
          only on the LATER bar that first trades through its level, within
          ``setup_ttl_bars`` of the setup. Handing over the setup bar itself
          would fill an order at a level the bar had already left, using a
          close that was not yet known when price was there.

``setup_ttl_bars`` is the engine's ``risk.max_resting_hours`` in bars, so a
paper order lives exactly as long as the live one would.
"""
from __future__ import annotations

import logging
import math

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view

from core.supply_demand_pro import SupplyDemandPro, TAKER_FEE

logger = logging.getLogger(__name__)

# One word for the strategy everywhere: trades.strategy, the account's
# strategy_mode and the config.yaml section. The dashboard and the notifier
# look a strategy's settings up as config[<strategy name>], so a section
# under any other name would be read by the engine and by nobody else.
STRATEGY_NAME = "adaptive"
CONFIG_KEY = STRATEGY_NAME
# Marks this strategy's rows in trades.zone_key (the S&D engines use _SD_ and
# _SDP_), which is how the fill counts are found again after a restart.
ZONE_TAG = "_ADP_"

# Used for setup_ttl_bars when risk.max_resting_hours is unset or 0. The live
# engine then never expires a resting entry at all, which paper cannot mirror
# (it only sees the candles in hand), so paper falls back to the 24h the
# platform config documents.
DEFAULT_RESTING_HOURS = 24.0
# adaptive.disabled_modes when the config does not set it. An empty list in
# the config turns every mode back on.
DEFAULT_DISABLED_MODES = ("LIQUIDITY_REVERSAL", "RANGE_SWEEP_REVERSAL")
_TF_SECONDS = {"1m": 60, "5m": 300, "15m": 900, "30m": 1800,
               "1h": 3600, "4h": 14400, "1d": 86400}


def _pivot_indices(high, low, left, right):
    """Indices of the confirmed swing highs and swing lows of a frame.

    A pivot at p is a bar whose high (low) is not exceeded by the `left` bars
    before it or the `right` bars after it. It depends on bars p-left..p+right
    only, so the pivots of the first m bars of a frame are exactly these
    pivots with p < m - right: computing them once serves every prefix.
    """
    n = len(high)
    left, right = max(1, int(left)), max(1, int(right))
    idx = np.arange(left, n - right)
    if idx.size == 0:
        return idx, idx
    before, after = idx - left, idx + 1
    is_high = ((high[idx] >= sliding_window_view(high, left)[before].max(axis=1))
               & (high[idx] >= sliding_window_view(high, right)[after].max(axis=1)))
    is_low = ((low[idx] <= sliding_window_view(low, left)[before].min(axis=1))
              & (low[idx] <= sliding_window_view(low, right)[after].min(axis=1)))
    return idx[is_high], idx[is_low]


class _Frame:
    """One pair's candles as arrays, plus what can be worked out once and
    then read for any bar: the pivots, the higher-timeframe EMA, and when
    each bar closed."""

    def __init__(self, df, htf_df, pivot_left, pivot_right, trend_ema):
        self.n = len(df)
        self.ts = df["timestamp"]
        self.h = df["high"].astype(float).to_numpy()
        self.l = df["low"].astype(float).to_numpy()
        self.c = df["close"].astype(float).to_numpy()

        def col(name):
            return df[name].astype(float).to_numpy() if name in df else None
        self.atr, self.adx, self.rsi = col("atr"), col("adx"), col("rsi")
        self.rvol, self.macd_h, self.ema = col("rvol"), col("macd_histogram"), col("ema_long")

        self.pivot_right = max(1, int(pivot_right))
        self.piv_hi, self.piv_lo = _pivot_indices(self.h, self.l, pivot_left, pivot_right)

        self.close_ns = self._close_times(self.ts)
        self.h_close = self.h_ema = self.h_close_ns = None
        if htf_df is not None and len(htf_df) and "close" in htf_df:
            hc = htf_df["close"].astype(float)
            self.h_close = hc.to_numpy()
            self.h_ema = hc.ewm(span=trend_ema, adjust=False).mean().to_numpy()
            if "timestamp" in htf_df:
                self.h_close_ns = self._close_times(htf_df["timestamp"])

    @staticmethod
    def _close_times(ts):
        """When each bar CLOSED, in ns - its open time plus one bar."""
        try:
            opened = pd.DatetimeIndex(ts).as_unit("ns").asi8
            if len(opened) < 2:
                return None
            return opened + int(np.median(np.diff(opened)))
        except Exception:
            return None

    def htf_rows(self, e):
        """How many higher-timeframe bars had closed by the close of bar `e`.

        The regime of an earlier bar must be read from the higher-timeframe
        bars that existed then, not from the ones in hand now. Without usable
        timestamps that cannot be worked out, so only the last bar (which is
        entitled to everything the engine handed over) gets a regime at all.
        """
        if self.h_close is None:
            return 0
        if self.h_close_ns is not None and self.close_ns is not None:
            return int(np.searchsorted(self.h_close_ns, self.close_ns[e], side="right"))
        return len(self.h_close) if e == self.n - 1 else 0


class AdaptiveStrategy(SupplyDemandPro):
    """Regime + liquidity + structure strategy using the existing execution API."""

    # A live resting entry of this strategy is cancelled by the engine's TTL
    # and by nothing else (see the module docstring). Its entries are levels -
    # a breakout level, a moving average - not zones, so the engine's
    # zone-still-valid check does not apply to them.
    resting_orders_ttl_only = True
    default_resting_hours = DEFAULT_RESTING_HOURS

    def __init__(self, config):
        super().__init__(config)
        config = config or {}
        c = config.get(CONFIG_KEY, {}) or {}
        self.min_score = float(c.get("min_trade_score", 82))
        self.strong_score = float(c.get("strong_trade_score", 90))
        self.lookback = int(c.get("structure_lookback", 20))
        self.pivot_left = int(c.get("pivot_left", 2))
        self.pivot_right = int(c.get("pivot_right", 2))
        self.adx_trend = float(c.get("adx_trend", 23))
        self.adx_range = float(c.get("adx_range", 17))
        self.rsi_long = float(c.get("rsi_long_trigger", 52))
        self.rsi_short = float(c.get("rsi_short_trigger", 48))
        self.rvol_min = float(c.get("min_rvol", 0.85))
        self.breakout_rvol = float(c.get("breakout_rvol", 1.20))
        self.atr_stop = float(c.get("stop_buffer_atr", 0.65))
        self.tp_r = float(c.get("tp_r_multiple", 2.2))
        self.max_risk_pct = float(c.get("max_stop_loss_percent", 5.0)) / 100.0
        self.require_sweep_for_reversal = bool(c.get("require_sweep_for_reversal", True))
        # Modes that never trade. The two reversal modes lost in both halves
        # of a 12-month, 30-pair replay after costs (LIQUIDITY_REVERSAL -0.13R
        # and -0.19R per trade, RANGE_SWEEP_REVERSAL -0.23R and -0.17R) and on
        # the paper book (-0.21R); BREAKOUT_RETEST made +0.09R and +0.11R.
        # A setup of a disabled mode is dropped, not traded as another mode.
        self.disabled_modes = frozenset(
            str(m).strip().upper() for m in
            (c.get("disabled_modes", DEFAULT_DISABLED_MODES) or ()))
        self.cooldown_bars = int(c.get("cooldown_bars_after_exit", 3))
        self.max_fills = int(c.get("max_fills_per_zone", 1))
        self.paper_start_equity = float(c.get("paper_start_equity", 100.0))
        self.risk_percent = float(c.get("risk_percent", 1.0))
        # Its own, not the one super() just read from the supply_demand_pro
        # section: retuning that strategy must not move this one's regime.
        self.trend_ema = int(c.get("trend_ema", 50))
        self.setup_ttl_bars = self._resting_bars(config)
        # Market filter (2026-11): this strategy trades a breakout and its
        # retest, which pays only while the market leader is in a strong
        # trend and only in that trend's direction. On a 12-month replay of
        # 35 pairs every signal together made +0.05R a trade (three quarters
        # of the year slightly negative); the signals taken with the leader's
        # 4h ADX at 35 or more AND in the direction of its last 7 days made
        # +0.50R on the first eight months and +0.74R on the four months the
        # rule had never seen, on about a fifth of the trades. Below that ADX
        # the same signals lost. `enabled: false` restores the old behaviour.
        mf = c.get("market_filter", {}) or {}
        self.mf_enabled = bool(mf.get("enabled", True))
        self.mf_leader = str(mf.get("leader", "BTC/USDT"))
        self.mf_min_adx = float(mf.get("min_leader_adx", 35.0))
        self.mf_adx_period = int(mf.get("adx_period", 14))
        self.mf_require_direction = bool(mf.get("require_leader_direction", True))
        self.mf_direction_bars = int(mf.get("direction_lookback_bars", 168))
        self._market_state = {}      # user_id -> what prepare_market() last read
        self._mf_adx_cache = {}      # (leader bar) -> ADX, shared by every account
        self._last_bar = {}
        self._zone_fills = {}
        self._cooldown = {}
        self._blocked = {}       # user_id -> pairs held live by another strategy
        # user_id -> {stage: count}: why this account's setups did not become
        # entries, counted in the runtime path rather than inferred after the
        # fact. The owner's "five days without a trade" question is answered
        # here - starvation (no_setup) and rejection (a gate) are different
        # repairs and must never be guessed between.
        self._stage_counts = {}

    def _count(self, user_id, stage):
        d = self._stage_counts.setdefault(user_id, {})
        d[stage] = d.get(stage, 0) + 1

    def stage_counts(self, user_id):
        """(dict) stage -> count since this engine started."""
        return dict(self._stage_counts.get(user_id) or {})

    @staticmethod
    def _resting_bars(config):
        """risk.max_resting_hours, in bars of the engine's timeframe."""
        tf_s = _TF_SECONDS.get(str(config.get("timeframe", "1h")), 3600)
        try:
            hours = float((config.get("risk") or {}).get("max_resting_hours") or 0)
        except (TypeError, ValueError):
            hours = 0.0
        if not math.isfinite(hours) or hours <= 0:
            hours = DEFAULT_RESTING_HOURS
        return max(1, int(hours * 3600 // tf_s))

    @property
    def _min_bars(self):
        return max(80, self.lookback + 20)

    # ------------------------------------------------------- engine state
    def hydrate_zone_fills(self, rows):
        """Reload, after a restart, the setups this strategy has already
        acted on.

        `rows` are (is_paper, zone_key, count) from the trades table. Only
        this strategy's keys are taken. Returns how many. The engine passes
        every row a setup produced - filled, still resting, cancelled or
        rejected - so a setup is acted on once whatever became of its order.

        This is what keeps a setup from being traded twice: the bar a signal
        was judged on is remembered in memory only, so after a restart inside
        the same hour the same bar is judged again.
        """
        loaded = 0
        for is_paper, zone_key, count in rows or ():
            if not zone_key or ZONE_TAG not in str(zone_key):
                continue
            suffix = "_PAPER" if is_paper else "_LIVE"
            key = zone_key if zone_key.endswith(suffix) else zone_key + suffix
            self._zone_fills[key] = int(count or 0)
            loaded += 1
        return loaded

    def hydrate_cooldowns(self, rows, timeframe="1h"):
        """Rebuild, after a restart, the cooldown each exit started.

        `rows` are (user_id, pair, exit_time): the latest exit of each of this
        strategy's pairs, from the trades table, in UTC. Returns how many
        were loaded.

        start_cooldown() blocks a pair until `cooldown_bars` bars after the
        last candle that had closed when the exit was booked. That candle is
        worked out again here from the exit time, so the result is the one
        the engine held before it stopped.

        It matters for longer than the cooldown itself. The paper replay
        (_paper_fill) passes over every setup judged at or before that time,
        and that is what keeps a setup which formed while the position was
        still open from being traded after it closed. An engine that forgot
        the cooldown could trade such a setup for as long as it stayed inside
        the replay window.
        """
        n = self.cooldown_bars
        if n <= 0:
            return 0
        tf_s = _TF_SECONDS.get(str(timeframe), 3600)
        loaded = 0
        for row in rows or ():
            try:
                user_id, pair, exit_time = row
                t = pd.Timestamp(exit_time)
                if pd.isna(t) or not pair:
                    continue
                if t.tzinfo is not None:
                    t = t.tz_convert("UTC").tz_localize(None)
                last_closed = t.floor(f"{tf_s}s") - pd.Timedelta(seconds=tf_s)
                until = last_closed + pd.Timedelta(seconds=tf_s * n)
            except Exception:
                continue
            key = (user_id, pair)
            held = self._cooldown.get(key)
            if held is None or until > held:
                self._cooldown[key] = until
                loaded += 1
        return loaded

    def set_blocked_pairs(self, user_id, pairs):
        """Pairs this account must not enter this cycle because ANOTHER
        strategy holds a live position or resting entry on them.

        The exchange nets a symbol's positions (one-way mode), so an entry
        here against another strategy's row on the same pair would shrink or
        flip that position instead of opening its own. The engine passes the
        current set every cycle; an empty one clears it.
        """
        pairs = set(pairs or ())
        if pairs:
            self._blocked[user_id] = pairs
        else:
            self._blocked.pop(user_id, None)

    # ------------------------------------------------------------------ zones
    def zones_for(self, df):
        """Return structure zones used to protect/cancel resting orders.

        These are derived from confirmed pivots but are not the same signal
        logic as the existing S&D engines.  A small ATR envelope makes them
        useful as pending-order anchors and for visual/analytics metadata.
        """
        if df is None or len(df) < max(40, self.lookback + 10):
            return []
        high = df["high"].astype(float).to_numpy()
        low = df["low"].astype(float).to_numpy()
        atr = df["atr"].astype(float).to_numpy() if "atr" in df else np.full(len(df), np.nan)
        out = []
        n = len(df)
        start = max(self.pivot_left, 3)
        end = n - self.pivot_right
        for p in range(start, end):
            a = atr[p]
            if not np.isfinite(a) or a <= 0:
                continue
            left_h = high[p - self.pivot_left:p]
            right_h = high[p + 1:p + 1 + self.pivot_right]
            left_l = low[p - self.pivot_left:p]
            right_l = low[p + 1:p + 1 + self.pivot_right]
            if len(left_h) < self.pivot_left or len(right_h) < self.pivot_right:
                continue
            ts = df["timestamp"].iloc[p]
            if high[p] >= max(left_h.max(), right_h.max()):
                out.append({
                    "type": "Supply", "top": high[p] + a * 0.15,
                    "bottom": high[p] - a * 0.35, "atr20": a,
                    "born": p, "born_ts": ts, "broken": False,
                })
            if low[p] <= min(left_l.min(), right_l.min()):
                out.append({
                    "type": "Demand", "top": low[p] + a * 0.35,
                    "bottom": low[p] - a * 0.15, "atr20": a,
                    "born": p, "born_ts": ts, "broken": False,
                })
        # Keep the newest useful levels only. The engine only needs active
        # levels to decide whether an existing resting order should survive.
        return out[-40:]

    # ------------------------------------------------------------- utilities
    @staticmethod
    def _safe(v, default=0.0):
        try:
            x = float(v)
            return x if math.isfinite(x) else default
        except Exception:
            return default

    # Every helper below judges bar `e` of a frame from bars 0..e only. That
    # is what lets the paper path ask about an earlier bar and get the answer
    # the live path gave when that bar was the newest one.

    def _regime(self, fr, e) -> str:
        rows = fr.htf_rows(e)
        if rows < 60:
            return "NEUTRAL"
        px = self._safe(fr.h_close[rows - 1])
        en = self._safe(fr.h_ema[rows - 1])
        ep = self._safe(fr.h_ema[rows - 3])
        slope = (en - ep) / max(abs(ep), 1e-12)
        adx = self._safe(fr.adx[e]) if fr.adx is not None else 0
        atr_pct = self._safe(fr.atr[e]) / max(self._safe(fr.c[e]), 1e-12) * 100

        if px > en and slope > 0 and adx >= self.adx_trend:
            return "TREND_UP"
        if px < en and slope < 0 and adx >= self.adx_trend:
            return "TREND_DOWN"
        if adx <= self.adx_range and atr_pct < 4.0:
            return "RANGE"
        # ADX between range/trend thresholds: treat as transition rather than
        # pretending a strong trend exists.
        return "TRANSITION"

    @staticmethod
    def _confirmed(pivots, last):
        """How many of a frame's pivots sit at or before bar `last`."""
        return int(np.searchsorted(pivots, last, side="right"))

    def _structure(self, fr, e) -> str:
        # A pivot is only known once the bars to its right have printed.
        nh = self._confirmed(fr.piv_hi, e - fr.pivot_right)
        nl = self._confirmed(fr.piv_lo, e - fr.pivot_right)
        if nh < 2 or nl < 2:
            return "NEUTRAL"
        h1, h2 = fr.h[fr.piv_hi[nh - 2]], fr.h[fr.piv_hi[nh - 1]]
        l1, l2 = fr.l[fr.piv_lo[nl - 2]], fr.l[fr.piv_lo[nl - 1]]
        if h2 > h1 and l2 > l1:
            return "BULLISH"
        if h2 < h1 and l2 < l1:
            return "BEARISH"
        return "NEUTRAL"

    def _liquidity(self, fr, e, side: str):
        """Detect a sweep of the most recent confirmed swing - confirmed
        without the help of bar `e` itself."""
        last = e - 1 - fr.pivot_right
        if side == "LONG":
            n = self._confirmed(fr.piv_lo, last)
            if n:
                level = fr.l[fr.piv_lo[n - 1]]
                return bool(fr.l[e] < level and fr.c[e] > level), level
        else:
            n = self._confirmed(fr.piv_hi, last)
            if n:
                level = fr.h[fr.piv_hi[n - 1]]
                return bool(fr.h[e] > level and fr.c[e] < level), level
        return False, None

    def _breakout_retest(self, fr, e, side: str):
        """A breakout must have happened on the previous closed candle; the
        current candle is the retest. This avoids using the current candle's
        late close to claim an earlier fill.
        """
        if e + 1 < self.lookback + 5:
            return False, None
        prev = e - 1
        ref_hi = np.max(fr.h[prev - self.lookback:prev])
        ref_lo = np.min(fr.l[prev - self.lookback:prev])
        v_prev = self._safe(fr.rvol[prev]) if fr.rvol is not None else 1.0
        if side == "LONG":
            broke = fr.c[prev] > ref_hi and v_prev >= self.breakout_rvol
            retest = fr.l[e] <= ref_hi and fr.c[e] >= ref_hi
            return bool(broke and retest), ref_hi if broke and retest else None
        broke = fr.c[prev] < ref_lo and v_prev >= self.breakout_rvol
        retest = fr.h[e] >= ref_lo and fr.c[e] <= ref_lo
        return bool(broke and retest), ref_lo if broke and retest else None

    def _target(self, fr, e, side, entry, stop):
        """tp_r x risk, pulled in to the nearest obstacle that stands in the way.

        An obstacle is a CONFIRMED swing high (swing low for a short) inside
        the lookback window and beyond the entry - the same pivots that
        define structure and the sweep level. It used to be the high or low
        of ANY bar in the window, and since the entry is itself a recent
        swing level, range edge or EMA, some bar almost always sat just
        beyond it: nearly every target was capped below the 1.45 R:R the
        strategy asks for, and a breakout was capped by its own breakout bar.

        A swing still waiting for the bars to its right is not an obstacle
        yet, so this reads bars 0..e only, like everything else here.
        """
        risk = abs(entry - stop)
        if risk <= 0:
            return None
        first, last = max(0, e - self.lookback), e - fr.pivot_right
        if side == "LONG":
            swings = fr.piv_hi[(fr.piv_hi >= first) & (fr.piv_hi <= last)]
            levels = fr.h[swings]
            levels = levels[levels > entry]
            target = entry + self.tp_r * risk
            if levels.size:
                target = min(target, float(levels.min()))
        else:
            swings = fr.piv_lo[(fr.piv_lo >= first) & (fr.piv_lo <= last)]
            levels = fr.l[swings]
            levels = levels[levels < entry]
            target = entry - self.tp_r * risk
            if levels.size:
                target = max(target, float(levels.max()))
        return float(target)

    def _candidate(self, fr, e, side, regime, structure, sweep, sweep_level, breakout,
                   entry, reason_mode):
        atr = self._safe(fr.atr[e])
        if atr <= 0 or entry <= 0:
            return None
        hi = self._safe(fr.h[e])
        lo = self._safe(fr.l[e])

        if side == "LONG":
            stop_anchor = sweep_level if sweep and sweep_level else min(lo, entry - atr)
            stop = stop_anchor - self.atr_stop * atr
            if stop >= entry:
                stop = entry - self.atr_stop * atr
        else:
            stop_anchor = sweep_level if sweep and sweep_level else max(hi, entry + atr)
            stop = stop_anchor + self.atr_stop * atr
            if stop <= entry:
                stop = entry + self.atr_stop * atr

        risk = abs(entry - stop)
        if risk <= entry * TAKER_FEE * 10:
            return None
        if risk / entry > self.max_risk_pct:
            return None
        target = self._target(fr, e, side, entry, stop)
        if target is None:
            return None
        reward = abs(target - entry)
        rr = reward / risk if risk else 0
        if rr < 1.45:
            return None

        rvol = self._safe(fr.rvol[e], 1.0) if fr.rvol is not None else 1.0
        rsi = self._safe(fr.rsi[e], 50.0) if fr.rsi is not None else 50.0
        adx = self._safe(fr.adx[e], 0.0) if fr.adx is not None else 0.0
        macd_h = self._safe(fr.macd_h[e], 0.0) if fr.macd_h is not None else 0.0

        score = 0.0
        if (side == "LONG" and regime == "TREND_UP") or (side == "SHORT" and regime == "TREND_DOWN"):
            score += 20
        elif regime == "RANGE":
            score += 12
        elif regime == "TRANSITION":
            score += 7

        if (side == "LONG" and structure == "BULLISH") or (side == "SHORT" and structure == "BEARISH"):
            score += 20
        elif structure == "NEUTRAL":
            score += 8

        if sweep:
            score += 20
        elif breakout:
            score += 17

        momentum_ok = (side == "LONG" and rsi >= self.rsi_long and macd_h >= 0) or \
                      (side == "SHORT" and rsi <= self.rsi_short and macd_h <= 0)
        if momentum_ok:
            score += 15
        elif (side == "LONG" and rsi >= 50) or (side == "SHORT" and rsi <= 50):
            score += 8

        if rvol >= self.breakout_rvol:
            score += 10
        elif rvol >= self.rvol_min:
            score += 6

        if rr >= 2.5:
            score += 15
        elif rr >= 2.0:
            score += 12
        elif rr >= 1.7:
            score += 9
        else:
            score += 5

        if score < self.min_score:
            return None

        # The level must have traded on the setup bar itself.
        if not (lo <= entry <= hi):
            return None

        return {
            "side": side,
            "entry_price": float(entry),
            "stop_loss": float(stop),
            "take_profit": float(target),
            "entry_atr": float(atr),
            "reward": float(reward),
            "risk": float(risk),
            "signal_score": round(score, 2),
            "entry_reason": (
                f"Adaptive {reason_mode}; regime={regime}; structure={structure}; "
                f"sweep={sweep}; breakout={breakout}; RVOL={rvol:.2f}; "
                f"ADX={adx:.1f}; RR={rr:.2f}"
            )[:500],
            "market_regime": regime,
            "rr": float(rr),
            "adaptive_mode": reason_mode,
            "liquidity_sweep": bool(sweep),
            "sweep_level": None if sweep_level is None else float(sweep_level),
            "breakout_retest": bool(breakout),
            "rvol": float(rvol),
            "rsi": float(rsi),
            "adx": float(adx),
        }

    def _setup(self, fr, e):
        """The setup formed on bar `e`, judged from bars 0..e - or None."""
        if e + 1 < self._min_bars or fr.atr is None:
            return None
        close = self._safe(fr.c[e])
        atr = self._safe(fr.atr[e])
        if close <= 0 or atr <= 0:
            return None
        regime = self._regime(fr, e)
        structure = self._structure(fr, e)

        candidates = []
        for side in ("LONG", "SHORT"):
            if side == "LONG" and regime == "TREND_DOWN" and structure == "BEARISH":
                continue
            if side == "SHORT" and regime == "TREND_UP" and structure == "BULLISH":
                continue

            sweep, sweep_level = self._liquidity(fr, e, side)
            breakout, breakout_level = self._breakout_retest(fr, e, side)

            # Reversal requires a sweep. In trend mode a clean breakout/retest
            # or pullback is acceptable. Range mode prefers a sweep.
            if regime == "RANGE":
                if self.require_sweep_for_reversal and not sweep:
                    continue
                entry = sweep_level if sweep_level else close
                mode = "RANGE_SWEEP_REVERSAL"
            elif breakout and breakout_level is not None:
                entry = breakout_level
                mode = "BREAKOUT_RETEST"
            elif sweep and sweep_level is not None:
                entry = sweep_level
                mode = "LIQUIDITY_REVERSAL"
            else:
                # Trend pullback: use EMA20/EMA21 already present in the
                # indicator frame; no trade if price is extended away from it.
                ema = self._safe(fr.ema[e], close) if fr.ema is not None else close
                extension = abs(close - ema) / atr
                if extension > 1.25:
                    continue
                if side == "LONG" and regime != "TREND_UP":
                    continue
                if side == "SHORT" and regime != "TREND_DOWN":
                    continue
                entry = ema
                mode = "TREND_PULLBACK"

            if mode in self.disabled_modes:
                continue
            sig = self._candidate(fr, e, side, regime, structure, sweep, sweep_level,
                                  breakout, float(entry), mode)
            if sig:
                candidates.append(sig)

        if not candidates:
            return None
        candidates.sort(key=lambda x: (x["signal_score"], x["rr"]), reverse=True)
        return candidates[0]

    # ------------------------------------------------------------- signal
    @staticmethod
    def _reaches(fr, j, side, price):
        """Did bar `j` trade at `price` or beyond it, moving against `side`?
        True for a long when the bar's low is at or under the price - which
        is when a resting buy fills, and when a long's stop is hit."""
        return bool(fr.l[j] <= price) if side == "LONG" else bool(fr.h[j] >= price)

    def _paper_fill(self, fr, until):
        """(setup, its bar) for the resting order that would have filled on
        the last closed bar, or None.

        The frame is replayed as the live engine would have run it over the
        last `setup_ttl_bars` bars: the earliest setup rests an order and owns
        the pair until that order fills, exactly as a live PENDING row keeps
        the pair busy; later setups are passed over meanwhile. An order
        resting since before this window has expired, so it is not looked at.
        """
        i = fr.n - 1
        k = max(i - self.setup_ttl_bars, self._min_bars - 1)
        while k < i:
            setup = self._setup(fr, k)
            placed = (setup is not None
                      # live skips a setup whose own bar already ran the stop
                      and not self._reaches(fr, k, setup["side"], setup["stop_loss"])
                      # and one judged while the pair was cooling off
                      and not (until is not None and fr.ts.iloc[k] <= until))
            if not placed:
                k += 1
                continue
            filled = next((j for j in range(k + 1, i + 1)
                           if self._reaches(fr, j, setup["side"], setup["entry_price"])), None)
            if filled is None:
                return None              # still resting, and still holding the pair
            if filled == i:
                return setup, k
            k = filled + 1               # filled on an earlier bar: that was its moment
        return None

    # ------------------------------------------------------- market filter
    def prepare_market(self, user_id, market):
        """Read the market leader from the data this account trades on.

        Called by the engine once per account per cycle, before check_entry,
        with that account's own market dict (its exchange's candles). Only
        closed bars are in it. Anything missing or unreadable leaves the
        state without a reading, and check_entry then takes nothing: a
        filter that cannot see the market does not wave trades through.
        """
        if not self.mf_enabled:
            return
        state = {"adx": None, "direction": None, "why": "leader data unavailable"}
        try:
            m = (market or {}).get(self.mf_leader) or {}
            htf, df = m.get("htf"), m.get("df")
            if htf is None or len(htf) < self.mf_adx_period * 4:
                state["why"] = f"{self.mf_leader} higher-timeframe candles unavailable"
            elif df is None or len(df) <= self.mf_direction_bars:
                state["why"] = f"{self.mf_leader} candles unavailable"
            else:
                # Every account on one exchange gets the same leader candles:
                # the ADX is worked out once per closed bar, not per account.
                ck = (len(htf), str(htf["timestamp"].iloc[-1]) if "timestamp" in htf else None,
                      float(htf["close"].iloc[-1]), float(htf["high"].iloc[-1]),
                      float(htf["low"].iloc[-1]), float(htf["close"].iloc[0]))
                adx = self._mf_adx_cache.get(ck)
                if adx is None:
                    import ta
                    adx = float(ta.trend.ADXIndicator(
                        htf["high"].astype(float), htf["low"].astype(float), htf["close"].astype(float),
                        window=self.mf_adx_period).adx().iloc[-1])
                    self._mf_adx_cache = {ck: adx}          # only the latest bar is ever asked for
                close = df["close"].astype(float)
                now, then = float(close.iloc[-1]), float(close.iloc[-1 - self.mf_direction_bars])
                if math.isfinite(adx) and adx > 0 and then > 0 and math.isfinite(now):
                    state = {"adx": adx, "why": None,
                             "direction": "LONG" if now > then else "SHORT" if now < then else None}
                else:
                    state["why"] = f"{self.mf_leader} reading unusable"
        except Exception as e:
            state["why"] = f"{self.mf_leader} could not be read ({type(e).__name__})"
        self._market_state[user_id] = state

    def market_state(self, user_id):
        """(dict) the leader reading this account was last judged on."""
        return dict(self._market_state.get(user_id) or {})

    def market_allows(self, user_id, side):
        """(allowed, reason). True for every side when the filter is off."""
        if not self.mf_enabled:
            return True, None
        st = self._market_state.get(user_id)
        if not st or st.get("adx") is None:
            return False, (st or {}).get("why") or "market not read yet"
        if st["adx"] < self.mf_min_adx:
            return False, f"{self.mf_leader} trend too weak (ADX {st['adx']:.1f} < {self.mf_min_adx:g})"
        if self.mf_require_direction and st.get("direction") != side:
            return False, f"against {self.mf_leader}'s direction ({st.get('direction')})"
        return True, None

    def check_entry(self, user_id, pair, df, htf_df=None, is_paper=False):
        sig = self._check_entry(user_id, pair, df, htf_df=htf_df, is_paper=is_paper)
        if not sig:
            return sig
        ok, why = self.market_allows(user_id, sig.get("side"))
        if not ok:
            self._count(user_id, 'market_filter')
            logger.info(f"[user {user_id}][ADAPTIVE] {pair} {sig.get('side')} setup not taken: {why}")
            return None
        return sig

    def _check_entry(self, user_id, pair, df, htf_df=None, is_paper=False):
        if df is None or len(df) < self._min_bars:
            self._count(user_id, 'insufficient_bars')
            return None
        i = len(df) - 1
        bar_ts = df["timestamp"].iloc[i]
        key = (user_id, pair)
        if self._last_bar.get(key) == bar_ts:
            # Not a rejection: the same closed bar is judged once. Counted
            # separately so it never looks like the market refused a setup.
            self._count(user_id, 'bar_already_judged')
            return None
        self._last_bar[key] = bar_ts
        until = self._cooldown.get(key)
        if until is not None and bar_ts <= until:
            self._count(user_id, 'cooldown')
            return None
        if pair in self._blocked.get(user_id, ()):
            self._count(user_id, 'foreign_owner')
            return None

        fr = _Frame(df, htf_df, self.pivot_left, self.pivot_right, self.trend_ema)
        if is_paper:
            found = self._paper_fill(fr, until)
            if found is None:
                self._count(user_id, 'no_setup')
                return None
            setup, k = found
        else:
            setup, k = self._setup(fr, i), i
            if setup is None:
                self._count(user_id, 'no_setup')
                return None

        side, stop = setup["side"], setup["stop_loss"]
        ztype = "Demand" if side == "LONG" else "Supply"
        zts = fr.ts.iloc[k]
        zone_key = f"{user_id}_{pair}{ZONE_TAG}{ztype}_{zts}_" + ("PAPER" if is_paper else "LIVE")
        # One trade per setup. The count is reloaded from the trades table at
        # startup (hydrate_zone_fills), so this also holds across a restart.
        if self._zone_fills.get(zone_key, 0) >= max(1, self.max_fills):
            self._count(user_id, 'zone_exhausted')
            return None

        # Live: the setup bar. Paper: the bar the order filled on - the rest
        # of that bar can run on through the stop.
        stopped = self._reaches(fr, i, side, stop)
        return {
            "pair": pair,
            "side": side,
            "entry_price": setup["entry_price"],
            "stop_loss": stop,
            "take_profit": setup["take_profit"],
            "entry_atr": setup["entry_atr"],
            "stopped_on_entry_bar": stopped,
            "zone_key": zone_key,
            "reward": setup["reward"],
            "risk": setup["risk"],
            "zone": f"{ztype} {min(setup['entry_price'], stop):.6g}-{max(setup['entry_price'], stop):.6g}",
            "signal_score": setup["signal_score"],
            "entry_reason": setup["entry_reason"],
            "market_regime": setup["market_regime"],
            "rr": setup["rr"],
            "adaptive_mode": setup["adaptive_mode"],
            "liquidity_sweep": setup["liquidity_sweep"],
            "sweep_level": setup["sweep_level"],
            "breakout_retest": setup["breakout_retest"],
            "rvol": setup["rvol"],
            "rsi": setup["rsi"],
            "adx": setup["adx"],
            # When the setup formed and how long its order waited. The paper
            # path does not act on stopped_on_entry_bar and does not store it,
            # so the same fact is recorded here where the analysis can see it.
            "setup_time": str(zts),
            "bars_to_fill": int(i - k),
            "stop_hit_on_fill_bar": bool(is_paper and stopped),
        }

    def apply_tuning(self, params: dict):
        """Apply only bounded, already-validated adaptive parameters in memory.

        This is deliberately narrow: the learner cannot replace the strategy
        object, execution contract, risk plumbing, or exchange behaviour.
        """
        bounds = {
            "min_trade_score": (80.0, 95.0),
            "strong_trade_score": (88.0, 98.0),
            "rvol_min": (0.85, 1.40),
            "breakout_rvol": (1.10, 1.60),
            "atr_stop": (0.50, 1.00),
            "tp_r": (1.70, 2.80),
            "adx_trend": (20.0, 30.0),
        }
        attr_map = {
            "min_trade_score": "min_score",
            "strong_trade_score": "strong_score",
            "rvol_min": "rvol_min",
            "breakout_rvol": "breakout_rvol",
            "atr_stop": "atr_stop",
            "tp_r": "tp_r",
            "adx_trend": "adx_trend",
        }
        applied = {}
        for key, value in (params or {}).items():
            if key not in bounds or key not in attr_map:
                continue
            lo, hi = bounds[key]
            try:
                value = max(lo, min(hi, float(value)))
            except Exception:
                continue
            setattr(self, attr_map[key], value)
            applied[key] = value
        return applied
