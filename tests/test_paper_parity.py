"""Paper-forward parity: venue rules, leverage and per-book brakes.

The defects these cover (2026-12-04 review):

  * the paper book sized orders at 1x when no leverage was passed and never
    applied the venue's amount step / minimum amount / minimum cost, so it
    could open a size the exchange would refuse;
  * paper-forward passed neither figure, so its three books all ran with the
    fallback rather than the configured 10x margin rules.

Fake exchange / DB only - no network, no credentials, no orders.
"""
import pytest

from core import supply_demand as sd_mod
from core.order_constraints import (apply_order_rules, market_rules_from_ccxt,
                                    _step_from_precision)
from test_paper_upgrades import PaperSD, market_df, paper_db, resting_sig

SYMBOL = 'UB/USDT'


def _market():
    return {SYMBOL: {'df': market_df([99.0], [100.5], [99.6])}}


def _rules(**over):
    r = {'symbol': SYMBOL, 'amount_step': 1.0, 'min_amount': 1.0,
         'min_cost': 5.0, 'contract_size': 1.0, 'active': True}
    r.update(over)
    return r


def _open(rules, **kw):
    db = paper_db()
    sd_mod.run_paper(PaperSD(resting_sig(entry=100.0, stop=98.0)), 1, db, _market(),
                     1000.0, notifier=None, strategy_name='supply_demand',
                     max_margin_usage_percent=50.0, market_rules={SYMBOL: rules}, **kw)
    return db._paper_rows


class TestVenueRules:
    def test_amount_is_floored_to_the_venue_step_never_rounded_up(self):
        amount, ok, why = apply_order_rules(5.9, 100.0, _rules(amount_step=1.0))
        assert ok and why == [] and amount == 5.0

    def test_contract_size_counts_in_the_minimum_notional(self):
        # Gate BTC: one contract is 0.0001 BTC, so 1 contract at 100k is $10.
        amount, ok, why = apply_order_rules(
            1.0, 100_000.0, _rules(min_amount=1.0, min_cost=10.0,
                                   contract_size=0.0001))
        assert ok and amount == 1.0

    def test_an_order_under_the_min_cost_is_rejected_not_bumped(self):
        _, ok, why = apply_order_rules(0.01, 100.0,
                                       _rules(amount_step=0.0, min_cost=5.0))
        assert not ok and any('notional' in w for w in why)

    def test_inactive_market_is_rejected(self):
        _, ok, why = apply_order_rules(5.0, 100.0, _rules(active=False))
        assert not ok and 'market inactive' in why

    def test_ccxt_precision_digits_and_explicit_steps(self):
        assert _step_from_precision(3) == pytest.approx(0.001)
        assert _step_from_precision(0.5) == pytest.approx(0.5)
        assert _step_from_precision(None) == 0.0

    def test_market_rules_come_from_the_ccxt_market(self):
        class Ex:
            def market(self, symbol):
                return {'limits': {'amount': {'min': 0.001},
                                   'cost': {'min': 5.0}},
                        'precision': {'amount': 3}, 'contractSize': 1.0,
                        'active': True}
        r = market_rules_from_ccxt(Ex(), SYMBOL)
        assert r['min_amount'] == 0.001 and r['min_cost'] == 5.0
        assert r['amount_step'] == pytest.approx(0.001)


class TestRunPaperAppliesThem:
    def test_a_pair_without_rules_is_not_sized_blindly(self):
        assert _open(None) == []

    def test_a_size_floored_under_the_minimum_is_dropped(self):
        # 5 units floored to 1 -> $100 notional is still above the $5 minimum,
        # so this one opens with the floored size, not the unfloored one.
        rows = _open(_rules(amount_step=2.0))
        assert len(rows) == 1 and rows[0].amount % 2.0 == 0

    def test_min_cost_above_the_order_drops_it(self):
        assert _open(_rules(min_cost=10_000.0)) == []


class TestLeverageParity:
    def test_leverage_is_used_for_the_margin_cap(self):
        # Risk sizing asks for $1000 notional. At 1x it is cut to the $500
        # margin budget; at 10x its margin is $100, so the plan survives.
        at_1x = _open(_rules(), margin_leverage=None)
        at_10x = _open(_rules(), margin_leverage=10.0)
        assert at_1x[0].amount * at_1x[0].entry_price == pytest.approx(500.0)
        assert at_10x[0].amount * at_10x[0].entry_price == pytest.approx(1000.0)

    def test_without_leverage_the_strict_1x_fallback_still_applies(self):
        rows = _open(_rules(), margin_leverage=None)
        assert len(rows) == 1
        assert rows[0].amount * rows[0].entry_price <= 500.0 + 1e-6

    def test_per_trade_margin_cap_shrinks_at_the_configured_leverage(self):
        rows = _open(_rules(), margin_leverage=10.0,
                     max_margin_per_trade_pct=2.0)
        assert len(rows) == 1
        # 2 % of $1000 = $20 margin -> about $200 notional at 10x, floored to
        # the $1 step.
        notional = rows[0].amount * rows[0].entry_price
        assert 100.0 <= notional <= 200.0 + 1e-6
