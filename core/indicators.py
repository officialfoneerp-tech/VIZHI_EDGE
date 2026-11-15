import pandas as pd
import ta

class Indicators:
    @staticmethod
    def add_all_indicators(df: pd.DataFrame, config: dict) -> pd.DataFrame:
        """
        Adds all technical indicators to the dataframe:
        - EMA Short (9), EMA Long (21), EMA Trend (200)
        - RSI (14)
        - Volume Moving Average (20)
        - ATR (14)
        - ADX (14)
        - MACD (12, 26, 9)
        """
        min_periods = max(
            config.get('ema_trend_period', 200),
            config.get('ema_long_period', 21),
            config.get('rsi_period', 14),
            config.get('volume_ma_period', 20),
            config.get('atr_period', 14),
            config.get('adx_period', 14),
            config.get('macd_slow', 26)
        )

        if len(df) < min_periods:
            return df

        # === EMA Indicators ===
        df['ema_short'] = ta.trend.ema_indicator(df['close'], window=config['ema_short_period'])
        df['ema_long'] = ta.trend.ema_indicator(df['close'], window=config['ema_long_period'])
        df['ema_trend'] = ta.trend.ema_indicator(df['close'], window=config.get('ema_trend_period', 200))

        # === RSI ===
        df['rsi'] = ta.momentum.rsi(df['close'], window=config['rsi_period'])

        # === Volume Moving Average & RVOL ===
        df['volume_ma'] = df['volume'].rolling(window=config['volume_ma_period']).mean()
        df['rvol'] = df['volume'] / df['volume_ma']

        # === ATR (Average True Range) ===
        df['atr'] = ta.volatility.average_true_range(
            df['high'], df['low'], df['close'], window=config['atr_period']
        )

        # === ADX (Average Directional Index) ===
        adx_indicator = ta.trend.ADXIndicator(
            df['high'], df['low'], df['close'], window=config.get('adx_period', 14)
        )
        df['adx'] = adx_indicator.adx()

        # === MACD ===
        macd_indicator = ta.trend.MACD(
            df['close'],
            window_slow=config.get('macd_slow', 26),
            window_fast=config.get('macd_fast', 12),
            window_sign=config.get('macd_signal', 9)
        )
        df['macd'] = macd_indicator.macd()
        df['macd_signal'] = macd_indicator.macd_signal()
        df['macd_histogram'] = macd_indicator.macd_diff()

        return df

