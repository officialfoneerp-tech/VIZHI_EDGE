"""Walk-forward fold construction: calendar aligned, warm, disjoint.

The defect: folds were cut by ROW INDEX over each pair's own history. Pairs
with different history lengths therefore got different calendar windows, the
reported dates came from whichever pair happened to be first, and fold 1
started at the first available bar - no warm-up. These tests pin the fix.
"""
import sys
import pathlib

import pandas as pd
import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'tools'))

from adaptive_walkforward import common_fold_bounds

H = 3_600_000


def _raw(start_ms, n):
    ts = [start_ms + i * H for i in range(n)]
    return pd.DataFrame({'ts': ts, 'open': 1.0, 'high': 1.0,
                         'low': 1.0, 'close': 1.0, 'volume': 1.0})


def test_pairs_with_different_histories_share_one_calendar_window():
    # Pair A starts 300 bars earlier than pair B; both must be cut at the
    # SAME timestamps, which is what "same fold" means.
    a = _raw(0, 2000)
    b = _raw(300 * H, 1700)
    bounds, lo0, hi0, base = common_fold_bounds({'A': a, 'B': b}, folds=4)
    assert len(bounds) == 5
    assert bounds[0] == max(a['ts'].iloc[0], b['ts'].iloc[0]) + 250 * H
    assert bounds[-1] <= min(a['ts'].iloc[-1], b['ts'].iloc[-1])
    for raw in (a, b):
        ts = raw['ts'].astype('int64').to_numpy()
        lo = int(ts.searchsorted(bounds[0], 'left'))
        assert lo >= 250, 'fold 1 must have warm-up bars before it'
        hi = int(ts.searchsorted(bounds[-1], 'left'))
        assert hi > lo


def test_folds_are_contiguous_and_disjoint():
    raw = _raw(0, 4000)
    bounds, *_ = common_fold_bounds({'A': raw}, folds=4)
    assert bounds == sorted(bounds)
    assert len(set(bounds)) == 5
    for left, right in zip(bounds, bounds[1:]):
        assert right > left


def test_too_little_history_is_an_error_not_a_silent_short_fold():
    with pytest.raises(ValueError):
        common_fold_bounds({'A': _raw(0, 200)}, folds=4)
