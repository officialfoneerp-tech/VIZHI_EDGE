"""Authoritative funding-settlement schedules (V10, refreshed in V14).

Funding coverage must never be inferred from the ledger being audited: a
missing row is a missing row, not evidence that the exchange changed its
schedule. Schedules come only from recorded venue settlement history — the
public funding-rate endpoints, whose `fundingTime` values ARE the settlements
the venue charged.

V14 adds `FundingScheduleService`, which *discovers* that evidence instead of
reading a hand-captured file:

* one provider per venue, keyless, no cross-venue fallback;
* a bounded in-memory + on-disk cache keyed by (venue, symbol);
* a TTL that separates *stale* evidence from *absent* evidence, so a source
  outage is reported as staleness rather than masquerading as a missing
  instrument;
* bounded retry with exponential backoff and a per-venue request gap;
* interval segments derived from the venue's own settlement timestamps, so a
  venue that changes its cadence (8h -> 4h -> 1h) or lists a new instrument is
  followed rather than assumed;
* fail-closed: no evidence means `resolve()` returns None and callers report
  `unresolved`.

The legacy `FundingScheduleStore` and `get_default_store()` are kept unchanged
so every existing caller and test keeps working.
"""
import json
import os
import tempfile
import threading
import time

DEFAULT_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)),
                            'data', 'funding_schedules.json')
KNOWN_INTERVALS_MS = (3600_000, 2 * 3600_000, 4 * 3600_000, 8 * 3600_000)
TOLERANCE_MS = 5_000          # venue clocks jitter by milliseconds

DEFAULT_TTL_S = 3600          # a resolved schedule is trusted for an hour
DEFAULT_MAX_AGE_S = 24 * 3600  # older than this is not usable evidence
DEFAULT_SCHEDULE_TTL_S = 60   # a declared next boundary moves every boundary
RETRY_BASE_S = 60
RETRY_MAX_S = 3600
MAX_CACHE_ENTRIES = 2048
MAX_BOUNDARIES = 1000         # bound the per-trade boundary walk


def pair_symbol(pair):
    """BTC/USDT:USDT -> BTCUSDT (Binance's concatenated market symbol)."""
    return str(pair or '').split(':')[0].replace('/', '').upper()


def venue_symbol(pair):
    """BTC/USDT:USDT -> BTC/USDT (the venue-neutral key + provider argument).

    Providers translate this into their OWN identifier: Binance concatenates
    (`BTCUSDT`), Gate underscores (`BTC_USDT`). Passing one venue's form to
    the other is exactly the mistake a cross-venue fallback would make
    invisible.
    """
    return str(pair or '').split(':')[0].strip().upper()


def infer_interval_ms(sample_times_ms):
    """Interval from >=3 consecutive settlement timestamps, else None.

    Returns (interval_ms, observed_diff_ms) or (None, None). Only exact
    multiples of an hour within TOLERANCE_MS are accepted; anything else is
    unknown rather than guessed.
    """
    times = sorted({int(t) for t in sample_times_ms})
    if len(times) < 4:
        return None, None
    diffs = sorted({b - a for a, b in zip(times, times[1:])})
    # A real schedule has one dominant diff; mixed diffs mean unknown.
    for interval in KNOWN_INTERVALS_MS:
        if all(abs(d - interval) <= TOLERANCE_MS for d in diffs):
            return interval, diffs[0]
    return None, None


def _interval_for_diff(diff):
    for interval in KNOWN_INTERVALS_MS:
        if abs(int(diff) - interval) <= TOLERANCE_MS:
            return interval
    return None


def _iso_ms(ms):
    import datetime as _dt
    try:
        return _dt.datetime.fromtimestamp(
            int(ms) / 1000.0, tz=_dt.timezone.utc).isoformat()
    except (TypeError, ValueError, OSError):
        return str(ms)


def first_boundary_after(at_ms, interval_ms, next_boundary_ms):
    """The first declared funding boundary strictly after `at_ms`.

    Boundaries repeat every `interval_ms` in both directions from the venue's
    declared next boundary, so a *past* instant resolves to the first grid
    point after it — not to today's next boundary. Returning today's boundary
    for a past window is how a missed settlement looked like "no boundary".
    Returns None when the arithmetic cannot be trusted.
    """
    interval_ms = int(interval_ms or 0)
    next_boundary_ms = int(next_boundary_ms or 0)
    if interval_ms <= 0 or next_boundary_ms <= 0:
        return None
    at_ms = int(at_ms)
    steps = (at_ms - next_boundary_ms) // interval_ms + 1
    if abs(steps) > MAX_BOUNDARIES * 10:
        return None
    return next_boundary_ms + steps * interval_ms


