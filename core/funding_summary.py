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

V14.2 (second independent audit) found two more:

B03 — **marks were not scoped to an instrument.** A single price per pair was
applied to every position holding that pair, whatever venue it was opened on,
so a Gate.io position could be valued at a Binance price (they differ by double
digits in the tail). Marks are now resolved with identity: a trade-id mark
first, then `(venue, pair)`, then a pair-keyed mapping that explicitly declares
the same venue. A bare pair price has no provenance and is refused, never
substituted; so is a mark for another venue.

B04 — **missing funding evidence passed as "nothing to check".** The verdict
only looked at coverage rows that happened to exist, so an empty
`funding_coverage` table read as complete, and an unreadable one (the reader
returns `[]` on error) read as "no gaps". Coverage state is now classified:
`present`, `missing`, `stale`, `unreadable` or `not_applicable` (spot only).
It is judged per `(venue, pair)` obligation, so one fresh row cannot excuse a
second pair with no row, an old row, or another venue's row; freshness is the
oldest relevant row. Only `not_applicable` may pass without evidence.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone

META_KEY = 'financials:{uid}:{strategy}'
TOL = 1e-9
# Coverage evidence older than this is not evidence (B04). The engine refreshes
# it every settlement pass; 26 h tolerates a missed daily pass and a restart.
COVERAGE_MAX_AGE_MS = 26 * 3600 * 1000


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


def _canon_venue(value):
    try:
        from core.paper_funding import venue_for_exchange
        return venue_for_exchange(value) if value else None
    except Exception:                             # noqa: BLE001 - reported
        return (str(value).lower() or None) if value else None


def _price_of(entry):
    """A mark entry may be a price or {'price': x, 'venue': v}."""
    if isinstance(entry, dict):
        return _f(entry.get('price'), None)
    try:
        return float(entry)
    except (TypeError, ValueError):
        return None


def _entry_venue(entry):
    return _canon_venue(entry.get('venue')) if isinstance(entry, dict) else None


def resolve_mark(marks, trade_id, venue, pair):
    """Resolve one position's mark WITH verified instrument provenance.

    A financial valuation may use:
    1. a mark keyed by this trade's id (the trade itself is the identity);
    2. a mark keyed by ``(venue, pair)`` when the trade's venue is known; or
    3. a pair-keyed mapping that explicitly declares its venue and that venue
       matches the trade.

    A bare price under a pair name has no provenance: with one price per pair
    it cannot be known whether it came from this position's venue, so it is
    refused rather than guessed. Returns `(price|None, source, reason|None)`.
    """
    venue = _canon_venue(venue)
    tid_keys = []
    if trade_id is not None:
        tid_keys = [('trade', int(trade_id)), ('trade_id', int(trade_id)),
                    ('id', int(trade_id))]
    for key in tid_keys:
        if key in marks:
            price = _price_of(marks[key])
            declared = _entry_venue(marks[key])
            if price is None:
                return None, None, 'unreadable trade mark'
            if declared and venue and declared != venue:
                return None, None, f'trade mark belongs to {declared}'
            return price, 'trade', None
    if venue and (venue, pair) in marks:
        price = _price_of(marks[(venue, pair)])
        declared = _entry_venue(marks[(venue, pair)])
        if price is None:
            return None, None, f'unreadable {venue} mark'
        if declared and declared != venue:
            return None, None, f'{venue} mark belongs to {declared}'
        return price, f'venue:{venue}', None
    if pair in marks:
        entry = marks[pair]
        declared = _entry_venue(entry)
        if not isinstance(entry, dict) or declared is None:
            return None, None, 'bare pair mark has no venue provenance'
        if venue is None:
            return None, None, 'trade venue unknown; mark cannot be verified'
        if declared != venue:
            return None, None, f'pair mark belongs to {declared}'
        price = _price_of(entry)
        if price is None:
            return None, None, 'unreadable pair mark'
        return price, f'pair:{declared}', None
    return None, None, 'no mark supplied'


PERP_VENUES = ('binance-usdm', 'gate-usdt')


