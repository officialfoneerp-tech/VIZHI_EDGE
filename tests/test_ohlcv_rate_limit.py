"""fetch_ohlcv: a 429 pauses market data instead of hammering the exchange
(Binance bans an IP for repeated 429s), and a network blip is tried once
more. On 2026-11-18 a restart burst drew 429s for ~85 pairs in two seconds,
and a one-off dropped connection cost POWR/USDT and EDEN/USDT a cycle."""
import logging

import ccxt
import pytest

from core import exchange_handler as eh
from core.exchange_handler import ExchangeHandler

HOUR_MS = 3_600_000


class _Client:
    markets = {'POWR/USDT:USDT': {}}

    def __init__(self, script, headers=None):
        self.script, self.calls, self.last_response_headers = list(script), 0, headers or {}

    def fetch_ohlcv(self, sym, tf, limit=None):
        self.calls += 1
        step = self.script.pop(0) if self.script else 'ok'
        if step != 'ok':
            raise step
        return [[0, 1, 2, 0.5, 1.5, 10], [HOUR_MS, 1.5, 2, 1, 1.8, 12]]

    def parse_timeframe(self, tf):
        return 3600

    def milliseconds(self):
        return 10 * HOUR_MS


def _handler(client):
    h = ExchangeHandler.__new__(ExchangeHandler)
    h.exchange, h.exchange_id, h.market_type = client, 'binance', 'futures'
    h._ohlcv_paused_until = 0.0
    return h


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(eh.time, 'sleep', lambda s: None)


def test_a_network_blip_is_tried_once_more():
    c = _Client([ccxt.NetworkError('binance GET https://fapi.binance.com/fapi/v1/klines')])
    df = _handler(c).fetch_ohlcv('POWR/USDT', '1h')
    assert c.calls == 2 and df is not None and len(df) == 2


def test_two_timeouts_in_a_row_count_as_a_failure(caplog):
    c = _Client([ccxt.RequestTimeout('t1'), ccxt.RequestTimeout('t2')])
    with caplog.at_level(logging.ERROR):
        assert _handler(c).fetch_ohlcv('EDEN/USDT', '1h') is None
    assert c.calls == 2
    assert 'Error fetching OHLCV for EDEN/USDT: RequestTimeout: t2' in caplog.text


def test_a_429_pauses_market_data_and_warns_once(caplog, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(eh.time, 'time', lambda: now[0])
    c = _Client([ccxt.RateLimitExceeded('binance 429 Too Many Requests {"code":-1003}')],
                headers={'Retry-After': '30'})
    h = _handler(c)
    with caplog.at_level(logging.WARNING):
        assert h.fetch_ohlcv('POWR/USDT', '1h') is None
        for _ in range(50):                       # the rest of the burst: nothing sent
            assert h.fetch_ohlcv('POWR/USDT', '1h') is None
    assert c.calls == 1                           # a 429 is never retried
    assert caplog.text.count('rate limit reached - market data paused for 30s') == 1
    assert 'Error fetching OHLCV' not in caplog.text
    now[0] += 31                                  # Retry-After has passed
    assert h.fetch_ohlcv('POWR/USDT', '1h') is not None and c.calls == 2


def test_a_418_ban_pauses_too_and_retry_after_is_bounded(monkeypatch):
    monkeypatch.setattr(eh.time, 'time', lambda: 0.0)
    h = _handler(_Client([ccxt.DDoSProtection('binance 418')], headers={'retry-after': '86400'}))
    assert h.fetch_ohlcv('POWR/USDT', '1h') is None
    assert h._ohlcv_paused_until == 300           # capped
    h = _handler(_Client([ccxt.RateLimitExceeded('x')]))
    h.fetch_ohlcv('POWR/USDT', '1h')
    assert h._ohlcv_paused_until == ExchangeHandler.RATE_LIMIT_PAUSE_S   # no header: default


def test_the_cache_serves_the_frame_of_this_bar_while_paused(monkeypatch):
    """A pause costs nothing for a pair already fetched inside the current bar."""
    import threading
    now = [7200.0 + 60]
    monkeypatch.setattr(eh.time, 'time', lambda: now[0])
    c = _Client(['ok', ccxt.RateLimitExceeded('429')])
    h = _handler(c)
    h._ohlcv_cache, h._ohlcv_lock = {}, threading.Lock()
    first = h.fetch_ohlcv_cached('POWR/USDT', '1h', max_age_s=55)
    now[0] += 60
    assert h.fetch_ohlcv_cached('POWR/USDT', '1h', max_age_s=55) is first
    assert h._ohlcv_paused_until > now[0]


def test_other_errors_are_not_retried(caplog):
    c = _Client([ccxt.BadSymbol('binance does not have market symbol POWR/USDT')])
    with caplog.at_level(logging.INFO):
        assert _handler(c).fetch_ohlcv('POWR/USDT', '1h') is None
    assert c.calls == 1
    # An unsupported symbol is a capability fact the guard learns, not an
    # engine ERROR that reddens every deployment acceptance window.
    assert 'venue does not list this market' in caplog.text
