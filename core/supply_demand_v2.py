"""Supply & Demand V2 — Selective & Adaptive Strategy Engine.

Successor to supply_demand.py.  Keeps the same zone-detection foundation
(confirmed pivot → ATR-normalised zone → merge → invalidate) and the same
duck-typed interface so ``run_live``, ``run_paper`` and ``manage_paper``
work without changes.

What V2 adds:
  1. Zone Quality Engine       — score every zone 0-100, ignore weak ones
  2. Freshness / Touch Count   — degrade zones that have been tested repeatedly
  3. Liquidity Sweep Detection — sweep-and-reclaim adds 10 points
  4. Market Structure Engine   — HH/HL/LH/LL, BOS, CHOCH
  5. Dynamic Entry             — aggressive / mid / confirmation based on grade
  6. Dynamic Stop Loss         — structure + sweep + buffer
  7. Dynamic Take Profit       — opposing zone / swing / ATR fallback
  8. Enhanced Candidate Scoring— multi-factor 0-100 trade score

The file is self-contained: import it, instantiate ``SupplyDemandV2(config)``,
and hand the instance to ``sd_mod.run_live`` / ``sd_mod.run_paper`` exactly as
you would a V1 ``SupplyDemand`` object.
"""

import logging
import pandas as pd
import math
from dataclasses import dataclass, field
from typing import List, Optional, Dict, Tuple

import numpy as np

logger = logging.getLogger(__name__)

TAKER_FEE = 0.0005


# ────────────────────────────────────────────────────────────────────
# Data structures
# ────────────────────────────────────────────────────────────────────

@dataclass
class StructureState:
    """Market structure derived from recent swing pivots."""
    bias: str = 'NEUTRAL'       # 'BULLISH' | 'BEARISH' | 'NEUTRAL'
    last_bos_bar: int = -1      # bar index of most recent BOS
    last_choch_bar: int = -1    # bar index of most recent CHOCH
    swing_highs: List[Tuple[int, float]] = field(default_factory=list)
    swing_lows: List[Tuple[int, float]] = field(default_factory=list)
    pattern: str = ''           # e.g. 'HH_HL' or 'LH_LL'


# ────────────────────────────────────────────────────────────────────
# Main strategy class
# ────────────────────────────────────────────────────────────────────

