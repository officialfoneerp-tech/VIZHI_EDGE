"""Venue instrument metadata (S24-3 follow-up, hardened in V14).

A pair string is not evidence of an instrument type: `ABC/USDT:USDT` may be a
spot alias, and a perp may be quoted without a settle suffix. Funding coverage
therefore asks the venue's own market metadata (keyless public
`load_markets`), never the spelling of the symbol.

V14 adds a persisted, bounded metadata cache and an explicit "unknown" answer:

* process cache -> on-disk cache (`data/instrument_metadata.json`) -> venue;
* `VIZHI_METADATA_OFFLINE=1` disables the network step, so a test or an
  air-gapped monitor never blocks on an exchange;
* a lookup that cannot be answered returns ``{'error': ...}``. Callers must
  treat that as *unknown* and fail closed — never as spot and never as perp.
"""
import json
import os
import tempfile
import threading
import time

import ccxt

DATA_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)),
                         'data', 'instrument_metadata.json')
DEFAULT_TTL_S = 6 * 3600
DEFAULT_MAX_AGE_S = 7 * 24 * 3600

_CACHE = {}
_CCXT = {'binance': 'binanceusdm', 'binance-usdm': 'binanceusdm',
         'binanceusdm': 'binanceusdm', 'binance_futures': 'binanceusdm',
         'gate': 'gateio', 'gateio': 'gateio', 'gate-usdt': 'gateio',
         'gate_usdt': 'gateio'}

SPOT = 'spot'
DERIVATIVE = ('swap', 'future')
_LOCK = threading.RLock()
_DISK = {'loaded_at': None, 'entries': {}}
_LAST_REFRESH = {}
# A07: a persisted classification is evidence with an age. Beyond this it is
# not served at all (the caller gets an error and fails closed), because a
# delisted/relisted symbol would otherwise keep a stale market type forever.
MAX_DISK_AGE_S = DEFAULT_MAX_AGE_S
# The live ccxt market list is cached; refresh it after this long so a newly
# listed instrument appears without restarting the process.
_MARKET_REFRESH_S = DEFAULT_TTL_S
_CACHE_AT = {}


def venue_for(exchange_id):
    """The ccxt venue that owns an account's instrument universe."""
    return _CCXT.get(str(exchange_id or 'binance').lower())


def is_offline():
    return os.environ.get('VIZHI_METADATA_OFFLINE', '') not in ('', '0',
                                                                'false', 'no')


def _load_disk(force=False):
    with _LOCK:
        if (_DISK['loaded_at'] is not None and not force):
            return
        try:
            with open(DATA_PATH, encoding='utf-8') as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            data = {}
        _DISK['entries'] = (data.get('venues') or {}) if isinstance(data, dict) \
            else {}
        _DISK['loaded_at'] = time.time()


def _save_disk():
    with _LOCK:
        payload = {'schema': 1,
                   'generated_at': time.strftime('%Y-%m-%dT%H:%M:%S+00:00',
                                                 time.gmtime()),
                   'venues': _DISK['entries']}
    try:
        directory = os.path.dirname(os.path.abspath(DATA_PATH))
        os.makedirs(directory, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix='.metadata-', dir=directory)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as fh:
                json.dump(payload, fh, indent=2, sort_keys=True)
            os.replace(tmp, DATA_PATH)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
    except OSError:
        pass


def _normalise(pair):
    text = str(pair or '').strip()
    return text.upper()


def _listed_ms(market):
    """When the venue says the instrument was listed, else None.

    Binance publishes `onboardDate` in the futures market info; ccxt also
    exposes `created` (milliseconds or ISO-8601). A listing time is only used
    to *exclude* impossible funding (a position cannot predate its market),
    never to infer a settlement that the venue did not publish.
    """
    info = market.get('info') or {}
    for raw in (info.get('onboardDate'), market.get('created'),
                info.get('listTime')):
        if raw in (None, ''):
            continue
        try:
            value = int(float(raw))
        except (TypeError, ValueError):
            try:
                from datetime import datetime, timezone
                value = int(datetime.fromisoformat(
                    str(raw).replace('Z', '+00:00')).replace(
                        tzinfo=timezone.utc).timestamp() * 1000)
            except ValueError:
                continue
        if value > 0:
            return value
    return None


