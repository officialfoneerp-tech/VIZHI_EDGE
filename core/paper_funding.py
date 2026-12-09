"""Paper funding settlement engine (V14 — closes audit defect H1).

The paper runner used to book no funding at all, and the reconciliation that
was supposed to catch it classified every pair with a ``':' in pair`` test.
V14 makes both halves authoritative:

* the instrument type comes from the venue's own market metadata
  (`core.instrument_metadata`), never from the symbol spelling;
* the settlements come from the venue's public funding-rate history
  (`core.funding_provider`), never from an assumed grid and never from the
  ledger being audited;
* the mark used for the notional is the venue's own settlement mark (Binance
  publishes it with the rate; Gate's is the 1m close at the settlement), never
  the entry price — booking at the entry would invent money.

Invariants this module enforces and the tests pin:

1. A settlement is booked at most once per (trade, settlement) — the DB UNIQUE
   `settlement_id` is the guard, so a restart, a replayed cycle or a duplicate
   venue reply cannot charge twice.
2. A long pays a positive rate, a short receives it (sign is symmetric).
3. A position is eligible only when it was open strictly after the settlement
   time and at or before its own exit: ``entry < settlement <= exit``.
4. Closed positions within the backfill window are revisited, so a settlement
   the venue published late is still booked (delayed settlement).
5. A missing instrument classification, an unreadable venue or a missing causal
   mark is reported as *unresolved/partial* and never converted into "zero
   funding". No row is ever written to make a check look green.
6. Every book is settled in its own (user_id, strategy) scope. A trade that is
   not paper, not owned by the user or not in the scope is refused by
   `record_paper_funding` and counted as an isolation error here.
"""
from __future__ import annotations

import logging
import math
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

DEFAULT_BACKFILL_DAYS = 30
MAX_SETTLEMENTS_PER_TRADE = 4000
FUNDING_VENUES = ('binance-usdm', 'gate-usdt')


def venue_for_exchange(exchange):
    """Map an account/exchange name onto a funding-evidence venue."""
    e = str(exchange or 'binance').lower()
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


def _iso(ms):
    if ms is None:
        return None
    return datetime.fromtimestamp(int(ms) / 1000.0,
                                  tz=timezone.utc).isoformat()


class SettlementResult(dict):
    """Plain dict payload with attribute access for readability."""

    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError as exc:                  # pragma: no cover
            raise AttributeError(name) from exc


