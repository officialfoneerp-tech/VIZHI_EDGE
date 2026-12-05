"""Run exact settlement through the live reconciler with local venue evidence."""
from datetime import datetime, timezone

import pytest

from database.models import Trade, VenueExecutionEvent
from tests.test_independent_audit_cases import PAIR, FlatVenue, db, settle, trade  # noqa: F401


def identify(db):
    tid = trade(db)
    with db.engine.begin() as conn:
        conn.execute(Trade.__table__.update().where(Trade.id == tid).values(
            entry_order_id='entry-order', stop_order_id='stop-order', tp_order_id='tp-order',
        ))
    return tid


def fill(eid, order, side, timestamp, price, fee):
    return {'id': eid, 'order': order, 'side': side, 'timestamp': timestamp,
            'price': price, 'amount': 1, 'fee': {'cost': fee, 'currency': 'USDT'}}


def venue(now):
    first_exit = fill('exit-a', 'stop-order', 'sell', now - 1000, '95', '.21')
    rows = [
        fill('entry-a', 'entry-order', 'buy', now - 5000, '99', '.05'),
        fill('entry-b', 'entry-order', 'buy', now - 4000, '101', '.07'),
        first_exit, first_exit.copy(),
        fill('exit-b', 'tp-order', 'sell', now, '105', '.37'),
        fill('irrelevant', 'unowned-order', 'sell', now, '900', '5'),
    ]
    exchange = FlatVenue(rows)
    exchange.exchange.fetch_funding_history = lambda *args, **kwargs: []
    return exchange


def test_actual_fees_and_vwap_are_posted_once(db):
    tid = identify(db)
    ex = venue(int(datetime.now(timezone.utc).timestamp() * 1000))
    for _ in range(3):
        settle(db, ex)
    row, = db.strategy_trades(1, 'supply_demand', False)
    assert row['exit_price'] == 100
    assert row['pnl'] == pytest.approx(-.70)
    with db.engine.connect() as conn:
        events = conn.execute(VenueExecutionEvent.__table__.select()).all()
        assert len(events) == 4
        assert {event.trade_id for event in events} == {tid}


def test_missing_fee_remains_durably_unsettled(db):
    tid = identify(db)
    ex = venue(int(datetime.now(timezone.utc).timestamp() * 1000))
    ex.fills[0].pop('fee')
    settle(db, ex)
    open_trade, = db.get_open_trades(user_id=1)
    assert open_trade.id == tid
    assert open_trade.settlement_status == 'UNSETTLED'
    assert db.get_daily_loss(user_id=1) == 0


def test_delayed_funding_blocks_final_post_and_deduplicates_retry(db):
    identify(db)
    now = int(datetime.now(timezone.utc).timestamp() * 1000)
    ex = venue(now)
    paid = now - 2000
    ex.fetch_settlement_schedule = lambda *args: [{'timestamp': paid, 'fundingRate': '.01'}]
    settle(db, ex)
    open_trade, = db.get_open_trades(user_id=1)
    assert open_trade.settlement_status == 'UNSETTLED'
    event = {'id': 'fund-1', 'timestamp': paid, 'currency': 'USDT',
             'symbol': PAIR + ':USDT', 'amount': '-3'}
    ex.exchange.fetch_funding_history = lambda *args, **kwargs: [event, event.copy()]
    settle(db, ex)
    settle(db, ex)
    row, = db.strategy_trades(1, 'supply_demand', False)
    assert row['pnl'] == pytest.approx(-3.70)


def test_cleanup_survives_a_verified_close_and_failure(db):
    tid = identify(db)
    ex = venue(int(datetime.now(timezone.utc).timestamp() * 1000))
    attempts = []

    def cancel(order, pair):
        attempts.append((order, pair))
        return len(attempts) > 1

    ex.cancel_order = cancel
    settle(db, ex)
    assert [row.id for row in db.get_pending_cleanup(1)] == [tid]
    settle(db, ex)
    assert attempts[:2] == [('stop-order', PAIR)] * 2
    assert db.get_pending_cleanup(1) == []


def test_same_native_account_has_one_reservation_across_users(db):
    from concurrent.futures import ThreadPoolExecutor
    from secrets import token_urlsafe
    from threading import Barrier

    uid = db.create_user('second@example.test', token_urlsafe(24))['user_id']
    gate = Barrier(2)

    def claim(user_id):
        gate.wait(timeout=5)
        return db.create_pending({'user_id': user_id, 'pair': PAIR, 'side': 'LONG',
                                  'entry_price': 100, 'amount': 2,
                                  'venue_account': 'a' * 64})

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(claim, [1, uid]))
    assert sum(row is not None for row in results) == 1
    owner, = db.get_pending_trades()
    assert owner.venue_account == 'a' * 64


def test_protection_intent_winner_survives_restart(db):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from database.db_handler import DBHandler

    tid = identify(db)
    gate = Barrier(2)

    def claim(_):
        gate.wait(timeout=5)
        return db.claim_protection_intent(tid, 'synthetic-stop-client-id')

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(claim, range(2))) == [False, True]
    restarted = DBHandler(str(db.engine.url))
    try:
        assert not restarted.claim_protection_intent(tid, 'synthetic-stop-client-id')
    finally:
        restarted.engine.dispose()
