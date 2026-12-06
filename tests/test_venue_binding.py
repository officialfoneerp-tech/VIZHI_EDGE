"""Existing positions stay bound to the venue they were executed on.

Venue provenance (`trades.exchange`) makes a position's exchange a recorded
fact. Reconciliation, however, only ever compares an account's rows against
ONE exchange account — the one the runtime is connected to. Before venue
scoping it took EVERY open and pending row:

  * a Binance position left open when the account moved to Gate.io was
    reported as an ORPHAN (its symbol is simply not in the Gate account), and
  * the same row's real position was then unreachable: SAFE was raised for the
    wrong reason, and the message pointed the owner at the wrong exchange.

Both directions matter. These tests pin:

1. a row executed on another venue is never mixed into this account's book;
2. it is reported as its own condition, `POSITION_ON_OTHER_VENUE`, naming the
   venue and the instrument, and it holds entries (a real unmanaged position);
3. a row of THIS venue is still reconciled exactly as before;
4. a legacy row with no provenance belongs to the platform exchange (where it
   was opened) — never to whatever venue the runtime happens to be on now.
"""
import pytest

from tests.test_hardening import FakeDB, FakeHandler, raw_order, row
from tests.test_hardening import runtime as base_runtime


GATE_ONLY_SYMBOL = 'BTC/USDT'


class VenueHandler(FakeHandler):
    """Binance-shaped fake with the Gate adapter's account-wide calls, so a
    runtime can be given either venue without a network call."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.trigger = []
        self.regular_gate = []

    def fetch_account_open_orders(self):
        return list(self.regular_gate)

    def fetch_account_trigger_orders(self):
        return list(self.trigger)


def runtime(handler, venue, platform='binance'):
    rt = base_runtime(handler)
    rt.venue = venue
    rt.platform_venue = platform
    rt.wallet_balance = 100.0
    return rt


# ── 1/2. a row from another venue is set aside and reported ─────────────────
def test_a_binance_row_is_not_an_orphan_on_a_gate_runtime():
    h = VenueHandler(exchange_id='gateio')
    db = FakeDB(open_rows=[row(pair='BOME/USDT', exchange='binance',
                               stop_order_id='111')])
    rt = runtime(h, 'gateio')
    positions, orders = rt._account_orphans(db)
    assert positions == [] and orders == []
    assert [t.pair for t in rt._foreign_rows] == ['BOME/USDT']


def test_a_row_from_another_venue_raises_its_own_safe_reason(caplog):
    import logging
    h = VenueHandler(exchange_id='gateio')
    db = FakeDB(open_rows=[row(pair='BOME/USDT', exchange='binance')])
    rt = runtime(h, 'gateio')
    with caplog.at_level(logging.ERROR):
        assert rt.reconcile_cycle(db) is False, 'entries must be held'
    assert db.health == [('SAFE', 'POSITION_ON_OTHER_VENUE')], db.health
    # The owner must be told WHICH venue holds it and WHICH one the bot watches.
    text = ' '.join(r.getMessage() for r in caplog.records)
    assert 'binance' in text and 'gateio' in text and 'BOME/USDT' in text


def test_a_foreign_resting_order_is_reported_too():
    h = VenueHandler(exchange_id='gateio')
    db = FakeDB(pending_rows=[row(pair='BOME/USDT', exchange='binance',
                                  entry_order_id='555')])
    rt = runtime(h, 'gateio')
    assert rt.reconcile_cycle(db) is False
    assert db.health == [('SAFE', 'POSITION_ON_OTHER_VENUE')]


# ── 3. this venue's own rows are reconciled exactly as before ───────────────
def test_this_venues_tracked_position_is_still_fine():
    pos = {'symbol': 'BOME/USDT:USDT', 'info': {'positionAmt': '-11534'}}
    h = VenueHandler(positions=[pos], exchange_id='gateio')
    db = FakeDB(open_rows=[row(pair='BOME/USDT', exchange='gateio',
                               stop_order_id='111')])
    rt = runtime(h, 'gateio')
    assert rt.reconcile_cycle(db) is True
    assert db.health == []


def test_this_venues_untracked_position_is_still_an_orphan():
    pos = {'symbol': 'BOME/USDT:USDT', 'info': {'positionAmt': '-11534'}}
    h = VenueHandler(positions=[pos], exchange_id='gateio')
    db = FakeDB()                                   # nothing in the book
    rt = runtime(h, 'gateio')
    assert rt.reconcile_cycle(db) is False
    assert db.health == [('SAFE', 'ORPHAN_POSITION')]


# ── 4. legacy rows belong to the platform exchange ──────────────────────────
def test_a_legacy_row_belongs_to_the_platform_venue():
    """Rows written before provenance existed were opened on the platform
    exchange. A Gate runtime must not adopt them; a Binance one must."""
    legacy = row(pair='BOME/USDT', stop_order_id='111')      # no `exchange`
    assert not hasattr(legacy, 'exchange')
    on_gate = runtime(VenueHandler(exchange_id='gateio'), 'gateio')
    on_gate_db = FakeDB(open_rows=[legacy])
    on_gate._account_orphans(on_gate_db)
    assert [t.pair for t in on_gate._foreign_rows] == ['BOME/USDT']

    pos = {'symbol': 'BOME/USDT:USDT', 'info': {'positionAmt': '-11534'}}
    on_binance = runtime(VenueHandler(positions=[pos]), 'binance')
    bins_db = FakeDB(open_rows=[row(pair='BOME/USDT', stop_order_id='111')])
    positions, orders = on_binance._account_orphans(bins_db)
    assert positions == [] and orders == [] and on_binance._foreign_rows == []


def test_venue_scoping_never_hides_a_symbol_it_owns():
    """A row of this venue and a row of another venue on the same pair: the
    account's own half is still checked, so a genuinely untracked position on
    THIS exchange is still caught."""
    pos = {'symbol': 'BOME/USDT:USDT', 'info': {'positionAmt': '-20000'}}
    h = VenueHandler(positions=[pos], exchange_id='gateio')
    db = FakeDB(open_rows=[row(pair='BOME/USDT', amount=11534.0, exchange='gateio'),
                           row(pair='BOME/USDT', amount=11534.0, exchange='binance')])
    rt = runtime(h, 'gateio')
    positions, _ = rt._account_orphans(db)
    assert [p['reason'] for p in positions] == ['size_exceeds_tracked(11534)'], positions
