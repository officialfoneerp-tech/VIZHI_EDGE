"""Gate-native pair universe (2026-10-28) — offline tests.

The 2026-10-28 change makes main.py build a per-venue PairManager for a
non-platform exchange, so a Gate user is ranked by GATE's own 24h volume
instead of the Binance-ranked 500 intersected with what Gate lists. The
Piece under test here is the PairManager itself, driven exactly the way
main.py drives it (a venue handler whose ccxt client returns that venue's
markets and tickers), plus the rank/cap/filter behaviour the engine relies
on. main.py's branch (native first, platform-intersection fallback when the
native universe comes back empty, `pair_filter.gate_native: false` reverts)
is a 15-line guard around this — regression-checked by the full suite and
verified live by the engine log after deploy.

Run: venv/bin/python -m pytest tests/test_gate_native_universe.py -q
"""
import unittest

from core.pair_manager import PairManager


class FakeGateClient:
    """A ccxt-shaped client returning Gate-style markets and tickers."""

    def __init__(self):
        self.markets = {
            'BTC/USDT:USDT': {'swap': True, 'linear': True, 'quote': 'USDT', 'active': True},
            'ETH/USDT:USDT': {'swap': True, 'linear': True, 'quote': 'USDT', 'active': True},
            'SMALL/USDT:USDT': {'swap': True, 'linear': True, 'quote': 'USDT', 'active': True},
            'DEAD/USDT:USDT': {'swap': True, 'linear': True, 'quote': 'USDT', 'active': False},
            'GOLD/USDT:USDT': {'swap': True, 'linear': True, 'quote': 'USDT', 'active': True,
                               'info': {'underlyingType': 'COMMODITY'}},
            'AAPL/USDT:USDT': {'swap': True, 'linear': True, 'quote': 'USDT', 'active': True,
                               'info': {'underlyingType': 'EQUITY'}},
            # Gate-style classes: no underlyingType, class in contract_type.
            'OIL/USDT:USDT': {'swap': True, 'linear': True, 'quote': 'USDT', 'active': True,
                              'info': {'contract_type': 'commodities'}},
            'HOTSTOCK/USDT:USDT': {'swap': True, 'linear': True, 'quote': 'USDT', 'active': True,
                                   'info': {'contract_type': 'stocks'}},
            'SPOTONLY/USDT': {'swap': False, 'linear': True, 'quote': 'USDT', 'active': True},
        }
        self.tickers = {
            'BTC/USDT:USDT': {'quoteVolume': 900_000_000, 'last': 68000, 'percentage': 1.2},
            'ETH/USDT:USDT': {'quoteVolume': 400_000_000, 'last': 3500, 'percentage': -0.4},
            # Gate ranks it high even though Binance barely lists it: the
            # whole point of the native universe.
            'SMALL/USDT:USDT': {'quoteVolume': 250_000_000, 'last': 0.42, 'percentage': 5.0},
            'DEAD/USDT:USDT': {'quoteVolume': 50_000_000, 'last': 1.0, 'percentage': 0.0},
            'GOLD/USDT:USDT': {'quoteVolume': 80_000_000, 'last': 2400, 'percentage': 0.1},
            'AAPL/USDT:USDT': {'quoteVolume': 3_000_000, 'last': 356, 'percentage': 0.5},
            'OIL/USDT:USDT': {'quoteVolume': 11_000_000, 'last': 84, 'percentage': -0.3},
            # Bigger 24h volume than BTC: only the class keeps it out.
            'HOTSTOCK/USDT:USDT': {'quoteVolume': 2_000_000_000, 'last': 50, 'percentage': 8.0},
            'SPOTONLY/USDT': {'quoteVolume': 10_000_000, 'last': 1.0, 'percentage': 0.0},
        }
        self.ticker_calls = 0

    def load_markets(self):
        return self.markets

    def fetch_tickers(self, symbols=None):
        self.ticker_calls += 1
        if symbols is None:
            return dict(self.tickers)
        return {k: v for k, v in self.tickers.items() if k in set(symbols)}


class FakeGateHandler:
    """Handler-shaped wrapper: PairManager touches .exchange only."""

    def __init__(self):
        self.exchange = FakeGateClient()


