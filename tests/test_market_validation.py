"""V7: venue-specific market validation."""
import logging

import pytest

from core.market_validation import (MarketValidation, TEMPORARY, UNSUPPORTED,
                                    classify)


def test_classification_splits_definitive_from_temporary():
    assert classify(RuntimeError('binance does not have market symbol CL/USDT')) == UNSUPPORTED
    assert classify(RuntimeError('MarketNotFound: BTC/XYZ')) == UNSUPPORTED
    assert classify(TimeoutError('timed out')) == TEMPORARY
    assert classify(RuntimeError('502 Bad Gateway')) == TEMPORARY
    assert classify(RuntimeError('rate limit exceeded')) == TEMPORARY


class Venue:
    def __init__(self, listed, exchange_id='binance'):
        self.exchange_id = exchange_id
        self.markets = {p: {} for p in listed}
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


def test_badsymbol_is_learned_temporary_error_is_retried(caplog):
    g = MarketValidation()

    class Raising(Venue):
        def __init__(self, exc):
            super().__init__([])
            self.exc = exc
            self.markets = {}

        def supports_symbol(self, symbol):
            raise AssertionError('not used when markets is empty')

    bad = Raising(RuntimeError('binance does not have market symbol CL/USDT'))
    with caplog.at_level(logging.INFO, logger='core.market_validation'):
        assert g.note_error(bad, 'CL/USDT', bad.exc) == UNSUPPORTED
        assert g.blocked(bad, 'CL/USDT') is True
        assert g.note_error(bad, 'CL/USDT', bad.exc) == UNSUPPORTED
    assert len([r for r in caplog.records if 'does not list' in r.getMessage()]) == 1

    flaky = Venue(['BTC/USDT'])
    assert g.note_error(flaky, 'BTC/USDT', TimeoutError('timeout')) == TEMPORARY
    assert g.blocked(flaky, 'BTC/USDT') is False
    assert g.stats['temporary'] == 1


def test_supports_symbol_is_authoritative_when_present():
    g = MarketValidation()

    class Adapter(Venue):
        def supports_symbol(self, symbol):
            return symbol == 'BTC/USDT'

    ex = Adapter(['BTC/USDT', 'CL/USDT'])       # markets list lies on purpose
    assert g.guard(ex, 'CL/USDT') is False
    assert g.guard(ex, 'BTC/USDT') is True
