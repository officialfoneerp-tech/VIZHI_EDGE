"""Exact, normalized execution evidence for the live futures book."""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation


class IncompleteSettlement(ValueError):
    """The available venue history cannot prove a complete settlement."""


@dataclass(frozen=True)
class Execution:
    event_id: str
    order_id: str
    timestamp: int
    side: str
    quantity: Decimal
    price: Decimal
    fee: Decimal


def _decimal(value):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise IncompleteSettlement('invalid decimal in venue history') from None
    if not number.is_finite():
        raise IncompleteSettlement('non-finite decimal in venue history')
    return number


def executions(rows, order_ids, quote):
    """Retain only assigned orders and require all execution and fee fields."""
    by_id = {}
    for row in rows:
        order_id = str(row.get('order') or '')
        if order_id not in order_ids:
            continue
        event_id = str(row.get('id') or '')
        side = row.get('side')
        timestamp = row.get('timestamp')
        if not event_id or side not in ('buy', 'sell') or not isinstance(timestamp, int):
            raise IncompleteSettlement('assigned fill lacks identity, side or execution time')
        raw = row.get('info') or {}
        amount = _decimal(row.get('exact_base_quantity', raw.get('qty', row.get('amount'))))
        price = _decimal(raw.get('price', row.get('price')))
        if amount <= 0 or price <= 0:
            raise IncompleteSettlement('assigned fill has non-positive amount or price')
        charges = row.get('fees') or ([row['fee']] if row.get('fee') else [])
        if raw.get('commission') is not None and raw.get('commissionAsset'):
            charges = [{'cost': raw['commission'], 'currency': raw['commissionAsset']}]
        if not charges:
            raise IncompleteSettlement('actual fill fee is unavailable')
        fee = Decimal(0)
        for charge in charges:
            cost = _decimal(charge.get('cost'))
            if cost and charge.get('currency') != quote:
                raise IncompleteSettlement('fee requires a verified conversion to settlement currency')
            fee += cost
        fill = Execution(event_id, order_id, timestamp, side, amount, price, fee)
        if event_id in by_id and by_id[event_id] != fill:
            raise IncompleteSettlement('conflicting payloads for one fill ID')
        by_id[event_id] = fill
    return list(by_id.values())


def summarize(fills, direction):
    enter = 'buy' if direction == 'LONG' else 'sell'
    available = Decimal(0)
    entry_quantity = exit_quantity = Decimal(0)
    entry_notional = exit_notional = fees = Decimal(0)
    opened_at = closed_at = None
    for fill in sorted(fills, key=lambda x: (x.timestamp, x.side != enter)):
        fees += fill.fee
        if fill.side == enter:
            opened_at = fill.timestamp if opened_at is None else opened_at
            available += fill.quantity
            entry_quantity += fill.quantity
            entry_notional += fill.quantity * fill.price
        else:
            closed_at = fill.timestamp
            available -= fill.quantity
            exit_quantity += fill.quantity
            exit_notional += fill.quantity * fill.price
            if available < 0:
                raise IncompleteSettlement('exit exceeds known open quantity')
    if not entry_quantity or not exit_quantity or available != 0:
        raise IncompleteSettlement('entry and exit fill quantities do not reconcile')
    direction_sign = 1 if enter == 'buy' else -1
    gross = (exit_notional - entry_notional) * direction_sign
    return exit_notional / exit_quantity, gross, fees, opened_at, closed_at


def funding_events(rows, pair, opened_at, closed_at, quote):
    by_id = {}
    for row in rows:
        if row.get('symbol', '').split(':', 1)[0] != pair:
            continue
        timestamp = row.get('timestamp')
        if not isinstance(timestamp, int):
            raise IncompleteSettlement('funding record lacks settlement time')
        if not opened_at < timestamp <= closed_at:
            continue
        eid = str(row.get('id') or '')
        if not eid or (row.get('currency') or row.get('code')) != quote:
            raise IncompleteSettlement('funding record lacks identity or has unconverted currency')
        raw = row.get('info') or {}
        entry = (timestamp, _decimal(raw.get('income', raw.get('change', row.get('amount')))))
        if eid in by_id and by_id[eid] != entry:
            raise IncompleteSettlement('conflicting payloads for one funding event')
        by_id[eid] = entry
    return by_id


def require_funding(schedule, cash, fills, direction, opened_at, closed_at):
    """Require one account cash posting for each nonzero observed settlement."""
    if schedule is None:
        raise IncompleteSettlement('public funding schedule unavailable')
    expected = {}
    enter = 'buy' if direction == 'LONG' else 'sell'
    for event in schedule:
        timestamp = event.get('timestamp')
        if not isinstance(timestamp, int):
            raise IncompleteSettlement('invalid public funding settlement timestamp')
        if not opened_at < timestamp <= closed_at:
            continue
        rate = _decimal(event.get('fundingRate'))
        if timestamp in expected and expected[timestamp] != rate:
            raise IncompleteSettlement('conflicting public funding schedule')
        if any(fill.timestamp == timestamp for fill in fills):
            raise IncompleteSettlement('cannot order fill and settlement at the same timestamp')
        quantity = sum((fill.quantity if fill.side == enter else -fill.quantity
                        for fill in fills if fill.timestamp < timestamp), Decimal(0))
        if quantity and rate:
            expected[timestamp] = rate
    for timestamp in expected:
        if sum(1 for paid_at, _ in cash.values() if paid_at == timestamp) != 1:
            raise IncompleteSettlement('scheduled funding cash posting not yet verified')
