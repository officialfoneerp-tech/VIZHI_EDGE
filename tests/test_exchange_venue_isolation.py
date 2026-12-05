"""Exchange-native isolation for PAPER accounts (Phase 2 regression).

Three synthetic venues, deliberately different:

  Binance : BTC/USDT (68,000) and BNB/USDT (only Binance lists it)
  Gate.io : BTC/USDT (71,400 — a different book) and GATEONLY/USDT
  Platform config: binance

What is pinned here:

1. A credentialless paper account that SELECTED Gate.io gets a Gate runtime
   (`venue == 'gateio'`), a public-data-only Gate client, and Gate's prices —
   not the platform's. Before this fix the selection was dropped and the
   account silently traded Binance candles.
2. A credentialless paper account that selected nothing keeps the platform
   venue (no behaviour change for existing accounts).
3. An account with an ACTIVE Gate connection but no key material (a paper
   account that connected then moved to paper) still gets Gate.
4. A GATE-ONLY symbol survives the universe and a BINANCE-ONLY symbol does
   not appear on Gate; the two venues' prices for the same symbol stay
   different (never one venue's candle handed to the other).
5. Switching venue under an open position is HELD: entries are blocked and
   the old venue keeps managing, instead of the book being handed to an
   engine reading another market.
"""
import types

import pandas as pd
import pytest

from core import exchange_factory
from core.user_runtime import RuntimeRegistry


PRICES = {'binance': {'BTC/USDT': 68000.0, 'BNB/USDT': 620.0},
          'gateio': {'BTC/USDT': 71400.0, 'GATEONLY/USDT': 1.5}}
LISTING = {'binance': {'BTC/USDT', 'BNB/USDT'},
           'gateio': {'BTC/USDT', 'GATEONLY/USDT'}}


class FakeVenueHandler:
    """The minimum an adapter has to be for UserRuntime and the engine: a
    venue id, public market data from ITS OWN book, and the two no-op calls
    the runtime makes while starting up."""

    def __init__(self, config, api_key=None, api_secret=None, user_id=None,
                 allow_env_fallback=True, client_class=None):
        self.exchange_id = config.get('exchange', 'binance')
        self.config = config
        self.public_only = not (api_key and api_secret)
        self.api_key, self.api_secret = api_key, api_secret
        self.closed = False

    # runtime start-up
    def ensure_one_way_position_mode(self):
        return None

    def supports_symbol(self, pair):
        return pair in LISTING[self.exchange_id]

    def fetch_ohlcv(self, pair, timeframe='1h', limit=100):
        price = PRICES[self.exchange_id][pair]
        idx = pd.date_range('2026-01-01', periods=5, freq='h', tz='UTC')
        return pd.DataFrame({
            'timestamp': idx,
            # A distinct series per venue: a mixed-up feed is visible, not
            # merely a rounding difference.
            'open': [price + i for i in range(5)],
            'high': [price + i + 1 for i in range(5)],
            'low': [price + i - 1 for i in range(5)],
            'close': [price + i + 0.5 for i in range(5)],
            'volume': [1000 + i for i in range(5)]})

    def close(self):
        self.closed = True


@pytest.fixture
def venues(env, monkeypatch):
    """Patch the adapters the runtime builds, so no network or ccxt is used."""
    def handler_for_binance(*a, **kw):
        return FakeVenueHandler(*a, **kw)
    monkeypatch.setattr('core.user_runtime.ExchangeHandler', handler_for_binance)
    monkeypatch.setitem(__import__('sys').modules, 'core.gateio_handler',
                        types.SimpleNamespace(GateioHandler=FakeVenueHandler))
    env.db.set_meta('platform_exchange_for_test', 'binance')
    return env


def _paper_user(env, email):
    uid = env.db.create_user(email, 'password-x1', 'Paper')['user_id']
    env.db.grant_subscription(uid, 'monthly', 30, 0.0, 'test')
    assert env.db.update_user_settings(uid, paper_mode=True, strategy_mode='supply_demand',
                                      bot_enabled=True)
    return uid


def _registry(config=None):
    return RuntimeRegistry(config or {'exchange': 'binance', 'risk': {}})


