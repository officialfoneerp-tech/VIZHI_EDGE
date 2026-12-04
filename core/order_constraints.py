"""Exchange-minimum helpers for small accounts.

Small accounts fail not because a strategy is wrong but because a risk-sized
order is below the venue's minimum notional or amount step. These helpers make
that constraint explicit and testable; they do not place orders.
"""
from __future__ import annotations

import math

from ccxt import TICK_SIZE


def risk_notional(equity, risk_pct, stop_pct):
    """Notional that risks ``risk_pct`` of equity over a ``stop_pct`` move."""
    eq = float(equity)
    rp = max(0.0, float(risk_pct)) / 100.0
    sp = max(1e-12, float(stop_pct)) / 100.0
    return eq * rp / sp


def required_margin(notional, leverage):
    return float(notional) / max(1e-12, float(leverage))


def min_order_check(price, amount, limits, contract_size=1.0):
    """Return ``(ok, reasons)`` for the rounded order against market limits.

    ``limits`` is the ccxt-like mapping: ``{'amount': {'min': ...},
    'cost': {'min': ...}}``. Missing limits are treated as no constraint.
    ``amount`` is in contracts; Gate's BTC contract is 0.0001 BTC, so the
    price alone is not the notional of one contract.
    """
    price = float(price)
    amount = float(amount)
    contract_size = float(contract_size or 1.0)
    reasons = []
    if amount <= 0 or price <= 0:
        return False, ['non-positive order']
    amt_min = ((limits or {}).get('amount') or {}).get('min')
    cost_min = ((limits or {}).get('cost') or {}).get('min')
    if amt_min is not None and amount < float(amt_min):
        reasons.append(f'amount {amount:.10g} < min {float(amt_min):.10g}')
    notional = amount * price * contract_size
    if cost_min is not None and notional < float(cost_min):
        reasons.append(f'notional {notional:.6g} < min {float(cost_min):.6g}')
    return not reasons, reasons


def affordable_risk_pct(equity, price, limits, stop_pct, leverage=10.0,
                        margin_cap_pct=30.0, contract_size=1.0):
    """Largest risk % whose minimum viable order still fits the margin cap."""
    limits = limits or {}
    contract_size = float(contract_size or 1.0)
    amt_min = ((limits.get('amount') or {}).get('min')) or 0.0
    cost_min = ((limits.get('cost') or {}).get('min')) or 0.0
    min_notional = max(float(cost_min),
                       float(amt_min) * float(price) * contract_size)
    max_margin = float(equity) * float(margin_cap_pct) / 100.0
    max_notional = max_margin * float(leverage)
    if min_notional <= 0 or max_notional < min_notional:
        return 0.0
    # risk = notional * stop%; the largest notional the margin cap allows
    return 100.0 * max_notional * (float(stop_pct) / 100.0) / float(equity)


def _step_from_precision(precision, tick_size_mode=False):
    """ccxt ``precision.amount`` is either digit count or an explicit step.

    Which one it is depends on the exchange's ``precisionMode``: in TICK_SIZE
    mode the value IS the step (a step of 1.0 means whole contracts), while in
    the default DECIMAL_PLACES mode a value >= 1 is a digit count (3 -> 0.001).
    Reading a TICK_SIZE market with the digit-count heuristic turned a
    whole-contract step into a 0.1 step - orders 10x the intended size, all
    passing every minimum check because the minimum was read the same way.
    """
    if precision is None:
        return 0.0
    try:
        p = float(precision)
    except (TypeError, ValueError):
        return 0.0
    if p <= 0:
        return 0.0
    if tick_size_mode:
        return p
    if p >= 1:
        # A digit count (e.g. 3 -> 0.001). Large counts are not steps.
        return 10.0 ** (-int(p)) if int(p) <= 12 else 0.0
    return p


def market_rules_from_ccxt(exchange, symbol):
    """Per-pair execution rules from a ccxt market, or ``None`` if unknown.

    These are the constraints a live order is actually bound by: the amount
    step/precision, the minimum amount, the minimum cost and the contract size
    (one Gate BTC contract is 0.0001 BTC, so price alone is not the notional).
    A missing market returns ``None`` so the caller can record "rules unknown"
    rather than silently paper-filling an order the venue would reject.
    """
    try:
        market = exchange.market(symbol)
    except Exception:
        try:
            exchange.load_markets()
            market = exchange.market(symbol)
        except Exception:
            return None
    if not isinstance(market, dict) or not market:
        return None
    limits = market.get('limits') or {}
    amount_lim = limits.get('amount') or {}
    cost_lim = limits.get('cost') or {}
    precision = market.get('precision') or {}
    tick_mode = str(getattr(exchange, 'precisionMode', '')) == str(TICK_SIZE)
    rules = {
        'symbol': symbol,
        'amount_step': _step_from_precision(precision.get('amount'),
                                            tick_size_mode=tick_mode),
        'min_amount': float(amount_lim.get('min') or 0.0),
        'min_cost': float(cost_lim.get('min') or 0.0),
        'contract_size': float(market.get('contractSize') or 1.0),
        'active': market.get('active', True) is not False,
    }
    # A venue that reports NaN where a number belongs cannot be trusted to
    # bound the order: "rules unknown" is the only safe reading, and the caller
    # refuses entries rather than paper-filling an unbounded size.
    for key in ('amount_step', 'min_amount', 'min_cost', 'contract_size'):
        value = float(rules[key])
        if not math.isfinite(value):
            return None
        # A negative minimum or step is malformed, not "no constraint": treat
        # it as absent so it cannot silently disable the check it belongs to.
        if value < 0:
            rules[key] = 0.0
    return rules


