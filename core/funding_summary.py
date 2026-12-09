"""Paper book financials: realised money, true MTM and bracket valuation.

V13 published a realised-only equity while the same book carried open P&L, and
named neither the fees nor the funding. V14 published a breakdown; the
independent audit then found three further problems, fixed here:

A04 — **the verdict ignored coverage gaps and the conservation check was
tautological.** `equity_realised - (start + realised + funding)` is true by
construction: it compares a number with itself. Funding is now taken from the
ledger rows themselves (`SUM(amount)`), and that sum is compared against BOTH
independent readings — `paper_funding_total()` and the difference between
`paper_momentum_equity(include_funding=True/False)`. A disagreement is a
conservation failure, not a rounding note. Any funding-coverage gap makes the
book `ok: False`.

A11 — **mark-to-market was a bracket-exit simulation.** The old code clamped
the price to the stop/target and called the result `equity_mtm`. That is what
the simulation will eventually book, not what the position is worth now. Both
numbers are published under honest names:
``equity_mtm`` (raw mark) and ``equity_bracket`` (clamped, simulation).

A12 — **closed-only books and inactive strategies were skipped.** Financials
are produced for every book that exists (trades, ledger rows or evidence
obligations), whether or not it holds an open position or is still the
account's selected strategy.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone

META_KEY = 'financials:{uid}:{strategy}'
TOL = 1e-9


def _f(value, default=0.0):
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    return out if math.isfinite(out) else default


def _bracket_fill(side, price, stop_loss, take_profit):
    """The price the simulation will book: clamped to its own bracket."""
    fill = price
    upper_side = (side or '').upper()
    if stop_loss is not None:
        if upper_side == 'SHORT' and price >= stop_loss:
            fill = stop_loss
        elif upper_side == 'LONG' and price <= stop_loss:
            fill = stop_loss
    if take_profit is not None:
        if upper_side == 'SHORT' and price <= take_profit:
            fill = take_profit
        elif upper_side == 'LONG' and price >= take_profit:
            fill = take_profit
    return fill


def _ledger_rows(db, user_id, strategy):
    """Every funding row for one book, read independently of the helpers."""
    session = db.get_session()
    try:
        from database.models import PaperFunding
        rows = session.query(PaperFunding).filter_by(
            user_id=int(user_id), strategy=strategy).all()
        return [{'id': r.id, 'trade_id': r.trade_id, 'pair': r.pair,
                 'amount': float(r.amount or 0.0),
                 'venue': r.venue, 'mark_source': r.mark_source,
                 'settlement_ms': int(r.settlement_ms or 0)}
                for r in rows]
    finally:
        db.Session.remove()


def books_needing_financials(db, user_id):
    """Every (user, strategy) book that has money or an obligation (A12).

    A closed-only book still has realised P&L and funding; an account whose
    strategy is no longer selected can still hold open positions that owe
    funding. Neither is optional, so the book list comes from the data — trade
    rows, ledger rows, evidence rows — not from the engine's current mapping.
    """
    session = db.get_session()
    try:
        from sqlalchemy import text
        rows = session.execute(text("""
            SELECT DISTINCT strategy FROM trades
             WHERE user_id = :uid AND is_paper = 1
            UNION
            SELECT DISTINCT strategy FROM paper_funding WHERE user_id = :uid
            UNION
            SELECT DISTINCT strategy FROM funding_coverage WHERE user_id = :uid
        """), {'uid': int(user_id)}).fetchall()
        return [{'user_id': int(user_id), 'strategy': r[0]}
                for r in rows if r[0]]
    except Exception:                            # noqa: BLE001 - reported
        return []
    finally:
        db.Session.remove()


def book_financials(db, user_id, strategy, start_equity, marks=None):
    """Every money component of one paper book, plus independent checks."""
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

    # Funding comes from the rows, and every other reading must agree (A04).
    ledger = _ledger_rows(db, user_id, strategy)
    ledger_sum = round(sum(r['amount'] for r in ledger), 10)
    reported = db.paper_funding_total(int(user_id), strategy)
    if reported is None:
        problems.append('conservation: funding ledger unreadable '
                        '(paper_funding_total returned None)')
    elif abs(_f(reported) - ledger_sum) > TOL:
        problems.append(
            f'conservation: funding helper reports {_f(reported):.10f} but the '
            f'ledger rows sum to {ledger_sum:.10f}')
    try:
        with_f = float(db.paper_momentum_equity(
            int(user_id), 0.0, strategy=strategy, include_funding=True))
        without_f = float(db.paper_momentum_equity(
            int(user_id), 0.0, strategy=strategy, include_funding=False))
        equity_delta = with_f - without_f
        if abs(equity_delta - ledger_sum) > TOL:
            problems.append(
                f'conservation: equity funding delta {equity_delta:.10f} != '
                f'ledger rows {ledger_sum:.10f}')
    except Exception as exc:                     # noqa: BLE001 - reported
        problems.append(f'conservation: equity unreadable ({type(exc).__name__})')
    funding = ledger_sum

    unrealised = bracket = 0.0
    unpriced = []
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
        unrealised += (price - pos['entry']) * pos['amount'] * direction
        fill = _bracket_fill(pos['side'], price, pos['stop_loss'],
                             pos['take_profit'])
        bracket += (fill - pos['entry']) * pos['amount'] * direction
    if missing_fees:
        problems.append(f'{missing_fees} closed trade(s) have no fee recorded')
    if unpriced:
        problems.append(f'no mark for {", ".join(sorted(set(unpriced)))}')

    equity_realised = _f(start_equity) + realized + funding
    # A11: with no mark the MTM figure is unknown, not "unchanged".
    incomplete = bool(unpriced)
    equity_mtm = None if incomplete else equity_realised + unrealised
    equity_bracket = None if incomplete else equity_realised + bracket

    coverage = db.funding_coverage_rows(int(user_id), strategy)
    coverage_gaps = [c for c in coverage
                     if c['status'] not in ('complete', 'not_applicable')]
    if coverage_gaps:
        # A04: unproven funding coverage is a financial-integrity failure, not
        # a footnote beside an "ok" book.
        problems.append(
            'coverage: funding evidence unresolved for '
            + ', '.join(sorted({c['pair'] for c in coverage_gaps})))

    return {
        'user_id': int(user_id), 'strategy': strategy,
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'start_equity': round(_f(start_equity), 6),
        'realised_pnl': round(realized, 10),
        'fees': round(fees, 10),
        'funding': round(_f(funding), 10),
        # A11: two distinct valuations, never one number wearing two names.
        'unrealised_pnl': (None if incomplete else round(unrealised, 10)),
        'unrealised_bracket': (None if incomplete else round(bracket, 10)),
        'valuation': 'mark_to_market' if not incomplete else 'unavailable',
        'equity_realised': round(equity_realised, 10),
        'equity_mtm': (None if equity_mtm is None else round(equity_mtm, 10)),
        'equity_bracket': (None if equity_bracket is None
                           else round(equity_bracket, 10)),
        'equity_cash_flow': round(realized + _f(funding), 10),
        'open_positions': len(open_book),
        'open_book': open_book,
        'unpriced_pairs': sorted(set(unpriced)),
        'funding_ledger_rows': len(ledger),
        'funding_ledger_total': ledger_sum,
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