def settle_book(db, user_id, strategy, *, now_ms=None, service=None,
                instrument_lookup=None, backfill_days=DEFAULT_BACKFILL_DAYS,
                max_trades=500, budget_s=None, clock=None):
    """Book every eligible funding settlement for one paper book.

    Returns a summary that always states what was **not** proven:
    ``coverage`` is ``complete`` only when every pair in scope resolved an
    authoritative instrument type and settlement source and every expected
    settlement has a causal mark. Otherwise it is ``partial`` (some pairs
    unresolved) or ``unresolved`` (nothing could be judged).
    """
    from database.models import Trade
    if service is None:
        from core.funding_schedule import get_default_service
        service = get_default_service()
    if instrument_lookup is None:
        from core import instrument_metadata
        instrument_lookup = instrument_metadata.lookup
    now_ms = int(now_ms if now_ms is not None else
                 (clock or (lambda: datetime.now(timezone.utc).timestamp()))() * 1000)
    started = (clock or (lambda: datetime.now(timezone.utc).timestamp()))()

    session = db.get_session()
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
            closed = (t.status == 'CLOSED' and exit_ is not None)
            if closed and exit_ < now_ms - int(backfill_days) * 86_400_000:
                # Too old to backfill on every cycle; an operator can raise
                # the window with tools/funding_reconcile.py --backfill-days.
                continue
            trades.append({'id': int(t.id), 'pair': t.pair, 'side': t.side,
                           'amount': float(t.amount or 0.0),
                           'exchange': getattr(t, 'exchange', None),
                           'entry_ms': entry,
                           'exit_ms': exit_ if closed else None})
        session.expunge_all()
    finally:
        db.Session.remove()
    if len(trades) > max_trades:
        trades = sorted(trades, key=lambda t: t['entry_ms'])[-max_trades:]

    booked, already, refused, amounts = 0, 0, 0, 0.0
    errors, gaps, pairs, coverage_rows = [], [], {}, []
    by_pair = {}
    for t in trades:
        by_pair.setdefault(t['pair'], []).append(t)

    for pair, group in by_pair.items():
        exchange = next((t['exchange'] for t in group if t['exchange']), None)
        venue = venue_for_exchange(exchange)
        meta = instrument_lookup(exchange, pair)
        info = {'pair': pair, 'venue': venue, 'trades': len(group),
                'settlements': 0, 'booked': 0, 'amount': 0.0,
                'status': 'complete', 'reason': None}
        if meta.get('error'):
            info.update(status='unresolved',
                        reason=f'instrument metadata: {meta["error"]}')
            errors.append(f'{pair}: {info["reason"]}')
            pairs[pair] = info
            coverage_rows.append({'user_id': int(user_id), 'strategy': strategy,
                                  'venue': str(venue)[:24], 'pair': pair,
                                  'status': 'unresolved', 'reason': info['reason'],
                                  'checked_ms': now_ms, 'expected': 0,
                                  'booked': 0})
            continue
        kind = meta.get('kind')
        if kind == 'spot':
            # A spot instrument funds nothing; that is a fact about the
            # venue's market metadata, not an assumption from the symbol.
            info.update(status='not_applicable', reason=f'{pair} is spot',
                        instrument=kind, settlements=0)
            pairs[pair] = info
            coverage_rows.append({'user_id': int(user_id), 'strategy': strategy,
                                  'venue': str(venue)[:24], 'pair': pair,
                                  'status': 'not_applicable',
                                  'reason': 'spot instrument funds nothing',
                                  'checked_ms': now_ms, 'expected': 0,
                                  'booked': 0})
            continue
        if venue not in FUNDING_VENUES:
            info.update(status='unresolved',
                        reason=f'no funding venue for exchange '
                               f'{exchange!r} ({venue})')
            errors.append(f'{pair}: {info["reason"]}')
            pairs[pair] = info
            coverage_rows.append({'user_id': int(user_id), 'strategy': strategy,
                                  'venue': str(venue)[:24], 'pair': pair,
                                  'status': 'unresolved', 'reason': info['reason'],
                                  'checked_ms': now_ms, 'expected': 0,
                                  'booked': 0})
            continue
        info['instrument'] = kind
        since = min(t['entry_ms'] for t in group)
        settlements, err = service.evidence(venue, pair, since, now_ms)
        if err:
            info.update(status='unresolved',
                        reason=f'settlement evidence: {err}')
            errors.append(f'{pair}: {err}')
            pairs[pair] = info
            coverage_rows.append({'user_id': int(user_id), 'strategy': strategy,
                                  'venue': str(venue)[:24], 'pair': pair,
                                  'status': 'unresolved', 'reason': info['reason'],
                                  'checked_ms': now_ms, 'expected': 0,
                                  'booked': 0})
            continue
        # A duplicate venue reply (or a replayed page) must not be booked as
        # two settlements, and two different rates at one instant are
        # contradictory evidence, not something to choose between.
        unique = {}
        for s in settlements:
            prior = unique.get(s.ms)
            if prior is not None and abs(prior.rate - s.rate) > 1e-12:
                info.update(status='unresolved',
                            reason=f'conflicting settlement rates at {s.ms}')
                errors.append(f'{pair}: {info["reason"]}')
                unique = None
                break
            unique[s.ms] = s
        if unique is None:
            pairs[pair] = info
            coverage_rows.append({'user_id': int(user_id), 'strategy': strategy,
                                  'venue': str(venue)[:24], 'pair': pair,
                                  'status': 'unresolved', 'reason': info['reason'],
                                  'checked_ms': now_ms, 'expected': 0,
                                  'booked': 0})
            continue
        settlements = sorted(unique.values(), key=lambda s: s.ms)
        info['settlements'] = len(settlements)
        if not settlements:
            # A listed derivative with no settlement in the window is not
            # "zero funding", it is missing evidence. Report; never book 0.
            info.update(status='unresolved',
                        reason='venue published no settlements in the window')
            errors.append(f'{pair}: {info["reason"]}')
            pairs[pair] = info
            coverage_rows.append({'user_id': int(user_id), 'strategy': strategy,
                                  'venue': str(venue)[:24], 'pair': pair,
                                  'status': 'unresolved', 'reason': info['reason'],
                                  'checked_ms': now_ms, 'expected': 0,
                                  'booked': 0})
            continue
        expected = 0
        for t in group:
            end = t['exit_ms'] if t['exit_ms'] is not None else now_ms
            if t['entry_ms'] >= end:
                continue
            eligible = [s for s in settlements
                        if t['entry_ms'] < s.ms <= end]
            if len(eligible) > MAX_SETTLEMENTS_PER_TRADE:
                info.update(status='partial',
                            reason=f'{t["id"]} has more settlements than the '
                                   f'booking budget')
                continue
            for s in eligible:
                expected += 1
                if db.has_paper_funding(int(user_id), t['id'], s.ms):
                    already += 1
                    continue
                mark = s.mark
                if mark is None:
                    try:
                        mark = service.mark_close(venue, pair, s.ms)
                    except Exception as exc:         # noqa: BLE001 - reported
                        errors.append(f'{pair}: mark lookup failed: {exc}')
                        mark = None
                if mark is None or not math.isfinite(float(mark)) or mark <= 0:
                    # Without a causal mark the notional cannot be computed
                    # honestly. Report the gap; never book at the entry.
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
                    # paper_funding.mark_source is VARCHAR(16): SQLite
                    # silently truncates an over-long value, MariaDB rejects
                    # the whole insert (error 1406) and the settlement would
                    # vanish. Keep the provenance codes inside the column.
                    'mark_source': ('venue_mark' if s.mark is not None
                                    else 'venue_close'),
                    'venue': venue, 'exchange_event_id': s.event_id,
                    'settlement_id': f"{t['id']}:{s.ms}",
                })
                if row is None or not applied:
                    refused += 1
                    errors.append(f'{pair}: settlement {s.ms} for trade '
                                  f'{t["id"]} was not recorded')
                    continue
                booked += 1
                amounts += signed
                info['booked'] += 1
                info['amount'] += signed
        info['expected'] = expected
        if info['status'] == 'complete' and expected:
            covered = sum(1 for t in group
                          for s in settlements
                          if t['entry_ms'] < s.ms <= (t['exit_ms']
                                                      if t['exit_ms'] is not None
                                                      else now_ms)
                          and db.has_paper_funding(int(user_id), t['id'], s.ms))
            if covered < expected:
                info['status'] = 'partial'
                info['reason'] = info['reason'] or 'not every settlement is booked'
        pairs[pair] = info
        coverage_rows.append({'user_id': int(user_id), 'strategy': strategy,
                              'venue': str(venue)[:24], 'pair': pair,
                              'status': info['status'],
                              'reason': info['reason'],
                              'checked_ms': now_ms, 'expected': expected,
                              'booked': info['booked']})

    for row in coverage_rows:
        try:
            db.upsert_funding_coverage(row)
        except Exception as exc:                 # noqa: BLE001 - reported
            errors.append(f'coverage ledger write failed: {exc}')

    statuses = {p['status'] for p in pairs.values()}
    if not pairs:
        coverage = 'empty'
    elif statuses <= {'complete', 'not_applicable'}:
        coverage = 'complete'
    elif statuses & {'complete', 'partial'}:
        coverage = 'partial'
    else:
        coverage = 'unresolved'
    if budget_s is not None and (clock or (lambda: datetime.now(timezone.utc)
                                           .timestamp()))() - started > budget_s:
        errors.append('funding settlement exceeded its time budget')
    try:
        ledger_total = db.paper_funding_total(int(user_id), strategy)
    except Exception:                            # noqa: BLE001 - reported
        ledger_total = None
    return SettlementResult({
        'user_id': int(user_id), 'strategy': strategy, 'as_of_ms': now_ms,
        'booked': booked, 'already_booked': already, 'refused': refused,
        'amount': round(amounts, 10), 'ledger_total': ledger_total,
        'pairs': pairs, 'gaps': gaps[:50], 'gap_count': len(gaps),
        'errors': errors[:20], 'coverage': coverage,
        'ok': coverage in ('complete', 'not_applicable', 'empty')
              and not errors,
    })
