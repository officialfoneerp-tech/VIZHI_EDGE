"""V8: venue/account/instrument market validation; no false blacklisting."""
import logging

import pytest

from core.market_validation import (INDETERMINATE, MarketValidation, TEMPORARY,
                                    UNSUPPORTED, classify)


def test_classification_splits_definitive_from_temporary():
    assert classify(RuntimeError('binance does not have market symbol CL/USDT')) == UNSUPPORTED
    assert classify(RuntimeError('MarketNotFound: BTC/XYZ')) == UNSUPPORTED
    assert classify(TimeoutError('timed out')) == TEMPORARY
    assert classify(RuntimeError('502 Bad Gateway')) == TEMPORARY
    assert classify(RuntimeError('rate limit exceeded')) == TEMPORARY


class Venue:
    def __init__(self, listed, exchange_id='binance', user_id=None,
                 default_type='future'):
        self.exchange_id = exchange_id
        self.user_id = user_id
        self.options = {'defaultType': default_type}
        self.markets = {p: {'type': default_type} for p in listed}
        self.calls = 0

    def fetch_ohlcv(self, pair, *a, **k):
        self.calls += 1
        return [[1, 1, 1, 1, 1, 0]]


def test_unsupported_is_skipped_without_a_request():
    g = MarketValidation()
    ex = Venue(['BTC/USDT'])
    assert g.guard(ex, 'CL/USDT') is False
    assert g.guard(ex, 'CL/USDT') is False
    assert ex.calls == 0
    assert g.stats['unsupported'] == 1
    assert g.stats['skipped_requests'] == 2


def test_venue_isolation_binance_answer_does_not_block_gate():
    g = MarketValidation()
    binance = Venue(['BTC/USDT'], 'binance')
    gate = Venue(['CL/USDT'], 'gateio')
    assert g.guard(binance, 'CL/USDT') is False
    assert g.guard(gate, 'CL/USDT') is True
    assert g.blocked(binance, 'CL/USDT') is True
    assert g.blocked(gate, 'CL/USDT') is False


def test_account_and_instrument_isolation():
    g = MarketValidation()
    a = Venue(['BTC/USDT'], user_id='acct-a', default_type='spot')
    b = Venue(['CL/USDT'], user_id='acct-b', default_type='spot')
    perp = Venue(['BTC/USDT'], user_id='acct-a', default_type='future')
    assert g.guard(a, 'CL/USDT') is False
    assert g.blocked(a, 'CL/USDT') is True
    assert g.guard(b, 'CL/USDT') is True          # another account is untouched
    assert g.guard(perp, 'CL/USDT') is False
    assert g.blocked(a, 'CL/USDT') is True
    assert g.blocked(b, 'CL/USDT') is False


def test_indeterminate_lookup_does_not_blacklist():
    g = MarketValidation()

    class Broken(Venue):
        def supports_symbol(self, symbol):
            raise TimeoutError('markets() timed out')

    ex = Broken([])
    assert g.supplies(ex, 'BTC/USDT') is None
    assert g.stats['indeterminate'] == 1
    assert g.guard(ex, 'BTC/USDT') is True        # may try, will learn from reply
    assert g.blocked(ex, 'BTC/USDT') is False


def test_temporary_failure_is_never_cached_and_success_after_timeout():
    g = MarketValidation()
    ex = Venue(['BTC/USDT'])
    assert g.note_error(ex, 'BTC/USDT', TimeoutError('timeout')) == TEMPORARY
    assert g.blocked(ex, 'BTC/USDT') is False
    assert g.guard(ex, 'BTC/USDT') is True
    assert g.stats['temporary'] == 1


def test_badsymbol_is_learned_once_and_logged_once(caplog):
    g = MarketValidation()

    class Raising(Venue):
        def __init__(self):
            super().__init__([])
            self.markets = {}

        def supports_symbol(self, symbol):
            raise AssertionError('unused')

    ex = Raising()
    with caplog.at_level(logging.INFO, logger='core.market_validation'):
        assert g.note_error(ex, 'CL/USDT',
                            RuntimeError('binance does not have market symbol CL/USDT')) == UNSUPPORTED
        assert g.note_error(ex, 'CL/USDT',
                            RuntimeError('binance does not have market symbol CL/USDT')) == UNSUPPORTED
    assert g.blocked(ex, 'CL/USDT') is True
    assert len([r for r in caplog.records if 'does not list' in r.getMessage()]) == 1


def test_supports_symbol_is_authoritative_when_present():
    g = MarketValidation()

    class Adapter(Venue):
        def supports_symbol(self, symbol):
            return symbol == 'BTC/USDT'

    ex = Adapter(['BTC/USDT', 'CL/USDT'])
    assert g.guard(ex, 'CL/USDT') is False
    assert g.guard(ex, 'BTC/USDT') is True
