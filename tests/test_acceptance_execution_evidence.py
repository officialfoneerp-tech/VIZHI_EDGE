"""Run exact settlement through the live reconciler with local venue evidence."""
from datetime import datetime, timezone
import os
from secrets import token_hex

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


@pytest.mark.parametrize('dialect', ['sqlite', 'mariadb'])
def test_same_native_account_has_one_reservation_across_users(db, dialect):
    from concurrent.futures import ThreadPoolExecutor
    from secrets import token_urlsafe
    from threading import Barrier

    if dialect == 'mariadb':
        from sqlalchemy.engine import make_url
        from database.db_handler import DBHandler

        url = os.environ.get('AUDIT_NATIVE_DB_URL')
        if not url:
            pytest.skip('requires disposable native-account MariaDB schema')
        parsed = make_url(url)
        assert (parsed.host, parsed.port, parsed.database) == ('127.0.0.1', 43368, 'vizhi_native_test')
        db = DBHandler(url)
    first = db.create_user(f'first-{token_hex(6)}@example.test', token_urlsafe(24))['user_id']
    uid = db.create_user(f'second-{token_hex(6)}@example.test', token_urlsafe(24))['user_id']
    account = token_hex(32)
    gate = Barrier(2)

    def claim(user_id):
        gate.wait(timeout=5)
        return db.create_pending({'user_id': user_id, 'pair': PAIR, 'side': 'LONG',
                                  'entry_price': 100, 'amount': 2,
                                  'venue_account': account})

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(claim, [first, uid]))
    assert sum(row is not None for row in results) == 1
    owner, = [row for row in db.get_pending_trades() if row.venue_account == account]
    assert owner.user_id in (first, uid)
    if dialect == 'mariadb':
        db.engine.dispose()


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


def test_cash_flow_and_restarts_preserve_marked_drawdown(db):
    from database.db_handler import DBHandler

    assert db.observe_cashflow_adjusted_equity(1, 'fixture', 100, 10) == (100, 100)
    assert db.observe_cashflow_adjusted_equity(1, 'fixture', 120, 10) == (120, 120)
    restarted = DBHandler(str(db.engine.url))
    try:
        assert restarted.observe_cashflow_adjusted_equity(1, 'fixture', 145, 60) == (95, 120)
        assert restarted.observe_cashflow_adjusted_equity(1, 'fixture', 75, -10) == (95, 120)
    finally:
        restarted.engine.dispose()


def test_active_runtime_profile_cannot_borrow_another_approval():
    from core import strategy_lifecycle as lifecycle

    strategy = 'supply_demand'
    base = {'exchange': 'binance', 'risk': {'max_open_trades': 2}}
    profile = lifecycle.runtime_profile_fingerprint(base, {}, strategy)
    registry = {strategy: {'state': lifecycle.APPROVED_FOR_LIVE,
                           'code_sha256': 'release', 'config_sha256': 'config',
                           'evidence': {'runtime_profiles_sha256': [profile]}}}
    active = ('release', 'config')
    assert lifecycle.live_entries_allowed(registry, strategy, True, active, profile)
    changed = lifecycle.runtime_profile_fingerprint(
        {'exchange': 'binance', 'risk': {'max_open_trades': 3}}, {}, strategy,
    )
    assert not lifecycle.live_entries_allowed(registry, strategy, True, active, changed)
    assert not lifecycle.live_entries_allowed(registry, strategy, True, ('other', 'config'), profile)


def test_confirmed_payment_recovers_after_process_interruption(db):
    from dashboard.accounts import decide_payment
    from database.models import PaymentEntitlement, Subscription

    now = datetime.now(timezone.utc)
    with db.engine.begin() as conn:
        row = conn.execute(Subscription.__table__.insert().values(
            user_id=1, plan='monthly', status='confirmed', started_at=now,
            expires_at=now, notes='payment method=binance ref=fixture-restart',
        ))
        payment_id = row.inserted_primary_key[0]
    assert decide_payment(db, payment_id, 'confirm', 1)['ok']
    assert decide_payment(db, payment_id, 'confirm', 1)['ok']
    with db.engine.connect() as conn:
        assert len(conn.execute(PaymentEntitlement.__table__.select()).all()) == 1


