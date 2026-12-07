"""Venue-specific market validation shared by every strategy (V7).

One rule: a symbol is tradable only if the account's OWN venue says it lists
it. Nothing here falls back to another exchange, and nothing treats a venue's
"no such market" answer as a temporary outage.

Two failure classes are kept apart:

* **unsupported** — the venue definitively does not list the symbol
  (`BadSymbol`, `MarketNotFound`, "does not have market symbol", ...). It is
  cached for the process lifetime, logged once at INFO, and never requested
  again.
* **temporary** — network, timeout, rate limit or an unknown exchange error.
  It is retried next cycle and logged as a warning, never cached as
  unsupported.

The guard is per (venue, symbol): Binance's listing says nothing about Gate's.
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

UNSUPPORTED = 'unsupported'
TEMPORARY = 'temporary'

_MARKERS = (
    'badsymbol', 'bad symbol', 'marketnotfound', 'market not found',
    'does not have market symbol', 'does not have a market',
    'symbol not found', 'unsupported symbol', 'invalid symbol',
    'market is not available', 'no such market',
)


def classify(exc) -> str:
    """'unsupported' for a definitive venue answer, else 'temporary'."""
    text = f'{type(exc).__name__}: {exc}'.lower()
    return UNSUPPORTED if any(m in text for m in _MARKERS) else TEMPORARY


def venue_of(exchange) -> str:
    return str(getattr(exchange, 'exchange_id', None)
               or getattr(exchange, 'id', None) or 'unknown')


class MarketValidation:
    def __init__(self):
        self._unsupported: set[tuple[str, str]] = set()
        self._logged: set[tuple[str, str]] = set()
        self.stats = {'checks': 0, 'unsupported': 0, 'temporary': 0,
                      'skipped_requests': 0}

    @staticmethod
    def _norm(symbol) -> str:
        return str(symbol or '').split(':')[0].upper()

    def blocked(self, exchange, symbol) -> bool:
        return (venue_of(exchange), self._norm(symbol)) in self._unsupported

    def mark_unsupported(self, exchange, symbol, reason: str = '') -> None:
        key = (venue_of(exchange), self._norm(symbol))
        self._unsupported.add(key)
        self.stats['unsupported'] = len(self._unsupported)
        if key not in self._logged:
            self._logged.add(key)
            logger.info('[%s] %s does not list this market%s - skipped '
                        '(no other venue is used)', key[1], key[0],
                        f' ({reason})' if reason else '')

    def supplies(self, exchange, symbol) -> bool:
        """Does the venue's own market list contain the symbol?

        `supports_symbol` (adapter) first, then a ccxt-style `markets` dict.
        Unknown venue information is permissive, but a later BadSymbol caches
        the pair as unsupported, so the permissive branch cannot loop.
        """
        fn = getattr(exchange, 'supports_symbol', None)
        if callable(fn):
            try:
                return bool(fn(symbol))
            except Exception:
                return False
        markets = getattr(exchange, 'markets', None)
        if isinstance(markets, dict) and markets:
            if symbol in markets:
                return True
            target = self._norm(symbol)
            return any(self._norm(k) == target for k in markets)
        return True

    def guard(self, exchange, symbol) -> bool:
        """True when a request may be made. Caches a definitive 'no'."""
        self.stats['checks'] += 1
        if self.blocked(exchange, symbol):
            self.stats['skipped_requests'] += 1
            return False
        if not self.supplies(exchange, symbol):
            self.mark_unsupported(exchange, symbol, 'not in venue market list')
            self.stats['skipped_requests'] += 1
            return False
        return True

    def note_error(self, exchange, symbol, exc) -> str:
        """Record a failed request; returns its class for the caller's log."""
        kind = classify(exc)
        if kind == UNSUPPORTED:
            self.mark_unsupported(exchange, symbol, type(exc).__name__)
        else:
            self.stats['temporary'] += 1
        return kind

    def snapshot(self) -> dict:
        return {'stats': dict(self.stats),
                'unsupported': sorted(f'{v}:{s}' for v, s in self._unsupported)}


_default = MarketValidation()


def default_guard() -> MarketValidation:
    return _default