def boundaries_between(since_ms, until_ms, interval_ms, next_boundary_ms):
    """How many declared boundaries fall in ``(since_ms, until_ms]``.

    Returns None when the schedule cannot place them, so a caller never reads
    an unavailable schedule as "nothing was owed".
    """
    interval_ms = int(interval_ms or 0)
    next_boundary_ms = int(next_boundary_ms or 0)
    if interval_ms <= 0 or next_boundary_ms <= 0:
        return None
    since_ms, until_ms = int(since_ms), int(until_ms)
    if until_ms <= since_ms:
        return 0
    # Largest boundary <= until_ms.
    steps = (until_ms - next_boundary_ms) // interval_ms
    boundary = next_boundary_ms + steps * interval_ms
    count = 0
    while boundary > since_ms and count < MAX_BOUNDARIES:
        count += 1
        boundary -= interval_ms
    if count >= MAX_BOUNDARIES:
        return None
    return count


def segments_from_settlements(times_ms):
    """Interval segments with change points, from venue settlement times.

    Returns ``[{'from_ms': t0, 'interval_ms': i}, ...]`` or ``[]`` when the
    series cannot establish an interval. A change point is the first
    settlement that followed the new cadence, which is exactly the instant the
    venue's schedule changed. Gaps (missing pages, venue outages) never look
    like a cadence change: only consecutive settlements with a recognised
    interval produce a segment, and an unrecognised diff ends the evidence
    rather than guessing.
    """
    times = sorted({int(t) for t in times_ms})
    if len(times) < 2:
        return []
    segments = []
    current = None
    for a, b in zip(times, times[1:]):
        interval = _interval_for_diff(b - a)
        if interval is None:
            # Unknown cadence between these two settlements: the series is
            # not usable across the gap. Close the current segment and let the
            # next recognised diff open a new one.
            current = None
            continue
        if current is None or current['interval_ms'] != interval:
            current = {'from_ms': int(a), 'interval_ms': int(interval)}
            segments.append(current)
    if segments:
        # The first observed settlement is the earliest *evidence*, not the
        # instant the cadence began: an instrument settles on its schedule
        # from listing, and a position can only exist after that. Extending
        # the earliest segment backwards is what lets a trade entered a few
        # minutes before the first settlement resolve its grid. Change points
        # stay exact. Nothing before the first observation can be judged
        # missing because the grid is generated from the trade's own entry.
        segments[0]['from_ms'] = 0
    return segments


class FundingScheduleStore:
    def __init__(self, data=None, path=None):
        if data is None:
            try:
                with open(path or DEFAULT_PATH, encoding='utf-8') as fh:
                    data = json.load(fh)
            except (OSError, ValueError):
                # V16: the shipped capture is a fallback, not a requirement.
                # A missing/corrupt cache means "no fallback evidence", which
                # callers report as unresolved — never as spot or as settled.
                data = {}
        self.data = data or {}
        self.schedules = (self.data.get('schedules')
                          or self.data.get('venues') or {})

    @classmethod
    def from_mapping(cls, mapping, source='test-fixture'):
        """mapping: {pair: interval_ms | [(from_ms, interval_ms), ...]}."""
        schedules = {}
        for pair, spec in mapping.items():
            if isinstance(spec, int):
                segments = [{'from_ms': 0, 'interval_ms': spec}]
            else:
                segments = [{'from_ms': int(a), 'interval_ms': int(b)}
                            for a, b in spec]
            schedules.setdefault('*', {})[pair_symbol(pair)] = {
                'segments': sorted(segments, key=lambda s: s['from_ms']),
                'source': source}
        return cls({'schema': 1, 'schedules': schedules})

    def resolve(self, venue, pair, at_ms):
        """Return {'interval_ms','source','from_ms'} or None (unresolved)."""
        sym = pair_symbol(pair)
        venue = (venue or '').lower()
        block = self.schedules.get(venue)
        if block is None:
            block = self.schedules.get('*') or {}
        entry = block.get(sym)
        if not entry:
            return None
        segments = entry.get('segments') or []
        chosen = None
        for seg in segments:
            if int(seg.get('from_ms') or 0) <= int(at_ms):
                chosen = seg
        if chosen is None or not chosen.get('interval_ms'):
            return None
        return {'interval_ms': int(chosen['interval_ms']),
                'from_ms': int(chosen.get('from_ms') or 0),
                'source': entry.get('source') or self.data.get('source')
                or 'venue-settlement-history'}


