"""Paper/live execution parity: venue rules decide whether a paper order opens.

The defect: the paper book sized an entry from risk % and a generic
`min_notional`, so it could open a size the venue would refuse (below the
amount step, below the minimum amount, below the minimum cost once contract
size is applied) and report it as a paper trade.

These tests pin the contract:

  * the amount is floored to the venue step, never rounded up;
  * a floored size under a minimum is dropped, never bumped back up;
  * contract size is part of the notional (Gate BTC = 0.0001 per contract);
  * an unknown market refuses the entry instead of guessing;
  * without `market_rules` the legacy behaviour is bit-for-bit unchanged.
"""
import pandas as pd
import pytest

from core import supply_demand as sd_mod
from core.order_constraints import apply_order_rules
from tests.test_paper_upgrades import PaperSD, paper_db, resting_sig


def _market(entry=100.0, pair='UB/USDT'):
    ts = pd.to_datetime([1729000000000 + i * 3600000 for i in range(3)], unit='ms')
    df = pd.DataFrame({'timestamp': ts, 'open': [entry] * 3, 'high': [entry] * 3,
                       'low': [entry] * 3, 'close': [entry] * 3,
                       'volume': [1.0] * 3, 'atr': [1.0] * 3})
    return {pair: {'df': df}}


def _rules(pair='UB/USDT'):
    return {pair: {'amount_step': 0.0, 'min_amount': 0.0, 'min_cost': 0.0,
                   'contract_size': 1.0, 'active': True}}


def _open_once(db, rules, equity=1000.0, margin_leverage=None, sig=None):
    return sd_mod.run_paper(
        PaperSD(sig or resting_sig(entry=100.0, stop=99.0)), 1, db, _market(),
        equity, notifier=None, strategy_name='supply_demand_v2',
        honest_fills=False, risk_percent=1.0, min_notional=1.0,
        market_rules=rules, margin_leverage=margin_leverage,
        max_margin_usage_percent=90.0)


def test_no_rules_keeps_legacy_behaviour():
    db = paper_db()
    _open_once(db, None)
    assert len(db._paper_rows) == 1


def test_size_is_floored_to_the_venue_step():
    db = paper_db()
    # 1 % of 1000 over a 1.0 stop = 10 units; step 3 -> floored to 9.
    _open_once(db, {'UB/USDT': {'amount_step': 3.0, 'min_amount': 1.0,
                                'min_cost': 1.0, 'contract_size': 1.0,
                                'active': True}})
    assert len(db._paper_rows) == 1
    assert db._paper_rows[0].amount == 9.0


def test_under_minimum_amount_is_refused_not_bumped():
    db = paper_db()
    # Step 20 floors 10 units to 0 -> no order at all (never bumped up to 20).
    _open_once(db, {'UB/USDT': {'amount_step': 20.0, 'min_amount': 20.0,
                                'min_cost': 1.0, 'contract_size': 1.0,
                                'active': True}})
    assert db._paper_rows == []


def test_minimum_cost_uses_base_notional():
    """min_cost is the venue's minimum order value in quote currency.

    The paper book sizes in BASE units and converts to the venue's CONTRACTS
    at the validator boundary (and back), so the floor is checked against the
    order's true base notional - 10 units at $100 is $1000 of exposure, not
    the $10 the old contract-units arithmetic read off it."""
    db = paper_db()
    _open_once(db, {'UB/USDT': {'amount_step': 0.0, 'min_amount': 0.0,
                                'min_cost': 5000.0, 'contract_size': 0.01,
                                'active': True}})
    assert db._paper_rows == []          # $1000 notional < $5000 minimum

    db2 = paper_db()
    _open_once(db2, {'UB/USDT': {'amount_step': 0.0, 'min_amount': 0.0,
                                 'min_cost': 500.0, 'contract_size': 0.01,
                                 'active': True}})
    assert len(db2._paper_rows) == 1     # $1000 notional >= $500 minimum


def test_unknown_market_refuses_the_entry():
    db = paper_db()
    _open_once(db, {'UB/USDT': None})
    assert db._paper_rows == []


def test_inactive_market_refuses_the_entry():
    db = paper_db()
    _open_once(db, {'UB/USDT': {'amount_step': 0.0, 'min_amount': 0.0,
                                'min_cost': 0.0, 'contract_size': 1.0,
                                'active': False}})
    assert db._paper_rows == []


