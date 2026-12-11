"""Authoritative, keyless funding-settlement evidence per venue (V14).

The schedule of funding settlements must come from the venue that charges
them. This module talks to exactly one venue per instance and never to
another: there is no cross-venue fallback anywhere in the funding path.

Two independent providers exist:

* `binance-usdm` -> ``https://fapi.binance.com/fapi/v1/fundingRate``
* `gate-usdt`    -> ``https://api.gateio.ws/api/v4/futures/usdt/funding_rate``

Both endpoints are public and keyless. A response is evidence only when it
parses, carries finite numbers and is not internally contradictory; anything
else raises `FundingEvidenceError`, which callers must report as *unresolved*
and never as "no funding happened".

The module is deliberately dependency-free (stdlib only) so the funding path
cannot change behaviour when ``ccxt`` does, and it exposes injectable
transport/clock/sleep hooks so tests never touch the network.
"""
from __future__ import annotations

import json
import math
import random
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

BINANCE_USDM = 'binance-usdm'
GATE_USDT = 'gate-usdt'
VENUES = (BINANCE_USDM, GATE_USDT)

MAX_PAGE = 1000          # both venues cap a page at 1000 rows
MAX_PAGES = 32           # bounded backfill: 32 pages * 1000 rows
MIN_REQUEST_GAP_S = 0.20  # polite: <= 5 requests/s per venue
DEFAULT_TIMEOUT_S = 8
DEFAULT_CALL_BUDGET_S = 10  # one settlements() call, including retries/pages


class FundingEvidenceError(RuntimeError):
    """The venue could not be asked, or answered with unusable evidence."""


class Settlement:
    """One venue settlement: time, rate, and the venue's own mark if given."""

    __slots__ = ('ms', 'rate', 'mark', 'event_id', 'venue')

    def __init__(self, ms, rate, mark=None, event_id=None, venue=None):
        self.ms = int(ms)
        self.rate = float(rate)
        self.mark = None if mark is None else float(mark)
        self.event_id = event_id
        self.venue = venue

    def __repr__(self):  # pragma: no cover - debugging aid
        return (f'Settlement({self.ms}, {self.rate!r}, mark={self.mark!r}, '
                f'venue={self.venue!r})')

    def as_dict(self):
        return {'ms': self.ms, 'rate': self.rate, 'mark': self.mark,
                'event_id': self.event_id, 'venue': self.venue}

    def __eq__(self, other):
        return (isinstance(other, Settlement) and self.ms == other.ms
                and self.rate == other.rate and self.mark == other.mark)

    def __hash__(self):
        return hash((self.ms, self.rate))


def _finite(value, what):
    try:
        f = float(value)
    except (TypeError, ValueError):
        raise FundingEvidenceError(f'{what} is not numeric: {value!r}')
    if not math.isfinite(f):
        raise FundingEvidenceError(f'{what} is not finite: {value!r}')
    return f


class _RateLimiter:
    """Per-venue minimum spacing between requests, plus bounded retry."""

    def __init__(self, min_gap_s=MIN_REQUEST_GAP_S, sleep=time.sleep,
                 clock=time.monotonic):
        self.min_gap_s = float(min_gap_s)
        self._sleep = sleep
        self._clock = clock
        self._last = 0.0
        self._lock = threading.Lock()

    def wait(self):
        with self._lock:
            now = self._clock()
            delay = self._last + self.min_gap_s - now
            if delay > 0:
                self._sleep(delay)
                now = self._clock()
            self._last = now