def apply_order_rules(amount, price, rules):
    """Round ``amount`` down to the venue step and check its minimums.

    Returns ``(amount, ok, reasons)``. The amount is floored, never rounded up:
    rounding up would risk more than the plan. A floored order that no longer
    meets a minimum is rejected instead of being bumped, because bumping is how
    a "0.5 % risk" book silently takes 3 % risk on a small account.
    """
    amount = float(amount)
    price = float(price)
    rules = rules or {}
    reasons = []
    if amount <= 0 or price <= 0:
        return 0.0, False, ['non-positive order']
    if not (math.isfinite(amount) and math.isfinite(price)):
        return 0.0, False, ['non-finite order']
    step = float(rules.get('amount_step') or 0.0)
    if not math.isfinite(step) or step < 0:
        return 0.0, False, ['unusable venue amount step']
    if step > 0:
        # Guard against float dust: 0.3/0.1 = 2.9999999999999996 floors to 2.
        n = int((amount / step) + 1e-9)
        amount = round(n * step, 12)
    if rules.get('active') is False:
        reasons.append('market inactive')
    ok, why = min_order_check(price, amount, {
        'amount': {'min': rules.get('min_amount')},
        'cost': {'min': rules.get('min_cost')}}, rules.get('contract_size', 1.0))
    reasons.extend(why)
    return amount, not reasons, reasons


def stop_vs_liquidation(entry, stop, side, leverage, mmr=0.005, buffer=0.2):
    """``(ok, reason)``: does the stop fire before the liquidation price?

    Isolated one-way estimate: ``entry - liq = entry * (1/L - mmr)`` for a LONG
    (mirrored for a SHORT). The stop must sit inside a buffer of that distance
    (``buffer`` 0.2 means "no further than 80 % of the way to liquidation").

    Skipped - and therefore ``ok`` - when leverage is 1x or less (the estimate
    degenerates) or the buffer is turned off with 0, exactly as the live path
    has always behaved. Anything unusable (non-finite, non-positive distance)
    fails closed: a stop that cannot be PROVEN to fire first is not placed.

    This is the single implementation used by both the live and paper entry
    paths; two copies of this arithmetic is how a paper book ends up taking a
    trade the live account would refuse.
    """
    try:
        entry = float(entry)
        stop = float(stop)
        lev = float(leverage)
        buf = float(buffer)
        mmr = float(mmr if mmr is not None else 0.005)
    except (TypeError, ValueError):
        return False, 'unusable liquidation inputs'
    import math
    if not all(math.isfinite(x) for x in (entry, stop, lev, buf, mmr)):
        return False, 'unusable liquidation inputs'
    if lev <= 1.0 or buf <= 0:
        return True, None
    side = str(side).upper()
    liq_dist = entry * (1.0 / lev - mmr)
    if side == 'LONG':
        stop_dist = entry - stop
    elif side == 'SHORT':
        stop_dist = stop - entry
    else:
        return False, f'unknown side {side!r}'
    # liq_dist <= 0 puts liquidation at or past the entry, so every stop is
    # inside the buffer and the entry must be held.
    if liq_dist <= 0:
        return False, 'liquidation at or past entry'
    if stop_dist <= 0:
        return False, 'stop on the wrong side of entry'
    if stop_dist > (1.0 - buf) * liq_dist:
        return False, (f'stop {stop_dist:.6g} > {1.0 - buf:.0%} of liquidation '
                       f'distance {liq_dist:.6g} at {lev:g}x')
    return True, None


def concurrent_stop_risk_dollars(rows):
    """``(total_dollar_risk, unmeasurable)`` for open and resting positions.

    A position's dollar risk is ``amount x |entry - stop|`` - the money it
    loses if its stop fires, fixed when it was opened. Resting entries count
    too: a resting limit is an intention that holds its slot, side and risk.

    ``unmeasurable`` counts positions whose risk cannot be computed (no stop,
    unusable numbers). The caller must treat that as "the cap cannot be
    proven to hold" and refuse new risk - a silent skip here would be exactly
    the hole this check exists to close.
    """
    total = 0.0
    unmeasurable = 0
    for t in rows or []:
        try:
            entry = float(getattr(t, 'entry_price', 0) or 0)
            amount = float(getattr(t, 'amount', 0) or 0)
        except (TypeError, ValueError):
            unmeasurable += 1
            continue
        stop = getattr(t, 'stop_loss', None)
        if stop is None:
            stop = getattr(t, 'original_stop_loss', None)
        try:
            stop = float(stop) if stop is not None else None
        except (TypeError, ValueError):
            stop = None
        if (not (entry > 0 and amount > 0) or stop is None
                or not all(math.isfinite(v) for v in (entry, stop, amount))):
            unmeasurable += 1
            continue
        total += abs(entry - stop) * amount
    return total, unmeasurable