def funding_obligation_scopes(trades, instrument_lookup):
    """(venue, pair) of this book's trades that must have funding evidence.

    Instrument type comes from venue metadata; an UNKNOWN instrument is an
    obligation (fail closed), never silently exempt. Venue is part of the
    identity: the same pair on two venues needs evidence on each of them.
    """
    out = set()
    for t in trades:
        venue = _canon_venue(getattr(t, 'exchange', None)) or 'unknown'
        if venue not in PERP_VENUES and venue != 'unknown':
            continue
        kind = None
        if instrument_lookup is not None:
            try:
                meta = instrument_lookup(getattr(t, 'exchange', None), t.pair)
                kind = (meta or {}).get('kind')
                if (meta or {}).get('error'):
                    kind = None
            except Exception:                     # noqa: BLE001 - reported
                kind = None
        if kind == 'spot':
            continue
        out.add((venue, t.pair))
    return sorted(out)


def _fmt_scopes(scopes):
    return ', '.join(f'{pair}@{venue}' for venue, pair in scopes)


def _coverage_state(db, user_id, strategy, obligation_scopes):
    """Classify funding evidence: present/missing/stale/unreadable/na.

    `funding_coverage_rows()` returns `[]` both when there is no evidence and
    when the table cannot be read, which is how a missing-evidence book could
    look clean. This asks the state question explicitly (B04).

    Coverage is per obligation, not per book: one fresh row must not excuse a
    second pair with no row, an old row, or a row for another venue. Freshness
    is the OLDEST relevant row, because every obligation needs current
    evidence; unrelated historical rows do not age the book.
    """
    try:
        if hasattr(db, 'funding_coverage_state'):
            state = db.funding_coverage_state(user_id, strategy)
            rows = (state or {}).get('rows')
            if (state or {}).get('error'):
                raise RuntimeError(state['error'])
        else:
            rows = db.funding_coverage_rows(user_id, strategy)
    except Exception as exc:                      # noqa: BLE001 - reported
        return {'state': 'unreadable', 'rows': [], 'gaps': [], 'age_ms': None,
                'missing': [], 'error': f'{type(exc).__name__}: {exc}'}
    if rows is None:
        return {'state': 'unreadable', 'rows': [], 'gaps': [], 'age_ms': None,
                'missing': [], 'error': 'coverage reader returned no result'}
    obligations = set(obligation_scopes or [])
    # Only rows for an obligation count as evidence for it. A row for another
    # venue (or for a pair the book no longer holds) is not a substitute.
    relevant = [r for r in rows
                if (_canon_venue(r.get('venue')), r.get('pair')) in obligations]
    seen = {(_canon_venue(r.get('venue')), r.get('pair')) for r in relevant}
    missing = sorted(obligations - seen)
    gaps = [r for r in relevant
            if r.get('status') not in ('complete', 'not_applicable',
                                       'no_settlement')]
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    oldest = min((int(r.get('checked_ms') or 0) for r in relevant), default=0)
    age_ms = (now_ms - oldest) if oldest else None
    if not obligations:
        return {'state': 'not_applicable', 'rows': rows, 'gaps': gaps,
                'age_ms': None, 'missing': [], 'error': None}
    if missing or not relevant:
        return {'state': 'missing', 'rows': rows, 'gaps': gaps,
                'age_ms': age_ms, 'missing': missing or sorted(obligations),
                'error': None}
    if age_ms is None or age_ms > COVERAGE_MAX_AGE_MS:
        return {'state': 'stale', 'rows': rows, 'gaps': gaps,
                'age_ms': age_ms, 'missing': [], 'error': None}
    return {'state': 'present', 'rows': rows, 'gaps': gaps,
            'age_ms': age_ms, 'missing': [], 'error': None}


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


