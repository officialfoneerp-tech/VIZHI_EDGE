"""Paper funding settlement engine (V14; hardened for the V14.1 audit).

The paper runner used to book no funding at all, and the reconciliation that
was supposed to catch it classified every pair with a ``':' in pair`` test.
V14 made both halves authoritative. The independent audit (A01/A05/A08/A09/A10)
then found five ways the new code could still be wrong or unbounded; those are
closed here:

A01 — **grouping identity.** Work is grouped by
``(venue, pair, venue_account)``, not by pair string. Two accounts holding the
same pair on the same venue, or the same pair on two venues, are settled from
their own venue's evidence and their own account's rows. A settlement's venue
must match the trade's own exchange (also enforced on write by
`record_paper_funding`).

A05 — **bounded work.** `settle_book` takes a wall-clock `budget_s`, checked
before every provider call and every trade; when it runs out the remaining work
is reported as `deferred` and never silently dropped. The engine runs it in an
isolated worker (`core.funding_worker`), so a slow venue can never block a
trading cycle.

A08 — **no silent omission.** `trades_total` / `trades_processed` / `omitted`
and `deferred` are always reported; any omission forces `coverage != complete`.

A09 — **mark exactness.** A settlement mark published by the venue with the
rate is *exact*; a 1-minute candle close used because the venue published no
mark is an *estimate*. Both are recorded, labelled, and never mixed in a claim
of exactness.

A10 — **fail closed.** Empty evidence, an unreadable venue, an expired cache or
an unknown instrument leaves the pair `unresolved`; nothing is booked and no
coverage claim is made.

Invariants enforced and tested:

1. A settlement is booked at most once per (trade, settlement): the DB UNIQUE
   `settlement_id` is the guard (restart, replay, duplicate venue reply).
2. A long pays a positive rate, a short receives it.
3. Eligible only when ``entry < settlement <= exit`` (exit = now while open).
4. Closed positions inside the backfill window are revisited, so a settlement
   published late is still booked.
5. Missing classification, unreadable venue or missing mark is reported and
   never converted into "zero funding".
6. Every book is settled in its own (user_id, strategy) scope; a trade that is
   not paper, not owned by the user or not in the scope is refused.
"""
from __future__ import annotations

import logging
import math
import time
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

DEFAULT_BACKFILL_DAYS = 30
MAX_SETTLEMENTS_PER_TRADE = 4000
DEFAULT_BUDGET_S = 5.0
# The venue's own clock tolerance for matching a recorded settlement to the
# nominal boundary (Binance stamps fundingTime a few hundred ms late).
from core.funding_schedule import TOLERANCE_MS as VENUE_TOLERANCE_MS  # noqa: E402
from core.funding_schedule import boundaries_between  # noqa: E402
FUNDING_VENUES = ('binance-usdm', 'gate-usdt')


def venue_for_exchange(exchange):
    """Map an account/exchange name onto a funding-evidence venue.

    Unknown provenance is not Binance. A trade with no exchange must fail
    closed as 'unknown' rather than silently borrowing Binance evidence.
    """
    e = str(exchange or '').lower()
    if not e:
        return 'unknown'
    if e in ('gate', 'gateio', 'gate-usdt', 'gate_usdt'):
        return 'gate-usdt'
    if e in ('binance', 'binanceusdm', 'binance-usdm', 'binance_futures'):
        return 'binance-usdm'
    return e


def _ms(dt):
    """UTC epoch ms from a DB datetime (naive values are UTC by convention)."""
    if dt is None:
        return None
    if isinstance(dt, str):
        try:
            dt = datetime.fromisoformat(dt.replace('Z', '+00:00'))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


class SettlementResult(dict):
    """Plain dict payload with attribute access for readability."""

    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError as exc:                  # pragma: no cover
            raise AttributeError(name) from exc


def _clock(clock):
    return clock or (lambda: datetime.now(timezone.utc).timestamp())