def test_size_shrunk_by_the_margin_cap_still_opens_when_legal():
    """Parity with live: a capped size is taken SMALLER, not refused."""
    db = paper_db()
    # $100 equity, 1 % risk, 1.0 stop -> 1 unit. Cap 90 % at 10x is ample.
    sd_mod.run_paper(PaperSD(resting_sig(entry=100.0, stop=99.0)), 1, db,
                     _market(), 100.0, notifier=None,
                     strategy_name='supply_demand_v2', honest_fills=False,
                     risk_percent=1.0, min_notional=1.0,
                     margin_leverage=10.0, max_margin_usage_percent=90.0,
                     market_rules={'UB/USDT': {'amount_step': 0.0,
                                               'min_amount': 0.0, 'min_cost': 1.0,
                                               'contract_size': 1.0, 'active': True}})
    assert len(db._paper_rows) == 1
    assert db._paper_rows[0].amount == pytest.approx(1.0)


def test_cap_shrunk_below_venue_minimum_is_refused_not_bumped():
    """The margin cap may shrink a size; it must never be bumped back up."""
    db = paper_db()
    # 1 % of $100 over a 1.0 stop = 1 unit = $100 notional. A 1 % margin cap
    # at 10x allows $10 -> the cap shrinks it under the venue's $50 minimum.
    sd_mod.run_paper(PaperSD(resting_sig(entry=100.0, stop=99.0)), 1, db,
                     _market(), 100.0, notifier=None,
                     strategy_name='supply_demand_v2', honest_fills=False,
                     risk_percent=1.0, min_notional=1.0,
                     margin_leverage=10.0, max_margin_usage_percent=1.0,
                     market_rules={'UB/USDT': {'amount_step': 0.0,
                                               'min_amount': 0.0, 'min_cost': 50.0,
                                               'contract_size': 1.0, 'active': True}})
    assert db._paper_rows == []


@pytest.mark.parametrize('amount,step,expected', [
    (0.3, 0.1, 0.3),        # float dust must not floor to 0.2
    (0.37, 0.001, 0.37),
    (10.0, 3.0, 9.0),
    (0.0001, 0.0001, 0.0001),
])
def test_apply_order_rules_floors_without_dust(amount, step, expected):
    got, ok, _ = apply_order_rules(amount, 100.0,
                                   {'amount_step': step, 'min_amount': 0.0,
                                    'min_cost': 0.0, 'contract_size': 1.0})
    assert ok and got == pytest.approx(expected)


def test_paper_refuses_a_stop_inside_the_liquidation_buffer():
    """Live refuses this trade; paper must too (10x, 12 % stop)."""
    db = paper_db()
    sd_mod.run_paper(PaperSD(resting_sig(entry=100.0, stop=88.0)), 1, db,
                     _market(), 1000.0, notifier=None,
                     strategy_name='supply_demand_v2', honest_fills=False,
                     risk_percent=1.0, min_notional=1.0,
                     margin_leverage=10.0, max_margin_usage_percent=90.0)
    assert db._paper_rows == []


def test_paper_allows_a_stop_well_inside_the_buffer_at_ten_x():
    db = paper_db()
    sd_mod.run_paper(PaperSD(resting_sig(entry=100.0, stop=95.0)), 1, db,
                     _market(), 1000.0, notifier=None,
                     strategy_name='supply_demand_v2', honest_fills=False,
                     risk_percent=1.0, min_notional=1.0,
                     margin_leverage=10.0, max_margin_usage_percent=90.0)
    assert len(db._paper_rows) == 1


def test_paper_liquidation_check_is_skipped_without_leverage():
    """No leverage figure -> the old behaviour, so nothing silently changes."""
    db = paper_db()
    sd_mod.run_paper(PaperSD(resting_sig(entry=100.0, stop=88.0)), 1, db,
                     _market(), 1000.0, notifier=None,
                     strategy_name='supply_demand_v2', honest_fills=False,
                     risk_percent=1.0, min_notional=1.0)
    assert len(db._paper_rows) == 1


# -------------------------------------------- dynamic total stop-risk cap ----
def _second_sig(entry=104.0, stop=102.0):
    return resting_sig(entry=entry, stop=stop)


def test_open_positions_consume_the_total_stop_risk_cap():
    """The 10 % cap is measured against CURRENT equity, not entry-time equity."""
    db = paper_db()
    # Two positions already open, each risking $10 of a $1000 book.
    for i, (entry, stop) in enumerate(((100.0, 90.0), (200.0, 180.0))):
        pair = f'P{i}/USDT'
        sd_mod.run_paper(PaperSD(resting_sig(entry=entry, stop=stop)), 1, db,
                         _market(entry, pair), 1000.0, notifier=None,
                         strategy_name='supply_demand_v2', honest_fills=False,
                         risk_percent=1.0, min_notional=1.0,
                         market_rules=_rules(pair),
                         max_total_stop_risk_pct=10.0,
                         max_margin_usage_percent=90.0)
    assert len(db._paper_rows) == 2
    # A third would take the booked stop risk to $31 > 10 % of $1000.
    sd_mod.run_paper(PaperSD(_second_sig()), 1, db, _market(104.0, 'P2/USDT'),
                     1000.0, notifier=None, strategy_name='supply_demand_v2',
                     honest_fills=False, risk_percent=1.0, min_notional=1.0,
                     market_rules=_rules('P2/USDT'),
                     max_total_stop_risk_pct=10.0, max_margin_usage_percent=90.0)
    assert len(db._paper_rows) == 2