class FundingProvider:
    """Base provider: one venue, no fallback, fail-closed on any error."""

    venue = 'base'
    endpoint = ''

    def __init__(self, transport=None, sleep=time.sleep, clock=time.monotonic,
                 timeout=DEFAULT_TIMEOUT_S, retries=3, min_gap_s=MIN_REQUEST_GAP_S,
                 max_pages=MAX_PAGES, call_budget_s=DEFAULT_CALL_BUDGET_S):
        self._transport = transport or self._http_get
        self._sleep = sleep
        self._clock = clock
        self.timeout = timeout
        self.retries = max(1, int(retries))
        self.call_budget_s = (None if call_budget_s is None
                              else max(0.1, float(call_budget_s)))
        self.limiter = _RateLimiter(min_gap_s, sleep=sleep, clock=clock)
        self.max_pages = max_pages

    # -- transport -------------------------------------------------------
    def _http_get(self, url, params):
        query = urllib.parse.urlencode(params)
        full = f'{url}?{query}' if query else url
        req = urllib.request.Request(full, headers={
            'User-Agent': 'vizhi-edge/funding-evidence (+keyless)',
            'Accept': 'application/json'})
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            body = resp.read()
        return json.loads(body.decode('utf-8'))

    def fetch(self, url, params, deadline=None):
        """One rate-limited, retried GET. Retries only transient failures."""
        last = None
        for attempt in range(self.retries):
            if deadline is not None and time.monotonic() >= deadline:
                raise FundingEvidenceError(
                    f'{self.venue} evidence call exceeded its time budget')
            try:
                self.limiter.wait()
                return self._transport(url, params)
            except urllib.error.HTTPError as exc:      # pragma: no cover - net
                last = exc
                if exc.code in (418, 451):
                    raise FundingEvidenceError(
                        f'{self.venue} refused the request (HTTP {exc.code})')
                if exc.code == 429:
                    retry_after = 0.0
                    try:
                        retry_after = float(exc.headers.get('Retry-After') or 0)
                    except (TypeError, ValueError):
                        retry_after = 0.0
                    self._sleep(min(max(retry_after, 1.0), 30.0))
                elif 400 <= exc.code < 500:
                    # A malformed/unsupported symbol is not transient.
                    raise FundingEvidenceError(
                        f'{self.venue} rejected the request (HTTP {exc.code})')
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last = exc
            except ValueError as exc:
                raise FundingEvidenceError(
                    f'{self.venue} returned unparseable evidence: {exc}')
            if attempt + 1 < self.retries:
                backoff = min(2.0 ** attempt, 4.0)
                self._sleep(backoff * (0.5 + random.random() / 2))
        raise FundingEvidenceError(
            f'{self.venue} evidence unavailable after {self.retries} attempts: '
            f'{type(last).__name__ if last else "unknown"}')

    # -- interface -------------------------------------------------------
    def settlements(self, symbol, since_ms, until_ms):
        """Settlements with ``since_ms <= t <= until_ms``, oldest first."""
        raise NotImplementedError

    def schedule(self, symbol):
        """The venue's own funding cadence and next boundary, or raise.

        A holding window whose in-range settlement query is empty is only a
        *verified* zero-settlement window when the venue itself states where
        its settlement boundaries fall. Returns
        ``{'next_boundary_ms', 'interval_ms', 'source', 'fetched_at'}``.
        """
        raise FundingEvidenceError(
            f'{self.venue} does not publish a funding schedule')

    def mark_close(self, symbol, settlement_ms):
        """Venue mark/close at the settlement, or None (never a guess)."""
        return None

    @staticmethod
    def _normalise(rows, venue):
        out = {}
        for row in rows or ():
            try:
                ms = int(row['ms'])
                rate = _finite(row['rate'], f'{venue} funding rate')
            except (KeyError, TypeError) as exc:
                raise FundingEvidenceError(
                    f'{venue} settlement row is unusable: {exc}')
            mark = row.get('mark')
            if mark is not None:
                mark = _finite(mark, f'{venue} mark price')
                if mark <= 0:
                    raise FundingEvidenceError(
                        f'{venue} mark price is not positive: {mark!r}')
            event_id = row.get('event_id')
            current = Settlement(ms, rate, mark, event_id, venue)
            prior = out.get(ms)
            if prior is not None and (prior.rate != current.rate
                                      or (prior.mark or 0) != (current.mark or 0)
                                      and prior.mark is not None
                                      and current.mark is not None):
                raise FundingEvidenceError(
                    f'{venue} published conflicting settlements at {ms}')
            out[ms] = current
        return sorted(out.values(), key=lambda s: s.ms)


