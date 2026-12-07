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

FUNDING_MS = 8 * 3600 * 1000


def audit(db: DBHandler, since_ms=None) -> dict:
    session = db.get_session()
    try:
        pairs = sorted({(r.user_id, r.strategy) for r in
                        session.query(PaperFunding).all()})
        users = {u['user_id']: u for u in
                 [{'user_id': r[0]} for r in session.query(Trade.user_id).distinct()]}
    finally:
        db.Session.remove()
    out = {'generated': datetime.now(timezone.utc).isoformat(),
           'books': [], 'problems': []}
    for uid, strategy in pairs:
        rec = db.paper_funding_reconciliation(
            uid, strategy, since_ms=since_ms)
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
    # settlement coverage for open paper positions
    now = datetime.now(timezone.utc)
    session = db.get_session()
    try:
        open_trades = session.query(Trade).filter(
            Trade.is_paper == True, Trade.status == 'OPEN').all()  # noqa: E712
        uncovered = []
        for t in open_trades:
            if t.entry_time is None:
                continue
            entry_ms = int(t.entry_time.replace(tzinfo=timezone.utc).timestamp() * 1000)
            first = ((entry_ms // FUNDING_MS) + 1) * FUNDING_MS
            if first > int(now.timestamp() * 1000):
                continue
            has = session.query(PaperFunding.id).filter_by(
                user_id=t.user_id, trade_id=t.id, settlement_ms=first).first()
            if not has:
                uncovered.append({'user_id': t.user_id, 'trade_id': t.id,
                                  'pair': t.pair, 'strategy': t.strategy,
                                  'first_settlement_ms': first})
        out['open_positions_missing_first_settlement'] = uncovered
        if uncovered:
            out['problems'].append(
                f'{len(uncovered)} open position(s) have no funding row for their '
                f'first crossed settlement')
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
    db = DBHandler(url)
    out = audit(db, args.since_ms)
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    json.dump(out, open(args.json, 'w'), indent=2, default=str)
    print(json.dumps({'books': out['books'], 'problems': out['problems'],
                      'ok': out['ok']}, indent=1, default=str)[:2500])
    print('written', args.json)
    return 0 if out['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
