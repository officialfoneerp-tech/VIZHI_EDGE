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


def test_m1_uses_next_open_and_strategy_specific_time_exit():
    frames = {'AAA/USDT:USDT': M._frame(_raw(slope=1.0))}
    trades = M.m1(frames)
    assert trades
    first = trades[0]
    row = frames['AAA/USDT:USDT']
    at = row.index[row['timestamp'].astype(str) == first['entry_dt']][0]
    assert first['entry'] == float(row.iloc[at]['open'])
    assert at > 220 and first['entry_dt'] > str(row.iloc[at - 1]['timestamp'])
    assert first['side'] == 'LONG'
    assert first['bars'] <= M.POLICIES['M1_time_series']['max_bars']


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


def _bars(rows):
    ts = (pd.Timestamp('2026-01-01', tz='UTC') +
          pd.to_timedelta(np.arange(len(rows)), unit='h')).astype('int64') // 10**6
    return pd.DataFrame({'timestamp': pd.to_datetime(ts, unit='ms', utc=True),
                         'open': [r[0] for r in rows], 'high': [r[1] for r in rows],
                         'low': [r[2] for r in rows], 'close': [r[3] for r in rows],
                         'atr': [1.0] * len(rows), 'ema20': [100.0] * len(rows)})


def test_actual_stop_loss_is_filled_from_ohlc_and_gap_uses_open():
    # signal 100 / ATR 1 -> stop 98.5; next bar opens 95, so the gap fills 95.
    rows = [(100, 100.2, 99.9, 100), (100, 100.2, 99.9, 100),
            (95, 96, 94, 95), (95, 96, 94, 95)]
    d = _bars(rows)
    t = M._trade_at(d, 0, 'LONG', {'stop_atr': 1.5, 'trail_atr': None,
                                   'max_bars': 10}, pair='A')
    assert t['reason'] == 'Stop Loss'
    assert t['exit'] == 95.0
    assert t['risk0'] == 1.5


def test_stop_is_checked_before_target_in_the_same_bar():
    rows = [(100, 100.2, 99.9, 100), (100, 100.2, 99.9, 100),
            (100, 103, 98, 100), (100, 100, 100, 100)]
    d = _bars(rows)
    t = M._trade_at(d, 0, 'LONG', {'stop_atr': 1.0, 'trail_atr': None,
                                   'max_bars': 10, 'target_atr': 2.0}, pair='A')
    assert t['reason'] == 'Stop Loss'
    assert t['exit'] == 99.0


def test_position_is_closed_by_time_exit_not_a_universal_hold():
    rows = [(100, 100.2, 99.9, 100)] * 8
    d = _bars(rows)
    t = M._trade_at(d, 0, 'LONG', {'stop_atr': 1.0, 'trail_atr': None,
                                   'max_bars': 3}, pair='A')
    assert t['reason'] == 'Time Exit'
    assert t['bars'] == 3


def test_funding_audit_rejects_missing_and_gapped_history():
    step = 8 * 3600 * 1000
    start = 1_700_000_000_000
    good = [(start + i * step, 0.00001) for i in range(10)]
    first, last = start + step, start + step * 9
    assert M.audit_funding('A', good, first, last)['complete'] is True
    assert M.audit_funding('A', [], first, last)['complete'] is False
    gap = good[:3] + good[5:]
    assert M.audit_funding('A', gap, first, last)['complete'] is False


def test_raw_span_uses_millisecond_candles_not_nanoseconds():
    d = _raw(n=5)
    first, last = M._raw_span_ms(d)
    assert first == int(d['ts'].iloc[0])
    assert last == int(d['ts'].iloc[-1])
    assert last > first


def test_momentum_exits_are_only_available_at_candle_close():
    frames = {'AAA/USDT:USDT': M._frame(_raw(n=520, slope=1.0))}
    trades = M.m1(frames)
    assert trades
    for t in trades[:20]:
        assert pd.Timestamp(t['exit_available_dt']) == \
            pd.Timestamp(t['dt']) + pd.Timedelta(hours=1)
