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


def test_stop_vs_liquidation_matches_live_behaviour():
    from core.order_constraints import stop_vs_liquidation

    # 10x, 0.5 % maintenance: liq distance is ~9.5 %, buffer 20 % -> 7.6 %.
    ok, why = stop_vs_liquidation(100.0, 90.0, 'LONG', 10.0)
    assert not ok and 'liquidation distance' in why
    ok, why = stop_vs_liquidation(100.0, 95.0, 'LONG', 10.0)
    assert ok and why is None
    # Below 2x the estimate degenerates and the rule is skipped, as live does.
    assert stop_vs_liquidation(100.0, 99.0, 'LONG', 1.0) == (True, None)
    # A configured-off buffer disables it.
    assert stop_vs_liquidation(100.0, 99.0, 'LONG', 10.0, buffer=0) == (True, None)


def test_stop_vs_liquidation_mirrors_for_shorts_and_fails_closed():
    from core.order_constraints import stop_vs_liquidation

    assert stop_vs_liquidation(100.0, 105.0, 'SHORT', 10.0)[0] is True
    # A SHORT stop below entry is on the wrong side: never place it.
    assert stop_vs_liquidation(100.0, 91.0, 'SHORT', 10.0)[0] is False
    assert stop_vs_liquidation(100.0, 90.0, 'SIDEWAYS', 10.0)[0] is False
    assert stop_vs_liquidation(float('nan'), 90.0, 'LONG', 10.0)[0] is False
    # Leverage high enough to eat the maintenance margin -> everything is too close.
    assert stop_vs_liquidation(100.0, 99.9, 'LONG', 300.0)[0] is False


def test_futures_symbol_prefers_settled_perpetual_over_spot():
    from types import SimpleNamespace
    from core.exchange_handler import ExchangeHandler

    ex = ExchangeHandler.__new__(ExchangeHandler)
    ex.market_type = 'futures'
    ex.exchange = SimpleNamespace(markets={'BTC/USDT': {}, 'BTC/USDT:USDT': {}})
    assert ex.get_exchange_symbol('BTC/USDT') == 'BTC/USDT:USDT'
    ex.market_type = 'spot'
    assert ex.get_exchange_symbol('BTC/USDT') == 'BTC/USDT'
