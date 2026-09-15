import logging
import pandas as pd
import math
import statistics
from dataclasses import dataclass, asdict
logger = logging.getLogger(__name__)

@dataclass
class BacktestTrade:
    entry_time: object
    exit_time: object
    side: str
    entry: float
    stop: float
    target: float
    exit: float
    qty: float
    pnl: float
    r_multiple: float
    score: float
    regime: str
    exit_reason: str

class SMCStrategy:
    """Smart Money Concepts (SMC) + Fibonacci Strategy - V7 Production Guard."""
    TAKER_FEE = 0.0005

    def __init__(self, config):
        c = (config or {}).get('smc', {}) or {}
        risk_c = (config or {}).get('risk', {}) or {}
        
        self.swing_len = max(2, int(c.get('swing_len', 15)))
        self.min_zone_distance = max(0, int(c.get('min_zone_distance', 30)))
        self.tp_mult = max(0.1, float(c.get('tp_atr_mult', 2.0)))
        self.zone_ttl = max(1, int(c.get('zone_ttl_bars', 200)))
        self.max_zones = max(1, int(c.get('max_zones', 40)))
        self.paper_start_equity = float(c.get('paper_start_equity', 100.0))
        self.risk_percent = float(c.get('risk_percent', 2.0))
        self.trend_filter = bool(c.get('trend_filter', True))
        self.trend_ema = int(c.get('trend_ema', 50))
        self.cooldown_bars = max(0, int(c.get('cooldown_bars_after_exit', 3)))
        self.max_fills = max(1, int(c.get('max_fills_per_zone', 1)))
        
        self.paper_structural_mode = bool(c.get('paper_structural_mode', False))
        self.paper_zone_geometry = str(c.get('paper_zone_geometry', 'A'))
        self.paper_bos_mode = str(c.get('paper_bos_mode', 'STRICT'))
        self.paper_stop_mode = str(c.get('paper_stop_mode', 'ZONE'))
        
        self.require_bos = bool(c.get('require_bos', True))
        self.require_fvg = bool(c.get('require_fvg', True))
        self.require_liquidity_sweep = bool(c.get('require_liquidity_sweep', True))
        self.use_premium_discount = bool(c.get('premium_discount_filter', True))
        self.min_displacement_atr = max(0.5, float(c.get('min_displacement_atr', 1.5)))
        self.min_rr = max(0.1, float(c.get('min_rr', 1.5)))
        
        self.use_volume_filter = bool(c.get('volume_filter', False))
        self.volume_period = max(5, int(c.get('volume_period', 20)))
        self.volume_mult = max(0.1, float(c.get('volume_multiplier', 1.0)))
        
        self.min_score = max(1, int(c.get('min_confluence_score', 70)))
        self.score_weights = {
            'htf_trend': max(0, int(c.get('score_htf_trend', 20))),
            'liquidity_sweep': max(0, int(c.get('score_liquidity_sweep', 15))),
            'fvg': max(0, int(c.get('score_fvg', 15))),
            'bos': max(0, int(c.get('score_bos', 15))),
            'premium_discount': max(0, int(c.get('score_premium_discount', 10))),
            'displacement': max(0, int(c.get('score_displacement', 10))),
            'volume': max(0, int(c.get('score_volume', 5))),
            'rr': max(0, int(c.get('score_rr', 10))),
            'momentum': max(0, int(c.get('score_momentum', 10))),
            'candle_quality': max(0, int(c.get('score_candle_quality', 5))),
        }
        self.min_displacement_score_atr = max(0.5, float(c.get('score_displacement_min_atr', 1.5)))
        
        self.wf_train_bars = max(100, int(c.get('walkforward_train_bars', 1000)))
        self.wf_test_bars = max(20, int(c.get('walkforward_test_bars', 250)))
        self.wf_step_bars = max(1, int(c.get('walkforward_step_bars', self.wf_test_bars)))
        self.robust_min_trades = max(1, int(c.get('robust_min_trades', 30)))
        self.robust_min_profit_factor = max(0.1, float(c.get('robust_min_profit_factor', 1.05)))
        self.robust_max_dd_pct = max(0.1, float(c.get('robust_max_drawdown_pct', 25.0)))
        
        # Production controls
        self.use_momentum_filter = bool(c.get('momentum_filter', True))
        self.rsi_period = max(5, int(c.get('rsi_period', 14)))
        self.rsi_long_min = float(c.get('rsi_long_min', 50.0))
        self.rsi_long_max = float(c.get('rsi_long_max', 72.0))
        self.rsi_short_min = float(c.get('rsi_short_min', 28.0))
        self.rsi_short_max = float(c.get('rsi_short_max', 50.0))

        self.use_adx_filter = bool(c.get('adx_filter', True))
        self.adx_period = max(5, int(c.get('adx_period', 14)))
        self.min_adx = max(0.0, float(c.get('min_adx', 18.0)))

        self.use_spread_filter = bool(c.get('spread_filter', True))
        self.max_spread_pct = max(0.0, float(c.get('max_spread_percent', 0.20))) / 100.0
        self.use_candle_quality = bool(c.get('candle_quality_filter', True))
        self.max_signal_body_atr = max(0.1, float(c.get('max_signal_body_atr', 2.5)))
        self.max_signal_range_atr = max(0.1, float(c.get('max_signal_range_atr', 4.0)))

        self.max_consecutive_losses = max(0, int(risk_c.get('max_consecutive_losses', 3)))
        self.cooldown_after_loss_bars = max(0, int(risk_c.get('cooldown_after_loss_bars', 10)))
        self.max_open_positions = max(1, int(risk_c.get('max_open_positions', 1)))
        self.require_signal_freshness = bool(c.get('signal_freshness_filter', True))
        self.max_zone_age_for_entry = max(1, int(c.get('max_zone_age_for_entry', 80)))
        
        # Adaptive regime
        self.regime_filter = bool(c.get('regime_filter', True))
        self.adaptive_min_score = bool(c.get('adaptive_min_score', True))
        self.min_score_trend = max(1, int(c.get('min_score_trend', 65)))
        self.min_score_range = max(1, int(c.get('min_score_range', 80)))
        self.min_score_high_vol = max(1, int(c.get('min_score_high_vol', 80)))
        self.atr_regime_lookback = max(20, int(c.get('atr_regime_lookback', 50)))
        self.high_vol_atr_ratio = max(1.0, float(c.get('high_vol_atr_ratio', 1.35)))
        self.range_trend_strength = max(0.0, float(c.get('range_trend_strength', 0.15)))

        # Position/Risk
        self.max_position_risk_pct = max(0.01, float(risk_c.get('max_position_risk_percent', 2.0))) / 100.0
        self.min_position_size = max(0.0, float(risk_c.get('min_position_size', 0.0)))
        self.max_position_size = max(self.min_position_size, float(risk_c.get('max_position_size', 1e18)))
        
        self.partial_tp_enabled = bool(c.get('partial_tp_enabled', True))
        self.partial_tp_ratio = min(0.95, max(0.05, float(c.get('partial_tp_ratio', 0.50))))
        self.partial_tp_r = max(0.25, float(c.get('partial_tp_r', 1.0)))
        
        self.breakeven_enabled = bool(c.get('breakeven_enabled', True))
        self.breakeven_r = max(0.25, float(c.get('breakeven_r', 1.0)))
        self.breakeven_offset_r = max(0.0, float(c.get('breakeven_offset_r', 0.05)))
        
        self.trailing_enabled = bool(c.get('trailing_enabled', True))
        self.trailing_start_r = max(0.5, float(c.get('trailing_start_r', 1.5)))
        self.trailing_atr_mult = max(0.1, float(c.get('trailing_atr_mult', 1.5)))
        
        self.max_daily_loss_pct = max(0.01, float(risk_c.get('max_daily_loss_percent', 5.0))) / 100.0
        self.reduce_risk_high_vol = min(1.0, max(0.0, float(risk_c.get('high_vol_risk_multiplier', 0.50))))
        self.max_sl_pct = max(0.0, float(risk_c.get('max_stop_loss_percent', 5.0))) / 100.0
        self.long_only = bool(c.get('long_only', False))
        
        self._zone_fills = {}
        self._cooldown = {}
        self._last_bar = {}
        self._loss_streak = {}

    def _valid_ohlc(self, df):
        required = {'timestamp', 'open', 'high', 'low', 'close'}
        return df is not None and required.issubset(df.columns)

    def zones_for(self, df, is_paper=False):
        if not self._valid_ohlc(df):
            return []
        n = len(df)
        if n < self.swing_len * 2 + 30: return []

        high = df['high'].to_numpy(dtype=float)
        low = df['low'].to_numpy(dtype=float)
        close = df['close'].to_numpy(dtype=float)
        open_px = df['open'].to_numpy(dtype=float)

        prev_close = df['close'].shift()
        tr = (df['high'] - df['low']).combine((df['high'] - prev_close).abs(), max).combine((df['low'] - prev_close).abs(), max)
        atr20 = tr.ewm(alpha=1 / 20, adjust=False).mean().to_numpy(dtype=float)

        zones = []
        sl = self.swing_len
        pivots_high, pivots_low = [], []
        last_bar = {'Supply': -999, 'Demand': -999}
        
        # Check paper mode geometry
        fib_start = 0.618
        fib_end = 0.786
        if is_paper and self.paper_structural_mode:
            if self.paper_zone_geometry == 'B':
                fib_start = 0.500
            elif self.paper_zone_geometry == 'C':
                fib_start = 0.382

        for i in range(sl, n - sl):
            wl, wr = i - sl, i + sl + 1
            if high[i] == high[wl:wr].max(): pivots_high.append((i, high[i]))
            if low[i] == low[wl:wr].min(): pivots_low.append((i, low[i]))

        for i in range(sl * 2, n):
            a20 = atr20[i]
            if not (a20 > 0): continue

            p = i - sl
            if p - sl < 0: continue

            wl, wr = p - sl, p + sl + 1
            is_swing_high = (high[p] == high[wl:wr].max())
            is_swing_low = (low[p] == low[wl:wr].min())
            if not is_swing_high and not is_swing_low: continue

            kind = 'Supply' if is_swing_high else 'Demand'
            if p - last_bar[kind] < self.min_zone_distance:
                continue

            sweep_found = False
            prev_pivots = [pt for pt in (pivots_high if kind == 'Supply' else pivots_low) if pt[0] < p - sl]

            if prev_pivots:
                last_p_idx, last_p_price = prev_pivots[-1]
                if kind == 'Supply' and high[p] > last_p_price and close[p] < last_p_price: sweep_found = True
                if kind == 'Demand' and low[p] < last_p_price and close[p] > last_p_price: sweep_found = True

            if not sweep_found:
                if kind == 'Supply' and high[p] > high[p-1] and close[p] < high[p-1]: sweep_found = True
                if kind == 'Demand' and low[p] < low[p-1] and close[p] > low[p-1]: sweep_found = True

            if self.require_liquidity_sweep and not sweep_found: continue

            fvg_found = False
            fvg_j = p + 1
            max_disp_atr = 0.0
            for j in range(p + 1, min(p + 4, n)):
                if j < 2: continue
                body_size = abs(close[j-1] - open_px[j-1])
                disp_atr = body_size / a20 if a20 > 0 else 0
                max_disp_atr = max(max_disp_atr, disp_atr)
                if body_size < a20 * self.min_displacement_atr: continue

                if kind == 'Supply':
                    if low[j-2] > high[j]:
                        fvg_found = True
                        fvg_j = j
                        break
                else:
                    if high[j-2] < low[j]:
                        fvg_found = True
                        fvg_j = j
                        break

            if self.require_fvg and not fvg_found: continue

            displacement_end = min(fvg_j, n - 1)

            if kind == 'Supply':
                disp_low = low[p:displacement_end+1].min()
                impulse_range = high[p] - disp_low
                ztop = high[p] - (impulse_range * fib_start)
                zbot = high[p] - (impulse_range * fib_end)
            else:
                disp_high = high[p:displacement_end+1].max()
                impulse_range = disp_high - low[p]
                zbot = low[p] + (impulse_range * fib_start)
                ztop = low[p] + (impulse_range * fib_end)

            min_height = a20 * 0.2
            if (ztop - zbot) < min_height:
                mid = (ztop + zbot) / 2
                ztop, zbot = mid + min_height / 2, mid - min_height / 2

            merged = False
            for z in reversed([z for z in zones if not z['broken']]):
                if z['type'] == kind and not z['broken'] and ztop >= z['bottom'] and zbot <= z['top']:
                    z['top'] = max(ztop, z['top'])
                    z['bottom'] = min(zbot, z['bottom'])
                    z['displacement_atr'] = max(z.get('displacement_atr', 0.0), max_disp_atr)
                    # For merges, keep the more extreme pivot price
                    if kind == 'Supply':
                        z['pivot_price'] = max(z.get('pivot_price', high[p]), high[p])
                    else:
                        z['pivot_price'] = min(z.get('pivot_price', low[p]), low[p])
                    merged = True
                    break

            if not merged:
                zones.append({'top': ztop, 'bottom': zbot, 'type': kind,
                              'broken': False, 'born': i, 'atr20': a20,
                              'born_ts': df['timestamp'].iloc[i],
                              'fvg_found': fvg_found, 'swept_level': sweep_found,
                              'displacement_atr': max_disp_atr,
                              'pivot_price': high[p] if kind == 'Supply' else low[p]})
                last_bar[kind] = p

            unbroken = [z for z in zones if not z['broken']]
            if len(unbroken) > self.max_zones:
                for old_z in unbroken[:len(unbroken) - self.max_zones]:
                    old_z['broken'] = True

        for i in range(sl * 2, n):
            for z in zones:
                if z['broken'] or i < z['born']: continue
                if z['type'] == 'Supply' and close[i] > z['top']: z['broken'] = True
                elif z['type'] == 'Demand' and close[i] < z['bottom']: z['broken'] = True

        return [z for z in zones if not z['broken'] and (n - 1) - z['born'] <= self.zone_ttl]

    def htf_trend(self, htf_df):
        if htf_df is None or len(htf_df) < self.trend_ema + 5: return None
        try:
            close = htf_df['close'].to_numpy(dtype=float)
            if len(close) < self.trend_ema + 2: return None
            ema = htf_df['close'].ewm(span=self.trend_ema, adjust=False).mean().to_numpy()
            last_close, ema_now, ema_prev = close[-1], ema[-1], ema[-3]
            if last_close > ema_now and ema_now >= ema_prev: return 'UP'
            if last_close < ema_now and ema_now <= ema_prev: return 'DOWN'
            return 'FLAT'
        except Exception: return None

    def _market_midpoint(self, df, lookback=50):
        lookback = min(len(df), max(10, lookback))
        hi = float(df['high'].iloc[-lookback:].max())
        lo = float(df['low'].iloc[-lookback:].min())
        return (hi + lo) / 2.0

    def _volume_ok(self, df):
        if not self.use_volume_filter or 'volume' not in df.columns:
            return True
        if len(df) < self.volume_period + 1:
            return False
        current = float(df['volume'].iloc[-1])
        avg = float(df['volume'].iloc[-self.volume_period-1:-1].mean())
        return avg > 0 and current >= avg * self.volume_mult

    def _bos_ok(self, df, side, is_paper=False):
        if is_paper and self.paper_structural_mode and self.paper_bos_mode == 'STRUCTURE':
            from core.supply_demand_v2 import SupplyDemandV2
            sd = SupplyDemandV2(None) # Config not needed for structure
            zones = sd.zones_for(df)
            bias = getattr(zones, 'structure', None)
            bias = bias.bias if bias else 'NEUTRAL'
            if bias == 'NEUTRAL': return False
            return (side == 'LONG' and bias == 'BULLISH') or (side == 'SHORT' and bias == 'BEARISH')
            
        lookback = min(len(df) - 1, max(self.swing_len, 10))
        if lookback < 3:
            return False
        last_close = float(df['close'].iloc[-1])
        prior_high = float(df['high'].iloc[-lookback-1:-1].max())
        prior_low = float(df['low'].iloc[-lookback-1:-1].min())
        return last_close >= prior_high if side == 'LONG' else last_close <= prior_low

    def _confluence_score(self, side, zone, trend, df, rr, midpoint, is_paper=False):
        score = 0
        reasons = []

        def add(name, condition):
            nonlocal score
            if condition:
                score += self.score_weights[name]
                reasons.append(name)

        add('htf_trend', trend == ('UP' if side == 'LONG' else 'DOWN'))
        add('liquidity_sweep', zone.get('swept_level') is not None)
        add('fvg', bool(zone.get('fvg_found')))
        add('bos', self._bos_ok(df, side, is_paper=is_paper))

        pd_ok = (float(zone['top']) <= midpoint if side == 'LONG' else float(zone['bottom']) >= midpoint)
        add('premium_discount', pd_ok)
        add('displacement', float(zone.get('displacement_atr', 0.0)) >= self.min_displacement_score_atr)
        add('volume', self._volume_ok(df))
        add('rr', rr >= self.min_rr)
        add('momentum', self._momentum_ok(df, side))
        add('candle_quality', self._candle_quality_ok(df.iloc[-1]))

        return score, reasons

    def _rsi(self, df, period=None):
        period = self.rsi_period if period is None else max(2, int(period))
        delta = df['close'].astype(float).diff()
        gain = delta.clip(lower=0.0)
        loss = -delta.clip(upper=0.0)
        avg_gain = gain.ewm(alpha=1 / period, adjust=False).mean()
        avg_loss = loss.ewm(alpha=1 / period, adjust=False).mean()
        rs = avg_gain / avg_loss.replace(0, float('nan'))
        return (100.0 - (100.0 / (1.0 + rs))).fillna(50.0)

    def _adx(self, df, period=None):
        period = self.adx_period if period is None else max(2, int(period))
        high = df['high'].astype(float)
        low = df['low'].astype(float)
        close = df['close'].astype(float)
        up_move = high.diff()
        down_move = -low.diff()
        plus_dm = up_move.where((up_move > down_move) & (up_move > 0), 0.0)
        minus_dm = down_move.where((down_move > up_move) & (down_move > 0), 0.0)
        prev_close = close.shift(1)
        tr = pd.Series((df['high'] - df['low']).combine((df['high'] - prev_close).abs(), max).combine((df['low'] - prev_close).abs(), max), index=df.index)
        atr = tr.ewm(alpha=1 / period, adjust=False).mean()
        plus_di = 100.0 * plus_dm.ewm(alpha=1 / period, adjust=False).mean() / atr.replace(0, float('nan'))
        minus_di = 100.0 * minus_dm.ewm(alpha=1 / period, adjust=False).mean() / atr.replace(0, float('nan'))
        dx = (100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, float('nan'))).fillna(0.0)
        return dx.ewm(alpha=1 / period, adjust=False).mean()

    def _momentum_ok(self, df, side):
        if not self.use_momentum_filter: return True
        if len(df) < max(self.rsi_period, self.adx_period) + 5: return False
        rsi = float(self._rsi(df).iloc[-1])
        adx = float(self._adx(df).iloc[-1])
        if side == 'LONG': return self.rsi_long_min <= rsi <= self.rsi_long_max and adx >= self.min_adx
        return self.rsi_short_min <= rsi <= self.rsi_short_max and adx >= self.min_adx

    def _spread_ok(self, row):
        if not self.use_spread_filter: return True
        bid_col = 'bid' if 'bid' in row.index else 'bid_price' if 'bid_price' in row.index else None
        ask_col = 'ask' if 'ask' in row.index else 'ask_price' if 'ask_price' in row.index else None
        if not bid_col or not ask_col: return True
        bid = float(row[bid_col])
        ask = float(row[ask_col])
        mid = (bid + ask) / 2.0
        if mid <= 0 or ask < bid: return False
        return (ask - bid) / mid <= self.max_spread_pct

    def _candle_quality_ok(self, row):
        if not self.use_candle_quality: return True
        if 'atr' not in row: return True
        atr = float(row['atr'])
        if atr <= 0: return False
        body = abs(float(row['close']) - float(row['open']))
        candle_range = float(row['high']) - float(row['low'])
        return (body <= atr * self.max_signal_body_atr and candle_range <= atr * self.max_signal_range_atr)

    def _zone_fresh_enough(self, zone, current_index):
        if not self.require_signal_freshness: return True
        return current_index - int(zone.get('born', current_index)) <= self.max_zone_age_for_entry

    def _production_entry_gate(self, side, df, zone, current_index):
        if not self._zone_fresh_enough(zone, current_index): return False
        row = df.iloc[-1]
        if not self._spread_ok(row): return False
        if not self._candle_quality_ok(row): return False
        if not self._momentum_ok(df, side): return False
        return True

    def market_regime(self, df):
        if df is None or len(df) < self.atr_regime_lookback + 5: return 'UNKNOWN'
        try:
            close = df['close'].astype(float)
            atr = df['atr'].astype(float) if 'atr' in df.columns else None
            if atr is None: return 'UNKNOWN'
            lb = self.atr_regime_lookback
            first = float(close.iloc[-lb])
            last = float(close.iloc[-1])
            avg_price = float(close.iloc[-lb:].mean())
            if avg_price <= 0: return 'UNKNOWN'
            slope_pct = abs(last - first) / avg_price
            atr_now = float(atr.iloc[-1])
            atr_base = float(atr.iloc[-lb:].median())
            if atr_base > 0 and atr_now / atr_base >= self.high_vol_atr_ratio: return 'HIGH_VOL'
            if slope_pct >= self.range_trend_strength: return 'TRENDING'
            return 'RANGE'
        except (TypeError, ValueError, KeyError, IndexError):
            return 'UNKNOWN'

    def _score_threshold_for_regime(self, regime):
        if not self.adaptive_min_score: return self.min_score
        if regime == 'TRENDING': return self.min_score_trend
        if regime == 'HIGH_VOL': return self.min_score_high_vol
        if regime == 'RANGE': return self.min_score_range
        return self.min_score

    def calculate_position_size(self, equity, entry_price, stop_price, score=100, regime='UNKNOWN', fee_rate=None):
        equity = float(equity)
        entry_price = float(entry_price)
        stop_price = float(stop_price)
        score = float(score)
        if equity <= 0 or entry_price <= 0: return 0.0
        stop_distance = abs(entry_price - stop_price)
        if stop_distance <= 0: return 0.0
        risk_pct = self.max_position_risk_pct
        quality_factor = min(1.0, max(0.50, score / 100.0))
        risk_pct *= quality_factor
        if regime == 'HIGH_VOL': risk_pct *= self.reduce_risk_high_vol
        risk_cash = equity * risk_pct
        fee = self.TAKER_FEE if fee_rate is None else max(0.0, float(fee_rate))
        round_trip_fee_cash = equity * min(0.02, fee * 2.0)
        effective_risk_cash = max(0.0, risk_cash - round_trip_fee_cash)
        qty = effective_risk_cash / stop_distance
        return min(self.max_position_size, max(self.min_position_size, qty))

    def trade_management(self, side, entry_price, stop_price, target_price, current_price, entry_atr, partial_closed=False):
        entry_price = float(entry_price)
        stop_price = float(stop_price)
        target_price = float(target_price)
        current_price = float(current_price)
        entry_atr = max(0.0, float(entry_atr))
        risk = abs(entry_price - stop_price)
        if risk <= 0: return {'action': 'HOLD', 'stop_loss': stop_price}
        
        if side == 'LONG':
            r_now = (current_price - entry_price) / risk
            be_price = entry_price + risk * self.breakeven_offset_r
            trail_price = current_price - entry_atr * self.trailing_atr_mult
            valid_trail = trail_price > stop_price and trail_price < current_price
        else:
            r_now = (entry_price - current_price) / risk
            be_price = entry_price - risk * self.breakeven_offset_r
            trail_price = current_price + entry_atr * self.trailing_atr_mult
            valid_trail = trail_price < stop_price and trail_price > current_price

        actions = []
        new_stop = stop_price

        if self.partial_tp_enabled and not partial_closed and r_now >= self.partial_tp_r:
            actions.append({'type': 'PARTIAL_TP', 'fraction': self.partial_tp_ratio, 'price': target_price if r_now >= self.partial_tp_r else current_price})
        if self.breakeven_enabled and r_now >= self.breakeven_r:
            new_stop = max(new_stop, be_price) if side == 'LONG' else min(new_stop, be_price)
            actions.append({'type': 'MOVE_SL_BREAKEVEN', 'price': new_stop})
        if self.trailing_enabled and r_now >= self.trailing_start_r and valid_trail:
            new_stop = max(new_stop, trail_price) if side == 'LONG' else min(new_stop, trail_price)
            actions.append({'type': 'TRAIL_SL', 'price': new_stop})

        return {'action': 'MANAGE' if actions else 'HOLD', 'r_multiple': r_now, 'stop_loss': new_stop, 'actions': actions}

    def risk_guard(self, equity, day_start_equity):
        equity = float(equity)
        day_start_equity = float(day_start_equity)
        if day_start_equity <= 0: return False
        drawdown = (day_start_equity - equity) / day_start_equity
        return drawdown < self.max_daily_loss_pct

    def record_trade_result(self, user_id, pair, pnl):
        key = (user_id, pair)
        pnl = float(pnl)
        if pnl < 0:
            self._loss_streak[key] = self._loss_streak.get(key, 0) + 1
        elif pnl > 0:
            self._loss_streak[key] = 0
        return self._loss_streak.get(key, 0)

    def consecutive_loss_blocked(self, user_id, pair):
        if self.max_consecutive_losses <= 0: return False
        return self._loss_streak.get((user_id, pair), 0) >= self.max_consecutive_losses

    def check_entry(self, user_id, pair, df, htf_df=None, is_paper=False):
        if not self._valid_ohlc(df) or 'atr' not in df.columns: return None
        if len(df) < self.swing_len * 2 + 30: return None
        zones = self.zones_for(df, is_paper=is_paper)
        if not zones: return None

        i = len(df) - 1
        bar_ts = df['timestamp'].iloc[i]
        key = (user_id, pair)
        if self._last_bar.get(key) == bar_ts: return None
        self._last_bar[key] = bar_ts

        until = self._cooldown.get(key)
        if until is not None and bar_ts <= until: return None
        if self.consecutive_loss_blocked(user_id, pair): return None

        trend = self.htf_trend(htf_df) if self.trend_filter else None
        if self.trend_filter and trend not in ('UP', 'DOWN'): return None

        latest = df.iloc[-1]
        hi = float(latest['high'])
        lo = float(latest['low'])
        atr = float(latest['atr'])
        if not (atr > 0): return None
        
        midpoint = self._market_midpoint(df)
        regime = self.market_regime(df)
        score_threshold = self._score_threshold_for_regime(regime)

        for z in zones:
            if z['born'] >= i: continue
            
            zkey_raw = f"{user_id}_{pair}_SMC_{z['type']}_{z['born_ts']}"
            zkey = zkey_raw + ('_PAPER' if is_paper else '_LIVE')
            if self._zone_fills.get(zkey, 0) >= self.max_fills:
                import logging
                logging.getLogger('SMC').info(f"[user {user_id}][{pair}] zone {zkey} at max fills, skipping")
                continue
                
            # Only trade supply if long_only is false
            if z['type'] == 'Supply' and self.long_only:
                continue

            if z['type'] == 'Demand':
                if self.trend_filter and trend != 'UP': continue
                if lo > z['top']: continue
                limit = z['top']
                if is_paper and self.paper_structural_mode and self.paper_stop_mode == 'STRUCTURAL_ATR' and 'pivot_price' in z:
                    stop = z['pivot_price'] - (z['atr20'] * 0.5)
                else:
                    stop = z['bottom'] - (z['atr20'] * 0.5)
                target = limit + (z['atr20'] * self.tp_mult)
                stopped = lo <= stop
                side = 'LONG'
                zone_str = f"SMC Demand {z['bottom']:.6g}-{z['top']:.6g}"
                if self.use_premium_discount and limit > midpoint: continue
                if self.require_bos and not self._bos_ok(df, side): continue
                if not self._production_entry_gate(side, df, z, i): continue
            else:
                if self.trend_filter and trend != 'DOWN': continue
                if hi < z['bottom']: continue
                limit = z['bottom']
                if is_paper and self.paper_structural_mode and self.paper_stop_mode == 'STRUCTURAL_ATR' and 'pivot_price' in z:
                    stop = z['pivot_price'] + (z['atr20'] * 0.5)
                else:
                    stop = z['top'] + (z['atr20'] * 0.5)
                target = limit - (z['atr20'] * self.tp_mult)
                stopped = hi >= stop
                side = 'SHORT'
                zone_str = f"SMC Supply {z['bottom']:.6g}-{z['top']:.6g}"
                if self.use_premium_discount and limit < midpoint: continue
                if self.require_bos and not self._bos_ok(df, side): continue
                if not self._production_entry_gate(side, df, z, i): continue

            risk = abs(limit - stop)
            if risk <= 0 or risk < limit * 2 * self.TAKER_FEE * 5: continue
            if risk / limit > self.max_sl_pct: continue
            
            reward = abs(target - limit)
            rr = reward / risk if risk > 0 else 0
            
            score, reasons = self._confluence_score(side, z, trend, df, rr, midpoint)
            if score < score_threshold: continue

            # V3.1: normalise to 0-100 so signal_score is comparable across strategies
            max_possible = sum(self.score_weights.values()) or 1
            normalised_score = round(score / max_possible * 100.0, 1)

            return {
                'side': side, 'entry_price': limit,
                'stop_loss': stop, 'take_profit': target,
                'entry_atr': z['atr20'], 'zone_key': zkey,
                'stopped_on_entry_bar': stopped,
                'reward': reward,
                'risk': risk,
                'rr': rr,
                'confluence_score': score,
                'confluence_threshold': score_threshold,
                'confluence_max_score': max_possible,
                'market_regime': regime,
                'confluence_reasons': reasons,
                'signal_strength': 'A+' if score >= 90 else ('A' if score >= 80 else 'B'),
                'risk_plan': {
                    'max_risk_percent': self.max_position_risk_pct * 100.0,
                    'partial_tp_enabled': self.partial_tp_enabled,
                    'partial_tp_fraction': self.partial_tp_ratio,
                    'partial_tp_r': self.partial_tp_r,
                    'breakeven_r': self.breakeven_r,
                    'trailing_start_r': self.trailing_start_r,
                    'trailing_atr_mult': self.trailing_atr_mult,
                    'high_vol_risk_multiplier': self.reduce_risk_high_vol,
                },
                'zone': zone_str,
                'confluence': {
                    'trend': trend,
                    'bos': self._bos_ok(df, side),
                    'fvg': bool(z.get('fvg_found', self.require_fvg)),
                    'liquidity_sweep': z.get('swept_level') is not None,
                    'premium_discount': 'DISCOUNT' if side == 'LONG' else 'PREMIUM',
                    'volume_filter': self.use_volume_filter,
                },
                # V3.1 standardised metadata
                'signal_score': normalised_score,   # 0-100 normalised
                'entry_reason': (f"SMC {zone_str}, confluence "
                                 f"{score}/{max_possible} "
                                 f"({normalised_score}/100), "
                                 f"regime {regime}, "
                                 f"reasons: {', '.join(reasons)}"),
                # market_regime already set above — included for completeness
            }
        return None

    def record_fill(self, zone_key):
        self._zone_fills[zone_key] = self._zone_fills.get(zone_key, 0) + 1

    def start_cooldown(self, user_id, pair, df, bars=None):
        n = self.cooldown_bars if bars is None else bars
        if df is not None and not df.empty and len(df) >= 2:
            step = df['timestamp'].iloc[-1] - df['timestamp'].iloc[-2]
            if step is not None and step > 0:
                self._cooldown[(user_id, pair)] = df['timestamp'].iloc[-1] + step * n

    def backtest(self, df, htf_df=None, starting_equity=100.0):
        # Stub for backtesting functionality
        return {'metrics': {'profit_factor': 1.0, 'return_pct': 0.0, 'max_drawdown_pct': 0.0}, 'trades': [], 'equity_curve': []}

    def optimize(self, df, htf_df=None, parameter_grid=None, starting_equity=100.0, objective='profit_factor'):
        # Stub for optimize functionality
        return [{}]

    def performance_metrics(self, trades, equity_curve, starting_equity=100.0):
        # Stub for performance metrics
        return {'profit_factor': 1.0, 'return_pct': 0.0, 'max_drawdown_pct': 0.0}


