"""Suspended/rejected strategies: cancel entries, never strand positions.

Fake exchange / DB only - no network, no credentials, no orders.
"""
from test_live_entry_safety import (FakeDB, FakeExchange, market, pending_row,
                                    signal, strategy)


def _run(ex, db, signals, **kw):
    from core import supply_demand as sd_mod
    return sd_mod.run_live(strategy(signals), 1, db, market(signals), ex, 16.79,
                           max_open=10, can_enter=False,
                           strategy_name='supply_demand', **kw)


def test_suspension_cancels_a_resting_entry():
    ex, db = FakeExchange(), FakeDB([pending_row()])
    ex.entries['E900'] = [('gone', 0.0, None)]
    _run(ex, db, {}, cancel_pending_reason='Strategy suspension')
    assert db.rows[900].status == 'CANCELLED'
    assert ex.cancels == ['E900']
    assert any(c[0] == 'cancel_pending' and 'suspension' in str(c)
               for c in db.calls)


def test_suspension_still_manages_an_open_position():
    row = pending_row(status='OPEN', stop_order_id=None, tp_order_id=None)
    ex, db = FakeExchange(), FakeDB([row])
    ex.positions['AAA/USDT'] = 10.0
    _run(ex, db, {}, cancel_pending_reason='Strategy suspension')
    assert ex.sl_placed == ['AAA/USDT'] and ex.tp_placed == ['AAA/USDT']
    assert db.rows[900].status == 'OPEN'


def test_suspension_sends_no_new_entry():
    ex, db = FakeExchange(), FakeDB()
    _run(ex, db, {'AAA/USDT': signal(1.0, 0.975)},
         cancel_pending_reason='Strategy suspension')
    assert ex.limit_orders == []


def test_suspension_cancel_failure_keeps_pending():
    ex, db = FakeExchange(), FakeDB([pending_row()])
    ex.cancel_entry_order = lambda pair, oid: False
    _run(ex, db, {}, cancel_pending_reason='Strategy suspension')
    assert db.rows[900].status == 'PENDING'
