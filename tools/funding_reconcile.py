"""Read-only paper-funding reconciliation (V7).

Per user/strategy: signed ledger total, equity delta it should explain,
duplicate event ids, ownership mismatches and open positions that have crossed
a settlement without a row. It never writes and never charges funding.

    .venv/bin/python tools/funding_reconcile.py --db sqlite:///... --json out.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from database.db_handler import DBHandler  # noqa: E402
from database.models import PaperFunding, Trade  # noqa: E402

FUNDING_MS = 8 * 3600 * 1000   # only the legacy default when no schedule


def default_interval_resolver(venue, pair, at_ms):
    """Authoritative settlement interval for a pair, or None (unknown).

    The V13 audit caught this tool judging every open position on an 8 h grid,
    which flags a genuine 1 h or 4 h pair as covered when it is not (and vice
    versa). The interval now comes from the venue's settlement evidence.
    """
    from core.funding_schedule import get_default_store, get_default_service
    # A03: the venue's own timestamped evidence wins; the shipped static
    # capture is only used when the venue cannot be reached.
    try:
        ev = get_default_service().resolve(venue, pair, at_ms)
        if ev:
            return ev['interval_ms']
    except Exception:                        # noqa: BLE001 - reported as unknown
        pass
    try:
        ev = get_default_store().resolve(venue, pair, at_ms)
        return ev['interval_ms'] if ev else None
    except (OSError, ValueError):
        return None


def audit(db: DBHandler, since_ms=None, instrument_lookup=None,
          interval_resolver=None) -> dict:
    if instrument_lookup is None:
        from core import instrument_metadata
        instrument_lookup = instrument_metadata.lookup
    interval_resolver = interval_resolver or default_interval_resolver
    session = db.get_session()
    try:
        # A12 variant: a book with trades but no funding rows yet (a fresh
        # book, or one whose only settlements are in the future) still needs
        # an audit; deriving the book list from PaperFunding alone skipped it.
        pairs = sorted({(r[0], r[1]) for r in session.query(
            Trade.user_id, Trade.strategy).filter(
            Trade.is_paper == True).distinct().all()}  # noqa: E712
            | {(r.user_id, r.strategy) for r in session.query(
                PaperFunding).all()})
        users = {u['user_id']: u for u in
                 [{'user_id': r[0]} for r in session.query(Trade.user_id).distinct()]}
    finally:
        db.Session.remove()
    out = {'generated': datetime.now(timezone.utc).isoformat(),
           'books': [], 'problems': []}
    for uid, strategy in pairs:
        rec = db.paper_funding_reconciliation(
            uid, strategy, since_ms=since_ms,
            instrument_lookup=instrument_lookup)
        out['books'].append(rec)
        if rec.get('error'):
            out['problems'].append(f'{uid}/{strategy}: {rec["error"]}')
            continue
        if rec.get('missing_count'):
            out['problems'].append(
                f'{uid}/{strategy}: {rec["missing_count"]} missing settlement(s)')
        if rec.get('unexpected_settlements'):
            out['problems'].append(
                f'{uid}/{strategy}: {len(rec["unexpected_settlements"])} '
                f'unexpected settlement(s)')
        if rec.get('delayed_settlements'):
            out['warnings'] = out.get('warnings', [])
            out['warnings'].append(
                f'{uid}/{strategy}: {len(rec["delayed_settlements"])} delayed '
                f'settlement(s) (recorded, reconciled)')
        if rec.get('foreign_rows'):
            out['problems'].append(
                f'{uid}/{strategy}: {len(rec["foreign_rows"])} foreign trade '
                f'reference(s)')
        if rec.get('orphan_rows'):
            out['problems'].append(
                f'{uid}/{strategy}: {len(rec["orphan_rows"])} orphan row(s)')
        if rec.get('provenance_mismatches'):
            out['problems'].append(f'{uid}/{strategy}: pair/strategy provenance mismatch')
        if rec.get('account_mismatches'):
            out['problems'].append(f'{uid}/{strategy}: account provenance mismatch')
        if rec.get('venue_mismatches'):
            # A01: a settlement recorded against another venue's instrument.
            out['problems'].append(
                f'{uid}/{strategy}: {len(rec["venue_mismatches"])} settlement '
                f'row(s) from a different venue')
        if rec.get('sign_mismatches'):
            out['problems'].append(f'{uid}/{strategy}: signed amount inconsistent')
        if rec.get('unresolved'):
            out['problems'].append(
                f'{uid}/{strategy}: funding coverage unresolved for '
                f'{len(rec["unresolved"])} instrument(s) - no authoritative '
                f'settlement evidence')
        if rec.get('conflicting_event_ids'):
            out['problems'].append(f'{uid}/{strategy}: conflicting event id(s)')
        if not rec.get('ok'):
            out['problems'].append(f'{uid}/{strategy}: integrity check failed')
        elif not rec['reconciled']:
            out['problems'].append(
                f'{uid}/{strategy}: ledger {rec["signed_total"]:.8f} != equity '
                f'delta {rec["equity_delta_from_funding"]:.8f}')
        if rec['ownership_mismatches']:
            out['problems'].append(f'{uid}/{strategy}: ownership mismatch')
        if rec['duplicate_event_ids']:
            out['problems'].append(f'{uid}/{strategy}: duplicate event ids')
    # settlement coverage for open paper positions, on the pair's OWN grid
    now = datetime.now(timezone.utc)
    now_ms = int(now.timestamp() * 1000)
    session = db.get_session()
    try:
        open_trades = session.query(Trade).filter(
            Trade.is_paper == True, Trade.status == 'OPEN').all()  # noqa: E712
        uncovered, unknown = [], []
        for t in open_trades:
            if t.entry_time is None:
                continue
            venue = ('gate-usdt' if str(getattr(t, 'exchange', '') or '')
                     .lower().startswith('gate') else 'binance-usdm')
            meta = instrument_lookup(getattr(t, 'exchange', None), t.pair)
            if meta.get('error'):
                unknown.append({'user_id': t.user_id, 'trade_id': t.id,
                                'pair': t.pair, 'reason': meta['error']})
                continue
            if meta.get('kind') == 'spot':
                continue
            entry_ms = int(t.entry_time.replace(
                tzinfo=timezone.utc).timestamp() * 1000)
            try:
                step = interval_resolver(venue, t.pair, entry_ms)
            except Exception:                # noqa: BLE001 - reported
                step = None
            if not step:
                unknown.append({'user_id': t.user_id, 'trade_id': t.id,
                                'pair': t.pair,
                                'reason': 'no authoritative settlement '
                                          'schedule evidence'})
                continue
            grid = int(step)
            first = ((entry_ms // grid) + 1) * grid
            if first > now_ms:
                continue
            has = session.query(PaperFunding.id).filter_by(
                user_id=t.user_id, trade_id=t.id, settlement_ms=first).first()
            if not has:
                uncovered.append({'user_id': t.user_id, 'trade_id': t.id,
                                  'pair': t.pair, 'strategy': t.strategy,
                                  'first_settlement_ms': first,
                                  'interval_ms': grid})
        out['open_positions_missing_first_settlement'] = uncovered
        out['open_positions_unjudged'] = unknown
        if uncovered:
            out['problems'].append(
                f'{len(uncovered)} open position(s) have no funding row for their '
                f'first crossed settlement')
        if unknown:
            out['problems'].append(
                f'{len(unknown)} open position(s) cannot be judged: no '
                f'authoritative instrument/schedule evidence')
    finally:
        db.Session.remove()
    out['ok'] = not out['problems']
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', default=None,
                    help='SQLAlchemy URL; default platform DATABASE_URL')
    ap.add_argument('--since-ms', type=int, default=None,
                    help='coverage window start (default: 7 days)')
    ap.add_argument('--json', default=os.path.join(tempfile.gettempdir(), 've', 'funding_reconcile.json'))
    args = ap.parse_args(argv)
    url = args.db or os.environ.get('DATABASE_URL', 'sqlite:///database/tradingbot.db')
    if not url.startswith(('sqlite:', 'mysql', 'mariadb')):
        print('refusing non-database URL'); return 2
    db = DBHandler(url, read_only=True)
    out = audit(db, args.since_ms)
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    json.dump(out, open(args.json, 'w'), indent=2, default=str)
    print(json.dumps({'books': out['books'], 'problems': out['problems'],
                      'ok': out['ok']}, indent=1, default=str)[:2500])
    print('written', args.json)
    return 0 if out['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