def test_drawdown_raises_the_effective_stop_risk_of_old_positions():
    """$20 of stop risk is 2 % of $1000 but 10 % of $200 - the cap must see it."""
    db = paper_db()
    sd_mod.run_paper(PaperSD(resting_sig(entry=100.0, stop=90.0)), 1, db,
                     _market(100.0), 1000.0, notifier=None,
                     strategy_name='supply_demand_v2', honest_fills=False,
                     risk_percent=1.0, min_notional=1.0,
                     max_total_stop_risk_pct=10.0, max_margin_usage_percent=90.0)
    assert len(db._paper_rows) == 1
    # The book has since drawn down to $200. The old position's $10 stop is
    # now 5 % of equity; a new 1 % ($2) entry would take booked risk to $12
    # = 6 % - still inside. A 5 % entry would not be.
    sd_mod.run_paper(PaperSD(resting_sig(entry=100.0, stop=95.0)), 1, db,
                     _market(100.0), 200.0, notifier=None,
                     strategy_name='supply_demand_v2', honest_fills=False,
                     risk_percent=5.0, min_notional=1.0,
                     max_total_stop_risk_pct=10.0, max_margin_usage_percent=90.0)
    assert len(db._paper_rows) == 1


def test_unmeasurable_position_blocks_new_risk():
    """No stop on an open position -> the cap cannot be proven -> refuse."""
    db = paper_db()
    sd_mod.run_paper(PaperSD(resting_sig(entry=100.0, stop=90.0)), 1, db,
                     _market(100.0), 1000.0, notifier=None,
                     strategy_name='supply_demand_v2', honest_fills=False,
                     risk_percent=1.0, min_notional=1.0,
                     max_total_stop_risk_pct=10.0, max_margin_usage_percent=90.0)
    assert len(db._paper_rows) == 1
    # Now strip the stop from the open row and try again.
    db._paper_rows[0].stop_loss = None
    before = len(db._paper_rows)
    sd_mod.run_paper(PaperSD(_second_sig()), 1, db, _market(104.0), 1000.0,
                     notifier=None, strategy_name='supply_demand_v2',
                     honest_fills=False, risk_percent=1.0, min_notional=1.0,
                     max_total_stop_risk_pct=10.0, max_margin_usage_percent=90.0)
    assert len(db._paper_rows) == before


def test_cap_off_keeps_the_old_behaviour():
    db = paper_db()
    for i, (entry, stop) in enumerate(((100.0, 90.0), (200.0, 180.0), (104.0, 102.0))):
        pair = f'Q{i}/USDT'
        sd_mod.run_paper(PaperSD(resting_sig(entry=entry, stop=stop)), 1, db,
                         _market(entry, pair), 1000.0, notifier=None,
                         strategy_name='supply_demand_v2', honest_fills=False,
                         risk_percent=1.0, min_notional=1.0,
                         market_rules=_rules(pair), max_open=5,
                         max_same_side_positions=3,
                         max_total_stop_risk_pct=0.0, max_margin_usage_percent=90.0)
    assert len(db._paper_rows) == 3


# ------------------------------------------------ small-account refusals ----
@pytest.mark.parametrize('equity,risk,stop,expect_open', [
    # notional = equity x risk / stop. Binance BTC minimum cost is $50.
    (10.0, 0.5, 2.0, False),    # $2.50 notional -> under every minimum
    (25.0, 0.5, 2.0, False),    # $6.25 -> under the $50 BTC minimum
    (100.0, 0.5, 2.0, False),   # $25.00 -> STILL under the $50 BTC minimum
    (100.0, 3.0, 2.0, True),    # $150 -> over the minimum, opens at planned risk
])
def test_small_accounts_are_refused_not_bumped(equity, risk, stop, expect_open):
    """A size under the venue minimum is dropped; risk is never inflated to
    make the minimum. The entry price is 100, so stop% == stop points."""
    db = paper_db()
    sig = resting_sig(entry=100.0, stop=100.0 - stop)
    sd_mod.run_paper(PaperSD(sig), 1, db, _market(100.0), equity, notifier=None,
                     strategy_name='supply_demand_v2', honest_fills=False,
                     risk_percent=risk, min_notional=5.0,
                     market_rules={'UB/USDT': {'amount_step': 0.0,
                                               'min_amount': 0.0,
                                               'min_cost': 50.0,
                                               'contract_size': 1.0,
                                               'active': True}},
                     margin_leverage=10.0, max_margin_usage_percent=90.0)
    assert bool(db._paper_rows) is expect_open