def test_protective_lookup_resumes_by_native_client_id_after_write_fault(db):
    from sqlalchemy import event

    tid = trade(db)

    class Venue(FlatVenue):
        exchange_id = 'gateio'

        def __init__(self):
            super().__init__([])
            self.orders = {}
            self.sl_submissions = 0

        def fetch_venue_account_id(self):
            return 'fixture-native-account'

        def fetch_positions_cached(self, **kwargs):
            return [{'symbol': PAIR, 'contracts': 2}]

        def normalize_symbol(self, symbol):
            return symbol

        def find_protection_by_client_id(self, pair, client_id):
            return ('found', self.orders[client_id]) if client_id in self.orders else ('absent', None)

        def place_stop_loss_order(self, pair, side, amount, price, client_id=None):
            self.sl_submissions += 1
            self.orders[client_id] = 'test-stop'
            return 'test-stop'

        def place_take_profit_order(self, pair, side, amount, price, client_id=None):
            self.orders[client_id] = 'test-target'
            return 'test-target'

        def fetch_order_status(self, order, pair):
            return {'status': 'open'}

    ex = Venue()

    def reject_journal(conn, cursor, stmt, params, ctx, many):
        if 'INSERT INTO venue_execution_events' in stmt:
            raise OSError('simulated journal interruption')

    event.listen(db.engine, 'before_cursor_execute', reject_journal)
    try:
        assert settle(db, ex)['safe_mode_trigger'] == 'PROTECTION_UNVERIFIED'
    finally:
        event.remove(db.engine, 'before_cursor_execute', reject_journal)
    settle(db, ex)
    live, = db.get_open_trades(user_id=1)
    assert live.id == tid and live.stop_order_id == 'test-stop'
    assert ex.sl_submissions == 1


def test_protective_exit_bound_by_child_fill_not_algo_id(db):
    """Binance fires a conditional order into a NEW child order.

    The closing fill therefore never carries the algo id stored on the row
    (stop_order_id/tp_order_id). The reconciler must still settle from the
    actual fills, not fall back to estimated taker fees, or every real
    stop/target exit books a fee that was never charged.
    """
    import time as _time
    tid = trade(db, amount=1)
    with db.engine.begin() as conn:
        conn.execute(Trade.__table__.update().where(Trade.id == tid).values(
            entry_order_id='entry-order', stop_order_id='1000000317469095',
            tp_order_id='1000000317469196',
        ))
    now = int(_time.time() * 1000)
    rows = [
        fill('entry-a', 'entry-order', 'buy', now - 500, '100', '.05'),
        # child market order produced by the triggered algo order
        fill('exit-child', '28712692628', 'sell', now + 500, '101', '.10'),
    ]
    ex = FlatVenue(rows)
    ex.exchange.fetch_funding_history = lambda *args, **kwargs: []
    settle(db, ex)
    row, = db.strategy_trades(1, 'supply_demand', False)
    assert row['exit_price'] == pytest.approx(101)
    # gross 1.00 minus the ACTUAL 0.05 + 0.10 fees; the taker estimate would
    # have been ~0.0804 and is deliberately different.
    assert row['pnl'] == pytest.approx(0.85)


def test_reconciler_queries_settled_symbol_since_entry(db):
    """The fill query must use the contract symbol and a `since` window.

    On Binance futures the bare pair resolves to the SPOT market, and ccxt
    returns the OLDEST trade page when no `since` is given. Either mistake
    left the closing fill out of the window, so the row was closed on the
    stop price - a fabricated loss - instead of the real exit.
    """
    import time as _time
    tid = trade(db, amount=1)
    with db.engine.begin() as conn:
        conn.execute(Trade.__table__.update().where(Trade.id == tid).values(
            entry_order_id='entry-order', stop_order_id='1000000317469095',
        ))
    now = int(_time.time() * 1000)
    rows = [
        fill('entry-a', 'entry-order', 'buy', now - 500, '100', '.05'),
        fill('exit-child', 'child-order', 'sell', now + 500, '90', '.10'),
    ]

    class Strict(FlatVenue):
        def __init__(self, rows):
            super().__init__(rows)
            self.calls = []

        def get_exchange_symbol(self, pair):
            return pair + ':USDT'

        def history(self, *args, **kwargs):
            self.calls.append((args, kwargs))
            return self.fills

    ex = Strict(rows)
    ex.exchange.fetch_funding_history = lambda *args, **kwargs: []
    settle(db, ex)
    assert ex.calls, 'no fill history was queried'
    called_symbol = ex.calls[0][0][0]
    called_since = ex.calls[0][0][1] if len(ex.calls[0][0]) > 1 else None
    assert called_symbol == PAIR + ':USDT', called_symbol
    assert called_since, 'no since window: ccxt would return the oldest page'
    row, = db.strategy_trades(1, 'supply_demand', False)
    assert row['exit_price'] == pytest.approx(90)   # the real fill, not the stop
    assert row['pnl'] == pytest.approx(-10 - .15)
