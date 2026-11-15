"""Exchange errors normalised into the platform's internal categories.

One vocabulary for every exchange, so nothing above the adapter has to know
what Binance or Gate.io calls a failure. The raw exchange text is NEVER part
of the result: it belongs in the server log only (it can carry request
details, order ids and account internals).

    authentication        key / signature / IP / permission refused
    insufficient_margin   not enough balance or margin for the order
    invalid_precision     price or size not on the exchange's tick / step
    invalid_quantity      size below the minimum or above the maximum
    invalid_order         any other definitive order rejection
    order_not_found       the exchange definitively does not know the order
    rate_limit            throttled
    network               temporary network error / timeout (state unknown)
    exchange_unavailable  exchange down, busy or in maintenance (state unknown)
    unknown               anything else
"""
import re

import ccxt

AUTHENTICATION = 'authentication'
INSUFFICIENT_MARGIN = 'insufficient_margin'
INVALID_PRECISION = 'invalid_precision'
INVALID_QUANTITY = 'invalid_quantity'
INVALID_ORDER = 'invalid_order'
ORDER_NOT_FOUND = 'order_not_found'
RATE_LIMIT = 'rate_limit'
NETWORK = 'network'
EXCHANGE_UNAVAILABLE = 'exchange_unavailable'
UNKNOWN = 'unknown'

CATEGORIES = (AUTHENTICATION, INSUFFICIENT_MARGIN, INVALID_PRECISION, INVALID_QUANTITY,
              INVALID_ORDER, ORDER_NOT_FOUND, RATE_LIMIT, NETWORK, EXCHANGE_UNAVAILABLE, UNKNOWN)

# After these the order's real state is NOT known: it may or may not exist on
# the exchange. Callers must never retry-create on them.
AMBIGUOUS = (RATE_LIMIT, NETWORK, EXCHANGE_UNAVAILABLE, UNKNOWN)

# Safe, fixed sentences. `{exchange}` is the exchange label.
MESSAGES = {
    AUTHENTICATION: '{exchange} rejected the API key or its permissions.',
    INSUFFICIENT_MARGIN: '{exchange} reports insufficient margin for this order.',
    INVALID_PRECISION: 'The order price or size does not match the {exchange} tick or step size.',
    INVALID_QUANTITY: 'The order size is outside what {exchange} accepts for this market.',
    INVALID_ORDER: '{exchange} rejected the order.',
    ORDER_NOT_FOUND: '{exchange} does not know this order.',
    RATE_LIMIT: '{exchange} is limiting requests right now.',
    NETWORK: '{exchange} could not be reached.',
    EXCHANGE_UNAVAILABLE: '{exchange} is temporarily unavailable.',
    UNKNOWN: '{exchange} returned an error.',
}