def book_financials(db, user_id, strategy, start_equity, marks=None,
                    instrument_lookup=None):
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
                              'venue': _canon_venue(getattr(t, 'exchange', None)),
                              'entry': _f(t.entry_price),
                              'amount': _f(t.amount),
                              'stop_loss': _f(t.stop_loss) if t.stop_loss else None,
                              'take_profit': (_f(t.take_profit)
                                              if t.take_profit else None)})
        # B04: which (venue, pair) actually owe funding? Any perpetual trade,
        # open or closed, is an obligation; a spot-only book is exempt.
        obligation_scopes = funding_obligation_scopes(
            list(open_rows) + list(closed), instrument_lookup)
        obligation_pairs = sorted({pair for _, pair in obligation_scopes})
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
    try:
        mark_ledger = db.paper_funding_mark_quality(int(user_id), strategy)
    except Exception:                            # noqa: BLE001 - reported
        mark_ledger = {'quality': None, 'error': 'unreadable'}

    unrealised = bracket = 0.0
    unpriced, refused, marks_used = [], [], {}
    unavailable_reasons = []
    for pos in open_book:
        # B03: identity-scoped resolution. A mark for another venue is never
        # used, and the refusal is reported rather than papered over.
        price, source, why = resolve_mark(marks, pos['id'], pos['venue'],
                                          pos['pair'])
        if why:
            refused.append({'pair': pos['pair'], 'venue': pos['venue'],
                            'trade_id': pos['id'], 'reason': why})
        usable = (price is not None and math.isfinite(price) and price > 0)
        if not usable:
            reason = why or ('invalid mark price' if price is not None
                             else 'no mark supplied')
            unavailable_reasons.append({
                'trade_id': pos['id'], 'pair': pos['pair'],
                'venue': pos['venue'], 'reason': reason})
            pos['mark_price'] = None
            pos['mark_source'] = None
            pos['mark_status'] = 'unavailable'
            pos['unavailable_reason'] = reason
            unpriced.append(pos['pair'])
            continue
        marks_used[pos['pair']] = source
        pos['mark_price'] = price
        pos['mark_source'] = source
        pos['mark_status'] = 'ok'
        pos['unavailable_reason'] = None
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

    cov_state = _coverage_state(db, int(user_id), strategy, obligation_scopes)
    coverage = cov_state['rows']
    coverage_gaps = cov_state['gaps']
    if cov_state['state'] == 'unreadable':
        # B04: an unreadable reader must not look like "no evidence needed".
        problems.append('coverage: funding evidence unreadable '
                        f"({cov_state.get('error') or 'reader error'})")
    elif cov_state['state'] == 'missing':
        problems.append(
            'coverage: no funding evidence for '
            + _fmt_scopes(cov_state.get('missing') or obligation_scopes))
    elif cov_state['state'] == 'stale':
        problems.append(
            'coverage: funding evidence is stale '
            f"({round((cov_state['age_ms'] or 0) / 3600000, 1)} h old)")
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
        # CD-03/V22 P0-5: every open position carries either a real mark or
        # an explicit unavailable reason; no null is silently treated as zero.
        'unavailable_reasons': unavailable_reasons,
        'mark_status': 'unavailable' if incomplete else 'complete',
        'funding_ledger_rows': len(ledger),
        'funding_ledger_total': ledger_sum,
        # F04: an estimated settlement mark is never presented as exact.
        'funding_mark_quality': mark_ledger.get('quality'),
        'funding_mark_rows': mark_ledger,
        'funding_coverage': coverage,
        'funding_coverage_gaps': coverage_gaps,
        # B04: present | missing | stale | unreadable | not_applicable.
        'funding_evidence_state': cov_state['state'],
        'funding_evidence_age_ms': cov_state['age_ms'],
        'funding_obligation_pairs': obligation_pairs,
        # B03: which marks were used, and which were refused and why.
        'marks_used': marks_used,
        'marks_refused': refused,
        'problems': problems,
        'ok': not problems,
    }


def publish_book_financials(db, user_id, strategy, start_equity, marks=None,
                            instrument_lookup=None):
    """Compute and store the book financials for the dashboard. Never raises."""
    try:
        doc = book_financials(db, user_id, strategy, start_equity, marks,
                              instrument_lookup)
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
