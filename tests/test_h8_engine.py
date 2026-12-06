"""Correctness regressions for the corrected 4h/H8 research engine."""
from __future__ import annotations

import os
import sys

import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from tools.research_v4.crypto_trend import funding_covers, resample_4h
from tools.research_v4.h8_path_audit import path_metrics


def _raw(n):
    return pd.DataFrame({
        'ts': [i * 3600_000 for i in range(n)],
        'open': [100.0] * n, 'high': [101.0] * n,
        'low': [99.0] * n, 'close': [100.0] * n,
        'volume': [10.0] * n,
    })


def test_resample_drops_incomplete_four_hour_bucket():
    assert len(resample_4h(_raw(3))) == 0
    full = resample_4h(_raw(4))
    assert len(full) == 1
    assert full.attrs['dropped_incomplete'] == 0
    partial = resample_4h(_raw(5))
    assert len(partial) == 1
    assert partial.attrs['dropped_incomplete'] == 1


def test_funding_coverage_requires_span():
    f = [(1000, 0.0), (2000, 0.0), (3000, 0.0)]
    assert funding_covers(f, 1500, 2500)
    assert not funding_covers(f, 500, 2500)
    assert not funding_covers(f, 1500, 3500)
    assert not funding_covers([], 1, 2)


def test_mfe_does_not_count_price_after_stop():
    raw = _raw(2)
    raw.loc[0, ['open', 'high', 'low', 'close']] = [100.0, 100.0, 96.0, 98.0]
    raw.loc[1, ['open', 'high', 'low', 'close']] = [98.0, 130.0, 98.0, 129.0]
    tr = {'side': 1, 'entry': 100.0, 'risk0': 3.0,
          'entry_dt': '1970-01-01 00:00:00+00:00',
          'exit_available_dt': '1970-01-01 02:00:00+00:00'}
    mfe, mae, stopped, target_hit = path_metrics(raw, tr)
    assert stopped is True
    assert target_hit is False
    assert mfe == 0.0          # 130 on the next bar is after the stop
    assert mae <= -1.0


def test_mfe_before_stop_is_counted():
    raw = _raw(2)
    raw.loc[0, ['open', 'high', 'low', 'close']] = [100.0, 105.0, 99.0, 104.0]
    raw.loc[1, ['open', 'high', 'low', 'close']] = [104.0, 104.0, 96.0, 97.0]
    tr = {'side': 1, 'entry': 100.0, 'risk0': 3.0,
          'entry_dt': '1970-01-01 00:00:00+00:00',
          'exit_available_dt': '1970-01-01 02:00:00+00:00'}
    mfe, mae, stopped, _ = path_metrics(raw, tr)
    assert stopped is True
    assert abs(mfe - 5 / 3) < 1e-9
