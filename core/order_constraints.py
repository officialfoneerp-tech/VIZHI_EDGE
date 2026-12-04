"""Exchange-minimum helpers for small accounts.

Small accounts fail not because a strategy is wrong but because a risk-sized
order is below the venue's minimum notional or amount step. These helpers make
that constraint explicit and testable; they do not place orders.
"""
from __future__ import annotations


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
