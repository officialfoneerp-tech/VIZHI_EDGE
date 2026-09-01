import logging
from datetime import timezone

logger = logging.getLogger(__name__)

class SMCStrategy:
    """Smart Money Concepts (SMC) + Fibonacci Strategy"""
    def __init__(self, config):
        c = (config or {}).get('smc', {}) or {}
        self.swing_len = int(c.get('swing_len', 15))
        self.min_zone_distance = int(c.get('min_zone_distance', 30))
        self.tp_mult = float(c.get('tp_atr_mult', 2.0))
        self.zone_ttl = int(c.get('zone_ttl_bars', 200))
        self.max_zones = int(c.get('max_zones', 40))
        self.paper_start_equity = float(c.get('paper_start_equity', 100.0))
        self.risk_percent = float(c.get('risk_percent', 2.0))
        self.trend_filter = bool(c.get('trend_filter', True))
        self.trend_ema = int(c.get('trend_ema', 50))
        self.cooldown_bars = int(c.get('cooldown_bars_after_exit', 3))
        self.max_fills = int(c.get('max_fills_per_zone', 1))
        risk_c = (config or {}).get('risk', {})
        self.max_sl_pct = float(risk_c.get('max_stop_loss_percent', 5.0)) / 100.0
        self._zone_fills = {}
        self._cooldown = {}
        self._last_bar = {}
        
    def zones_for(self, df):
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
                
            if not sweep_found: continue
                
            fvg_found = False
            fvg_j = p + 1
            for j in range(p + 1, min(p + 4, n)):
                if j < 2: continue
                # Displacement is on the middle candle (j-1)
                body_size = abs(close[j-1] - open_px[j-1])
                if body_size < a20 * 1.5: continue
                    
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
                        
            if not fvg_found: continue
                
            displacement_end = min(fvg_j, n - 1)
            
            if kind == 'Supply':
                disp_low = low[p:displacement_end+1].min()
                impulse_range = high[p] - disp_low
                fib_618 = high[p] - (impulse_range * 0.618)
                fib_786 = high[p] - (impulse_range * 0.786)
                ztop, zbot = fib_618, fib_786
            else:
                disp_high = high[p:displacement_end+1].max()
                impulse_range = disp_high - low[p]
                fib_618 = low[p] + (impulse_range * 0.618)
                fib_786 = low[p] + (impulse_range * 0.786)
                ztop, zbot = fib_786, fib_618
                
            min_height = a20 * 0.2
            if (ztop - zbot) < min_height:
                mid = (ztop + zbot) / 2
                ztop, zbot = mid + min_height / 2, mid - min_height / 2
                
            merged = False
            for z in reversed([z for z in zones if not z['broken']]):
                if z['type'] == kind and not z['broken'] and ztop >= z['bottom'] and zbot <= z['top']:
                    z['top'] = max(ztop, z['top'])
                    z['bottom'] = min(zbot, z['bottom'])
                    merged = True
                    break
                    
            if not merged:
                zones.append({'top': ztop, 'bottom': zbot, 'type': kind,
                              'broken': False, 'born': i, 'atr20': a20,
                              'born_ts': df['timestamp'].iloc[i]})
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

    def check_entry(self, user_id, pair, df, htf_df=None, is_paper=False):
        if len(df) < self.swing_len * 2: return None
        zones = self.zones_for(df)
        if not zones: return None
        
        i = len(df) - 1
        bar_ts = df['timestamp'].iloc[i]
        key = (user_id, pair)
        if self._last_bar.get(key) == bar_ts: return None
        self._last_bar[key] = bar_ts
        
        until = self._cooldown.get(key)
        if until is not None and bar_ts <= until:
            return None
            
        trend = self.htf_trend(htf_df) if self.trend_filter else None
        if self.trend_filter and trend not in ('UP', 'DOWN'): return None
        
        latest = df.iloc[-1]
        hi = float(latest['high'])
        lo = float(latest['low'])
        atr = float(latest['atr'])
        if not (atr > 0): return None
        
        TAKER_FEE = 0.0005
        
        for z in zones:
            if z['born'] >= i: continue
            
            zkey_raw = f"{user_id}_{pair}_SMC_{z['type']}_{z['born_ts']}"
            zkey = zkey_raw + ('_PAPER' if is_paper else '_LIVE')
            if self._zone_fills.get(zkey, 0) >= self.max_fills:
                import logging
                logging.getLogger('SMC').info(f"[user {user_id}][{pair}] zone {zkey} at max fills, skipping")
                continue
                
            if z['type'] == 'Demand':
                if self.trend_filter and trend != 'UP': continue
                if lo > z['top']: continue
                
                limit = z['top']
                stop = z['bottom'] - (z['atr20'] * 0.5)
                target = limit + (z['atr20'] * self.tp_mult)
                stopped = lo <= stop
                side = 'LONG'
                zone_str = f"SMC Demand {z['bottom']:.6g}-{z['top']:.6g}"
            else:
                if self.trend_filter and trend != 'DOWN': continue
                if hi < z['bottom']: continue
                
                limit = z['bottom']
                stop = z['top'] + (z['atr20'] * 0.5)
                target = limit - (z['atr20'] * self.tp_mult)
                stopped = hi >= stop
                side = 'SHORT'
                zone_str = f"SMC Supply {z['bottom']:.6g}-{z['top']:.6g}"
                
            risk = abs(limit - stop)
            if risk <= 0 or risk < limit * 2 * TAKER_FEE * 5:
                continue
                
            if risk / limit > self.max_sl_pct:
                continue
                
            return {
                'side': side, 'entry_price': limit,
                'stop_loss': stop, 'take_profit': target,
                'entry_atr': z['atr20'], 'zone_key': zkey,
                'stopped_on_entry_bar': stopped,
                'reward': abs(target - limit),
                'risk': risk,
                'zone': zone_str
            }
        return None

    def record_fill(self, zone_key):
        self._zone_fills[zone_key] = self._zone_fills.get(zone_key, 0) + 1

    def start_cooldown(self, user_id, pair, df, bars=None):
        """Block this pair until `bars` more candles have printed."""
        n = self.cooldown_bars if bars is None else bars
        if df is not None and not df.empty:
            step = df['timestamp'].iloc[-1] - df['timestamp'].iloc[-2]
            if step is not None:
                self._cooldown[(user_id, pair)] = df['timestamp'].iloc[-1] + step * n