# Gate.io APIv4 error labels (https://www.gate.com/docs/developers/apiv4/en/#label-list).
# The label is authoritative where present: the installed ccxt does not know
# every label (AUTO_ORDER_NOT_FOUND, for one, reaches us as a bare
# ExchangeError), so the class alone is not enough.
_GATE_LABELS = {
    AUTHENTICATION: {'INVALID_CREDENTIALS', 'INVALID_KEY', 'IP_FORBIDDEN', 'READ_ONLY',
                     'INVALID_SIGNATURE', 'MISSING_REQUIRED_HEADER', 'REQUEST_EXPIRED',
                     'ACCOUNT_LOCKED', 'FORBIDDEN', 'SUB_ACCOUNT_LOCKED', 'USER_NOT_FOUND'},
    INSUFFICIENT_MARGIN: {'FUTURES_BALANCE_NOT_ENOUGH', 'BALANCE_NOT_ENOUGH',
                          'MARGIN_BALANCE_NOT_ENOUGH', 'INSUFFICIENT_AVAILABLE',
                          'TRADE_RESTRICTED', 'RISK_LIMIT_EXCEEDED'},
    INVALID_PRECISION: {'INVALID_PRECISION'},
    INVALID_QUANTITY: {'SIZE_TOO_LARGE', 'SIZE_TOO_SMALL', 'AMOUNT_TOO_LITTLE', 'AMOUNT_TOO_MUCH',
                       'QUANTITY_NOT_ENOUGH'},
    ORDER_NOT_FOUND: {'ORDER_NOT_FOUND', 'AUTO_ORDER_NOT_FOUND', 'CLIENT_ID_NOT_FOUND'},
    RATE_LIMIT: {'TOO_FAST', 'TOO_MANY_REQUESTS'},
    EXCHANGE_UNAVAILABLE: {'INTERNAL', 'SERVER_ERROR', 'TOO_BUSY'},
    INVALID_ORDER: {'ORDER_CLOSED', 'ORDER_CANCELLED', 'ORDER_FINISHED', 'LIQUIDATE_IMMEDIATELY',
                    'LEVERAGE_TOO_HIGH', 'LEVERAGE_TOO_LOW', 'POSITION_EMPTY', 'PRICE_TOO_DEVIATED',
                    'PRICE_OVER_LIQUIDATION', 'PRICE_OVER_BANKRUPT', 'INCREASE_POSITION',
                    'CONTRACT_IN_DELISTING', 'CONTRACT_NOT_FOUND', 'CONTRACT_NO_COUNTER',
                    'POSITION_IN_LIQUIDATION', 'POSITION_IN_CLOSE', 'POSITION_CROSS_MARGIN',
                    'AUTO_TRIGGER_PRICE_LESS_LAST', 'AUTO_TRIGGER_PRICE_GREATE_LAST',
                    'AUTO_INVALID_PARAM_TRIGGER', 'INVALID_PARAM_VALUE', 'INVALID_ARGUMENT',
                    'INVALID_REQUEST_BODY', 'MISSING_REQUIRED_PARAM', 'BAD_REQUEST',
                    'POC_FILL_IMMEDIATELY', 'ORDER_POC_IMMEDIATE', 'TOO_MANY_ORDERS',
                    'REPEATED_CREATION', 'POSITION_HOLDING', 'NO_CHANGE'},
}
_GATE_LABEL_TO_CATEGORY = {label: cat for cat, labels in _GATE_LABELS.items() for label in labels}

_LABEL_RE = re.compile(r'"label"\s*:\s*"([A-Za-z0-9_]+)"')


def gate_error_label(exc):
    """The Gate.io `label` carried by an exception, or None."""
    m = _LABEL_RE.search(str(exc) or '')
    return m.group(1) if m else None


def classify_exchange_error(exc, exchange_id=None):
    """Internal category for an exception raised by an exchange client."""
    if exchange_id in ('gateio', 'gate'):
        label = gate_error_label(exc)
        if label and label.upper() in _GATE_LABEL_TO_CATEGORY:
            return _GATE_LABEL_TO_CATEGORY[label.upper()]

    if isinstance(exc, ccxt.OrderNotFound):
        return ORDER_NOT_FOUND
    if isinstance(exc, (ccxt.AuthenticationError, ccxt.PermissionDenied)):
        return AUTHENTICATION        # includes AccountSuspended / AccountNotEnabled
    if isinstance(exc, ccxt.InsufficientFunds):
        return INSUFFICIENT_MARGIN
    if isinstance(exc, (ccxt.RateLimitExceeded, ccxt.DDoSProtection)):
        return RATE_LIMIT
    if isinstance(exc, (ccxt.ExchangeNotAvailable, ccxt.OnMaintenance)):
        return EXCHANGE_UNAVAILABLE
    if isinstance(exc, (ccxt.NetworkError, TimeoutError, ConnectionError)):
        return NETWORK
    if isinstance(exc, ccxt.InvalidOrder):
        return INVALID_ORDER
    if isinstance(exc, (ccxt.BadRequest, ccxt.BadSymbol)):
        return INVALID_ORDER
    return UNKNOWN


def is_order_not_found(exc, exchange_id=None):
    """True only for a DEFINITIVE 'the exchange does not know this order'."""
    return classify_exchange_error(exc, exchange_id) == ORDER_NOT_FOUND


def safe_error_message(category, exchange_label='The exchange'):
    """A fixed sentence for a category - never the exchange's own text."""
    return MESSAGES.get(category, MESSAGES[UNKNOWN]).format(exchange=exchange_label)
