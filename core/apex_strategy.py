"""VIZHI APEX - an Adaptive-based strategy of its own (PAPER / RESEARCH ONLY).

APEX reuses the Adaptive engine's machinery as it is - the candle frame,
pivots, regime, structure, liquidity sweep, breakout-retest, target, the
paper replay and the engine contract (zones_for / check_entry / record_fill /
start_cooldown) - and changes four things, all inside this file:

1. Graded leader filter. Adaptive turns every setup away while the leader's
   (BTC/USDT) 4h ADX is under 35. APEX instead takes a setup down to a floor
   ADX (`leader_filter.floor_adx`) and, between the floor and `full_adx`,
   lowers its score by up to `max_score_penalty` and its size by down to
   `min_risk_scale`. Below the floor, or against the leader's direction, it
   still takes nothing. floor_adx == full_adx is Adaptive's hard filter.
   NOTE: Adaptive's own 12-month replay found setups under ADX 35 lost money.
   The floor is therefore a hypothesis for tools/apex_lab.py to test, not a
   setting to trust.

2. Every rejection has a reason. Each gate a setup fails is counted per
   account (``funnel``), logged at DEBUG, and summarised at INFO once per
   bar, so the funnel can be measured instead of guessed.

3. Net-R gate. A setup is taken only if its reward:risk still clears
   `costs.min_net_rr` after a round trip of fees and assumed slippage.

4. Signal metadata. The signal carries the price and time it was judged at,
   the intended entry, the leader reading, base/final score, the size scale
   and the cost assumptions, so slippage (fill vs signal) can be measured
   later. The fill price itself is only known to the engine.

Nothing here is registered with main.py: APEX does not trade, on paper or on
real money, until it is wired in by a separately approved change. Adaptive
itself (core/adaptive_strategy.py) is not modified and its trades, zone keys
and log lines are untouched: APEX uses its own name, config section, zone
tag and log tag.

`risk_scale` is reported in the signal; the existing engine sizes from its
own risk % and does not read it yet.
"""
from __future__ import annotations

import collections
import logging

import numpy as np

from core.adaptive_strategy import (
    AdaptiveStrategy, _Frame, CONFIG_KEY as ADAPTIVE_CONFIG_KEY,
)
from core.supply_demand_pro import TAKER_FEE

logger = logging.getLogger(__name__)

STRATEGY_NAME = "apex"
CONFIG_KEY = STRATEGY_NAME
ZONE_TAG = "_APX_"          # Adaptive uses _ADP_; the two never share a key
LOG_TAG = "APEX"
APEX_VERSION = 1

LEADER_DEFAULTS = {
    "enabled": True,
    "leader": "BTC/USDT",
    "adx_period": 14,
    "floor_adx": 25.0,
    "full_adx": 35.0,
    "max_score_penalty": 10.0,
    "min_risk_scale": 0.5,
    "require_leader_direction": True,
    "direction_lookback_bars": 168,
}
COST_DEFAULTS = {
    "fee_per_side": TAKER_FEE,      # worst case: taker on both sides
    "slippage_bps": 5.0,            # assumed, per side
    "min_net_rr": 1.30,
}
ENTRY_DEFAULTS = {
    "mode": "limit",                # the engine's execution today
    "max_slippage_bps": 15.0,       # market entries beyond this are skipped
}

# Funnel reason keys - one word each so logs and the lab can group them.
R_DATA = "insufficient_data"
R_BAR_SEEN = "bar_already_judged"
R_COOLDOWN = "cooldown"
R_BLOCKED = "pair_held_by_other_strategy"
R_COUNTER_TREND = "side_against_regime_and_structure"
R_RANGE_NO_SWEEP = "range_without_sweep"
R_EXTENDED = "price_extended_from_ema"
R_NO_TREND = "pullback_without_trend"
R_MODE_OFF = "mode_disabled"
R_BAD_ATR = "atr_or_entry_invalid"
R_RISK_TINY = "risk_below_fee_floor"
R_RISK_WIDE = "stop_too_wide"
R_NO_TARGET = "no_target"
R_RR = "rr_below_1.45"
R_NET_RR = "net_rr_after_costs_too_low"
R_SCORE = "score_below_min"
R_LEVEL = "level_not_traded_on_setup_bar"
R_ZONE_USED = "setup_already_traded"
R_LEADER_NA = "leader_unavailable"
R_LEADER_DIR = "against_leader_direction"
R_LEADER_WEAK = "leader_adx_below_floor"
R_LEADER_SCORE = "score_below_min_after_leader_penalty"