def _store(venue, pair, market):
    kind = ('spot' if market.get('spot') else
            'swap' if market.get('swap') else
            'future' if market.get('future') else 'unknown')
    if kind == 'unknown':
        # A venue entry that is neither spot nor a derivative (an option, a
        # prediction market, an index) is not a funding instrument.
        return None
    record = {'kind': kind, 'settle': market.get('settle'),
              'symbol': market.get('symbol'), 'id': market.get('id'),
              'listed_ms': _listed_ms(market),
              'fetched_at': time.time()}
    _DISK['entries'].setdefault(venue, {})[_normalise(pair)] = record
    _DISK['entries'][venue].setdefault('__market_list__',
                                       {})[_normalise(market.get('symbol'))] = \
        record
    return record


def market_for(exchange_id, pair):
    """{'kind','settle','symbol','id'} or {'error'} — never guessed.

    Live venue query with a process cache. Used by the deployment preflight,
    which is allowed to talk to the venue.
    """
    venue = venue_for(exchange_id)
    if not venue:
        return {'error': f'unknown venue {exchange_id}'}
    try:
        ex = _CACHE.get(venue)
        loaded_at = _CACHE_AT.get(venue, 0)
        if ex is None or (time.time() - loaded_at) > _MARKET_REFRESH_S:
            # A07: the venue's market list is refreshed, not kept for the
            # lifetime of the process; a new listing must become visible.
            ex = getattr(ccxt, venue)({'enableRateLimit': True})
            ex.load_markets()
            _CACHE[venue] = ex
            _CACHE_AT[venue] = time.time()
        symbol = str(pair)
        market = ex.markets.get(symbol)
        if market is None:
            # ccxt keys some futures as BASE/QUOTE:SETTLE; try the id too.
            wanted = symbol.replace('/', '').upper()
            market = next((m for m in ex.markets.values()
                           if str(m.get('id') or '').upper() == wanted
                           or str(m.get('symbol') or '').upper() == wanted.upper()),
                          None)
        if market is None:
            return {'error': f'{symbol} not listed on {venue}'}
        record = _store(venue, symbol, market)
        if record is None:
            return {'error': f'{symbol} is not a spot/derivative market'}
        return {'kind': record['kind'], 'settle': record['settle'],
                'symbol': record['symbol'], 'id': record['id'],
                'listed_ms': record.get('listed_ms')}
    except Exception as e:
        return {'error': f'{type(e).__name__}: {e}'}


def lookup(exchange_id, pair, ttl_s=DEFAULT_TTL_S):
    """Cache-first classification. Unknown stays unknown (fail-closed)."""
    venue = venue_for(exchange_id)
    if not venue:
        return {'error': f'unknown venue {exchange_id}'}
    _load_disk()
    key = _normalise(pair)
    with _LOCK:
        entry = (_DISK['entries'].get(venue) or {}).get(key)
        live = _CACHE.get(venue)
    now = time.time()
    age = None if not entry else now - float(entry.get('fetched_at') or 0)
    if entry and entry.get('kind') in ('spot',) + DERIVATIVE:
        if age is not None and age <= ttl_s:
            return {'kind': entry['kind'], 'settle': entry.get('settle'),
                    'symbol': entry.get('symbol'), 'id': entry.get('id'),
                    'listed_ms': entry.get('listed_ms'), 'source': 'cache'}
    if is_offline():
        # A07: an offline reader may use the persisted cache, but only while
        # it is younger than the maximum usable age. Older evidence is not
        # evidence; it is reported as unavailable so the caller fails closed.
        if (entry and entry.get('kind') in ('spot',) + DERIVATIVE
                and age is not None and age <= MAX_DISK_AGE_S):
            return {'kind': entry['kind'], 'settle': entry.get('settle'),
                    'symbol': entry.get('symbol'), 'id': entry.get('id'),
                    'listed_ms': entry.get('listed_ms'),
                    'source': 'disk-cache'}
        return {'error': f'{pair} instrument metadata unavailable '
                         f'(offline; no fresh evidence)'}
    if live is not None:
        market = live.markets.get(str(pair)) or next(
            (m for m in live.markets.values() if m and
             (_normalise(m.get('symbol')) == key
              or _normalise(m.get('id')) == key.replace('/', ''))), None)
        if market:
            record = _store(venue, market.get('symbol'), market)
            if record is None:
                return {'error': f'{pair} is not a spot/derivative market'}
            return {'kind': record['kind'], 'settle': record['settle'],
                    'symbol': record['symbol'], 'id': record['id'],
                    'listed_ms': record.get('listed_ms'),
                    'source': 'venue-live'}
    result = market_for(exchange_id, pair)
    if not result.get('error'):
        _save_disk()
        result['source'] = 'venue-live'
    return result


