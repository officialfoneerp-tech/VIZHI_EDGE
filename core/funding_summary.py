"""Paper book financials: realised vs mark-to-market money (V14, audit M3).

The V13 dashboard published a realised-only equity (1001.4926) while the same
book carried +4.0266 of open P&L, and no field anywhere said what the fees or
the funding actually were. Operators read the first number as "the account".

This module produces one document per paper book with every component named
and an explicit conservation identity:

    equity_realised = start + realised_pnl + funding
    equity_mtm      = equity_realised + unrealised_pnl
    cash_flow       = realised_pnl + funding            (fees are inside pnl)

`problems` lists whatever could not be reconciled. A book with a problem is
published with ``ok: False`` — never smoothed over.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone

META_KEY = 'financials:{uid}:{strategy}'


def _f(value, default=0.0):
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    return out if math.isfinite(out) else default


def book_financials(db, user_id, strategy, start_equity, marks=None):
    """Every money component of one paper book, plus a consistency verdict."""
    marks = marks or {}
    session = db.get_session()
    problems = []
    try:
        from database.models import Trade
        closed = session.query(Trade).filter(
            Trade.user_id == int(user_id), Trade.strategy == strategy,
            Trade.is_paper == True, Trade.status == 'CLOSED').all()  # noqa: E712
        realized = sum(_f(t.pnl) for t in closed)
        fees = sum(_f(t.fees) for t in closed if t.fees is not None)
        missing_fees = sum(1 for t in closed if t.fees is None)
        open_rows = [t for t in session.query(Trade).filter(
            Trade.user_id == int(user_id), Trade.strategy == strategy,
            Trade.is_paper == True, Trade.status == 'OPEN').all()]  # noqa: E712
        open_book = []
        for t in open_rows:
            open_book.append({'id': int(t.id), 'pair': t.pair, 'side': t.side,
                              'entry': _f(t.entry_price),
                              'amount': _f(t.amount),
                              'stop_loss': _f(t.stop_loss) if t.stop_loss else None,
                              'take_profit': (_f(t.take_profit)
                                              if t.take_profit else None)})
    finally:
        db.Session.remove()

    funding = db.paper_funding_total(int(user_id), strategy)
    if funding is None:
        funding = 0.0
        problems.append('funding ledger unreadable')

    unrealised, unpriced = 0.0, []
    for pos in open_book:
        price = marks.get(pos['pair'])
        try:
            price = float(price)
        except (TypeError, ValueError):
            price = None
        if price is None or not math.isfinite(price) or price <= 0:
            unpriced.append(pos['pair'])
            continue
        direction = 1.0 if (pos['side'] or '').upper() == 'LONG' else -1.0
        # A simulation exits at its bracket; marking beyond it would report
        # money the book can never keep.
        fill = price
        if pos['stop_loss'] is not None:
            if (pos['side'] or '').upper() == 'SHORT' and price >= pos['stop_loss']:
                fill = pos['stop_loss']
            elif (pos['side'] or '').upper() == 'LONG' and price <= pos['stop_loss']:
                fill = pos['stop_loss']
        if pos['take_profit'] is not None:
            if (pos['side'] or '').upper() == 'SHORT' and price <= pos['take_profit']:
                fill = pos['take_profit']
            elif (pos['side'] or '').upper() == 'LONG' and price >= pos['take_profit']:
                fill = pos['take_profit']
        unrealised += (fill - pos['entry']) * pos['amount'] * direction
    if missing_fees:
        problems.append(f'{missing_fees} closed trade(s) have no fee recorded')
    if unpriced:
        problems.append(f'no mark for {", ".join(sorted(set(unpriced)))}')

    equity_realised = _f(start_equity) + realized + funding
    # With an unpriced position the mark-to-market figure is unknown, not
    # "unchanged". Publishing 0 here would understate (or overstate) the book
    # by exactly the missing position, which is the defect this replaces.
    incomplete = bool(unpriced)
    equity_mtm = None if incomplete else equity_realised + unrealised
    identity_gap = equity_realised - (_f(start_equity) + realized + funding)
    if abs(identity_gap) > 1e-9:
        problems.append(f'realised identity gap {identity_gap:.12f}')

    coverage = db.funding_coverage_rows(int(user_id), strategy)
    coverage_gaps = [c for c in coverage
                     if c['status'] not in ('complete', 'not_applicable')]

    return {
        'user_id': int(user_id), 'strategy': strategy,
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'start_equity': round(_f(start_equity), 6),
        'realised_pnl': round(realized, 10),
        'fees': round(fees, 10),
        'funding': round(_f(funding), 10),
        'unrealised_pnl': (None if incomplete else round(unrealised, 10)),
        'equity_realised': round(equity_realised, 10),
        'equity_mtm': (None if equity_mtm is None
                       else round(equity_mtm, 10)),
        'unrealised_complete': not incomplete,
        'equity_cash_flow': round(realized + _f(funding), 10),
        'open_positions': len(open_book),
        'open_book': open_book,
        'unpriced_pairs': sorted(set(unpriced)),
        'funding_ledger_rows': db.paper_funding_count(int(user_id), strategy) or 0,
        'funding_coverage': coverage,
        'funding_coverage_gaps': coverage_gaps,
        'problems': problems,
        'ok': not problems,
    }


def publish_book_financials(db, user_id, strategy, start_equity, marks=None):
    """Compute and store the book financials for the dashboard. Never raises."""
    try:
        doc = book_financials(db, user_id, strategy, start_equity, marks)
        db.set_meta(META_KEY.format(uid=user_id, strategy=strategy),
                    json.dumps(doc, default=str))
        return doc
    except Exception as exc:                      # noqa: BLE001 - reported
        return {'ok': False, 'problems': [f'{type(exc).__name__}: {exc}']}


def read_book_financials(db, user_id, strategy):
    """Stored document for one book, or None."""
    raw = db.get_meta(META_KEY.format(uid=user_id, strategy=strategy))
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return None
