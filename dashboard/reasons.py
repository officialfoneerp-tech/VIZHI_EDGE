"""Plain-language text for the engine's signal rejection codes.

The engine stores raw codes in signal_events.rejection_reason, e.g.
`MARGIN_PER_TRADE_CAP (needs $2.58)` or `MAX_OPEN (5)`. Those stay as they
are in the database and the logs (admins and debugging need them); the
dashboard shows subscribers the sentence from `plain_reason()` instead.

Codes are taken from core/supply_demand*.py. An unknown code gets a neutral
sentence - never the raw text, which for EXCHANGE_REJECTED carries the
exchange's own error message.
"""
import re

_NEEDS = re.compile(r'\(needs \$([0-9]+(?:\.[0-9]+)?)\)')
_PAREN = re.compile(r'\(([^)]*)\)')

GENERIC = 'Skipped by the bot\'s safety and risk rules.'

# code -> sentence; {needs} / {arg} are filled from the raw text when present
REASONS = {
    'MARGIN_PER_TRADE_CAP': ('Skipped: this trade would need {needs}, more than the '
                             'per-trade margin limit allows.'),
    'MARGIN_CAP': ('Skipped: the total margin limit is reached — open positions and resting '
                   'orders already use it.'),
    'INSUFFICIENT_AVAILABLE_MARGIN': ('Skipped: not enough free margin on Binance after the '
                                      'safety reserve.'),
    'MARGIN_SNAPSHOT_UNAVAILABLE': ('Skipped: the bot could not read your margin from Binance, '
                                    'so it placed nothing to stay safe.'),
    'MAX_OPEN': 'Skipped: the maximum number of open trades{arg_of} is already reached.',
    'SAME_SIDE_CAP': ('Skipped: enough trades in this direction are already open{arg_of} - '
                      'the bot spreads risk across longs and shorts.'),
    'MIN_NOTIONAL': 'Skipped: the trade would be smaller than the minimum order size.',
    'MIN_NOTIONAL_AFTER_MARGIN_CAP': ('Skipped: within the margin limit the trade would be '
                                      'smaller than the minimum order size.'),
    'ZERO_RISK': 'Skipped: the signal had no valid stop distance.',
    'NO_REWARD_OR_RISK': 'Skipped: the signal had no valid stop or target distance.',
    'ZERO_AMOUNT': 'Skipped: the position size worked out to zero.',
    'INVALID_AMOUNT': ('Skipped: the calculated trade amount was invalid, so the entry was '
                       'blocked.'),
    'RR_RANKING': 'Skipped: better-ranked signals took the available slots.',
    'BUSY_PAIR': 'Skipped: there is already a position or order on this pair.',
    'RISK_REJECTED': 'Skipped by your risk rules.',
    'STOPPED_ON_ENTRY': 'Skipped: price had already passed the stop.',
    'LIQ_TOO_CLOSE': ('Skipped: at this leverage the stop would sit too close to the '
                      'liquidation price.'),
    'NO_MARKET_RULES': ('Skipped: this pair\'s exchange rules could not be read, so no '
                        'size can be proven to be one the venue would accept.'),
    'ORDER_RULES': ('Skipped: the size would break the exchange\'s minimum amount or '
                    'minimum order value.'),
    'PAPER_MARGIN_CAP_AFTER_RULES': ('Skipped: once rounded to the exchange step, the '
                                     'trade no longer fits the margin limit.'),
    'TOTAL_STOP_RISK': ('Skipped: the stops already open would lose too much of the '
                        'account if they all fired together.'),
    'TOTAL_STOP_RISK_UNKNOWN': ('Skipped: an open position has no measurable stop, so the '
                                'total-risk cap cannot be proven.'),
    'PAPER_MARGIN_CAP': ('Skipped: the paper account\'s margin limit is reached — open '
                         'positions and resting orders already use it.'),
    'LEVERAGE_SETUP_FAILED': 'Not placed: Binance did not accept the leverage setting for this pair.',
    'ORDER_RETURNED_NONE': 'Not placed: Binance did not confirm the order.',
    'EXCHANGE_REJECTED': 'Not placed: Binance rejected the order.',
    'DB_LOG_TRADE_FAILED': 'Not placed: an internal error occurred. It has been logged.',
    'DB_CREATE_PENDING_FAILED': 'Not placed: an internal error occurred. It has been logged.',
}


def reason_code(raw):
    """The bare code: 'MARGIN_CAP (needs $3.10)' -> 'MARGIN_CAP',
    'EXCHANGE_REJECTED: <exchange text>' -> 'EXCHANGE_REJECTED'."""
    if not raw:
        return None
    m = re.match(r'\s*([A-Z][A-Z0-9_]+)', str(raw))
    return m.group(1) if m else None


def plain_reason(raw):
    """User-facing sentence for a raw rejection reason, or None for no reason."""
    if not raw:
        return None
    code = reason_code(raw)
    template = REASONS.get(code)
    if not template:
        return GENERIC
    text = str(raw)
    needs = _NEEDS.search(text)
    if code == 'MARGIN_PER_TRADE_CAP' and not needs:
        return 'Skipped: this trade would need more margin than the per-trade margin limit allows.'
    needs_txt = f'${float(needs.group(1)):.2f} of margin' if needs else 'more margin'
    arg = None
    if code in ('MAX_OPEN', 'SAME_SIDE_CAP'):
        m = _PAREN.search(text)
        if m and m.group(1).strip().isdigit():
            arg = m.group(1).strip()
    return template.format(needs=needs_txt, arg_of=f' ({arg})' if arg else '')
