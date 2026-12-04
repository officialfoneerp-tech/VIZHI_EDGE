"""Funding settlements must be charged per trade, not ignored."""
import pytest

from tools.strategy_replay import funding_cost_r


F = [(1000, 0.0001), (2000, 0.0002), (3000, -0.0001)]


def test_long_pays_positive_funding():
    # entry at 1000, exit at 3000: the 2000 and 3000 settlements count
    r = funding_cost_r('LONG', 100.0, 2.0, 1000, 3000, F)
    assert r == pytest.approx((0.0002 - 0.0001) * 100.0 / 2.0)


def test_short_receives_positive_funding():
    r = funding_cost_r('SHORT', 100.0, 2.0, 1000, 3000, F)
    assert r == pytest.approx(-(0.0002 - 0.0001) * 100.0 / 2.0)


def test_only_settlements_after_entry_and_at_or_before_exit_count():
    # entry exactly on a settlement excludes it; exit exactly on one includes it
    assert funding_cost_r('LONG', 100.0, 2.0, 2000, 2000, F) == 0.0
    assert funding_cost_r('LONG', 100.0, 2.0, 1500, 2500, F) == pytest.approx(
        0.0002 * 100.0 / 2.0)


def test_no_funding_data_is_zero():
    assert funding_cost_r('LONG', 100.0, 2.0, 0, 9999, []) == 0.0
    assert funding_cost_r('LONG', 100.0, 0.0, 0, 9999, F) == 0.0
