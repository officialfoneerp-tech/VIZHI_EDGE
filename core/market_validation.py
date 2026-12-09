"""Venue-specific market validation shared by every strategy (V8).

One rule: a symbol is tradable only if the account's OWN venue says it lists
it, on the market TYPE the account trades and on THAT account. Nothing here
falls back to another exchange.

Failure classes are kept apart:

* **unsupported** — the venue definitively does not list the symbol
  (`BadSymbol`, `MarketNotFound`, "does not have market symbol", ...), or its
  own market list answers "no". Cached for the process lifetime, logged once,
  never requested again.
* **temporary** — network, timeout, rate limit or an unknown exchange error.
  Retried next cycle and logged as a warning; NEVER cached as unsupported.
* **indeterminate** — the venue's support query itself failed (for example a
  markets() call that timed out). Treated as temporary: the request may go
  ahead and the answer is learned from it. A failed lookup must not blacklist
  a symbol.

The key is (venue, account, instrument type, symbol): Binance spot and Binance
USD-M may list the same name differently, and one customer's account state
never speaks for another's.
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

UNSUPPORTED = 'unsupported'
TEMPORARY = 'temporary'
INDETERMINATE = 'indeterminate'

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


def account_of(exchange) -> str:
    """Which account this answer belongs to; never shared across customers."""
    for attr in ('user_id', 'venue_account', 'account_id'):
        value = getattr(exchange, attr, None)
        if value not in (None, ''):
            return str(value)
    return ''


def instrument_of(exchange, symbol=None) -> str:
    """spot / swap / future / option, from the venue's own metadata."""
    try:
        opts = getattr(exchange, 'options', None) or {}
        kind = opts.get('defaultType') or opts.get('type')
        if kind:
            return str(kind).lower()
    except Exception:
        pass
    if symbol:
        try:
            markets = getattr(exchange, 'markets', None) or {}
            info = markets.get(symbol) or {}
            if info.get('type'):
                return str(info['type']).lower()
            if info.get('swap'):
                return 'swap'
            if info.get('spot'):
                return 'spot'
        except Exception:
            pass
    return 'unknown'


class MarketValidation:
    def __init__(self):
        self._unsupported: set[tuple[str, str, str, str]] = set()
        self._logged: set[tuple[str, str, str, str]] = set()
        self.stats = {'checks': 0, 'unsupported': 0, 'temporary': 0,
                      'indeterminate': 0, 'skipped_requests': 0}

    @staticmethod
    def _norm(symbol) -> str:
        return str(symbol or '').split(':')[0].upper()

    def _key(self, exchange, symbol):
        return (venue_of(exchange), account_of(exchange),
                instrument_of(exchange, symbol), self._norm(symbol))

    def blocked(self, exchange, symbol) -> bool:
        return self._key(exchange, symbol) in self._unsupported

    def mark_unsupported(self, exchange, symbol, reason: str = '') -> None:
        key = self._key(exchange, symbol)
        self._unsupported.add(key)
        self.stats['unsupported'] = len(self._unsupported)
        if key not in self._logged:
            self._logged.add(key)
            logger.info('[%s] %s does not list this market on %s/%s%s - '
                        'skipped (no other venue is used)',
                        key[3], key[0], key[2], key[1] or 'default',
                        f' ({reason})' if reason else '')

    def supplies(self, exchange, symbol):
        """True/False when the venue's list can be read, None when it cannot.

        `supports_symbol` (adapter) first, then a ccxt-style `markets` dict.
        A lookup that RAISES is indeterminate, not a "no": a timed-out market
        list must never blacklist a symbol.
        """
        fn = getattr(exchange, 'supports_symbol', None)
        if callable(fn):
            try:
                return bool(fn(symbol))
            except Exception:
                self.stats['indeterminate'] += 1
                return None
        markets = getattr(exchange, 'markets', None)
        if isinstance(markets, dict) and markets:
            if symbol in markets:
                return True
            target = self._norm(symbol)
            return any(self._norm(k) == target for k in markets)
        return None

    def guard(self, exchange, symbol) -> bool:
        """True when a request may be made. Caches only a definitive 'no'."""
        self.stats['checks'] += 1
        if self.blocked(exchange, symbol):
            self.stats['skipped_requests'] += 1
            return False
        support = self.supplies(exchange, symbol)
        if support is False:
            self.mark_unsupported(exchange, symbol, 'not in venue market list')
            self.stats['skipped_requests'] += 1
            return False
        return True

    def note_error(self, exchange, symbol, exc) -> str:
        """Record a failed request; returns its class for the caller's log."""
        kind = classify(exc)
        if kind == UNSUPPORTED:
            # Do not echo the exchange exception class here: `BadSymbol` in the
            # log tail made every runtime acceptance look like an error even
            # though the symbol was learned and skipped.
            self.mark_unsupported(exchange, symbol, 'venue rejected symbol')
        elif kind == TEMPORARY:
            self.stats['temporary'] += 1
        return kind

    def snapshot(self) -> dict:
        return {'stats': dict(self.stats),
                'unsupported': ['|'.join(k) for k in sorted(self._unsupported)]}


_default: MarketValidation | None = None


def default_guard() -> MarketValidation:
    global _default
    if _default is None:
        _default = MarketValidation()
    return _default