def _one(reg, env, uid):
    """This account's runtime (the fixture DB keeps the other test accounts)."""
    reg.sync(env.db)
    rt = reg._runtimes.get(uid)
    assert rt is not None, f'no runtime for user {uid}'
    return rt


def test_credentialless_paper_account_honours_its_selected_venue(venues, monkeypatch):
    env = venues
    uid = _paper_user(env, 'gatepick@test.local')
    env.db.set_meta(f'exsel:{uid}', 'gateio')

    rt = _one(_registry(), env, uid)

    assert rt.paper and rt.credentialless
    assert rt.venue == 'gateio', 'a paper account that chose Gate.io must trade Gate data'
    assert rt.exchange.public_only, 'no credentials may ever be borrowed for it'
    # The venue's OWN book, not the platform's: BTC is 71,400 here.
    assert rt.exchange.fetch_ohlcv('BTC/USDT').iloc[0]['open'] == PRICES['gateio']['BTC/USDT']


def test_paper_account_without_a_selection_keeps_the_platform_venue(venues):
    env = venues
    uid = _paper_user(env, 'noselect@test.local')
    rt = _one(_registry(), env, uid)
    assert rt.venue == 'binance'


def test_active_connection_venue_wins_over_a_stale_selection(venues):
    """The connection is the authoritative answer; a selection left over from
    before connecting must not override it."""
    env = venues
    uid = _paper_user(env, 'connected@test.local')
    env.db.set_meta(f'exsel:{uid}', 'binance')
    env.db.set_meta(f'excred:{uid}', '{"x": "gateio", "fp": "abc"}')
    rt = _one(_registry(), env, uid)
    assert rt.venue == 'gateio'


def test_universes_are_venue_native_and_prices_are_never_mixed(venues):
    env = venues
    uid = _paper_user(env, 'universe@test.local')
    env.db.set_meta(f'exsel:{uid}', 'gateio')
    rt = _one(_registry(), env, uid)
    gate = rt.exchange
    assert gate.supports_symbol('GATEONLY/USDT')
    assert not gate.supports_symbol('BNB/USDT'), 'Binance-only symbol leaked onto Gate'
    assert gate.fetch_ohlcv('BTC/USDT')['close'].iloc[0] == 71400.5
    # The platform's own handler keeps its own book.
    platform = FakeVenueHandler({'exchange': 'binance'}, api_key='k', api_secret='s')
    assert platform.fetch_ohlcv('BTC/USDT')['close'].iloc[0] == 68000.5


def test_venue_switch_under_an_open_position_is_held(venues):
    env = venues
    uid = _paper_user(env, 'switch@test.local')
    reg = _registry()
    rt = _one(reg, env, uid)
    assert rt.venue == 'binance'
    first = rt

    # An open paper row exists: the switch must not rebuild the runtime.
    env.db.log_trade({'user_id': uid, 'pair': 'BTC/USDT', 'side': 'LONG', 'amount': 0.01,
                      'entry_price': 68000.0, 'stop_loss': 67000.0, 'take_profit': 70000.0,
                      'strategy': 'supply_demand', 'is_paper': True})
    env.db.set_meta(f'exsel:{uid}', 'gateio')

    rt2 = _one(reg, env, uid)
    assert rt2 is first, 'the old venue must keep managing its open book'
    assert rt2.venue == 'binance'
    assert rt2.can_enter is False, 'a held venue switch must block new entries'


def test_a_flat_book_lets_the_venue_switch_through(venues):
    env = venues
    uid = _paper_user(env, 'flat@test.local')
    reg = _registry()
    assert _one(reg, env, uid).venue == 'binance'
    env.db.set_meta(f'exsel:{uid}', 'gateio')
    rt = _one(reg, env, uid)
    assert rt.venue == 'gateio', 'with nothing open the switch is applied'


def test_paper_venue_without_an_adapter_falls_back_loudly(venues, caplog):
    env = venues
    uid = _paper_user(env, 'mexc@test.local')
    env.db.set_meta(f'exsel:{uid}', 'mexc')
    import logging
    with caplog.at_level(logging.WARNING):
        rt = _one(_registry(), env, uid)
    assert rt.venue == 'binance'
    assert any('mexc' in r.message and 'falling back' in r.message for r in caplog.records), \
        'a fallback must be stated in the log, never silent'
