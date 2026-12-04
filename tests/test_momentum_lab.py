"""Momentum research is causal and bounded: next-bar fill, fixed rules."""
import pathlib
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'tools'))
import momentum_lab as M  # noqa: E402


def _raw(n=320, slope=1.0, start=100.0):
    ts = (pd.Timestamp('2026-01-01', tz='UTC') +
          pd.to_timedelta(np.arange(n), unit='h')).astype('int64') // 10**6
    close = start + slope * np.arange(n, dtype=float)
    return pd.DataFrame({'ts': ts, 'open': close - 0.2, 'high': close + 0.5,
                         'low': close - 0.5, 'close': close,
                         'volume': np.ones(n)})


def test_m1_uses_next_open_and_fixed_hold():
    frames = {'AAA/USDT:USDT': M._frame(_raw(slope=1.0))}
    trades = M.m1(frames)
    assert trades
    first = trades[0]
    row = frames['AAA/USDT:USDT']
    at = row.index[row['timestamp'].astype(str) == first['entry_dt']][0]
    assert first['entry'] == float(row.iloc[at]['open'])
    assert at > 220 and first['entry_dt'] > str(row.iloc[at - 1]['timestamp'])
    assert first['side'] == 'LONG'
    assert first['bars'] == M.HOLD


def test_m2_and_m3_need_a_cross_section_and_are_deterministic():
    frames = {}
    for i in range(10):
        frames[f'P{i}/USDT:USDT'] = M._frame(_raw(slope=0.5 + i * 0.1,
                                                   start=50 + i * 10))
    a, b = M.m2(frames), M.m2(frames)
    assert a and [(t['pair'], t['side']) for t in a] == \
        [(t['pair'], t['side']) for t in b]
    c = M.m3(frames)
    assert c and all(t['r'] != 0 or t['funding_r'] == 0 for t in c)


def test_position_size_uses_signal_bar_atr_not_future_entry_candle():
    row = pd.Series({'atr': 2.0, 'timestamp': pd.Timestamp('2026-01-01', tz='UTC')})
    entry = pd.Series({'open': 100.0, 'atr': 10.0,
                       'timestamp': pd.Timestamp('2026-01-01 01:00', tz='UTC')})
    exit_ = pd.Series({'open': 101.0,
                       'timestamp': pd.Timestamp('2026-01-02 01:00', tz='UTC')})
    t = M._trade(row, entry, exit_, 'LONG')
    assert t['risk0'] == 3.0


def test_vol_contraction_breakout_and_range_reversion_are_bounded():
    frames = {'AAA/USDT:USDT': M._frame(_raw(n=520, slope=1.0))}
    assert isinstance(M.h4_range_reversion(frames), list)
    assert isinstance(M.h5_vol_expansion(frames), list)