def refresh(exchange_id, pairs=(), max_age_s=DEFAULT_TTL_S):
    """Refresh the persisted metadata for a venue (optionally for pairs).

    Returns {'venue','markets','ok','error'}. A venue that cannot be queried
    leaves the previous evidence intact and reports the error.
    """
    venue = venue_for(exchange_id)
    if not venue:
        return {'ok': False, 'error': f'unknown venue {exchange_id}'}
    if is_offline():
        return {'ok': False, 'error': 'metadata refresh disabled (offline)'}
    try:
        ex = getattr(ccxt, venue)({'enableRateLimit': True})
        markets = ex.load_markets()
    except Exception as exc:                    # noqa: BLE001 - reported
        return {'ok': False, 'error': f'{type(exc).__name__}: {exc}'}
    _load_disk()
    stored = 0
    with _LOCK:
        block = _DISK['entries'].setdefault(venue, {})
        block.pop('__market_list__', None)
        wanted = {_normalise(p) for p in pairs} if pairs else None
        for market in markets.values():
            symbol = market.get('symbol')
            if not symbol:
                continue
            if wanted is not None and _normalise(symbol) not in wanted:
                continue
            _store(venue, symbol, market)
            stored += 1
        _LAST_REFRESH[venue] = time.time()
        # The next live lookup must re-read the venue rather than a market
        # object captured before this refresh.
        _CACHE.pop(venue, None)
        _CACHE_AT.pop(venue, None)
    _save_disk()
    return {'ok': True, 'venue': venue, 'markets': stored, 'error': None,
            'fetched_at': time.time()}


def kind_of(exchange_id, pair, ttl_s=DEFAULT_TTL_S):
    """'spot' | 'swap' | 'future' | None (unknown -> caller must fail closed)."""
    meta = lookup(exchange_id, pair, ttl_s=ttl_s)
    if meta.get('error'):
        return None
    return meta.get('kind')


def is_derivative(exchange_id, pair, ttl_s=DEFAULT_TTL_S):
    """True / False / None. None means the venue did not answer: unknown."""
    kind = kind_of(exchange_id, pair, ttl_s=ttl_s)
    if kind is None:
        return None
    return kind in DERIVATIVE


def reset_cache():
    """Test hook: forget process and disk caches."""
    with _LOCK:
        _CACHE.clear()
        _CACHE_AT.clear()
        _DISK['loaded_at'] = None
        _DISK['entries'] = {}


def seed(exchange_id, pair, market, persist=True):
    """Test hook: write one market into the persisted cache."""
    venue = venue_for(exchange_id) or str(exchange_id).lower()
    _load_disk()
    with _LOCK:
        _store(venue, pair, {'symbol': market.get('symbol', pair),
                             'id': market.get('id'), 'spot': market.get('spot'),
                             'swap': market.get('swap'),
                             'future': market.get('future'),
                             'settle': market.get('settle')})
    if persist:
        _save_disk()