class SupplyDemandV2:
    """Supply & Demand V2 — selective, adaptive zone strategy.

    Duck-typed interface compatible with V1's ``SupplyDemand``:
        zones_for(df)
        check_entry(user_id, pair, df, htf_df, is_paper)
        record_fill(zone_key)
        start_cooldown(user_id, pair, df, bars)
        .risk_percent, .paper_start_equity, .cooldown_bars, .max_fills
    """

    def __init__(self, config):
        self.config = config.get('pair_filter', {})
        c = (config or {}).get('supply_demand_v2', {}) or {}
        # Fall back to V1 config for shared params if V2 section is sparse
        c1 = (config or {}).get('supply_demand', {}) or {}

        def _get(key, default, typ=float):
            val = c.get(key, c1.get(key, default))
            return typ(val)

        # ── Core zone detection (inherited from V1) ──
        self.swing_len      = _get('swing_len', 15, int)
        self.min_zone_distance = _get('min_zone_distance', 44, int)
        self.zone_atr       = _get('zone_height_atr', 1.0)
        self.zone_ttl       = _get('zone_ttl_bars', 200, int)
        self.max_zones      = _get('max_zones', 40, int)
        self.paper_start_equity = _get('paper_start_equity', 100.0)
        self.risk_percent   = _get('risk_percent', 2.0)
        self.max_fills      = _get('max_fills_per_zone', 1, int)
        self.cooldown_bars  = _get('cooldown_bars_after_exit', 3, int)
        risk_c = (config or {}).get('risk', {})
        self.max_sl_pct     = float(risk_c.get('max_stop_loss_percent', 5.0)) / 100.0

        # ── HTF trend ──
        self.trend_filter   = bool(c.get('trend_filter', c1.get('trend_filter', True)))
        self.trend_ema      = _get('trend_ema', 50, int)

        # ── Zone quality engine ──
        self.min_zone_score = _get('min_zone_score', 55, int)
        self.impulse_atr_threshold = _get('impulse_atr_threshold', 1.5)
        self.volume_surge_mult = _get('volume_surge_mult', 1.3)
        self.zone_score_weights = {
            'htf_alignment':      int(c.get('score_htf', 20)),
            'impulse_strength':   int(c.get('score_impulse', 15)),
            'freshness':          int(c.get('score_freshness', 15)),
            'volume':             int(c.get('score_volume', 10)),
            'atr_expansion':      int(c.get('score_atr_expansion', 10)),
            'liquidity_sweep':    int(c.get('score_sweep', 10)),
            'structure_break':    int(c.get('score_bos', 10)),
            'clean_departure':    int(c.get('score_departure', 5)),
            'low_age':            int(c.get('score_age', 5)),
        }

        # ── Freshness / touch tracking ──
        self.max_touches    = _get('max_touches', 3, int)

        # ── Liquidity sweep ──
        self.sweep_lookback = _get('sweep_lookback_bars', 3, int)

        # ── Structure ──
        self.structure_pivot_count = _get('structure_pivot_count', 5, int)
        self.require_bos    = bool(c.get('require_bos', False))

        # ── Entry ──
        self.entry_mode     = str(c.get('entry_mode', 'dynamic'))  # dynamic|mid|near
        # Entries fill when placed or are cancelled, live and on paper alike
        # (run_live step 1 / run_paper; see core/supply_demand.py, 2026-11-21).
        # On the 159-day Gate replay it took V2 from 100 -> 40 to 100 -> 67.
        self.entry_fill_or_cancel = bool(c.get('entry_fill_or_cancel', True))

        # ── Stops & targets ──
        self.stop_buf_atr   = _get('stop_buffer_atr', 0.5)
        self.tp_mult        = _get('tp_atr_mult', 2.0)
        self.use_structure_tp = bool(c.get('use_structure_tp', True))

        # ── Candidate scoring ──
        self.min_trade_score = _get('min_trade_score', 60, int)
        self.trade_score_weights = {
            'zone_quality':    0.30,
            'structure_align': 0.20,
            'liquidity_event': 0.15,
            'rr_ratio':        0.15,
            'freshness':       0.10,
            'volatility_fit':  0.10,
        }

        # ── Per-user state ──
        self._last_bar    = {}   # (user_id, pair) -> ts
        self._zone_fills  = {}   # zone_key -> fill count
        self._cooldown    = {}   # (user_id, pair) -> ts

    # ================================================================
    # 1. ZONE DETECTION  (ported from V1, enriched with metadata)
    # ================================================================

    def zones_for(self, df):
        """Rebuild the zone book from candles.

        Returns a list of zone dicts, each enriched with quality metadata
        used by the scoring engine.  Stateless: recomputed every cycle.
        """
        n = len(df)
        if n < self.swing_len * 2 + 30:
            return []

        high  = df['high'].to_numpy(dtype=float)
        low   = df['low'].to_numpy(dtype=float)
        close = df['close'].to_numpy(dtype=float)
        open_px = df['open'].to_numpy(dtype=float)

        volume = (df['volume'].to_numpy(dtype=float)
                  if 'volume' in df.columns else np.zeros(n))

        # ATR20 via EWM
        prev_close = np.empty(n)
        prev_close[0] = close[0]
        prev_close[1:] = close[:-1]
        tr = np.maximum(high - low,
                        np.maximum(np.abs(high - prev_close),
                                   np.abs(low - prev_close)))
        alpha = 1.0 / 20.0
        atr20 = np.empty(n)
        atr20[0] = tr[0]
        for k in range(1, n):
            atr20[k] = alpha * tr[k] + (1 - alpha) * atr20[k - 1]

        # Volume MA (20)
        vol_ma = np.empty(n)
        vol_ma[:20] = volume[:20].mean() if volume[:20].sum() > 0 else 1.0
        cumsum = np.cumsum(volume)
        for k in range(20, n):
            vol_ma[k] = (cumsum[k] - cumsum[k - 20]) / 20.0

        # ── Collect all swing pivots for structure analysis ──
        sl = self.swing_len
        all_swing_highs = []
        all_swing_lows = []
        for i in range(sl, n - sl):
            wl, wr = i - sl, i + sl + 1
            if high[i] == high[wl:wr].max():
                all_swing_highs.append((i, high[i]))
            if low[i] == low[wl:wr].min():
                all_swing_lows.append((i, low[i]))

        # ── Build zones ──
        zones = []
        last_bar = {'Supply': -10**9, 'Demand': -10**9}

        for i in range(sl * 2, n):
            a20 = atr20[i]
            if not (a20 > 0):
                continue
            p = i - sl
            if p - sl < 0:
                continue

            wl, wr = p - sl, p + sl + 1
            for kind, is_piv in (('Supply', high[p] == high[wl:wr].max()),
                                 ('Demand', low[p] == low[wl:wr].min())):
                if not is_piv:
                    continue
                if (p - last_bar[kind]) < self.min_zone_distance:
                    continue

                mid = (high[p] + low[p]) / 2.0
                h = a20 * self.zone_atr
                ztop, zbot = mid + h / 2, mid - h / 2

                # ── Impulse / departure strength ──
                departure_range = 0.0
                check_end = min(p + sl + 1, n)
                if kind == 'Supply':
                    departure_low = low[p:check_end].min()
                    departure_range = (high[p] - departure_low) / a20 if a20 > 0 else 0
                else:
                    departure_high = high[p:check_end].max()
                    departure_range = (departure_high - low[p]) / a20 if a20 > 0 else 0

                # ── Volume at pivot ──
                vol_at_pivot = volume[p] if p < n else 0
                vol_avg = vol_ma[p] if p < n else 1.0
                volume_surge = (vol_at_pivot / vol_avg) if vol_avg > 0 else 0

                # ── ATR expansion: is ATR elevated vs recent median? ──
                atr_lb = max(0, p - 50)
                atr_median = float(np.median(atr20[atr_lb:p+1])) if p > atr_lb else a20
                atr_expansion = (a20 / atr_median) if atr_median > 0 else 1.0

                # ── Clean departure: first bar after pivot moves away cleanly ──
                clean_departure = False
                if p + 1 < n:
                    if kind == 'Supply':
                        clean_departure = (close[p+1] < open_px[p+1] and
                                           close[p+1] < zbot)
                    else:
                        clean_departure = (close[p+1] > open_px[p+1] and
                                           close[p+1] > ztop)

                # ── Liquidity sweep at the pivot bar ──
                sweep = self._detect_sweep_at_pivot(
                    kind, p, high, low, close, open_px,
                    all_swing_highs if kind == 'Supply' else all_swing_lows)

                # ── Merge into overlapping zone ──
                merged = False
                for z in reversed([z for z in zones if not z['broken']]):
                    if (z['type'] == kind and not z['broken']
                            and ztop >= z['bottom'] and zbot <= z['top']):
                        z['top'] = max(ztop, z['top'])
                        z['bottom'] = min(zbot, z['bottom'])
                        # Keep the stronger metadata
                        if departure_range > z.get('departure_strength', 0):
                            z['departure_strength'] = departure_range
                        if sweep and not z.get('sweep'):
                            z['sweep'] = True
                        merged = True
                        break

                if not merged:
                    zones.append({
                        'top': ztop,
                        'bottom': zbot,
                        'type': kind,
                        'broken': False,
                        'born': i,
                        'born_bar': p,
                        'atr20': a20,
                        'born_ts': df['timestamp'].iloc[i],
                        # V2 metadata
                        'departure_strength': departure_range,
                        'volume_surge': volume_surge,
                        'atr_expansion': atr_expansion,
                        'clean_departure': clean_departure,
                        'sweep': sweep,
                        'touch_count': 0,
                        'first_touch_bar': -1,
                        'last_touch_bar': -1,
                    })
                    last_bar[kind] = p

                    if len([z for z in zones if not z['broken']]) > self.max_zones:
                        for old_z in zones:
                            if not old_z['broken']:
                                old_z['broken'] = True
                                break

            # ── Zone invalidation + touch tracking ──
            for z in zones:
                if z['broken']:
                    continue
                # Invalidation: close through zone
                if z['type'] == 'Supply' and close[i] > z['top']:
                    z['broken'] = True
                elif z['type'] == 'Demand' and close[i] < z['bottom']:
                    z['broken'] = True
                # Touch tracking: price enters zone but doesn't close through
                elif not z['broken'] and z['born'] < i:
                    touched = False
                    if z['type'] == 'Supply' and high[i] >= z['bottom'] and close[i] <= z['top']:
                        touched = True
                    elif z['type'] == 'Demand' and low[i] <= z['top'] and close[i] >= z['bottom']:
                        touched = True
                    if touched:
                        # Don't double-count consecutive bars in the same zone visit
                        if z['last_touch_bar'] < i - 1:
                            z['touch_count'] += 1
                            if z['first_touch_bar'] < 0:
                                z['first_touch_bar'] = i
                        z['last_touch_bar'] = i

        # ── Filter: active, within TTL ──
        active = [z for z in zones
                  if not z['broken']
                  and (n - 1) - z['born'] <= self.zone_ttl]

        # ── Store structure data on the return for check_entry ──
        structure = self._analyze_structure(all_swing_highs, all_swing_lows, n)
        result = _ZoneList(active)
        result.structure = structure
        result.all_swing_highs = all_swing_highs
        result.all_swing_lows = all_swing_lows
        return result

    # ================================================================
    # 2. ZONE QUALITY ENGINE
    # ================================================================

    def _score_zone(self, z, trend, structure, n):
        """Score a zone 0-100 based on its properties."""
        score = 0
        reasons = []
        w = self.zone_score_weights
        age = (n - 1) - z['born']

        # HTF alignment: demand in uptrend, supply in downtrend
        if trend is not None:
            if (z['type'] == 'Demand' and trend == 'UP') or \
               (z['type'] == 'Supply' and trend == 'DOWN'):
                score += w['htf_alignment']
                reasons.append('htf_aligned')

        # Strong impulse away from zone
        if z.get('departure_strength', 0) >= self.impulse_atr_threshold:
            score += w['impulse_strength']
            reasons.append('strong_impulse')

        # Freshness (0 touches = full score, degrades)
        touches = z.get('touch_count', 0)
        if touches == 0:
            score += w['freshness']
            reasons.append('fresh')
        elif touches == 1:
            score += int(w['freshness'] * 0.7)
            reasons.append('1st_retest')
        elif touches == 2:
            score += int(w['freshness'] * 0.3)
            reasons.append('2nd_retest')

        # Volume confirmation at pivot
        if z.get('volume_surge', 0) >= self.volume_surge_mult:
            score += w['volume']
            reasons.append('volume_confirmed')

        # ATR expansion
        if z.get('atr_expansion', 1.0) >= 1.2:
            score += w['atr_expansion']
            reasons.append('atr_expanding')

        # Liquidity sweep
        if z.get('sweep', False):
            score += w['liquidity_sweep']
            reasons.append('liquidity_sweep')

        # Structure break alignment
        if structure and structure.bias != 'NEUTRAL':
            bos_aligns = ((z['type'] == 'Demand' and structure.bias == 'BULLISH') or
                          (z['type'] == 'Supply' and structure.bias == 'BEARISH'))
            if bos_aligns:
                score += w['structure_break']
                reasons.append('bos_aligned')

        # Clean departure
        if z.get('clean_departure', False):
            score += w['clean_departure']
            reasons.append('clean_departure')

        # Low zone age
        if age <= self.zone_ttl * 0.3:
            score += w['low_age']
            reasons.append('young_zone')

        return score, reasons

    # ================================================================
    # 3. LIQUIDITY SWEEP DETECTION
    # ================================================================

    def _detect_sweep_at_pivot(self, kind, p, high, low, close, open_px,
                               prev_pivots):
        """Check if the pivot bar swept a previous level and reclaimed."""
        # Look at recent pivots of the same type
        recent = [pv for pv in prev_pivots if pv[0] < p - self.swing_len]
        if not recent:
            # Also check immediate prior bar (single-bar sweep)
            if p > 0:
                if kind == 'Supply':
                    if high[p] > high[p-1] and close[p] < high[p-1]:
                        return True
                else:
                    if low[p] < low[p-1] and close[p] > low[p-1]:
                        return True
            return False

        for prev_idx, prev_price in reversed(recent[-self.sweep_lookback:]):
            if kind == 'Supply':
                if high[p] > prev_price and close[p] < prev_price:
                    return True
            else:
                if low[p] < prev_price and close[p] > prev_price:
                    return True

        # Single-bar sweep fallback
        if p > 0:
            if kind == 'Supply':
                if high[p] > high[p-1] and close[p] < high[p-1]:
                    return True
            else:
                if low[p] < low[p-1] and close[p] > low[p-1]:
                    return True

        return False

    # ================================================================
    # 4. MARKET STRUCTURE ENGINE
    # ================================================================

    def _analyze_structure(self, swing_highs, swing_lows, n):
        """Determine market structure from swing pivots.

        Detects HH/HL (bullish) vs LH/LL (bearish), BOS, and CHOCH.
        """
        state = StructureState()

        recent_highs = swing_highs[-self.structure_pivot_count:]
        recent_lows = swing_lows[-self.structure_pivot_count:]
        state.swing_highs = recent_highs
        state.swing_lows = recent_lows

        if len(recent_highs) < 2 or len(recent_lows) < 2:
            return state

        # Classify highs
        hh_count = 0
        lh_count = 0
        for j in range(1, len(recent_highs)):
            if recent_highs[j][1] > recent_highs[j-1][1]:
                hh_count += 1
            elif recent_highs[j][1] < recent_highs[j-1][1]:
                lh_count += 1

        # Classify lows
        hl_count = 0
        ll_count = 0
        for j in range(1, len(recent_lows)):
            if recent_lows[j][1] > recent_lows[j-1][1]:
                hl_count += 1
            elif recent_lows[j][1] < recent_lows[j-1][1]:
                ll_count += 1

        bullish_signals = hh_count + hl_count
        bearish_signals = lh_count + ll_count

        if bullish_signals > bearish_signals and bullish_signals >= 2:
            state.bias = 'BULLISH'
            state.pattern = 'HH_HL'
        elif bearish_signals > bullish_signals and bearish_signals >= 2:
            state.bias = 'BEARISH'
            state.pattern = 'LH_LL'
        else:
            state.bias = 'NEUTRAL'
            state.pattern = 'MIXED'

        # BOS detection
        if len(recent_highs) >= 2 and len(recent_lows) >= 2:
            last_sh = recent_highs[-1]
            prev_sh = recent_highs[-2]
            last_sl = recent_lows[-1]
            prev_sl = recent_lows[-2]

            if last_sh[1] > prev_sh[1] and state.bias == 'BULLISH':
                state.last_bos_bar = last_sh[0]
            if last_sl[1] < prev_sl[1] and state.bias == 'BEARISH':
                state.last_bos_bar = last_sl[0]

            # CHOCH: first break against prevailing structure
            if state.bias == 'BULLISH' and last_sl[1] < prev_sl[1]:
                state.last_choch_bar = last_sl[0]
            elif state.bias == 'BEARISH' and last_sh[1] > prev_sh[1]:
                state.last_choch_bar = last_sh[0]

        return state

    # ================================================================
    # 5. HTF TREND  (ported from V1)
    # ================================================================

    def htf_trend(self, htf_df):
        """'UP' / 'DOWN' / 'FLAT' from the higher-timeframe frame."""
        if htf_df is None or len(htf_df) < self.trend_ema + 5:
            return None
        try:
            c = htf_df['close']
            ema = c.ewm(span=self.trend_ema, adjust=False).mean()
            price = float(c.iloc[-1])
            e_now = float(ema.iloc[-1])
            e_prev = float(ema.iloc[-3])
        except (KeyError, IndexError, ValueError):
            return None
        if price > e_now and e_now >= e_prev:
            return 'UP'
        if price < e_now and e_now <= e_prev:
            return 'DOWN'
        return 'FLAT'

    # ================================================================
    # 6. DYNAMIC ENTRY SELECTION
    # ================================================================

    def _select_entry(self, z, zone_score, zone_grade):
        """Choose entry price based on zone quality."""
        zmid = (z['top'] + z['bottom']) / 2.0

        if self.entry_mode == 'mid':
            return zmid
        elif self.entry_mode == 'near':
            if z['type'] == 'Supply':
                return z['bottom']
            else:
                return z['top']

        # Dynamic mode
        if zone_grade == 'A+' and z.get('sweep', False):
            # Aggressive: near the turning edge for best R:R
            if z['type'] == 'Supply':
                return z['bottom']
            else:
                return z['top']
        elif zone_grade in ('A+', 'A'):
            return zmid
        else:
            # Weak zone: deeper entry (more confirmation needed)
            if z['type'] == 'Supply':
                return z['top']
            else:
                return z['bottom']

    # ================================================================
    # 7. DYNAMIC STOP LOSS
    # ================================================================

    def _compute_stop(self, z, structure, side):
        """Compute stop loss using structure + sweep + buffer."""
        a20 = z['atr20']
        buf = self.stop_buf_atr * a20

        if side == 'LONG':
            base_stop = z['bottom']
            structure_stop = base_stop
            if structure and structure.swing_lows:
                for idx, price in reversed(structure.swing_lows):
                    if price < z['bottom']:
                        structure_stop = price
                        break
            raw_stop = min(base_stop, structure_stop)
            sl = raw_stop - buf
            sl_source = 'structure' if structure_stop < base_stop else 'zone_boundary'
        else:
            base_stop = z['top']
            structure_stop = base_stop
            if structure and structure.swing_highs:
                for idx, price in reversed(structure.swing_highs):
                    if price > z['top']:
                        structure_stop = price
                        break
            raw_stop = max(base_stop, structure_stop)
            sl = raw_stop + buf
            sl_source = 'structure' if structure_stop > base_stop else 'zone_boundary'

        return sl, sl_source

    # ================================================================
    # 8. DYNAMIC TAKE PROFIT
    # ================================================================

    def _compute_targets(self, z, entry, side, atr, zones, structure):
        """Compute take profit using opposing zones, swings, or ATR fallback."""
        targets = []
        tp_source = 'atr_fallback'

        if self.use_structure_tp:
            # Opposing zone
            for oz in zones:
                if oz is z or oz.get('broken', False):
                    continue
                if side == 'LONG' and oz['type'] == 'Supply':
                    dist = oz['bottom'] - entry
                    if dist > 0:
                        targets.append((oz['bottom'], dist, 'opposing_zone'))
                elif side == 'SHORT' and oz['type'] == 'Demand':
                    dist = entry - oz['top']
                    if dist > 0:
                        targets.append((oz['top'], dist, 'opposing_zone'))

            # Swing levels
            if structure:
                levels = (structure.swing_highs if side == 'LONG'
                          else structure.swing_lows)
                for idx, price in levels:
                    if side == 'LONG':
                        dist = price - entry
                        if dist > 0:
                            targets.append((price, dist, 'swing_level'))
                    else:
                        dist = entry - price
                        if dist > 0:
                            targets.append((price, dist, 'swing_level'))

        # Sort by distance (nearest first)
        targets.sort(key=lambda t: t[1])

        if targets:
            tp = targets[0][0]
            tp_source = targets[0][2]
        else:
            if side == 'LONG':
                tp = entry + self.tp_mult * atr
            else:
                tp = entry - self.tp_mult * atr

        return tp, tp_source

    # ================================================================
    # 9. ENHANCED CANDIDATE SCORING
    # ================================================================

    def _score_candidate(self, zone_score, rr, z, structure, trend):
        """Multi-factor trade score, normalised to 0-100."""
        w = self.trade_score_weights
        score = 0.0

        # Zone quality (already 0-100)
        score += w['zone_quality'] * zone_score

        # Structure alignment
        struct_score = 0
        if structure and structure.bias != 'NEUTRAL':
            if ((z['type'] == 'Demand' and structure.bias == 'BULLISH') or
                    (z['type'] == 'Supply' and structure.bias == 'BEARISH')):
                struct_score = 100
        score += w['structure_align'] * struct_score

        # Liquidity event
        sweep_score = 100 if z.get('sweep', False) else 0
        score += w['liquidity_event'] * sweep_score

        # R:R ratio (capped contribution)
        rr_score = min(100, rr * 33.3)  # 3R = 100
        score += w['rr_ratio'] * rr_score

        # Freshness
        touches = z.get('touch_count', 0)
        fresh_score = max(0, 100 - touches * 40)
        score += w['freshness'] * fresh_score

        # Volatility fit
        vol_score = min(100, z.get('atr_expansion', 1.0) * 60)
        score += w['volatility_fit'] * vol_score

        return int(score)

    def _trade_grade(self, trade_score):
        if trade_score >= 85:
            return 'A+'
        elif trade_score >= 75:
            return 'A'
        elif trade_score >= 65:
            return 'B'
        elif trade_score >= 55:
            return 'C'
        return 'D'

    def _zone_grade(self, zone_score):
        if zone_score >= 85:
            return 'A+'
        elif zone_score >= 70:
            return 'A'
        elif zone_score >= 55:
            return 'B'
        return 'C'

    # ================================================================
    # 10. CHECK ENTRY  (full pipeline)
    # ================================================================

    def check_entry(self, user_id, pair, df, htf_df=None, is_paper=False):
        """Full V2 entry pipeline.

        Pipeline:
          zones_for → score zones → filter by quality → touch filter →
          trend filter → structure → dynamic entry → dynamic SL/TP →
          candidate score → return best signal or None.
        """
        zones = self.zones_for(df)
        if not zones:
            return None

        i = len(df) - 1
        bar_ts = df['timestamp'].iloc[i]
        key = (user_id, pair)

        if self._last_bar.get(key) == bar_ts:
            return None
        self._last_bar[key] = bar_ts

        # Cooldown
        until = self._cooldown.get(key)
        if until is not None and bar_ts <= until:
            return None

        hi  = float(df['high'].iloc[i])
        lo  = float(df['low'].iloc[i])
        atr = float(df['atr'].iloc[i]) if 'atr' in df.columns else 0.0
        if not (atr > 0):
            return None

        # RVOL Gate (Volume Filter)
        if 'rvol' in df.columns:
            min_rvol = float(self.config.get('min_rvol', 0.5))
            if pd.notna(df['rvol'].iloc[i]) and float(df['rvol'].iloc[i]) < min_rvol:
                return None

        # HTF trend
        trend = None
        if self.trend_filter:
            trend = self.htf_trend(htf_df)
            if trend not in ('UP', 'DOWN'):
                return None

        # Structure (attached by zones_for)
        structure = getattr(zones, 'structure', None)

        # Score and filter each zone, then evaluate as candidates
        candidates = []
        for z in zones:
            if z['born'] >= i:
                continue

            # ── Trend filter ──
            if trend is not None:
                if (z['type'] == 'Demand') != (trend == 'UP'):
                    continue

            # ── Fill limit ──
            zkey_raw = f"{user_id}_{pair}_SD_{z['type']}_{z['born_ts']}"
            zkey = zkey_raw + ('_PAPER' if is_paper else '_LIVE')
            if self._zone_fills.get(zkey, 0) >= self.max_fills:
                continue

            # ── Zone quality score ──
            zone_score, zone_reasons = self._score_zone(z, trend, structure, len(df))
            if zone_score < self.min_zone_score:
                continue

            # ── Touch filter ──
            if z.get('touch_count', 0) > self.max_touches:
                continue

            # ── BOS requirement ──
            if self.require_bos:
                if not structure or structure.bias == 'NEUTRAL':
                    continue
                bos_aligns = ((z['type'] == 'Demand' and structure.bias == 'BULLISH') or
                              (z['type'] == 'Supply' and structure.bias == 'BEARISH'))
                if not bos_aligns:
                    continue

            zone_grade = self._zone_grade(zone_score)

            # ── Dynamic entry price ──
            limit = self._select_entry(z, zone_score, zone_grade)

            # ── Would it have filled on this bar? ──
            if z['type'] == 'Supply':
                if hi < limit:
                    continue
                side = 'SHORT'
            else:
                if lo > limit:
                    continue
                side = 'LONG'

            # ── Dynamic stop loss ──
            stop, sl_source = self._compute_stop(z, structure, side)

            # ── Dynamic take profit ──
            target, tp_source = self._compute_targets(
                z, limit, side, atr, zones, structure)

            # ── Risk validation ──
            risk = abs(limit - stop)
            if risk <= 0 or risk < limit * 2 * TAKER_FEE * 5:
                continue
            if risk / limit > self.max_sl_pct:
                continue

            reward = abs(target - limit)
            rr = reward / risk if risk > 0 else 0

            # ── Fill-bar stop check ──
            stopped = ((side == 'SHORT' and hi >= stop) or
                       (side == 'LONG' and lo <= stop))

            # ── Candidate trade score ──
            trade_score = self._score_candidate(
                zone_score, rr, z, structure, trend)
            if trade_score < self.min_trade_score:
                continue

            trade_grade = self._trade_grade(trade_score)

            candidates.append({
                'pair': pair,
                'side': side,
                'entry_price': limit,
                'stop_loss': stop,
                'take_profit': target,
                'entry_atr': atr,
                'stopped_on_entry_bar': stopped,
                'zone_key': zkey,
                'zone_low': float(z['bottom']),
                'zone_high': float(z['top']),
                'reward': reward,
                'risk': risk,
                'zone': f"{z['type']} {z['bottom']:.6g}-{z['top']:.6g}",
                # V2 metadata
                'zone_score': zone_score,
                'zone_reasons': zone_reasons,
                'zone_grade': zone_grade,
                'zone_touches': z.get('touch_count', 0),
                'zone_age_bars': (len(df) - 1) - z['born'],
                'sweep_detected': z.get('sweep', False),
                'structure_bias': structure.bias if structure else 'UNKNOWN',
                'bos_aligned': 'bos_aligned' in zone_reasons,
                'departure_strength': z.get('departure_strength', 0),
                'trade_score': trade_score,
                'trade_grade': trade_grade,
                'entry_mode': self.entry_mode,
                'sl_source': sl_source,
                'tp_source': tp_source,
                'rr': rr,
                # V3.1 standardised metadata
                'signal_score': trade_score,    # already 0-100
                'entry_reason': (f"S&D V2 {z['type']} zone "
                                 f"{z['bottom']:.6g}-{z['top']:.6g}, "
                                 f"score {zone_score}/100 ({zone_grade}), "
                                 f"{', '.join(zone_reasons)}"),
                'market_regime': (structure.bias if structure
                                  else ('UP' if trend == 'UP'
                                        else 'DOWN' if trend == 'DOWN'
                                        else 'NEUTRAL')),
            })

        if not candidates:
            return None

        # Rank by trade score (not just R:R)
        candidates.sort(key=lambda c: c['trade_score'], reverse=True)
        return candidates[0]

    # ================================================================
    # INTERFACE METHODS (duck-type compatibility with V1)
    # ================================================================

    def record_fill(self, zone_key):
        self._zone_fills[zone_key] = self._zone_fills.get(zone_key, 0) + 1

    def start_cooldown(self, user_id, pair, df, bars=None):
        n = self.cooldown_bars if bars is None else bars
        if n <= 0 or df is None or df.empty:
            return
        if len(df) >= 2:
            step = df['timestamp'].iloc[-1] - df['timestamp'].iloc[-2]
            if step is not None:
                self._cooldown[(user_id, pair)] = df['timestamp'].iloc[-1] + step * n


# ────────────────────────────────────────────────────────────────────
# Helpers
# ────────────────────────────────────────────────────────────────────

class _ZoneList(list):
    """A plain list with extra attributes so zones_for() can carry
    structure data without changing the return type contract."""
    structure = None
    all_swing_highs = []
    all_swing_lows = []

