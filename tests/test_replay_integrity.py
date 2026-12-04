"""Automated replay-integrity checks: causality and stop-first exits.

Uses a stub signal source so the test is network-free; the replay loop and
accounting are the real functions in tools/strategy_matrix.py.
"""
import pathlib

import pandas as pd
import pytest
import yaml

from tools.strategy_matrix import replay_pair

ROOT = pathlib.Path(__file__).resolve().parents[1]
CFG = yaml.safe_load(open(ROOT / 'config.yaml'))


class StubStrategy:
    """One deterministic long setup per bar, no look-ahead of its own."""
    entry_at = 'mid'
    stop_buf_atr = 0.5
    tp_mult = 2.0
    zone_ttl = 200
    zone_atr = 1.0
    swing_len = 15
    min_zone_distance = 44
    max_zones = 40
    long_only = False
    trend_filter = False
    trend_ema = 50
    entry_fill_or_cancel = True
    entry_ttl_bars = 0
    max_fills = 1
    cooldown_bars = 3

    def __init__(self):
        self._last_bar = {}
        self._zone_fills = {}
        self._cooldown = {}

    def check_entry(self, uid, pair, window, htf_df=None, is_paper=False):
        b = window.iloc[-1]
        c = float(b['close'])
        return {'side': 'LONG', 'entry_price': c, 'stop_loss': c - 1.0,
                'take_profit': c + 2.0, 'entry_atr': 1.0,
                'stopped_on_entry_bar': False, 'zone_key': 'stub',
                'reward': 2.0, 'risk': 1.0, 'signal_score': 100,
                'entry_reason': 'stub', 'zone': 'stub', 'zone_low': c - 1,
                'zone_high': c, 'market_regime': 'up', 'adx': 30.0,
                'adaptive_mode': None}


def make(n=420, stop_after=300):
    ts = pd.date_range('2026-01-01', periods=n, freq='1h', tz='UTC')
    import math
    close = [100.0 + 2.0 * math.sin(i / 5.0) for i in range(n)]
    high = [c + 0.8 for c in close]
    low = [c - 0.8 for c in close]
    # After the cut, make a large up move so any future peek is obvious.
    for i in range(stop_after, n):
        close[i] = 200.0
        high[i] = 202.0
        low[i] = 199.0
    return pd.DataFrame({'ts': (ts.astype('int64') // 10 ** 6),
                         'open': close, 'high': high, 'low': low,
                         'close': close, 'volume': [1000.0] * n,
                         'timestamp': ts})


def test_future_bars_do_not_change_past_trades():
    df = make()
    cfg = {**CFG, 'supply_demand': {}, 'risk': {'breakeven_at_r': 0}}
    htf = pd.DataFrame({'dt': df['timestamp'], 'open': df['open'],
                        'high': df['high'], 'low': df['low'],
                        'close': df['close'], 'volume': df['volume']})
    full = replay_pair(StubStrategy(), 'supply_demand', df, htf,
                          None, cfg, fee=0.0007, pair='T')
    short_df = df.iloc[:300].reset_index(drop=True)
    short_htf = pd.DataFrame({'dt': short_df['timestamp'], 'open': short_df['open'],
                              'high': short_df['high'], 'low': short_df['low'],
                              'close': short_df['close'], 'volume': short_df['volume']})
    short = replay_pair(StubStrategy(), 'supply_demand', short_df, short_htf,
                           None, cfg, fee=0.0007, pair='T')
    cutoff = df['timestamp'].iloc[299]
    a = [(str(t['dt']), t['side'], round(t['entry'], 6), round(t['r'], 10))
         for t in full if t['dt'] <= cutoff]
    b = [(str(t['dt']), t['side'], round(t['entry'], 6), round(t['r'], 10))
         for t in short]
    assert a and a == b


def test_stop_is_taken_before_target_in_the_same_bar():
    n = 420
    ts = pd.date_range('2026-01-01', periods=n, freq='1h', tz='UTC')
    close = [100.0] * n
    high = [100.6] * n
    low = [99.4] * n
    # Entry at 100; next bar prints both the stop (99) and target (102).
    high[300] = 103.0
    low[300] = 98.0
    df = pd.DataFrame({'ts': (ts.astype('int64') // 10 ** 6),
                       'open': close, 'high': high, 'low': low,
                       'close': close, 'volume': [1000.0] * n,
                       'timestamp': ts})
    cfg = {**CFG, 'supply_demand': {}, 'risk': {'breakeven_at_r': 0}}
    htf = pd.DataFrame({'dt': ts, 'open': close, 'high': high,
                        'low': low, 'close': close, 'volume': [1000.0] * n})
    trades = replay_pair(StubStrategy(), 'supply_demand', df, htf,
                            None, cfg, fee=0.0007, pair='T')
    assert trades
    assert trades[0]['reason'] == 'Stop Loss'
    assert trades[0]['exit'] == pytest.approx(99.0)


def test_exit_availability_is_the_close_of_the_exit_bar():
    df = make()
    cfg = {**CFG, 'supply_demand': {}, 'risk': {'breakeven_at_r': 0}}
    htf = pd.DataFrame({'dt': df['timestamp'], 'open': df['open'],
                        'high': df['high'], 'low': df['low'],
                        'close': df['close'], 'volume': df['volume']})
    trades = replay_pair(StubStrategy(), 'supply_demand', df, htf,
                         None, cfg, fee=0.0007, pair='T')
    assert trades
    t = trades[0]
    assert pd.Timestamp(t['exit_available_dt']) == \
        pd.Timestamp(t['dt']) + pd.Timedelta(hours=1)
    assert t['exit_bar_dt'] == str(t['dt'])
