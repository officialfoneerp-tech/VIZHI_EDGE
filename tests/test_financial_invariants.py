"""Independent financial-invariant checks with malformed and extreme inputs.

These tests do not reuse the production arithmetic to verify itself: each
expected value is computed inline from first principles. The defect class here
is "a malformed number silently becomes a successful result":

  * a NaN funding rate poisoned a trade's R, and through it the book's equity;
  * a NaN pnl row was stored as NULL by SQLite and then dropped by every
    equity query, so the loss vanished and equity was overstated;
  * a NaN risk unit made the slot cap fall back to the FULL slot count;
  * a NaN notional flowed straight through the margin fitter;
  * a NaN price was accepted by the order-rule check.
"""
import math

import pytest

from core.order_constraints import apply_order_rules, market_rules_from_ccxt
from core.supply_demand import fit_notional_to_margin, slots_within_total_risk
from tools.strategy_replay import funding_cost_r

NAN = float('nan')
INF = float('inf')


# ---------------------------------------------------------------- funding ----
def test_funding_cost_r_matches_hand_calculation():
    # LONG pays a positive rate: one settlement of 0.01 % on $100 notional
    # against a $10 risk unit = +0.001 R of COST.
    assert funding_cost_r('LONG', 100.0, 10.0, 1000, 2000,
                          [(1500, 0.0001)]) == pytest.approx(0.001)
    # SHORT receives it: same events, opposite sign.
    assert funding_cost_r('SHORT', 100.0, 10.0, 1000, 2000,
                          [(1500, 0.0001)]) == pytest.approx(-0.001)


def test_funding_cost_r_settlement_window_is_half_open():
    ev = [(1000, 0.001), (2000, 0.001), (3000, 0.001)]
    # Strictly after entry, no later than exit: only the ts=2000 settlement
    # counts -> 100 * 0.001 / 10 = 0.01 R.
    assert funding_cost_r('LONG', 100.0, 10.0, 1000, 2000, ev) == pytest.approx(0.01)


def test_funding_cost_r_fails_closed_on_non_finite_inputs():
    for args in (('LONG', 100.0, NAN, 1000, 2000, [(1500, 0.0001)]),
                 ('LONG', NAN, 10.0, 1000, 2000, [(1500, 0.0001)]),
                 ('LONG', 100.0, 10.0, 1000, 2000, [(1500, NAN)]),
                 ('LONG', 100.0, 10.0, 1000, 2000, [(1500, INF)])):
        with pytest.raises(ValueError):
            funding_cost_r(*args)


# ----------------------------------------------------------------- margin ----
def test_fit_notional_matches_hand_calculation():
    from core.supply_demand import TAKER_FEE

    # $3 margin left at 10x, taker fee each way -> fit = 3/(1+2f)*10.
    assert fit_notional_to_margin(60.0, 10.0, 3.0, 5.0) == pytest.approx(
        3.0 / (1 + 2 * TAKER_FEE) * 10.0)


def test_fit_notional_fails_closed_on_unusable_inputs():
    for args in ((NAN, 10.0, 3.0, 5.0), (-60.0, 10.0, 3.0, 5.0),
                 (60.0, NAN, 3.0, 5.0), (60.0, 10.0, NAN, 5.0),
                 (60.0, 10.0, 3.0, NAN), (0.0, 10.0, 3.0, 5.0)):
        assert fit_notional_to_margin(*args) is None


# ------------------------------------------------------------------ slots ----
def test_slots_match_the_owner_rule():
    assert slots_within_total_risk(5, 3.0, 10.0) == 3   # 3 % x 5 > 10 % cap
    assert slots_within_total_risk(5, 2.0, 10.0) == 5
    assert slots_within_total_risk(2, 3.0, 10.0) == 2   # never above max_open
    assert slots_within_total_risk(5, 3.0, 0) == 5      # 0 = cap off


