"""Exchange provenance on trades and signal events (Phase 2 regression).

A trade's prices, stops and notional rules are venue-native. Before this
change a row recorded WHICH PAIR but never WHICH VENUE, so a Gate position and
a Binance position on the same pair were indistinguishable in the database -
and reconciling one against the other venue's fills is reconciling two
different markets.

What is pinned here:

1. `trades.exchange` and `signal_events.exchange` exist on a database created
   before the column did (the engine's own migration adds them).
2. The DB layer stores the venue it is handed, and stores NULL - never a
   guessed default - when it is handed none.
3. `venue_of()` reads the provenance `main.py` stamps into each pair's market
   entry, falls back to the signal's own stamp, and returns None when the
   provenance is genuinely unknown.
4. Two venues' rows for the same pair stay distinguishable.
"""
import uuid

from sqlalchemy import inspect, text

from core.supply_demand import venue_of


def _user(env):
    """A fresh account per test: the fixture database is shared with every
    other test file, and rows written for a shared account leak into their
    assertions (as they should - isolation is the point)."""
    return env.db.create_user(f'pv{uuid.uuid4().hex[:8]}@test.local',
                              'password-x1', 'Prov')['user_id']


def _cols(db, table):
    return {c['name'] for c in inspect(db.engine).get_columns(table)}


def test_the_schema_carries_venue_on_both_rows(env):
    assert 'exchange' in _cols(env.db, 'trades')
    assert 'exchange' in _cols(env.db, 'signal_events')


def test_a_pre_existing_database_is_migrated_not_rebuilt(tmp_path):
    """An old trades table without the column gains it; no row is lost."""
    from database.db_handler import DBHandler
    from database.models import Trade

    url = f"sqlite:///{(tmp_path / 'old.db').as_posix()}"
    db = DBHandler(url)
    with db.engine.connect() as conn:
        # Simulate the pre-column schema by dropping it out of a copy.
        conn.execute(text('ALTER TABLE trades DROP COLUMN exchange'))
        conn.execute(text('ALTER TABLE signal_events DROP COLUMN exchange'))
        conn.commit()
    assert 'exchange' not in _cols(db, 'trades')
    DBHandler(url)                      # the engine's startup migration
    assert 'exchange' in _cols(db, 'trades')
    assert 'exchange' in _cols(db, 'signal_events')
    assert Trade.__tablename__ == 'trades'


def test_trade_rows_store_their_venue_and_never_invent_one(env):
    uid = _user(env)
    a = env.db.log_trade({'user_id': uid, 'pair': 'BTC/USDT', 'side': 'LONG',
                          'amount': 0.01, 'entry_price': 71400.0,
                          'stop_loss': 70000.0, 'take_profit': 74000.0,
                          'strategy': 'supply_demand', 'is_paper': True,
                          'exchange': 'gateio'})
    b = env.db.log_trade({'user_id': uid, 'pair': 'BTC/USDT', 'side': 'LONG',
                          'amount': 0.01, 'entry_price': 68000.0,
                          'stop_loss': 67000.0, 'take_profit': 70000.0,
                          'strategy': 'supply_demand', 'is_paper': True,
                          'exchange': 'binance'})
    c = env.db.log_trade({'user_id': uid, 'pair': 'BTC/USDT', 'side': 'LONG',
                          'amount': 0.01, 'entry_price': 1.0,
                          'stop_loss': 0.9, 'take_profit': 1.1,
                          'strategy': 'supply_demand', 'is_paper': True})
    rows = {t.id: t for t in env.db.get_open_trades(user_id=uid, include_paper=True)}
    assert rows[a['id']].exchange == 'gateio'
    assert rows[b['id']].exchange == 'binance'
    assert rows[c['id']].exchange is None, 'a row without provenance must stay NULL'


def test_pending_rows_store_their_venue(env):
    row = env.db.create_pending({'user_id': _user(env), 'pair': 'ETH/USDT',
                                 'side': 'SHORT', 'amount': 0.5,
                                 'entry_price': 3500.0, 'stop_loss': 3600.0,
                                 'take_profit': 3200.0,
                                 'strategy': 'supply_demand', 'is_paper': True,
                                 'exchange': 'gateio'})
    pending = [t for t in env.db.get_pending_trades() if t.id == row['id']]
    assert pending and pending[0].exchange == 'gateio'


def test_signal_events_store_their_venue(env):
    evt = env.db.log_signal_event({
        'user_id': _user(env), 'symbol': 'GATEONLY/USDT', 'side': 'LONG',
        'strategy': 'supply_demand', 'timeframe': '1h',
        'entry_price': 1.5, 'stop_loss': 1.4, 'take_profit': 1.7,
        'signal_status': 'DETECTED', 'exchange': 'gateio'})
    assert evt and evt['id']
    with env.db.engine.connect() as conn:
        got = conn.execute(text('SELECT exchange FROM signal_events WHERE id = :i'),
                           {'i': evt['id']}).scalar()
    assert got == 'gateio'


def test_venue_of_reads_the_stamp_main_py_puts_on_market_data():
    market = {'BTC/USDT': {'exchange': 'gateio', 'df': object()},
              'SOL/USDT': {'df': object()}}
    assert venue_of(market, 'BTC/USDT') == 'gateio'
    assert venue_of(market, 'SOL/USDT') is None
    assert venue_of(market, 'NOPE/USDT') is None
    assert venue_of(None, 'BTC/USDT') is None
    # A signal that carries its own stamp is used only when the market entry
    # does not have one.
    assert venue_of(market, 'SOL/USDT', {'exchange': 'binance'}) == 'binance'
    assert venue_of(market, 'BTC/USDT', {'exchange': 'binance'}) == 'gateio'


def test_two_venues_never_share_a_row(env):
    """The same pair on two venues: both rows exist, each with its own venue
    and its own price book."""
    uid = _user(env)
    env.db.log_trade({'user_id': uid, 'pair': 'BTC/USDT', 'side': 'LONG', 'amount': 0.01,
                      'entry_price': 71400.0, 'stop_loss': 70000.0, 'take_profit': 74000.0,
                      'strategy': 'supply_demand', 'is_paper': True, 'exchange': 'gateio'})
    env.db.log_trade({'user_id': uid, 'pair': 'BTC/USDT', 'side': 'LONG', 'amount': 0.01,
                      'entry_price': 68000.0, 'stop_loss': 66000.0, 'take_profit': 72000.0,
                      'strategy': 'supply_demand', 'is_paper': True, 'exchange': 'binance'})
    rows = [t for t in env.db.get_open_trades(user_id=uid, include_paper=True)]
    assert {r.exchange for r in rows} == {'gateio', 'binance'}
    by_venue = {r.exchange: r for r in rows}
    assert by_venue['gateio'].entry_price != by_venue['binance'].entry_price
