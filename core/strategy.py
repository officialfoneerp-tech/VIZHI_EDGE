import logging
import pandas as pd
from datetime import datetime, timezone
from core.indicators import Indicators

logger = logging.getLogger(__name__)

class Strategy:
    def __init__(self, config):
        self.config = config.get('strategy', config)
        # Pull market_type from root config if present, else fallback
        self.market_type = config.get('market_type', 'spot')
        # Track last losing trade time per pair for cooldown
        self.last_loss_time = {}
        # Candle timestamp that last produced a signal, per pair. On a 5m
        # timeframe the 60s loop re-evaluates the SAME closed candle ~5 times;
        # without this the bot could re-enter a stale setup after a stop-out.
        self.last_signal_candle = {}

    def set_cooldown(self, pair: str):
        """Set cooldown timer after a losing trade."""
        self.last_loss_time[pair] = datetime.now(timezone.utc)

    def is_in_cooldown(self, pair: str, df: pd.DataFrame) -> bool:
        """
        Check if we're in a cooldown period after a losing trade.
        """
        if pair not in self.last_loss_time:
            return False

        cooldown_candles = self.config.get('cooldown_candles', 3)
        last_loss = self.last_loss_time[pair]
        now = datetime.now(timezone.utc)

        if len(df) >= 2:
            candle_duration = (df['timestamp'].iloc[-1] - df['timestamp'].iloc[-2]).total_seconds()
        else:
            candle_duration = 900  # Default 15 minutes

        cooldown_seconds = cooldown_candles * candle_duration

        if (now - last_loss).total_seconds() < cooldown_seconds:
            logger.info(f"[{pair}] In cooldown period after loss. Skipping signal.")
            return True

        return False

    def htf_trend(self, htf_df):
        """Direction of the higher timeframe: 'UP', 'DOWN' or None if unknown.

        A 200-EMA on 5m candles only spans ~16 hours, so it tracks noise rather
        than trend. Aligning entries with a slower timeframe is what stops the
        bot buying into 5m spikes that immediately mean-revert."""
        if htf_df is None or len(htf_df) < 55:
            return None
        try:
            period = self.config.get('htf_ema_period', 50)
            ema = htf_df['close'].ewm(span=period, adjust=False).mean()
            close = float(htf_df['close'].iloc[-1])
            ema_now, ema_prev = float(ema.iloc[-1]), float(ema.iloc[-3])
            if close > ema_now and ema_now >= ema_prev:
                return 'UP'
            if close < ema_now and ema_now <= ema_prev:
                return 'DOWN'
            return 'FLAT'
        except Exception:
            return None

    def generate_signal(self, df, pair="BTC/USDT", htf_df=None):
        """
        Enhanced multi-indicator strategy with:
        1. 200-EMA Trend Filter
        2. EMA 9/21 Crossover
        3. ADX Trend Strength Filter
        4. MACD Momentum Confirmation
        5. Tightened RSI Filter
        6. Strong Volume Filter
        7. Cooldown after losses
        8. Spot Market Guard: No SHORT signals on Spot market

        Returns 'LONG', 'SHORT', or 'NEUTRAL'.
        """
        if df is None or len(df) < 200:
            return 'NEUTRAL'

        # Ensure indicators exist
        if 'ema_long' not in df.columns:
            df = Indicators.add_all_indicators(df, self.config)

        # Get the latest candles (unclosed candle was already dropped)
        current = df.iloc[-1]
        previous = df.iloc[-2]
        prev2 = df.iloc[-3]

        # Check indicator warm-up
        required_fields = ['ema_long', 'ema_trend', 'rsi', 'atr', 'adx', 'macd', 'macd_signal']
        for field in required_fields:
            if pd.isna(current.get(field)):
                return 'NEUTRAL'

        # Check cooldown
        if self.is_in_cooldown(pair, df):
            return 'NEUTRAL'

        # One entry per signal candle — never re-fire on a candle already used
        candle_ts = current['timestamp']
        if self.last_signal_candle.get(pair) == candle_ts:
            return 'NEUTRAL'

        # Volatility ceiling. On a coin whose hourly ATR is 5%+, the stop sits
        # ~7.5% away while liquidation at 10x is only ~9% away — barely beyond
        # it, so one fast move can jump the stop and liquidate instead. Those
        # coins are also the thinnest, where real fills drift furthest from the
        # backtested price. Simplest protection is not to trade them.
        max_atr_pct = self.config.get('max_atr_percent', 0)
        if max_atr_pct:
            price = float(current['close'])
            atr_pct = (float(current['atr']) / price * 100) if price > 0 else 0
            if atr_pct > max_atr_pct:
                return 'NEUTRAL'

        # === MEAN-REVERSION MODE (backtest-validated on 1h) ===
        # Fade RSI extremes in non-trending conditions. Validated fee-net
        # positive in-sample AND out-of-sample over 120d (backtest.py);
        # every crossover variant tested negative.
        if self.config.get('strategy_mode') == 'mean_reversion':
            if current['adx'] > 30:          # never fade a strong trend
                return 'NEUTRAL'
            # Fee filter: risk must dwarf round-trip fees (5x)
            if (current['atr'] * 1.5) < (current['close'] * 0.005):
                return 'NEUTRAL'
            side = None
            if (previous['rsi'] < 28 and current['rsi'] > previous['rsi']
                    and current['close'] > current['open']):
                side = 'LONG'
            elif (previous['rsi'] > 72 and current['rsi'] < previous['rsi']
                    and current['close'] < current['open']):
                side = 'SHORT'
            if side:
                self.last_signal_candle[pair] = candle_ts
                logger.info(f"[{pair}] ✅ {side} MR SIGNAL | RSI {previous['rsi']:.1f}→{current['rsi']:.1f} "
                            f"| ADX {current['adx']:.1f}")
                return side
            return 'NEUTRAL'

        # Higher-timeframe alignment. Computed here, below the mean-reversion
        # branch, because that branch never reads it and this is an ewm pass
        # over 200 rows for every pair, every user, every cycle.
        htf = self.htf_trend(htf_df) if self.config.get('use_htf_filter', True) else None

        # === FILTER 1: ADX Trend Strength ===
        adx_threshold = self.config.get('adx_threshold', 20)
        if current['adx'] < adx_threshold:
            return 'NEUTRAL'

        # === FILTER 2: Volume Confirmation ===
        volume_multiplier = self.config.get('volume_multiplier', 1.5)
        volume_valid = current['volume'] > (current['volume_ma'] * volume_multiplier)
        if not volume_valid:
            return 'NEUTRAL'

        # === EMA Crossover Detection ===
        if self.config.get('require_confirmation_candle', True):
            # Crossover on the PREVIOUS candle; the current candle must then
            # confirm by closing beyond it in the signal direction. Entries at
            # the crossover candle itself were dying within ~4 candles (avg
            # loss duration 19.7min on 5m) — classic crossover fakeouts.
            ema_cross_up = (prev2['ema_short'] <= prev2['ema_long'] and
                            previous['ema_short'] > previous['ema_long'] and
                            current['close'] > previous['high'] and
                            current['close'] > current['open'])
            ema_cross_down = (prev2['ema_short'] >= prev2['ema_long'] and
                              previous['ema_short'] < previous['ema_long'] and
                              current['close'] < previous['low'] and
                              current['close'] < current['open'])
        else:
            ema_cross_up = (previous['ema_short'] <= previous['ema_long'] and
                            current['ema_short'] > current['ema_long'])
            ema_cross_down = (previous['ema_short'] >= previous['ema_long'] and
                              current['ema_short'] < current['ema_long'])

        # ============================================
        # LONG SIGNAL
        # ============================================
        if ema_cross_up:
            # 200-EMA Trend Filter: Price must be ABOVE 200-EMA
            if current['close'] <= current['ema_trend']:
                return 'NEUTRAL'

            # Higher-timeframe must agree
            if htf is not None and htf != 'UP':
                logger.info(f"[{pair}] LONG skipped — 1h trend is {htf}, not UP")
                return 'NEUTRAL'

            # Anti-chase filter: skip if the signal candle is overextended.
            # Entering at the close of a big spike candle = buying the top;
            # mean reversion then stops the trade out within 1-2 candles.
            max_ext = self.config.get('max_extension_atr', 1.0)
            if (current['close'] - current['ema_short']) > (max_ext * current['atr']):
                logger.info(f"[{pair}] LONG skipped — candle overextended "
                            f"({(current['close'] - current['ema_short']) / current['atr']:.2f} ATR above EMA9)")
                return 'NEUTRAL'

            # RSI Filter
            rsi_long_min = self.config.get('rsi_long_min', 45)
            rsi_long_max = self.config.get('rsi_long_max', 65)
            if not (rsi_long_min < current['rsi'] < rsi_long_max):
                return 'NEUTRAL'

            # MACD Confirmation
            if current['macd'] <= current['macd_signal']:
                return 'NEUTRAL'

            self.last_signal_candle[pair] = candle_ts
            logger.info(f"[{pair}] ✅ LONG SIGNAL | RSI: {current['rsi']:.1f} | "
                        f"ADX: {current['adx']:.1f} | 1h: {htf or 'n/a'}")
            return 'LONG'

        # ============================================
        # SHORT SIGNAL
        # ============================================
        if ema_cross_down:
            # Spot Market Guard: Do NOT generate SHORT signals on Spot
            if self.market_type == 'spot':
                logger.debug(f"[{pair}] SHORT signal ignored (Market type is SPOT).")
                return 'NEUTRAL'

            # 200-EMA Trend Filter: Price must be BELOW 200-EMA
            if current['close'] >= current['ema_trend']:
                return 'NEUTRAL'

            # Higher-timeframe must agree
            if htf is not None and htf != 'DOWN':
                logger.info(f"[{pair}] SHORT skipped — 1h trend is {htf}, not DOWN")
                return 'NEUTRAL'

            # Anti-chase filter (mirror of LONG): skip overextended dump candles
            max_ext = self.config.get('max_extension_atr', 1.0)
            if (current['ema_short'] - current['close']) > (max_ext * current['atr']):
                logger.info(f"[{pair}] SHORT skipped — candle overextended "
                            f"({(current['ema_short'] - current['close']) / current['atr']:.2f} ATR below EMA9)")
                return 'NEUTRAL'

            # RSI Filter
            rsi_short_min = self.config.get('rsi_short_min', 35)
            rsi_short_max = self.config.get('rsi_short_max', 55)
            if not (rsi_short_min < current['rsi'] < rsi_short_max):
                return 'NEUTRAL'

            # MACD Confirmation
            if current['macd'] >= current['macd_signal']:
                return 'NEUTRAL'

            self.last_signal_candle[pair] = candle_ts
            logger.info(f"[{pair}] ✅ SHORT SIGNAL | RSI: {current['rsi']:.1f} | "
                        f"ADX: {current['adx']:.1f} | 1h: {htf or 'n/a'}")
            return 'SHORT'

        return 'NEUTRAL'