def test_slots_fail_closed_on_non_finite_risk():
    """A NaN budget used to fall back to the FULL slot count."""
    assert slots_within_total_risk(5, NAN, 10.0) == 1
    assert slots_within_total_risk(5, 3.0, NAN) == 1
    assert slots_within_total_risk(5, INF, 10.0) == 1


# ----------------------------------------------------------- order rules ----
def test_apply_order_rules_rejects_non_finite_price_or_step():
    assert apply_order_rules(1.0, NAN, {'amount_step': 0.1})[1] is False
    assert apply_order_rules(NAN, 100.0, {'amount_step': 0.1})[1] is False
    assert apply_order_rules(1.0, 100.0, {'amount_step': NAN})[1] is False
    # A negative step is clamped to "no step" at the source; a raw
    # negative handed straight in is refused rather than rounded with.
    assert apply_order_rules(1.0, 100.0, {'amount_step': -0.1})[1] is False


def test_market_rules_with_a_nan_limit_are_treated_as_unknown():
    class FakeEx:
        def market(self, symbol):
            return {'limits': {'amount': {'min': NAN}}, 'precision': {}}

    assert market_rules_from_ccxt(FakeEx(), 'X/USDT') is None


def test_apply_order_rules_floor_is_exact_against_a_reference():
    # 0.3 / 0.1 in floats is 2.9999999999999996; the guard must keep 3 steps.
    amount, ok, _ = apply_order_rules(0.3, 100.0,
                                      {'amount_step': 0.1, 'min_amount': 0.0,
                                       'min_cost': 0.0, 'contract_size': 1.0})
    assert ok and amount == pytest.approx(0.3)


# ------------------------------------------------------- close-path guard ----
def test_close_trade_refuses_a_nan_pnl_and_leaves_the_position_open(env):
    """A NaN close used to vanish from every equity query (SQLite NaN -> NULL)."""
    import uuid
    from datetime import datetime, timezone
    from database.models import Trade

    uid = env.db.create_user(f'nan-close-{uuid.uuid4().hex[:8]}@test.local',
                             'password-a1', 'X')['user_id']
    r = env.db.log_trade({'user_id': uid, 'pair': 'BTC/USDT', 'side': 'LONG',
                          'entry_price': 100.0, 'amount': 1.0,
                          'stop_loss': 99.0, 'take_profit': 102.0,
                          'strategy': 'book_a', 'is_paper': True,
                          'status': 'OPEN'})
    tid = r['id']
    assert env.db.close_trade(tid, float('nan'), -5.0, 'Stop Loss') is None
    assert env.db.close_trade(tid, 99.0, float('nan'), 'Stop Loss') is None
    assert env.db.close_trade(tid, 99.0, float('inf'), 'Stop Loss') is None
    # Still open, still managed, nothing written.
    open_rows = [t for t in env.db.get_open_trades(user_id=uid, include_paper=True)]
    assert len(open_rows) == 1
    s = env.db.get_session()
    try:
        row = s.query(Trade).filter_by(id=tid).first()
        assert row.status == 'OPEN' and row.pnl is None and row.exit_price is None
    finally:
        env.db.Session.remove()


def test_close_trade_still_closes_with_a_valid_loss(env):
    import uuid
    uid = env.db.create_user(f'ok-close-{uuid.uuid4().hex[:8]}@test.local',
                             'password-a1', 'X')['user_id']
    r = env.db.log_trade({'user_id': uid, 'pair': 'BTC/USDT', 'side': 'LONG',
                          'entry_price': 100.0, 'amount': 1.0,
                          'stop_loss': 99.0, 'take_profit': 102.0,
                          'strategy': 'book_a', 'is_paper': True,
                          'status': 'OPEN'})
    out = env.db.close_trade(r['id'], 99.0, -1.0, 'Stop Loss', fees=0.14)
    assert out and out['status'] == 'CLOSED' and out['pnl'] == -1.0