def _merged(defaults, given):
    out = dict(defaults)
    out.update({k: v for k, v in (given or {}).items() if v is not None})
    return out


class ApexStrategy(AdaptiveStrategy):
    """Adaptive's setups, a graded leader filter, a net-R gate and a funnel."""

    def __init__(self, config):
        config = config or {}
        own = dict(config.get(CONFIG_KEY) or {})
        lf = _merged(LEADER_DEFAULTS, own.get("leader_filter"))
        # AdaptiveStrategy reads config["adaptive"]. Hand it APEX's section
        # under that name, in a copy: the caller's config and the real
        # Adaptive section are never touched. Its hard market filter is kept
        # running only to READ the leader (prepare_market); APEX decides.
        shadow_own = dict(own)
        shadow_own["market_filter"] = {
            "enabled": bool(lf["enabled"]),
            "leader": lf["leader"],
            "adx_period": int(lf["adx_period"]),
            "min_leader_adx": float(lf["floor_adx"]),
            "require_leader_direction": bool(lf["require_leader_direction"]),
            "direction_lookback_bars": int(lf["direction_lookback_bars"]),
        }
        shadow = dict(config)
        shadow[ADAPTIVE_CONFIG_KEY] = shadow_own
        super().__init__(shadow)

        self.lf = lf
        self.lf_floor = float(lf["floor_adx"])
        self.lf_full = max(float(lf["full_adx"]), self.lf_floor)
        self.lf_penalty = max(0.0, float(lf["max_score_penalty"]))
        self.lf_min_scale = min(1.0, max(0.0, float(lf["min_risk_scale"])))
        costs = _merged(COST_DEFAULTS, own.get("costs"))
        self.fee_per_side = float(costs["fee_per_side"])
        self.slippage_bps = float(costs["slippage_bps"])
        self.min_net_rr = float(costs["min_net_rr"])
        entry = _merged(ENTRY_DEFAULTS, own.get("entry"))
        self.entry_mode = str(entry["mode"]).lower()
        self.max_slippage_bps = float(entry["max_slippage_bps"])
        self.paper_only = True      # live is refused until separately approved

        self.funnel = collections.defaultdict(collections.Counter)   # user -> Counter
        self._funnel_bar = {}
        self._ctx_user = None
        self._note_bar = None

    # ------------------------------------------------------------ funnel
    def _note(self, e, reason):
        """Count a rejection of the newest bar only. The paper replay
        re-judges older bars every cycle; those were counted when they were
        the newest, so counting them again would inflate the funnel."""
        if e != self._note_bar:
            return
        self.funnel[self._ctx_user][reason] += 1
        logger.debug(f"[user {self._ctx_user}][{LOG_TAG}] rejected: {reason}")

    def _flush_funnel(self, user_id, bar_ts):
        """At the first look at a new bar, summarise the previous one."""
        prev = self._funnel_bar.get(user_id)
        if prev is not None and prev != bar_ts:
            c = self.funnel.get(user_id)
            if c:
                body = ", ".join(f"{k}={v}" for k, v in c.most_common())
                logger.info(f"[user {user_id}][{LOG_TAG}] funnel bar {prev}: {body}")
                c.clear()
        self._funnel_bar[user_id] = bar_ts

    def funnel_snapshot(self, user_id):
        return dict(self.funnel.get(user_id) or {})

    # ------------------------------------------------------------- costs
    def round_trip_cost_frac(self):
        """Fees for entry + exit and assumed slippage both ways, as a
        fraction of price."""
        return 2.0 * self.fee_per_side + 2.0 * self.slippage_bps / 1e4

    def net_rr(self, entry, reward, risk):
        """Reward:risk once a round trip of costs is taken off the reward
        and added to the risk."""
        cost = abs(entry) * self.round_trip_cost_frac()
        denom = risk + cost
        return (reward - cost) / denom if denom > 0 else 0.0

    # ---------------------------------------------------- leader grading
    def leader_decision(self, side, score_base, adx, direction):
        """(ok, reason, score_final, risk_scale) for a setup, given the
        leader's ADX and direction at the time it was judged.

        Pure: the lab calls it with the reading as of each historical bar.
        """
        if not self.lf["enabled"]:
            return True, None, float(score_base), 1.0
        if adx is None or not np.isfinite(adx):
            return False, R_LEADER_NA, float(score_base), 0.0
        if self.lf["require_leader_direction"] and direction != side:
            return False, R_LEADER_DIR, float(score_base), 0.0
        if adx < self.lf_floor:
            return False, R_LEADER_WEAK, float(score_base), 0.0
        span = self.lf_full - self.lf_floor
        t = 0.0 if span <= 0 else min(1.0, max(0.0, (self.lf_full - adx) / span))
        score = float(score_base) - self.lf_penalty * t
        scale = 1.0 - (1.0 - self.lf_min_scale) * t
        if score < self.min_score:
            return False, R_LEADER_SCORE, score, 0.0
        return True, None, score, scale

    # ------------------------------------------------- setup (with notes)
    # _setup and _candidate follow AdaptiveStrategy's logic of 2026-11-26
    # line for line; the only additions are the rejection notes and the
    # net-R gate. Adaptive's copy stays the reference and is not changed.

    def _setup(self, fr, e):
        if e + 1 < self._min_bars or fr.atr is None:
            self._note(e, R_DATA)
            return None
        close = self._safe(fr.c[e])
        atr = self._safe(fr.atr[e])
        if close <= 0 or atr <= 0:
            self._note(e, R_BAD_ATR)
            return None
        regime = self._regime(fr, e)
        structure = self._structure(fr, e)

        candidates = []
        for side in ("LONG", "SHORT"):
            if side == "LONG" and regime == "TREND_DOWN" and structure == "BEARISH":
                self._note(e, R_COUNTER_TREND)
                continue
            if side == "SHORT" and regime == "TREND_UP" and structure == "BULLISH":
                self._note(e, R_COUNTER_TREND)
                continue

            sweep, sweep_level = self._liquidity(fr, e, side)
            breakout, breakout_level = self._breakout_retest(fr, e, side)

            if regime == "RANGE":
                if self.require_sweep_for_reversal and not sweep:
                    self._note(e, R_RANGE_NO_SWEEP)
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
                ema = self._safe(fr.ema[e], close) if fr.ema is not None else close
                if abs(close - ema) / atr > 1.25:
                    self._note(e, R_EXTENDED)
                    continue
                if (side == "LONG" and regime != "TREND_UP") or \
                        (side == "SHORT" and regime != "TREND_DOWN"):
                    self._note(e, R_NO_TREND)
                    continue
                entry = ema
                mode = "TREND_PULLBACK"

            if mode in self.disabled_modes:
                self._note(e, R_MODE_OFF)
                continue
            sig = self._candidate(fr, e, side, regime, structure, sweep, sweep_level,
                                  breakout, float(entry), mode)
            if sig:
                candidates.append(sig)

        if not candidates:
            return None
        candidates.sort(key=lambda x: (x["signal_score"], x["rr"]), reverse=True)
        return candidates[0]

    def _candidate(self, fr, e, side, regime, structure, sweep, sweep_level, breakout,
                   entry, reason_mode):
        atr = self._safe(fr.atr[e])
        if atr <= 0 or entry <= 0:
            self._note(e, R_BAD_ATR)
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
            self._note(e, R_RISK_TINY)
            return None
        if risk / entry > self.max_risk_pct:
            self._note(e, R_RISK_WIDE)
            return None
        target = self._target(fr, e, side, entry, stop)
        if target is None:
            self._note(e, R_NO_TARGET)
            return None
        reward = abs(target - entry)
        rr = reward / risk if risk else 0
        if rr < 1.45:
            self._note(e, R_RR)
            return None
        nrr = self.net_rr(entry, reward, risk)
        if nrr < self.min_net_rr:
            self._note(e, R_NET_RR)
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
            self._note(e, R_SCORE)
            return None
        if not (lo <= entry <= hi):
            self._note(e, R_LEVEL)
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
                f"APEX {reason_mode}; regime={regime}; structure={structure}; "
                f"sweep={sweep}; breakout={breakout}; RVOL={rvol:.2f}; "
                f"ADX={adx:.1f}; RR={rr:.2f}; netRR={nrr:.2f}"
            )[:500],
            "market_regime": regime,
            "rr": float(rr),
            "net_rr": float(nrr),
            "adaptive_mode": reason_mode,
            "liquidity_sweep": bool(sweep),
            "sweep_level": None if sweep_level is None else float(sweep_level),
            "breakout_retest": bool(breakout),
            "rvol": float(rvol),
            "rsi": float(rsi),
            "adx": float(adx),
            "signal_price": float(fr.c[e]),
        }

    # ----------------------------------------------------- engine state
    def hydrate_zone_fills(self, rows):
        """As Adaptive's, for APEX's own zone keys only."""
        loaded = 0
        for is_paper, zone_key, count in rows or ():
            if not zone_key or ZONE_TAG not in str(zone_key):
                continue
            suffix = "_PAPER" if is_paper else "_LIVE"
            key = zone_key if zone_key.endswith(suffix) else zone_key + suffix
            self._zone_fills[key] = int(count or 0)
            loaded += 1
        return loaded

    # ----------------------------------------------------------- signal
    def check_entry(self, user_id, pair, df, htf_df=None, is_paper=False):
        if not is_paper:
            # Paper only until a separate, explicit approval wires live in.
            return None
        sig = self._check_entry(user_id, pair, df, htf_df=htf_df, is_paper=is_paper)
        if not sig:
            return sig
        st = self._market_state.get(user_id) or {}
        ok, why, score, scale = self.leader_decision(
            sig["side"], sig["signal_score"], st.get("adx"), st.get("direction"))
        if not ok:
            self.funnel[user_id][why] += 1
            logger.info(f"[user {user_id}][{LOG_TAG}] {pair} {sig['side']} setup not taken: {why} "
                        f"(leader ADX {st.get('adx')}, direction {st.get('direction')}, "
                        f"score {score:.1f})")
            return None
        sig["score_base"] = sig["signal_score"]
        sig["signal_score"] = round(score, 2)
        sig["risk_scale"] = round(scale, 4)
        sig["leader_adx"] = st.get("adx")
        sig["leader_direction"] = st.get("direction")
        self.funnel[user_id]["signal"] += 1
        return sig

    def _check_entry(self, user_id, pair, df, htf_df=None, is_paper=False):
        self._ctx_user = user_id
        if df is None or len(df) < self._min_bars:
            self.funnel[user_id][R_DATA] += 1
            return None
        i = len(df) - 1
        # The bar judged for the first time this cycle: live judges the
        # newest bar; the paper replay judges bars before it, so the newest
        # one it has not seen yet is i - 1.
        self._note_bar = i - 1 if is_paper else i
        bar_ts = df["timestamp"].iloc[i]
        self._flush_funnel(user_id, bar_ts)
        key = (user_id, pair)
        if self._last_bar.get(key) == bar_ts:
            return None          # the same bar, next cycle: not a rejection
        self._last_bar[key] = bar_ts
        self.funnel[user_id]["evaluated"] += 1
        until = self._cooldown.get(key)
        if until is not None and bar_ts <= until:
            self.funnel[user_id][R_COOLDOWN] += 1
            return None
        if pair in self._blocked.get(user_id, ()):
            self.funnel[user_id][R_BLOCKED] += 1
            return None

        fr = _Frame(df, htf_df, self.pivot_left, self.pivot_right, self.trend_ema)
        if is_paper:
            found = self._paper_fill(fr, until)
            if found is None:
                return None      # nothing filled on this bar
            setup, k = found
        else:
            setup, k = self._setup(fr, i), i
            if setup is None:
                return None

        side, stop = setup["side"], setup["stop_loss"]
        ztype = "Demand" if side == "LONG" else "Supply"
        zts = fr.ts.iloc[k]
        zone_key = f"{user_id}_{pair}{ZONE_TAG}{ztype}_{zts}_" + ("PAPER" if is_paper else "LIVE")
        if self._zone_fills.get(zone_key, 0) >= max(1, self.max_fills):
            self.funnel[user_id][R_ZONE_USED] += 1
            return None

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
            "net_rr": setup["net_rr"],
            "adaptive_mode": setup["adaptive_mode"],
            "liquidity_sweep": setup["liquidity_sweep"],
            "sweep_level": setup["sweep_level"],
            "breakout_retest": setup["breakout_retest"],
            "rvol": setup["rvol"],
            "rsi": setup["rsi"],
            "adx": setup["adx"],
            "setup_time": str(zts),
            "bars_to_fill": int(i - k),
            "stop_hit_on_fill_bar": bool(is_paper and stopped),
            # Slippage evidence: what the strategy saw and intended. The
            # engine knows the real fill; paper fills at the intended entry.
            "apex_version": APEX_VERSION,
            "signal_price": setup["signal_price"],
            "signal_time": str(zts),
            "intended_entry": setup["entry_price"],
            "paper_fill_price": setup["entry_price"] if is_paper else None,
            "entry_mode": self.entry_mode,
            "max_slippage_bps": self.max_slippage_bps,
            "cost_frac_assumed": self.round_trip_cost_frac(),
        }