class BinanceUsdmFunding(FundingProvider):
    venue = BINANCE_USDM
    endpoint = 'https://fapi.binance.com/fapi/v1/fundingRate'
    klines = 'https://fapi.binance.com/fapi/v1/markPriceKlines'
    premium = 'https://fapi.binance.com/fapi/v1/premiumIndex'
    funding_info = 'https://fapi.binance.com/fapi/v1/fundingInfo'
    DEFAULT_INTERVAL_H = 8
    INFO_TTL_S = 3600

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._info = None
        self._info_at = 0.0
        self._info_updated = {}
        self._info_lock = threading.Lock()

    def _intervals(self):
        """{SYMBOL: interval_hours} for instruments whose cadence is not 8h.

        Binance documents `fundingInfo` as returning only symbols whose
        funding interval differs from the default 8 hours, so an absent
        symbol means the default. The answer is cached for an hour; a
        schedule change is picked up, but a hot loop cannot hammer the
        endpoint.
        """
        with self._info_lock:
            fresh = (self._info is not None
                     and (time.monotonic() - self._info_at) <= self.INFO_TTL_S)
            if fresh:
                return self._info
        rows = self.fetch(self.funding_info, {})
        if not isinstance(rows, list):
            raise FundingEvidenceError(
                f'{self.venue} fundingInfo returned '
                f'{type(rows).__name__}, not a list')
        out = {}
        updated = {}
        for row in rows:
            try:
                sym = str(row.get('symbol') or '').upper()
                hours = float(row.get('fundingIntervalHours'))
            except (AttributeError, TypeError, ValueError):
                continue
            if not sym or not math.isfinite(hours) or hours <= 0:
                continue
            out[sym] = hours
            try:
                updated[sym] = int(row.get('updateTime') or 0) or None
            except (TypeError, ValueError):
                updated[sym] = None
        with self._info_lock:
            self._info = out
            self._info_updated = updated
            self._info_at = time.monotonic()
        return out

    def schedule(self, symbol):
        from core.funding_schedule import pair_symbol
        sym = pair_symbol(symbol).split(':')[0]
        row = self.fetch(self.premium, {'symbol': sym})
        if not isinstance(row, dict):
            raise FundingEvidenceError(
                f'{self.venue} premiumIndex returned '
                f'{type(row).__name__}, not an object')
        try:
            next_ms = int(row.get('nextFundingTime'))
        except (TypeError, ValueError):
            raise FundingEvidenceError(
                f'{self.venue} premiumIndex has no usable nextFundingTime '
                f'for {sym}')
        if next_ms <= 0:
            raise FundingEvidenceError(
                f'{self.venue} published no next funding boundary for {sym}')
        hours = self._intervals().get(sym, self.DEFAULT_INTERVAL_H)
        return {'next_boundary_ms': next_ms,
                'interval_ms': int(round(hours * 3600_000)),
                # When the venue last changed the cadence: it lets a caller
                # judge whether today's interval is valid for a past window.
                'interval_updated_ms': self._info_updated.get(sym),
                'source': f'{self.venue} premiumIndex+fundingInfo',
                'fetched_at': time.time()}

    def settlements(self, symbol, since_ms, until_ms):
        from core.funding_schedule import pair_symbol
        sym = pair_symbol(symbol).split(':')[0]
        cursor = int(since_ms)
        until = int(until_ms)
        events = []
        deadline = (None if self.call_budget_s is None
                    else time.monotonic() + self.call_budget_s)
        for _ in range(self.max_pages):
            rows = self.fetch(self.endpoint, {
                'symbol': sym, 'startTime': cursor, 'endTime': until,
                'limit': MAX_PAGE}, deadline=deadline)
            if not isinstance(rows, list):
                raise FundingEvidenceError(
                    f'{self.venue} returned {type(rows).__name__}, not a list')
            page = [{'ms': r.get('fundingTime'),
                     'rate': r.get('fundingRate'),
                     'mark': r.get('markPrice'),
                     'event_id': f"{sym}:{r.get('fundingTime')}"}
                    for r in rows]
            events.extend(self._normalise(page, self.venue))
            if len(rows) < MAX_PAGE:
                break
            newest = max((int(r.get('fundingTime') or 0) for r in rows),
                         default=cursor)
            if newest <= cursor:
                raise FundingEvidenceError(
                    f'{self.venue} pagination failed to advance')
            cursor = newest + 1
        else:
            raise FundingEvidenceError(
                f'{self.venue} funding history exceeds the page budget')
        return [e for e in events if int(since_ms) <= e.ms <= until]

    def mark_close(self, symbol, settlement_ms):
        """Last 1m mark-price close at or before the settlement."""
        from core.funding_schedule import pair_symbol
        sym = pair_symbol(symbol).split(':')[0]
        ms = int(settlement_ms)
        try:
            rows = self.fetch(self.klines, {
                'symbol': sym, 'interval': '1m',
                'startTime': ms - 5 * 60_000, 'endTime': ms, 'limit': 10})
        except FundingEvidenceError:
            return None
        if not isinstance(rows, list) or not rows:
            return None
        best = None
        for row in rows:
            try:
                if int(row[0]) + 60_000 <= ms:
                    best = _finite(row[4], f'{self.venue} kline close')
            except (TypeError, ValueError, IndexError):
                continue
        return best if best and best > 0 else None


