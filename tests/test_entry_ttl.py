"""The 24h TTL on resting entry orders (risk.max_resting_hours).

An entry order that never fills holds a slot and a margin reservation
indefinitely, so one that has rested longer than `max_resting_hours` is
cancelled. The cancel is the dangerous half: a row marked CANCELLED while its
order is still live on the exchange becomes an orphan, which the account-level
orphan check latches SAFE MODE on. So the row is only written once the
exchange CONFIRMS the order is gone with nothing filled - a failed or
unverifiable cancel leaves it PENDING for the next cycle.

These tests exist because the TTL had no coverage: the whole path was dead on
an UnboundLocalError (a redundant `from datetime import ...` inside run_live
shadowed the module-level one for the entire function) while every other
suite stayed green, because nothing here reached it.

Fake exchange / DB only - no network, no credentials, no orders.
"""
from datetime import datetime, timedelta, timezone

from core import supply_demand as sd_mod
from test_live_entry_safety import FakeDB, FakeExchange, market, run, signal, strategy


def resting(age_hours, ttl_hours=24, cancel_ok=True, gone_after_cancel=True,
            zones=True, entry_time=True):
    """Place one entry, age it, then run the settle cycle that sees it resting.

    Returns (row, exchange, result, db) after the second cycle.
    """
    ex, db = FakeExchange(), FakeDB()
    ex.config = {'risk': {'max_resting_hours': ttl_hours}}

    run(ex, db, {'AAA/USDT': signal(1.0, 0.975)})
    row = next(iter(db.rows.values()))
    assert row.status == 'PENDING'                      # precondition: it rested

    row.entry_time = (datetime.now(timezone.utc).replace(tzinfo=None)
                      - timedelta(hours=age_hours)) if entry_time else None
    ex.entries[row.entry_order_id] = [('open', 0.0, None)]

    def cancel(pair, order_id):
        ex.cancels.append(order_id)
        if cancel_ok and gone_after_cancel:
            ex.entries.pop(order_id, None)              # exchange confirms it gone
        return cancel_ok

    ex.cancel_entry_order = cancel

    res = sd_mod.run_live(strategy({}, zones=zones), 1, db, market(['AAA/USDT']), ex,
                          16.79, max_open=10, can_enter=False,
                          strategy_name='supply_demand')
    return row, ex, res, db


def cancel_reason(db):
    """The reason run_live passed to cancel_pending, or None if it never did."""
    return next((c[2] for c in db.calls if c[0] == 'cancel_pending'), None)


class TestRestingOrderTtl:
    def test_an_order_inside_the_ttl_is_left_alone(self):
        row, ex, res, _ = resting(age_hours=23)
        assert row.status == 'PENDING'
        assert ex.cancels == [] and res['dropped'] == []

    def test_an_expired_order_is_cancelled_once_the_exchange_confirms_it_gone(self):
        row, ex, res, _ = resting(age_hours=25)
        assert row.status == 'CANCELLED'
        assert ex.cancels == ['E1'] and res['dropped'] == ['AAA/USDT']

    def test_the_cancelled_row_records_the_ttl_as_its_reason(self):
        row, _ex, _res, db = resting(age_hours=25)
        assert row.status == 'CANCELLED'
        assert cancel_reason(db) == 'TTL Expired'

    def test_a_failed_cancel_keeps_the_row_pending(self):
        row, ex, res, _ = resting(age_hours=25, cancel_ok=False)
        assert row.status == 'PENDING'                   # never orphaned
        assert ex.cancels == ['E1'] and res['dropped'] == []
        assert any('kept PENDING' in e for e in res['errors'])

    def test_a_cancel_the_exchange_does_not_confirm_keeps_the_row_pending(self):
        row, ex, res, _ = resting(age_hours=25, gone_after_cancel=False)
        assert row.status == 'PENDING'                   # still open: may yet fill
        assert ex.cancels == ['E1'] and res['dropped'] == []
        assert any('unconfirmed' in e for e in res['errors'])

    def test_the_ttl_is_off_when_max_resting_hours_is_zero(self):
        row, ex, res, _ = resting(age_hours=999, ttl_hours=0)
        assert row.status == 'PENDING'
        assert ex.cancels == [] and res['dropped'] == []

    def test_a_row_without_an_entry_time_is_never_expired(self):
        row, ex, _res, _db = resting(age_hours=999, entry_time=False)
        assert row.status == 'PENDING' and ex.cancels == []

    def test_an_exchange_with_no_config_at_all_disables_the_ttl(self):
        ex, db = FakeExchange(), FakeDB()                # no .config attribute
        run(ex, db, {'AAA/USDT': signal(1.0, 0.975)})
        row = next(iter(db.rows.values()))
        row.entry_time = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=999)
        ex.entries[row.entry_order_id] = [('open', 0.0, None)]
        sd_mod.run_live(strategy({}), 1, db, market(['AAA/USDT']), ex, 16.79,
                        max_open=10, can_enter=False, strategy_name='supply_demand')
        assert row.status == 'PENDING' and ex.cancels == []


class TestZoneDropIsUnchanged:
    def test_a_dropped_zone_still_cancels_inside_the_ttl(self):
        row, ex, res, db = resting(age_hours=1, zones=False)
        assert row.status == 'CANCELLED'
        assert cancel_reason(db) == 'Zone no longer valid'
        assert ex.cancels == ['E1'] and res['dropped'] == ['AAA/USDT']

    def test_a_dropped_zone_still_needs_a_confirmed_cancel(self):
        row, ex, res, _ = resting(age_hours=1, zones=False, cancel_ok=False)
        assert row.status == 'PENDING' and res['dropped'] == []

    def test_a_valid_zone_inside_the_ttl_is_left_resting(self):
        row, ex, res, _ = resting(age_hours=1)
        assert row.status == 'PENDING' and ex.cancels == []


class TestTtlNeverPreemptsASettlement:
    """The TTL lives in the `status == 'open'` branch only: a fill, a partial
    fill or an unverifiable state is settled by the existing flow first, no
    matter how old the row is. Cancelling on an unverified state is how a
    filled position ends up with no stop and no row."""

    def test_a_fill_on_an_expired_order_is_promoted_not_cancelled(self):
        ex, db = FakeExchange(), FakeDB()
        ex.config = {'risk': {'max_resting_hours': 24}}
        run(ex, db, {'AAA/USDT': signal(1.0, 0.975)})
        row = next(iter(db.rows.values()))
        row.entry_time = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=99)
        ex.entries[row.entry_order_id] = [('closed', 10.0, 1.0)]
        ex.positions['AAA/USDT'] = 10.0
        sd_mod.run_live(strategy({}), 1, db, market(['AAA/USDT']), ex, 16.79,
                        max_open=10, can_enter=False, strategy_name='supply_demand')
        assert row.status == 'OPEN'
        assert ex.cancels == [] and row.stop_order_id and row.tp_order_id

    def test_an_unverifiable_expired_order_stays_pending(self):
        ex, db = FakeExchange(), FakeDB()
        ex.config = {'risk': {'max_resting_hours': 24}}
        run(ex, db, {'AAA/USDT': signal(1.0, 0.975)})
        row = next(iter(db.rows.values()))
        row.entry_time = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=99)
        ex.entries[row.entry_order_id] = [RuntimeError('unreadable')]
        sd_mod.run_live(strategy({}), 1, db, market(['AAA/USDT']), ex, 16.79,
                        max_open=10, can_enter=False, strategy_name='supply_demand')
        assert row.status == 'PENDING' and ex.cancels == []
