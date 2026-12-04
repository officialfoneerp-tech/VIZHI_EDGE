import pytest

from core.order_constraints import (affordable_risk_pct, min_order_check,
                                    required_margin, risk_notional)


def test_risk_notional_scales_with_risk_and_inverse_stop():
    assert risk_notional(10, 2.0, 2.0) == pytest.approx(10.0)
    assert risk_notional(10, 0.5, 2.0) == pytest.approx(2.5)


def test_min_notional_rejects_a_small_but_positive_order():
    ok, why = min_order_check(50000, 0.00004,
                              {'amount': {'min': 0.0001},
                               'cost': {'min': 5.0}})
    assert not ok and any('notional' in w for w in why)


def test_min_amount_rejects_below_step():
    ok, why = min_order_check(1.0, 0.5,
                              {'amount': {'min': 1.0}, 'cost': {'min': 1.0}})
    assert not ok and any('amount' in w for w in why)


def test_order_at_both_minimums_passes():
    ok, why = min_order_check(10.0, 0.5,
                              {'amount': {'min': 0.5}, 'cost': {'min': 5.0}})
    assert ok and why == []


def test_small_account_margin_cap_can_make_minimum_unaffordable():
    # $10, 10x, 30 % margin cap = $30 notional. A $50 minimum is impossible.
    assert affordable_risk_pct(10, 50000, {'cost': {'min': 50}}, 2.0,
                               leverage=10, margin_cap_pct=30) == 0.0


def test_contract_size_is_part_of_notional():
    # One Gate BTC contract is 0.0001 BTC, not one BTC.
    ok, why = min_order_check(50000, 1, {'amount': {'min': 1},
                                         'cost': {'min': 5}}, contract_size=0.0001)
    assert ok and why == []


def test_required_margin_is_notional_over_leverage():
    assert required_margin(30, 10) == 3