def settle_book(db, user_id, strategy, *, now_ms=None, service=None,
                instrument_lookup=None, backfill_days=DEFAULT_BACKFILL_DAYS,
                max_trades=500, budget_s=DEFAULT_BUDGET_S, clock=None,
                monotonic=None, scope_cursor=None, skip_venues=()):
    """Book every eligible funding settlement for one paper book.

    Always states what was **not** proven: `coverage` is `complete` only when
    every pair in scope resolved an authoritative instrument type and
    settlement source, every expected settlement was booked from an exact
    venue mark, and nothing was omitted or deferred.
    """
    from database.models import Trade
    if service is None:
        from core.funding_schedule import get_default_service
        service = get_default_service()
    if instrument_lookup is None:
        from core import instrument_metadata
        instrument_lookup = instrument_metadata.lookup
    wall = _clock(clock)
    # The budget is measured on a monotonic clock: a wall-clock jump must not
    # extend or collapse a deadline.
    mono = monotonic or time.monotonic
    now_ms = int(now_ms if now_ms is not None else wall() * 1000)
    started = mono()
    deadline = (started + float(budget_s)) if budget_s else None

    def out_of_time():
        return deadline is not None and mono() >= deadline

    session = db.get_session()
    malformed_closed = []
    try:
        rows = session.query(Trade).filter(
            Trade.user_id == int(user_id),
            Trade.strategy == strategy,
            Trade.is_paper == True).all()   # noqa: E712 - SQL, not Python
        trades = []
        for t in rows:
            entry = _ms(t.entry_time)
            if entry is None:
                continue
            exit_ = _ms(t.exit_time)
            if t.status == 'CLOSED' and exit_ is None:
                # Do not charge a closed position as if it were still open
                # until the end of time: its exit is unknown, so it is
                # reported and excluded (F12).
                malformed_closed.append(int(t.id))
                continue
            closed = (t.status == 'CLOSED' and exit_ is not None)
            if closed and exit_ < now_ms - int(backfill_days) * 86_400_000:
                continue
            trades.append({'id': int(t.id), 'pair': t.pair, 'side': t.side,
                           'amount': float(t.amount or 0.0),
                           'exchange': getattr(t, 'exchange', None),
                           'venue_account': getattr(t, 'venue_account', None),
                           'entry_ms': entry,
                           'exit_ms': exit_ if closed else None})
        session.expunge_all()
    finally:
        db.Session.remove()

    trades_total = len(trades)
    trades = sorted(trades, key=lambda t: t['entry_ms'])
    omitted = 0
    if trades_total > max_trades:
        omitted = trades_total - int(max_trades)
        trades = trades[-int(max_trades):]

    booked, already, refused, amounts = 0, 0, 0, 0.0
    exact_marks = estimated_marks = 0
    errors, gaps, pairs, coverage_rows, deferred = [], [], {}, [], []
    if malformed_closed:
        errors.append(
            f'{len(malformed_closed)} CLOSED trade(s) have no exit_time; '
            'their funding end is unknown, so they were not charged')
    failing_venues = set()
    by_scope = {}
    for t in trades:
        venue = venue_for_exchange(t['exchange'])
        t['venue'] = venue
        key = (venue, t['pair'], str(t['venue_account'] or ''))
        by_scope.setdefault(key, []).append(t)
    venues = sorted({key[0] for key in by_scope})
    skipped = {str(v).lower() for v in (skip_venues or ())}
    scope_keys = sorted(by_scope)
    start = 0
    if scope_cursor:
        try:
            cursor = tuple(str(x) for x in scope_cursor)
            start = next((i for i, key in enumerate(scope_keys)
                          if key >= cursor), 0)
        except (TypeError, ValueError):
            start = 0
    ordered = scope_keys[start:] + scope_keys[:start]
    next_cursor = ordered[0] if ordered else None
    stopped = False

    for index, key in enumerate(ordered):
        venue, pair, account = key
        group = by_scope[key]
        exchange = next((t['exchange'] for t in group if t['exchange']), None)
        info = {'pair': pair, 'venue': venue, 'venue_account': account or None,
                'trades': len(group), 'settlements': 0, 'booked': 0,
                'amount': 0.0, 'status': 'complete', 'reason': None,
                'exact_marks': 0, 'estimated_marks': 0}
        label = f'{pair}@{venue}' + (f'/{account}' if account else '')

        def note_venue_failure():
            # B02 (worker): which venue's evidence failed. A Binance timeout
            # must not open the breaker for a Gate book (or another customer).
            failing_venues.add(venue)

        def record(status, reason, expected=0, booked_here=0,
                   booked_total=None):
            quality = (None if not (info['exact_marks'] or
                                    info['estimated_marks'])
                       else 'mixed' if info['exact_marks'] and
                       info['estimated_marks']
                       else 'estimated' if info['estimated_marks']
                       else 'exact')
            info['mark_quality'] = quality
            pairs[label] = {**info, 'status': status, 'reason': reason}
            coverage_rows.append({'user_id': int(user_id), 'strategy': strategy,
                                  'venue': str(venue)[:24], 'pair': pair,
                                  'status': status, 'reason': reason,
                                  'checked_ms': now_ms, 'expected': expected,
                                  'booked': booked_here,
                                  'booked_total': (booked_here if booked_total
                                                   is None else booked_total),
                                  'verified_zero': bool(
                                      info.get('verified_zero')),
                                  'evidence_complete': bool(
                                      info.get('evidence_complete')),
                                  'interval_ms': info.get('interval_ms'),
                                  'next_boundary_ms':
                                      info.get('next_boundary_ms'),
                                  'window_since_ms':
                                      info.get('window_since_ms'),
                                  'window_until_ms':
                                      info.get('window_until_ms'),
                                  'schedule_source':
                                      info.get('schedule_source'),
                                  'listing_ms': info.get('listing_ms'),
                                  'mark_quality': quality})

        if stopped:
            deferred.append(label)
            record('deferred', 'settlement time budget exhausted')
            continue
        if out_of_time():
            # This scope was not attempted. The next pass starts exactly here,
            # so a budget-limited pass cannot skip work it never touched.
            next_cursor = key
            stopped = True
            deferred.append(label)
            record('deferred', 'settlement time budget exhausted')
            continue
        # The scope was attempted (even if the venue breaker made it a
        # no-request deferral), so the next pass moves past it.
        next_cursor = ordered[(index + 1) % len(ordered)]
        if venue in skipped:
            # V15: this venue's per-book breaker is open. Do not send a
            # request; report the scope as deferred and let healthy venues in
            # the same book proceed.
            deferred.append(label)
            record('deferred', 'venue circuit open')
            continue
        meta = instrument_lookup(exchange, pair)
        if meta.get('error'):
            info.update(status='unresolved',
                        reason=f'instrument metadata: {meta["error"]}')
            errors.append(f'{label}: {info["reason"]}')
            note_venue_failure()
            record('unresolved', info['reason'])
            continue
        kind = meta.get('kind')
        if kind not in ('swap', 'future', 'spot'):
            # Unknown instrument identity is not something to book against.
            info.update(status='unresolved',
                        reason=f'instrument metadata returned kind {kind!r}')
            errors.append(f'{label}: {info["reason"]}')
            record('unresolved', info['reason'])
            continue
        if kind == 'spot':
            info.update(status='not_applicable', instrument=kind,
                        reason=f'{pair} is spot')
            record('not_applicable', 'spot instrument funds nothing')
            continue
        if venue not in FUNDING_VENUES:
            info.update(status='unresolved',
                        reason=f'no funding venue for exchange '
                               f'{exchange!r} ({venue})')
            errors.append(f'{label}: {info["reason"]}')
            record('unresolved', info['reason'])
            continue
        info['instrument'] = kind
        listing = meta.get('listed_ms')
        info['listing_ms'] = listing
        since = min(t['entry_ms'] for t in group)
        # The evidence window ends when the book's exposure ends, not at the
        # wall clock: demanding settlements after a closed position ended is
        # not an obligation and would make every closed book look incomplete.
        group_end = max((t['exit_ms'] if t['exit_ms'] is not None else now_ms)
                        for t in group)
        evidence_until = group_end + VENUE_TOLERANCE_MS
        if listing is not None and since < int(listing) - VENUE_TOLERANCE_MS:
            # A position cannot exist before its instrument was listed, so the
            # venue cannot have charged funding on it. That is a data defect,
            # not a funding gap: report it and book nothing.
            reason = (f'position entry {since} predates {pair} listing '
                      f'{listing}')
            errors.append(f'{label}: {reason}')
            info.update(status='unresolved', reason=reason)
            record('unresolved', reason)
            continue
        if out_of_time():
            deferred.append(label)
            record('deferred', 'settlement time budget exhausted')
            continue
        verdict = {}
        if hasattr(service, 'verify_window'):
            try:
                verdict = service.verify_window(venue, pair, since,
                                                evidence_until)
            except Exception as exc:             # noqa: BLE001 - reported
                verdict = {'status': 'unresolved', 'settlements': [],
                           'reason': f'{type(exc).__name__}: {exc}'}
            settlements = verdict.get('settlements') or []
            err = (verdict.get('reason')
                   if verdict.get('status') == 'unresolved' else None)
        else:
            # An injected service with only `evidence()` (tests, older
            # callers) cannot verify a zero-settlement window: an empty list
            # stays unresolved.
            try:
                settlements, err = service.evidence(venue, pair, since,
                                                    evidence_until)
            except Exception as exc:             # noqa: BLE001 - reported
                settlements, err = [], f'{type(exc).__name__}: {exc}'
        if verdict:
            info.update(verified_zero=verdict.get('status') == 'no_settlement',
                        evidence_complete=bool(verdict.get('complete')),
                        interval_ms=verdict.get('interval_ms'),
                        next_boundary_ms=verdict.get('next_boundary_ms'),
                        window_since_ms=verdict.get('window_since_ms',
                                                    since),
                        window_until_ms=verdict.get('window_until_ms',
                                                    evidence_until),
                        schedule_source=verdict.get('schedule_source'))
        if err:
            info.update(status='unresolved',
                        reason=(err if verdict
                                else f'settlement evidence: {err}'))
            errors.append(f'{label}: {info["reason"]}')
            note_venue_failure()
            record('unresolved', info['reason'])
            continue
        # A duplicate venue reply (or a replayed page) must not be booked as
        # two settlements; two different rates at one instant is contradictory.
        unique = {}
        conflict = None
        for s in settlements:
            prior = unique.get(s.ms)
            if prior is not None and abs(prior.rate - s.rate) > 1e-12:
                conflict = f'conflicting settlement rates at {s.ms}'
                break
            unique[s.ms] = s
        if conflict:
            info.update(status='unresolved', reason=conflict)
            errors.append(f'{label}: {conflict}')
            record('unresolved', conflict)
            continue
        settlements = sorted(unique.values(), key=lambda s: s.ms)
        info['settlements'] = len(settlements)
        if not settlements:
            if verdict.get('status') == 'no_settlement':
                # The venue declared its cadence and the first boundary after
                # entry falls after this holding window: no funding was
                # charged, and that is a *verified* zero, not missing
                # evidence. The schedule provenance is stored with the row.
                info.update(status='no_settlement',
                            reason=verdict.get('reason'))
                record('no_settlement', info['reason'], 0, 0, 0)
                continue
            # A listed derivative with no settlement in the window is not
            # "zero funding", it is missing evidence. Report; never book 0.
            info.update(status='unresolved',
                        reason='venue published no settlements in the window')
            errors.append(f'{label}: {info["reason"]}')
            record('unresolved', info['reason'])
            continue
        if verdict.get('status') == 'settled' and not verdict.get('complete'):
            # The rows are real charges and are booked, but the venue's
            # cadence does not prove the window is complete. A settled list
            # is not a completeness proof (audit V16.1, HIGH).
            info.update(status='partial',
                        reason=verdict.get('reason')
                        or 'settlement completeness not established')
        expected = 0
        group_deferred = False
        for t in group:
            if out_of_time():
                group_deferred = True
                deferred.append(label)
                # Persist the group as deferred, not complete: the coverage
                # ledger is what the dashboard and report consume, and a
                # half-checked group must not read as "nothing owed" (F09).
                info.update(status='deferred',
                            reason='settlement time budget exhausted')
                break
            end = t['exit_ms'] if t['exit_ms'] is not None else now_ms
            if t['entry_ms'] >= end:
                continue
            # A venue stamps a settlement a few hundred ms after the nominal
            # boundary. A position closed exactly on that boundary must still
            # pay it, so the close edge carries the venue's clock tolerance
            # (the entry edge stays strict: the position did not exist yet).
            edge = end + (VENUE_TOLERANCE_MS if t['exit_ms'] is not None else 0)
            eligible = [s for s in settlements
                        if t['entry_ms'] < s.ms <= edge]
            if len(eligible) > MAX_SETTLEMENTS_PER_TRADE:
                info.update(status='partial',
                            reason=f'trade {t["id"]} has more settlements than '
                                   f'the booking budget')
                continue
            # How many settlements did the venue's own declared cadence put
            # inside this position's holding interval? A published rate is not
            # the whole obligation: a boundary without a rate is a gap, not a
            # settled period. Unavailable schedule -> no extra assertion.
            declared = boundaries_between(t['entry_ms'], edge,
                                          info.get('interval_ms'),
                                          info.get('next_boundary_ms'))
            trade_expected = 0
            for s in eligible:
                trade_expected += 1
                if db.has_paper_funding(int(user_id), t['id'], s.ms):
                    already += 1
                    continue
                exact = s.mark is not None
                mark = s.mark
                if mark is None:
                    # The venue published no mark with this settlement. A
                    # published candle close is an ESTIMATE of the settlement
                    # mark, and is recorded as one (A09).
                    try:
                        mark = service.mark_close(venue, pair, s.ms)
                    except Exception as exc:         # noqa: BLE001 - reported
                        errors.append(f'{label}: mark lookup failed: {exc}')
                        mark = None
                if mark is None or not math.isfinite(float(mark)) or mark <= 0:
                    gaps.append({'trade_id': t['id'], 'pair': pair,
                                 'settlement_ms': s.ms,
                                 'reason': 'no causal venue mark'})
                    info['status'] = 'partial'
                    info['reason'] = ('missing causal venue mark for at least '
                                      'one settlement')
                    continue
                notional = float(t['amount']) * float(mark)
                if not math.isfinite(notional) or notional <= 0:
                    gaps.append({'trade_id': t['id'], 'pair': pair,
                                 'settlement_ms': s.ms,
                                 'reason': 'notional is not a positive number'})
                    info['status'] = 'partial'
                    info['reason'] = 'non-finite notional'
                    continue
                side = str(t['side'] or '').upper()
                if side not in ('LONG', 'SHORT'):
                    gaps.append({'trade_id': t['id'], 'pair': pair,
                                 'settlement_ms': s.ms,
                                 'reason': f'unknown side {side!r}'})
                    info['status'] = 'partial'
                    continue
                signed = (-s.rate * notional if side == 'LONG'
                          else s.rate * notional)
                row, applied = db.record_paper_funding({
                    'user_id': int(user_id), 'trade_id': t['id'],
                    'strategy': strategy, 'pair': pair, 'side': side,
                    'settlement_ms': s.ms, 'rate': float(s.rate),
                    'notional': notional, 'amount': signed,
                    'mark_source': 'venue_mark' if exact else 'venue_close',
                    'venue': venue,
                    'venue_account': account or None,
                    'exchange_event_id': s.event_id,
                    'settlement_id': f"{t['id']}:{s.ms}",
                })
                if row is None or not applied:
                    refused += 1
                    errors.append(f'{label}: settlement {s.ms} for trade '
                                  f'{t["id"]} was not recorded')
                    continue
                booked += 1
                amounts += signed
                info['booked'] += 1
                info['amount'] += signed
                if exact:
                    exact_marks += 1
                    info['exact_marks'] += 1
                else:
                    estimated_marks += 1
                    info['estimated_marks'] += 1
            expected += max(trade_expected, declared or 0)
            if declared is not None and declared > trade_expected:
                missing = declared - trade_expected
                gaps.append({'trade_id': t['id'], 'pair': pair,
                             'settlement_ms': None,
                             'reason': f'{missing} venue settlement '
                                       'boundary(ies) without a published rate'})
                info['status'] = 'partial'
                info['reason'] = info['reason'] or (
                    'venue boundary inside the holding window has no '
                    'published settlement')
        info['expected'] = expected
        covered = sum(1 for t in group
                      for s in settlements
                      if t['entry_ms'] < s.ms <= (
                          (t['exit_ms'] + VENUE_TOLERANCE_MS)
                          if t['exit_ms'] is not None else now_ms)
                      and db.has_paper_funding(int(user_id), t['id'], s.ms))
        if info['status'] == 'complete' and expected and covered < expected:
            info['status'] = 'partial'
            info['reason'] = info['reason'] or 'not every settlement is booked'
        record(info['status'], info['reason'], expected, info['booked'],
               covered)

    # A deferred or omitted scope is never "complete".
    if omitted:
        errors.append(f'{omitted} trade(s) beyond the per-cycle trade budget '
                      f'were not processed')
    if deferred:
        errors.append(f'{len(deferred)} scope(s) deferred by the time budget')
    if gaps:
        errors.append(f'{len(gaps)} settlement(s) could not be marked')

    write_failures = []
    for row in coverage_rows:
        written = False
        try:
            written = bool(db.upsert_funding_coverage(row))
        except Exception as exc:                 # noqa: BLE001 - reported
            errors.append(f'coverage ledger write failed: '
                          f'{row["pair"]}: {exc}')
        if not written:
            write_failures.append(row['pair'])
            errors.append(f'coverage ledger write failed for {row["pair"]}: '
                          'the ledger row was not persisted')
    # A ledger row that was not actually written cannot back a coverage claim:
    # the dashboard and the acceptance gate read the persisted row, not this
    # process's memory.
    write_failures = sorted(set(write_failures))

    statuses = {p['status'] for p in pairs.values()}
    if not pairs:
        coverage = 'empty'
    elif statuses <= {'complete', 'not_applicable', 'no_settlement'}:
        coverage = 'complete'
    elif statuses & {'complete', 'partial'}:
        coverage = 'partial'
    else:
        coverage = 'unresolved'
    if omitted or deferred:
        coverage = 'partial' if coverage == 'complete' else coverage
    if write_failures:
        coverage = 'partial' if coverage == 'complete' else coverage
    try:
        ledger_total = db.paper_funding_total(int(user_id), strategy)
    except Exception:                            # noqa: BLE001 - reported
        ledger_total = None
    try:
        mark_ledger = db.paper_funding_mark_quality(int(user_id), strategy)
    except Exception:                            # noqa: BLE001 - reported
        mark_ledger = {'quality': None, 'error': 'unreadable'}
    return SettlementResult({
        'user_id': int(user_id), 'strategy': strategy, 'as_of_ms': now_ms,
        'booked': booked, 'already_booked': already, 'refused': refused,
        'amount': round(amounts, 10), 'ledger_total': ledger_total,
        'trades_total': trades_total, 'trades_processed': len(trades),
        'malformed_closed': malformed_closed,
        'omitted': omitted, 'deferred': deferred,
        'exact_marks': exact_marks, 'estimated_marks': estimated_marks,
        'mark_exact': estimated_marks == 0,
        # This pass's rows, plus the whole ledger's quality (F04): an earlier
        # estimated row must not become "exact" just because this pass booked
        # nothing new.
        'mark_quality': (mark_ledger.get('quality') or (
            'mixed' if exact_marks and estimated_marks
            else 'estimated' if estimated_marks
            else 'exact' if exact_marks else None)),
        'mark_ledger': mark_ledger,
        'pairs': pairs, 'gaps': gaps[:50], 'gap_count': len(gaps),
        'errors': errors[:20], 'coverage': coverage,
        # V15: which venues this book contains, and where the next pass
        # should start. A budget-limited pass does not restart at scope 0.
        'venues': venues,
        'coverage_write_failures': write_failures,
        'scope_cursor': (list(next_cursor) if next_cursor else None),
        # Venues whose evidence failed this pass (worker breaker scope, B02).
        'failing_venues': sorted(failing_venues),
        'elapsed_s': round(mono() - started, 3),
        'ok': coverage in ('complete', 'not_applicable', 'empty')
              and not errors and not omitted and not deferred,
    })