class FundingScheduleService:
    """Discover, cache and serve one venue's funding evidence.

    `provider_factory(venue)` returns an object with
    ``settlements(symbol, since_ms, until_ms)`` and ``mark_close(symbol, ms)``
    (see `core.funding_provider`). Injecting it is how tests stay offline.
    """

    def __init__(self, provider_factory=None, clock=time.time,
                 ttl_s=DEFAULT_TTL_S, max_age_s=DEFAULT_MAX_AGE_S,
                 cache_path=DEFAULT_PATH, persist=True,
                 retry_base_s=RETRY_BASE_S, retry_max_s=RETRY_MAX_S,
                 max_entries=MAX_CACHE_ENTRIES,
                 schedule_ttl_s=DEFAULT_SCHEDULE_TTL_S,
                 max_settlements_per_symbol=2000):
        self._factory = provider_factory
        self._clock = clock
        self.ttl_s = float(ttl_s)
        self.max_age_s = float(max_age_s)
        self.schedule_ttl_s = float(schedule_ttl_s)
        self.cache_path = cache_path
        self.persist = bool(persist)
        self.retry_base_s = float(retry_base_s)
        self.retry_max_s = float(retry_max_s)
        self.max_entries = int(max_entries)
        # A08: the per-symbol settlement list is bounded. When the bound is
        # hit, the fact is recorded and any request that reaches earlier than
        # the retained range fails closed instead of returning a short list
        # that looks complete.
        self.max_settlements_per_symbol = int(max_settlements_per_symbol)
        self._cache = {}          # (venue, symbol) -> entry dict
        self._declared = {}       # (venue, symbol) -> schedule/error
        self._lock = threading.RLock()
        self._loaded_path = None
        self._load_disk()

    # -- persistence -----------------------------------------------------
    def _load_disk(self):
        if not self.cache_path:
            return
        try:
            with open(self.cache_path, encoding='utf-8') as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        self._loaded_path = self.cache_path
        for venue, block in (data.get('schedules') or {}).items():
            if not isinstance(block, dict):
                continue
            for symbol, entry in block.items():
                if not isinstance(entry, dict):
                    continue
                fetched_at = entry.get('fetched_at')
                key = (str(venue).lower(), str(symbol).upper())
                if key in self._cache:
                    continue
                self._cache[key] = {
                    'segments': entry.get('segments') or [],
                    'samples': entry.get('samples'),
                    'first_ms': entry.get('first_ms'),
                    'last_ms': entry.get('last_ms'),
                    'source': entry.get('source') or 'venue-settlement-history',
                    'fetched_at': float(fetched_at) if fetched_at else None,
                    'window_since_ms': entry.get('window_since_ms'),
                    'window_until_ms': entry.get('window_until_ms'),
                    # The on-disk snapshot deliberately omits settlement rows
                    # (the cache stays small). They are not evidence until a
                    # refresh reloads them, so `evidence()` must not treat
                    # this entry as covering a window.
                    'settlements': [],
                    'truncated': False,
                    'evidence_loaded': False,
                    'error': None, 'failures': 0, 'next_retry_at': 0.0,
                }
        self._evict()

    def _flush_disk(self):
        if not self.persist or not self.cache_path:
            return
        snapshots = {}
        with self._lock:
            for (venue, symbol), entry in self._cache.items():
                if not entry.get('segments'):
                    continue
                snapshots.setdefault(venue, {})[symbol] = {
                    'segments': entry['segments'],
                    'samples': entry.get('samples'),
                    'first_ms': entry.get('first_ms'),
                    'last_ms': entry.get('last_ms'),
                    'source': entry['source'],
                    'fetched_at': entry.get('fetched_at'),
                    'window_since_ms': entry.get('window_since_ms'),
                    'window_until_ms': entry.get('window_until_ms'),
                }
        try:
            with open(self.cache_path, encoding='utf-8') as fh:
                data = json.load(fh)
            if not isinstance(data, dict):
                data = {}
        except (OSError, ValueError):
            data = {}
        data.setdefault('schema', 1)
        schedules = data.setdefault('schedules', {})
        for venue, block in snapshots.items():
            schedules.setdefault(venue, {}).update(block)
        # A bounded in-memory cache is not enough if the on-disk snapshot
        # grows forever: evicted symbols would come back on the next restart.
        entries = [(float(entry.get('fetched_at') or 0), venue, symbol)
                   for venue, block in schedules.items()
                   for symbol, entry in block.items()
                   if isinstance(entry, dict)]
        excess = len(entries) - self.max_entries
        if excess > 0:
            for _, venue, symbol in sorted(entries)[:excess]:
                schedules.get(venue, {}).pop(symbol, None)
            for venue in [v for v, block in schedules.items() if not block]:
                schedules.pop(venue, None)
        data['generated_at'] = time.strftime('%Y-%m-%dT%H:%M:%S+00:00',
                                             time.gmtime(self._clock()))
        try:
            directory = os.path.dirname(os.path.abspath(self.cache_path))
            os.makedirs(directory, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix='.funding-', dir=directory)
            try:
                with os.fdopen(fd, 'w', encoding='utf-8') as fh:
                    json.dump(data, fh, indent=2, sort_keys=True)
                os.replace(tmp, self.cache_path)
            finally:
                if os.path.exists(tmp):
                    os.unlink(tmp)
        except OSError:
            # A read-only evidence directory must not stop the engine: the
            # in-memory cache still serves this process, and the next cycle
            # retries the write.
            pass

    # -- provider --------------------------------------------------------
    def _provider(self, venue):
        if self._factory is not None:
            return self._factory(venue)
        if os.environ.get('VIZHI_FUNDING_OFFLINE', '') not in (
                '', '0', 'false', 'no'):
            raise FundingScheduleUnresolved(
                'funding evidence disabled (VIZHI_FUNDING_OFFLINE)')
        from core.funding_provider import get_provider
        return get_provider(venue)

    def mark_close(self, venue, pair, settlement_ms):
        """The venue's own mark/close at a settlement, or None."""
        try:
            provider = self._provider(venue)
        except FundingScheduleUnresolved:
            return None
        try:
            return provider.mark_close(venue_symbol(pair), settlement_ms)
        except Exception:                            # noqa: BLE001 - reported
            return None

    # -- cache -----------------------------------------------------------
    def _entry(self, venue, symbol):
        key = (str(venue).lower(), str(symbol).upper())
        entry = self._cache.get(key)
        if entry is None:
            entry = {'segments': [], 'samples': None, 'first_ms': None,
                     'last_ms': None, 'source': None, 'fetched_at': None,
                     'error': None, 'failures': 0, 'next_retry_at': 0.0,
                     'settlements': [], 'truncated': False,
                     'evidence_loaded': False,
                     'window_since_ms': None, 'window_until_ms': None}
            self._cache[key] = entry
        return key, entry

    def _evict(self):
        if len(self._cache) <= self.max_entries:
            return
        ordered = sorted(self._cache.items(),
                         key=lambda kv: kv[1].get('fetched_at') or 0)
        for key, _ in ordered[:len(self._cache) - self.max_entries]:
            self._cache.pop(key, None)

    def _now_s(self):
        return float(self._clock())

    def _is_fresh(self, entry, now):
        if entry.get('fetched_at') is None:
            return False
        # An answer with zero settlements is still an answer: cache it for the
        # same TTL instead of re-asking the venue on every call (F09).
        if entry.get('evidence_loaded'):
            return (now - entry['fetched_at']) <= self.ttl_s
        if not entry.get('segments'):
            return False
        return (now - entry['fetched_at']) <= self.ttl_s

    def _backoff(self, failures):
        delay = self.retry_base_s * (2 ** max(0, failures - 1))
        return min(delay, self.retry_max_s)

    def refresh(self, venue, symbol, since_ms, until_ms, min_samples=4):
        """Ask the venue, update the cache. Returns (entry, error)."""
        symbol = venue_symbol(symbol)
        key, entry = self._entry(venue, symbol)
        try:
            provider = self._provider(venue)
            if provider is None:
                raise RuntimeError(f'no funding provider for {venue}')
            settlements = provider.settlements(symbol, since_ms, until_ms) or []
            times = [s.ms for s in settlements]
            segments = segments_from_settlements(times)
            now = self._clock()
            if not segments or len(times) < min_samples:
                # The venue answered and its settlements ARE evidence: they
                # are kept for booking. What cannot be established yet is a
                # *cadence* (a new listing has one settlement, not four), so
                # `resolve()` stays unresolved while `evidence()` serves the
                # rows. Nothing is guessed.
                entry.update({'segments': [], 'samples': len(times),
                              'first_ms': min(times) if times else None,
                              'last_ms': max(times) if times else None,
                              'source': (f'{getattr(provider, "endpoint", venue)} '
                                         f'fundingTime history'),
                              'fetched_at': now, 'error': None, 'failures': 0,
                              'next_retry_at': 0.0,
                              'evidence_loaded': True,
                              'window_since_ms': int(since_ms),
                              'window_until_ms': int(until_ms),
                              'settlements': settlements[
                        -self.max_settlements_per_symbol:],
                    'truncated': (len(settlements)
                                  > self.max_settlements_per_symbol)})
                return entry, None
            entry.update({
                'segments': segments, 'samples': len(times),
                'first_ms': min(times), 'last_ms': max(times),
                'source': (f'{getattr(provider, "endpoint", venue)} '
                           f'fundingTime history'),
                'fetched_at': now, 'error': None, 'failures': 0,
                'next_retry_at': 0.0,
                'evidence_loaded': True,
                'window_since_ms': int(since_ms),
                'window_until_ms': int(until_ms),
                # Bound what an entry can hold: the booking path needs the
                # settlements inside its own window, not the venue's history.
                'settlements': settlements[-self.max_settlements_per_symbol:],
                # A08: an eviction is recorded, never silent.
                'truncated': (len(settlements)
                              > self.max_settlements_per_symbol)})
            return entry, None
        except Exception as exc:                     # noqa: BLE001 - reported
            now = self._clock()
            failures = int(entry.get('failures') or 0) + 1
            entry.update({'error': f'{type(exc).__name__}: {exc}',
                          'failures': failures,
                          'next_retry_at': now + self._backoff(failures)})
            return entry, entry['error']

    # -- public API ------------------------------------------------------
    def evidence(self, venue, symbol, since_ms, until_ms):
        """Settlements for a window, refreshing when the cache cannot answer.

        Returns ``(settlements, error)``. An empty list with ``error is None``
        means the venue genuinely published nothing in that window.
        """
        symbol = venue_symbol(symbol)
        now = int(self._clock())
        with self._lock:
            key, entry = self._entry(venue, symbol)
            fetched = entry.get('fetched_at')
            first = entry.get('first_ms')
            last = entry.get('last_ms')
            # A successful answer covers the window it was asked for. Using
            # the observed first/last settlement as a proxy failed for an
            # empty answer (no rows -> no bounds -> a fetch on every call)
            # and could treat a narrow refresh as covering older history.
            covered = False
            if entry.get('evidence_loaded'):
                ws = entry.get('window_since_ms')
                wu = entry.get('window_until_ms')
                covered = (fetched is not None and ws is not None
                           and wu is not None
                           and int(ws) <= int(since_ms)
                           and int(wu) >= int(until_ms))
            needs = (not self._is_fresh(entry, now)) or not covered
            blocked = (entry.get('error') and entry.get('next_retry_at')
                       and now < entry['next_retry_at'])
        if needs and not blocked:
            self.refresh(venue, symbol, since_ms, until_ms)
        with self._lock:
            _, entry = self._entry(venue, symbol)
            segments = list(entry.get('segments') or [])
            fetched = entry.get('fetched_at')
            error = entry.get('error')
        if error and not segments:
            return [], error
        if fetched is None or (now - fetched) > self.max_age_s:
            return [], (error or f'funding evidence for {symbol} on {venue} '
                                 f'expired (age {int(now - (fetched or 0))}s)')
        values = [s for s in entry.get('settlements') or []
                  if int(since_ms) <= s.ms <= int(until_ms)]
        if entry.get('truncated') and values:
            retained_from = values[0].ms
            if int(since_ms) < retained_from - 3600_000:
                # The requested window starts before what is retained: a
                # short list here would look complete. Fail closed (A08).
                return [], (f'settlement history for {symbol} on {venue} is '
                            f'truncated at {retained_from}; the requested '
                            f'window starts earlier')
        return values, error

    def resolve(self, venue, pair, at_ms):
        """{'interval_ms','source','from_ms'} or None, never guessed."""
        symbol = venue_symbol(pair)
        now = int(self._clock())
        with self._lock:
            _, entry = self._entry(venue, symbol)
            stale = (entry.get('fetched_at') is not None
                     and (now - entry['fetched_at']) > self.max_age_s)
            window_since = entry.get('window_since_ms')
            need_history = (window_since is not None
                            and int(at_ms) < int(window_since))
            if not entry.get('segments') or stale:
                need = True
            else:
                need = not self._is_fresh(entry, now)
            if need_history:
                need = True
            blocked = (entry.get('error') and entry.get('next_retry_at')
                       and now < entry['next_retry_at'])
        if need and not blocked:
            # A resolve call has no window of its own: ask for a bounded
            # recent history, which is enough to establish the cadence.
            # `now` is seconds; the provider speaks milliseconds.
            since = now * 1000 - 30 * 24 * 3600_000
            if need_history:
                # A narrow cache warm must not lend its *current* cadence to
                # a historic timestamp. Ask for evidence that actually covers
                # the instant being judged.
                since = max(0, min(since, int(at_ms) - 30 * 24 * 3600_000))
            self.refresh(venue, symbol, since, now * 1000)
        with self._lock:
            _, entry = self._entry(venue, symbol)
            segments = entry.get('segments') or []
            fetched = entry.get('fetched_at')
            window_since = entry.get('window_since_ms')
        if (not segments or fetched is None
                or (now - fetched) > self.max_age_s):
            return None
        if window_since is not None and int(at_ms) < int(window_since):
            # The refresh still does not cover the instant asked about: the
            # cadence there is unknown, so it is not guessed.
            return None
        chosen = None
        for seg in segments:
            if int(seg.get('from_ms') or 0) <= int(at_ms):
                chosen = seg
        if chosen is None or not chosen.get('interval_ms'):
            return None
        return {'interval_ms': int(chosen['interval_ms']),
                'from_ms': int(chosen.get('from_ms') or 0),
                'source': entry.get('source') or 'venue-settlement-history'}

    def coverage(self, venue, pair, at_ms=None):
        """Status of the evidence backing a pair. Never raises."""
        symbol = venue_symbol(pair)
        now_s = self._now_s() if at_ms is None else int(at_ms) / 1000.0
        now = int(now_s)
        with self._lock:
            _, entry = self._entry(venue, symbol)
            fetched = entry.get('fetched_at')
            error = entry.get('error')
            segments = entry.get('segments') or []
        if not segments:
            # No settlement history can establish a cadence (a new listing
            # has one settlement, not four). The venue's *declared* schedule
            # is still authoritative evidence that the pair funds on a known
            # cadence, but only for the present: a historical instant keeps
            # failing closed because the cadence then is not proven.
            #
            # The declared cadence is only usable when the venue has actually
            # answered a settlement query inside its freshness bound. A
            # service that never asked, or whose evidence is older than
            # `max_age_s`, is not fresh just because a schedule endpoint
            # answered: schedule freshness is not settlement freshness.
            if at_ms is None and not entry.get('evidence_loaded'):
                try:
                    window_end = int(now * 1000)
                    self.refresh(venue, symbol, window_end - 30 * 86400_000,
                                 window_end)
                except Exception:                # noqa: BLE001 - reported
                    pass
            with self._lock:
                _, entry = self._entry(venue, symbol)
                fetched = entry.get('fetched_at')
                error = entry.get('error')
            age = None if fetched is None else max(0.0, now - fetched)
            declared = None
            if (at_ms is None and entry.get('evidence_loaded')
                    and age is not None and age <= self.max_age_s):
                try:
                    declared, _ = self.declared_schedule(venue, pair)
                except Exception:                # noqa: BLE001 - reported
                    declared = None
            if declared:
                return {'ok': True, 'status': 'fresh', 'venue': venue,
                        'symbol': symbol, 'error': None,
                        'age_s': (None if age is None else round(age, 1)),
                        'interval_h': round(
                            declared['interval_ms'] / 3600000, 3),
                        'source': declared.get('source'),
                        'segments': 0,
                        'next_boundary_ms': declared['next_boundary_ms'],
                        'declared': True,
                        'truncated': bool(entry.get('truncated'))}
            return {'ok': False, 'status': 'unresolved',
                    'venue': venue, 'symbol': symbol, 'error': error,
                    'age_s': None, 'interval_h': None, 'source': None,
                    'truncated': bool(entry.get('truncated'))}
        age = None if fetched is None else max(0.0, now - fetched)
        if age is not None and age > self.max_age_s:
            status = 'expired'
        elif age is not None and age > self.ttl_s:
            status = 'stale'
        else:
            status = 'fresh'
        ev = (self.resolve(venue, pair, int(now_s * 1000))
              if status in ('fresh', 'stale') else None)
        return {'ok': status in ('fresh', 'stale') and ev is not None,
                'status': status, 'venue': venue, 'symbol': symbol,
                'error': error, 'age_s': (None if age is None else round(age, 1)),
                'interval_h': (round(ev['interval_ms'] / 3600000, 3) if ev else None),
                'source': (ev or {}).get('source'),
                'segments': len(segments),
                'truncated': bool(entry.get('truncated'))}

    def segments(self, venue, pair):
        with self._lock:
            _, entry = self._entry(venue, venue_symbol(pair))
            return list(entry.get('segments') or [])

    def last_settlement_ms(self, venue, pair):
        """The newest settlement actually observed for this instrument."""
        with self._lock:
            _, entry = self._entry(venue, venue_symbol(pair))
            last = entry.get('last_ms')
            return None if last is None else int(last)

    def declared_schedule(self, venue, pair):
        """(schedule, error) from the venue's own schedule endpoint.

        Cached for `schedule_ttl_s`; a failure is cached for `retry_base_s`
        so an outage cannot turn into a request storm. Never raises.
        """
        key = (str(venue).lower(), venue_symbol(pair))
        now = self._clock()
        with self._lock:
            held = self._declared.get(key)
            if held is not None:
                age = now - float(held.get('fetched_at') or 0)
                if held.get('value') and age <= self.schedule_ttl_s:
                    return dict(held['value']), None
                if (held.get('error')
                        and now < float(held.get('next_retry_at') or 0)):
                    return None, held['error']
        try:
            provider = self._provider(venue)
            if provider is None:
                raise FundingScheduleUnresolved(
                    f'no funding provider for {venue}')
            value = provider.schedule(key[1])
            interval = int(value.get('interval_ms') or 0)
            nxt = int(value.get('next_boundary_ms') or 0)
            if interval not in KNOWN_INTERVALS_MS:
                raise FundingScheduleUnresolved(
                    f'{venue} declared an unrecognised funding interval '
                    f'{interval} ms for {key[1]}')
            if nxt <= 0:
                raise FundingScheduleUnresolved(
                    f'{venue} declared no next funding boundary for {key[1]}')
            value = {'next_boundary_ms': nxt, 'interval_ms': interval,
                     'source': value.get('source') or f'{venue} schedule',
                     'interval_updated_ms': value.get('interval_updated_ms'),
                     'fetched_at': float(value.get('fetched_at') or now)}
            with self._lock:
                self._declared[key] = {'value': value, 'fetched_at': now,
                                       'error': None, 'next_retry_at': 0.0}
            return dict(value), None
        except Exception as exc:                 # noqa: BLE001 - reported
            err = f'{type(exc).__name__}: {exc}'
            with self._lock:
                self._declared[key] = {'value': None, 'fetched_at': now,
                                       'error': err,
                                       'next_retry_at':
                                           now + self.retry_base_s}
            return None, err

    def _grid_check(self, venue, pair, since_ms, until_ms, sched, settlements):
        """Prove the declared grid explains every published settlement.

        Returns `complete` only when a single declared cadence applies to the
        whole window, it agrees with observed history, every expected boundary
        has exactly one settlement and every settlement is on the grid.
        Anything else is reported with a reason and is NOT complete.
        """
        out = {'complete': False, 'interval_ms': None,
               'next_boundary_ms': None, 'boundaries': [],
               'off_boundary': [], 'missing_boundaries': [],
               'edge_settlements': [], 'reason': None}
        updated = sched.get('interval_updated_ms')
        interval = int(sched['interval_ms'])
        nxt = int(sched['next_boundary_ms'])
        out.update(interval_ms=interval, next_boundary_ms=nxt)
        if updated and int(updated) > since_ms:
            where = ('inside' if int(updated) <= until_ms else 'after')
            out['reason'] = (
                f'venue funding interval changed at {_iso_ms(int(updated))}, '
                f'{where} the holding window; the cadence in force then is '
                'not established')
            return out
        # With no in-window rows, the observed history is the only cadence
        # cross-check. With rows, the grid match below is authoritative and
        # reports an off-grid settlement by name.
        last = None if settlements else self.last_settlement_ms(venue, pair)
        if last is not None and last <= nxt:
            steps = (nxt - last) / float(interval)
            if abs(steps - round(steps)) > 0.01:
                out['reason'] = (
                    'settlement schedule disagrees with observed settlements '
                    f'(last {last}, next {nxt}, interval {interval})')
                return out
        first = first_boundary_after(since_ms, interval, nxt)
        if first is None:
            out['reason'] = 'could not place a settlement boundary'
            return out
        boundaries = []
        boundary = first
        while boundary <= until_ms and len(boundaries) < MAX_BOUNDARIES:
            boundaries.append(boundary)
            boundary += interval
        if len(boundaries) >= MAX_BOUNDARIES:
            out['reason'] = 'settlement boundaries exceed the validation budget'
            return out
        out['boundaries'] = boundaries
        used = set()
        for bms in boundaries:
            hit = next((s for s in settlements
                        if abs(s.ms - bms) <= TOLERANCE_MS), None)
            if hit is None:
                out['missing_boundaries'].append(bms)
            else:
                used.add(hit.ms)
        for settlement in settlements:
            if settlement.ms in used:
                continue
            if abs(settlement.ms - since_ms) <= TOLERANCE_MS:
                # The venue stamps a settlement a few hundred ms after the
                # nominal boundary; at the entry edge that makes "did this
                # position exist?" genuinely ambiguous. It is reported, and
                # it is still booked by its own edge rules, but it is not an
                # off-grid anomaly.
                out['edge_settlements'].append(settlement.ms)
            else:
                out['off_boundary'].append(settlement.ms)
        if out['off_boundary']:
            out['reason'] = (
                f"{len(out['off_boundary'])} settlement(s) are not on the "
                'declared funding grid')
            return out
        if out['missing_boundaries']:
            out['reason'] = (
                f"{len(out['missing_boundaries'])} declared settlement "
                'boundary(ies) have no published rate')
            return out
        out['complete'] = True
        return out

    def verify_window(self, venue, pair, since_ms, until_ms):
        """Classify a holding window and whether completeness is *proven*.

        `status` is `settled`, `no_settlement` or `unresolved`. `complete` is
        a separate fact: a settled window can be `partial` evidence when the
        venue's cadence cannot be established for the whole window, when a
        boundary has no published rate, when a settlement is off the declared
        grid, or when the cadence changed inside the window. Callers must
        never book a coverage claim of "complete" from settlement rows alone.

        A zero-settlement window is verified only when the venue answered the
        in-window query successfully, declared its cadence and next boundary,
        the grid is consistent with observed history, and no boundary falls
        inside the holding window.
        """
        since_ms, until_ms = int(since_ms), int(until_ms)
        settlements, error = self.evidence(venue, pair, since_ms, until_ms)
        out = {'status': 'unresolved', 'settlements': settlements or [],
               'complete': False,
               'interval_ms': None, 'next_boundary_ms': None,
               'schedule_source': None, 'interval_updated_ms': None,
               'boundaries': [], 'off_boundary': [],
               'missing_boundaries': [], 'edge_settlements': [],
               'reason': None,
               'window_since_ms': since_ms, 'window_until_ms': until_ms}
        if error:
            out['reason'] = f'settlement evidence: {error}'
            return out
        sched, serr = self.declared_schedule(venue, pair)
        if sched is None:
            # The venue published rows (or none) but its cadence cannot be
            # established: funding that was charged is still bookable, but a
            # completeness claim is not. With no rows this stays unresolved.
            out['schedule_error'] = serr
            if settlements:
                out['status'] = 'settled'
                out['reason'] = (f'settlement schedule unavailable ({serr}); '
                                 'completeness not established')
            else:
                out['reason'] = f'settlement schedule: {serr}'
            return out
        out.update({'schedule_source': sched.get('source'),
                    'interval_updated_ms': sched.get('interval_updated_ms')})
        grid = self._grid_check(venue, pair, since_ms, until_ms, sched,
                                settlements)
        out.update({'interval_ms': grid['interval_ms'],
                    'next_boundary_ms': grid['next_boundary_ms'],
                    'boundaries': grid['boundaries'],
                    'off_boundary': grid['off_boundary'],
                    'missing_boundaries': grid['missing_boundaries'],
                    'edge_settlements': grid['edge_settlements'],
                    'complete': grid['complete']})
        if settlements:
            out['status'] = 'settled'
            if not grid['complete']:
                out['reason'] = grid['reason']
                return out
            if not grid['boundaries']:
                # Published rows with no boundary in the window: the venue and
                # the declared cadence contradict each other. Never complete.
                out['complete'] = False
                out['reason'] = ('settlements published but the declared grid '
                                 'places no boundary inside the window')
            return out
        # No published settlements in the window.
        if grid['complete'] and not grid['boundaries']:
            out['status'] = 'no_settlement'
            boundary = first_boundary_after(since_ms,
                                            int(sched['interval_ms']),
                                            int(sched['next_boundary_ms']))
            out['reason'] = (
                'verified zero-settlement window: next funding boundary '
                f'{_iso_ms(boundary)} is after the holding window end '
                f'{_iso_ms(until_ms)}')
            return out
        out['reason'] = grid['reason'] or (
            'settlement evidence is incomplete for the holding window')
        return out

    def warm(self, venue, pairs, since_ms=None, until_ms=None):
        """Refresh a bounded set of pairs; returns {pair: coverage}."""
        now_ms = int(self._now_s() * 1000)
        since = (since_ms if since_ms is not None
                 else now_ms - 30 * 24 * 3600_000)
        until = until_ms if until_ms is not None else now_ms
        out = {}
        for pair in pairs:
            self.refresh(venue, venue_symbol(pair), since, until)
            out[pair] = self.coverage(venue, pair, now_ms)
        self._evict()
        self._flush_disk()
        return out


class FundingScheduleUnresolved(RuntimeError):
    """No authoritative settlement evidence exists for the requested pair."""


_DEFAULT_SERVICE = None
_DEFAULT_LOCK = threading.Lock()


def get_default_service():
    """Process-wide schedule service backed by the venues' public endpoints."""
    global _DEFAULT_SERVICE
    with _DEFAULT_LOCK:
        if _DEFAULT_SERVICE is None:
            _DEFAULT_SERVICE = FundingScheduleService()
        return _DEFAULT_SERVICE


def reset_default_service():
    """Test hook: forget the process-wide service (and its cache)."""
    global _DEFAULT_SERVICE
    with _DEFAULT_LOCK:
        _DEFAULT_SERVICE = None


_DEFAULT = None


def get_default_store():
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = FundingScheduleStore()
    return _DEFAULT