class GateUsdtFunding(FundingProvider):
    venue = GATE_USDT
    endpoint = 'https://api.gateio.ws/api/v4/futures/usdt/funding_rate'
    candles = 'https://api.gateio.ws/api/v4/futures/usdt/candlesticks'
    contracts = 'https://api.gateio.ws/api/v4/futures/usdt/contracts'

    @staticmethod
    def contract(symbol):
        """Gate's futures contract id: BASE_QUOTE (e.g. BTC_USDT).

        Gate does NOT use Binance's concatenated form: `BTCUSDT` is rejected
        with HTTP 400. The two venues are therefore never allowed to share a
        symbol mapping — this is exactly the kind of assumption a cross-venue
        fallback would hide.
        """
        text = str(symbol or '').split(':')[0].strip().upper()
        if '/' in text:
            base, quote = text.split('/', 1)
            return f'{base}_{quote}'
        return text

    def schedule(self, symbol):
        contract = self.contract(symbol)
        row = self.fetch(f'{self.contracts}/{contract}', {})
        if not isinstance(row, dict):
            raise FundingEvidenceError(
                f'{self.venue} contract detail for {contract} returned '
                f'{type(row).__name__}, not an object')
        try:
            next_s = int(row.get('funding_next_apply'))
            interval_s = int(row.get('funding_interval'))
        except (TypeError, ValueError):
            raise FundingEvidenceError(
                f'{self.venue} contract detail for {contract} has no usable '
                f'funding_next_apply/funding_interval')
        if next_s <= 0 or interval_s <= 0:
            raise FundingEvidenceError(
                f'{self.venue} published no funding boundary for {contract}')
        return {'next_boundary_ms': next_s * 1000,
                'interval_ms': interval_s * 1000,
                'source': f'{self.venue} futures contract detail',
                'fetched_at': time.time()}

    def settlements(self, symbol, since_ms, until_ms):
        contract = self.contract(symbol)
        cursor = int(since_ms) // 1000
        until = int(until_ms) // 1000
        events = []
        deadline = (None if self.call_budget_s is None
                    else time.monotonic() + self.call_budget_s)
        for _ in range(self.max_pages):
            rows = self.fetch(self.endpoint, {
                'contract': contract, 'from': cursor, 'to': until,
                'limit': MAX_PAGE}, deadline=deadline)
            if not isinstance(rows, list):
                raise FundingEvidenceError(
                    f'{self.venue} returned {type(rows).__name__}, not a list')
            page = [{'ms': int(r.get('t') or 0) * 1000, 'rate': r.get('r'),
                     'event_id': f"{contract}:{r.get('t')}"}
                    for r in rows]
            events.extend(self._normalise(page, self.venue))
            if len(rows) < MAX_PAGE:
                break
            newest = max((int(r.get('t') or 0) for r in rows), default=cursor)
            if newest <= cursor:
                raise FundingEvidenceError(
                    f'{self.venue} pagination failed to advance')
            cursor = newest + 1
        else:
            raise FundingEvidenceError(
                f'{self.venue} funding history exceeds the page budget')
        return [e for e in events
                if int(since_ms) <= e.ms <= int(until_ms)]

    def mark_close(self, symbol, settlement_ms):
        contract = self.contract(symbol)
        ms = int(settlement_ms)
        try:
            rows = self.fetch(self.candles, {
                'contract': contract, 'interval': '1m',
                'from': ms // 1000 - 300, 'to': ms // 1000})
        except FundingEvidenceError:
            return None
        if not isinstance(rows, list) or not rows:
            return None
        best = None
        for row in rows:
            try:
                stamp = int(row.get('t')) * 1000
                close = _finite(row.get('c'), f'{self.venue} candle close')
            except (TypeError, ValueError):
                continue
            if stamp + 60_000 <= ms:
                best = close
        return best if best and best > 0 else None


PROVIDERS = {BINANCE_USDM: BinanceUsdmFunding,
             GATE_USDT: GateUsdtFunding}
_INSTANCES = {}
_INSTANCES_LOCK = threading.Lock()


def get_provider(venue):
    """The one provider for a venue. Unknown venue -> unresolvable."""
    key = str(venue or '').lower()
    if key not in PROVIDERS:
        raise FundingEvidenceError(f'unknown funding venue: {venue!r}')
    with _INSTANCES_LOCK:
        prov = _INSTANCES.get(key)
        if prov is None:
            prov = PROVIDERS[key]()
            _INSTANCES[key] = prov
        return prov


def reset_providers():
    """Test hook: drop cached provider instances."""
    with _INSTANCES_LOCK:
        _INSTANCES.clear()
