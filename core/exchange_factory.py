"""Which exchange adapter a user's runtime gets.

The platform still has ONE market-data exchange (`exchange:` in config.yaml).
Execution is per user: each account has exactly one active exchange
connection, and its orders go through that exchange's adapter.

    binance  -> core.exchange_handler.ExchangeHandler   (unchanged)
    gateio   -> core.gateio_handler.GateioHandler

Any other exchange has no execution adapter and is never handed to the
engine for real-money trading.
"""
import json
import logging
import os

logger = logging.getLogger(__name__)

# Exchanges with a real-money execution adapter in this release.
EXECUTION_EXCHANGES = ('binance', 'gateio')


# Adapters that stay OFF for real money until an operator switches them on,
# by naming the exchange in `live_enabled_exchanges` (platform config) or
# LIVE_ENABLED_EXCHANGES (environment, comma separated). Gate.io is opt-in
# until its adapter has been validated against Gate.io itself with
# authenticated requests.
OPT_IN_EXCHANGES = ('gateio',)


# Display names used in alerts and logs. dashboard/accounts.py carries the
# same labels for the UI (it cannot be imported here: the dashboard imports
# core, not the other way round), and a test pins the two equal so they cannot
# drift apart.
EXCHANGE_LABELS = {'binance': 'Binance', 'mexc': 'MEXC', 'gateio': 'Gate.io'}


def has_execution_adapter(exchange_id):
    return exchange_id in EXECUTION_EXCHANGES


def exchange_label(exchange):
    """Display label for an exchange id OR an ExchangeHandler, else None.

    None when nothing identifiable was passed: a card must say nothing about
    the venue rather than guess one, and a paper trade has no venue at all.
    """
    ex_id = getattr(exchange, 'exchange_id', None)
    if ex_id is None:
        # Only a handler or a plain id can name a venue. Anything else (an
        # object with no exchange_id) must produce no label rather than a
        # stringified repr.
        ex_id = exchange if isinstance(exchange, str) else None
    ex_id = str(ex_id or '').strip().lower()
    if not ex_id:
        return None
    return EXCHANGE_LABELS.get(ex_id) or ex_id.title()


def enabled_opt_in_exchanges(config=None):
    out = set()
    for raw in ((config or {}).get('live_enabled_exchanges') or []):
        out.add(str(raw).strip().lower())
    for raw in (os.environ.get('LIVE_ENABLED_EXCHANGES') or '').split(','):
        if raw.strip():
            out.add(raw.strip().lower())
    return out


def live_execution_enabled(exchange_id, config=None):
    """True when real orders may be sent to `exchange_id` on this platform."""
    if not has_execution_adapter(exchange_id):
        return False
    return exchange_id not in OPT_IN_EXCHANGES or exchange_id in enabled_opt_in_exchanges(config)


def user_exchange_id(db, user_id, default='binance'):
    """Exchange of this user's ONE active connection, read from the account
    registry (`excred:<uid>` in bot_state). A key stored before the registry
    existed belongs to the platform exchange (`default`)."""
    try:
        raw = db.get_meta(f'excred:{int(user_id)}')
        if raw:
            exchange = (json.loads(raw) or {}).get('x')
            if exchange:
                return str(exchange)
    except Exception as e:
        logger.warning(f"[user {user_id}] exchange registry unreadable ({type(e).__name__}) "
                       f"- using {default}")
    return default


def selected_exchange_id(db, user_id):
    """The venue this account PICKED in the UI (`exsel:<uid>`), or None.

    A selection is not a connection: it is stored before any key exists, which
    is exactly the case a credentialless paper account is in."""
    try:
        raw = db.get_meta(f'exsel:{int(user_id)}')
        return str(raw).strip().lower() or None if raw else None
    except Exception as e:
        logger.warning(f"[user {user_id}] exchange selection unreadable "
                       f"({type(e).__name__})")
        return None


def paper_exchange_id(db, user_id, default='binance'):
    """The venue a PAPER runtime must trade - which is NOT always the
    platform's.

    1. the venue of the account's active connection (`excred:<uid>`), because
       a connected key names the venue the owner is looking at; else
    2. the venue the account selected (`exsel:<uid>`), which is the only
       signal a credentialless paper account can give; else
    3. the platform exchange, exactly as before.

    Without step 2 a paper account that chose Gate.io silently traded Binance
    data: different prices, different stops, and a record of trades that were
    never available on the venue the owner was watching.
    """
    connected = user_exchange_id(db, user_id, None)
    if connected:
        return connected
    return selected_exchange_id(db, user_id) or default


def build_exchange_handler(config, exchange_id=None, **kwargs):
    """The adapter for `exchange_id` (default: the config's own exchange)."""
    exchange_id = exchange_id or (config or {}).get('exchange', 'binance')
    if exchange_id == 'gateio':
        from core.gateio_handler import GateioHandler
        return GateioHandler(config, **kwargs)
    from core.exchange_handler import ExchangeHandler
    cfg = config
    if (config or {}).get('exchange', 'binance') != exchange_id:
        cfg = dict(config or {})
        cfg['exchange'] = exchange_id
    return ExchangeHandler(cfg, **kwargs)