class TestGateNativeUniverse(unittest.TestCase):

    def _mgr(self, cfg=None):
        return PairManager(FakeGateHandler(), cfg or {})

    def test_ranks_by_own_venue_volume(self):
        m = self._mgr({'max_pairs': 50})
        pairs = m.get_tradeable_pairs()
        symbols = [p['symbol'] for p in pairs]
        self.assertEqual(symbols, ['BTC/USDT', 'ETH/USDT', 'SMALL/USDT'],
                         'ranked by THIS venue volume, capped, filtered')
        self.assertNotIn('SPOTONLY', symbols)
        self.assertNotIn('GOLD', symbols)
        self.assertNotIn('DEAD', symbols)

    def test_cap_keeps_best(self):
        # The cap is applied to the venue's own ranked window, exactly as it
        # was before classes were read; a non-crypto slot is then left out.
        m = self._mgr({'max_pairs': 2})
        symbols = [p['symbol'] for p in m.get_tradeable_pairs()]
        self.assertEqual(symbols, ['BTC/USDT'],
                         'the 2-pair window is HOTSTOCK + BTC; the stock is left out')
        m = self._mgr({'max_pairs': 3})
        symbols = [p['symbol'] for p in m.get_tradeable_pairs()]
        self.assertEqual(symbols, ['BTC/USDT', 'ETH/USDT'],
                         'the next crypto in the venue ranked window')

    def test_caches_within_refresh_window(self):
        m = self._mgr({'max_pairs': 50})
        m.get_tradeable_pairs()
        m.get_tradeable_pairs()
        self.assertEqual(m.handler.exchange.ticker_calls, 1,
                         'one refresh serves the whole refresh window')

    def test_failed_refresh_keeps_previous_universe(self):
        m = self._mgr({'max_pairs': 50})
        m.get_tradeable_pairs()
        m.handler.exchange.load_markets = None  # next refresh will raise
        m._last_refresh = 0                       # force the refresh attempt
        pairs = m.get_tradeable_pairs()
        self.assertEqual([p['symbol'] for p in pairs],
                         ['BTC/USDT', 'ETH/USDT', 'SMALL/USDT'],
                         'a failed refresh keeps the previous universe (fail-safe)')

    def test_exclude_respected(self):
        m = self._mgr({'max_pairs': 50, 'exclude': ['BTC/USDT']})
        symbols = [p['symbol'] for p in m.get_tradeable_pairs()]
        self.assertNotIn('BTC/USDT', symbols)

    # --- always-kept instruments (gold / oil, later stocks) -------------

    def test_include_promotes_tradfi_commodity(self):
        m = self._mgr({'max_pairs': 50, 'include': ['GOLD/USDT']})
        by = {p['symbol']: p for p in m.get_tradeable_pairs()}
        self.assertIn('GOLD/USDT', by, 'a named commodity is never rejected as TradFi')
        self.assertEqual(by['GOLD/USDT']['asset_class'], 'commodity')
        self.assertTrue(by['GOLD/USDT']['included'])

    def test_include_survives_the_cap(self):
        m = self._mgr({'max_pairs': 1, 'include': ['GOLD/USDT']})
        symbols = [p['symbol'] for p in m.get_tradeable_pairs()]
        self.assertEqual(symbols, ['GOLD/USDT'],
                         'named instruments are kept before the volume cap')

    def test_include_still_obeys_exclude(self):
        m = self._mgr({'max_pairs': 50, 'include': ['GOLD/USDT'],
                       'exclude': ['GOLD/USDT']})
        self.assertNotIn('GOLD/USDT',
                         [p['symbol'] for p in m.get_tradeable_pairs()])

    def test_include_can_add_a_stock(self):
        m = self._mgr({'max_pairs': 50, 'include': ['AAPL/USDT:USDT']})
        by = {p['symbol']: p for p in m.get_tradeable_pairs()}
        self.assertIn('AAPL/USDT', by, 'the :USDT form in config is understood')
        self.assertEqual(by['AAPL/USDT']['asset_class'], 'stock')

    def test_unnamed_tradfi_stays_out(self):
        m = self._mgr({'max_pairs': 50, 'include': ['GOLD/USDT']})
        symbols = [p['symbol'] for p in m.get_tradeable_pairs()]
        self.assertNotIn('AAPL/USDT', symbols,
                         'only the named instrument is let in, not its whole class')

    def test_gate_contract_type_is_read(self):
        m = self._mgr({'max_pairs': 50, 'include': ['OIL/USDT']})
        by = {p['symbol']: p for p in m.get_tradeable_pairs()}
        self.assertIn('OIL/USDT', by)
        self.assertEqual(by['OIL/USDT']['asset_class'], 'commodity',
                         'Gate contract_type=commodities is a commodity')

    def test_gate_stock_kept_out_even_with_huge_volume(self):
        m = self._mgr({'max_pairs': 50, 'min_volume_24h': 0})
        symbols = [p['symbol'] for p in m.get_tradeable_pairs()]
        self.assertNotIn('HOTSTOCK/USDT', symbols,
                         'a stock is not crypto just because its volume is high')
        self.assertIn('BTC/USDT', symbols)


if __name__ == '__main__':
    unittest.main()
