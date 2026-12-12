#!/usr/bin/env python3
"""V16.3 — verify the settlement deadline and retry trail on real window data.

Uses a **disposable copy** of the staging database (never the live file). For
each of the six V16.2 boundary failures it:

1. removes the settlement rows that were booked at boundary + 30 s;
2. evaluates reconciliation at boundary + 16 s (the monitor's sample time) and
   proves the obligation is `pending`, not `missing`;
3. restores the rows;
4. for one boundary, runs the bounded retry synchronizer while a booking lands
   ~0.6 s later and records the initial observation and retry trail;
5. after the 120 s deadline with no booking, proves it becomes `missing` and
   fails.

The live database is only read (through the backup API).
"""
import argparse
import json
import sqlite3
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from database.db_handler import DBHandler  # noqa: E402
from tools import deploy_preflight as dp  # noqa: E402
from tools import staging_verify as sv  # noqa: E402

BOUNDARIES = ('2026-12-11T12:00', '2026-12-11T16:00', '2026-12-11T20:00',
              '2026-12-12T00:00', '2026-12-12T04:00', '2026-12-12T08:00')
DEADLINE_S = 120


def _ms(text):
    return int(datetime.fromisoformat(text + ':00+00:00').timestamp() * 1000)


def _rows(con, bms):
    return [dict(r) for r in con.execute(
        'SELECT user_id, trade_id, strategy, pair, side, settlement_ms, rate,'
        ' notional, amount, mark_source, settlement_id, venue,'
        ' exchange_event_id, created_at FROM paper_funding'
        ' WHERE settlement_ms BETWEEN ? AND ? ORDER BY trade_id',
        (bms - 1000, bms + 2000))]


def _delete(con, rows):
    for r in rows:
        con.execute('DELETE FROM paper_funding WHERE settlement_id=?',
                    (r['settlement_id'],))
    con.commit()


def _insert(con, rows):
    for r in rows:
        con.execute(
            'INSERT INTO paper_funding (user_id, trade_id, strategy, pair,'
            ' side, settlement_ms, rate, notional, amount, mark_source,'
            ' settlement_id, venue, exchange_event_id, created_at)'
            ' VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (r['user_id'], r['trade_id'], r['strategy'], r['pair'], r['side'],
             r['settlement_ms'], r['rate'], r['notional'], r['amount'],
             r['mark_source'], r['settlement_id'], r['venue'],
             r['exchange_event_id'], r['created_at']))
    con.commit()


def _reconcile(db, uid, now_ms, deadline=DEADLINE_S):
    from core import instrument_metadata
    from core.funding_schedule import get_default_service
    return db.paper_funding_reconciliation(
        uid, 'gold_oil', since_ms=0,
        instrument_lookup=instrument_metadata.lookup,
        funding_service=get_default_service(),
        settlement_deadline_s=deadline, now_ms=now_ms)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', default='/home/ubuntu/edge-staging/data/staging.db')
    ap.add_argument('--out', required=True)
    ap.add_argument('--workdir', default='/tmp/opencode/v163-deadline')
    args = ap.parse_args(argv)
    workdir = Path(args.workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    copy_path = workdir / 'staging-copy.db'
    dp.backup(args.db, str(copy_path))
    db = DBHandler(f'sqlite:///{copy_path.as_posix()}')
    con = sqlite3.connect(str(copy_path), isolation_level=None)
    con.row_factory = sqlite3.Row
    report = {'source': args.db, 'copy': str(copy_path),
              'deadline_s': DEADLINE_S, 'boundaries': [], 'ok': False}
    try:
        all_ok = True
        # Every XAU row in the copy, so each boundary test can reproduce the
        # exact state at sample time: rows at or before the boundary are kept;
        # later rows did not exist yet.
        all_rows = [dict(r) for r in con.execute(
            'SELECT user_id, trade_id, strategy, pair, side, settlement_ms,'
            ' rate, notional, amount, mark_source, settlement_id, venue,'
            ' exchange_event_id, created_at FROM paper_funding'
            ' WHERE pair = ? ORDER BY settlement_ms', ('XAU/USDT',))]
        for label in BOUNDARIES:
            bms = _ms(label)
            future = [r for r in all_rows
                      if int(r['settlement_ms']) > bms]
            _delete(con, future)
            rec = _reconcile(db, 2, bms + 16_000)
            entry = {
                'boundary': label,
                'rows_removed': len(future),
                'booking_delays_s': sorted(
                    round((datetime.fromisoformat(str(r['created_at']))
                           .replace(tzinfo=timezone.utc)
                           - datetime.fromisoformat(label + ':00+00:00')
                           ).total_seconds(), 2)
                    for r in future
                    if abs(int(r['settlement_ms']) - bms) <= 5000),
                'at_plus_16s': {
                    'pending': rec.get('pending_count'),
                    'missing': rec.get('missing_count'),
                    'oldest_pending_age_s': rec.get('oldest_pending_age_s'),
                    'remaining_s': (rec.get('pending_settlements') or [{}])[0]
                    .get('remaining_s'),
                    'ok': rec.get('ok'),
                    'reconciled': rec.get('reconciled')},
            }
            entry['pending_not_missing'] = bool(
                rec.get('pending_count') == 1
                and rec.get('missing_count') == 0
                and not rec.get('unexpected_settlements')
                and rec.get('ok') is True)
            all_ok = all_ok and entry['pending_not_missing']
            _insert(con, future)
            report['boundaries'].append(entry)

        # Bounded retry: a booking lands while the verifier waits.
        label = BOUNDARIES[0]
        bms = _ms(label)
        future = [r for r in all_rows if int(r['settlement_ms']) > bms]
        boundary_rows = [r for r in future
                         if abs(int(r['settlement_ms']) - bms) <= 5000]
        _delete(con, future)

        def book_later():
            time.sleep(0.6)
            # A separate connection: the sqlite3 module refuses cross-thread
            # use of the main connection, which would silently skip the
            # booking and fake a timeout.
            c2 = sqlite3.connect(str(copy_path), isolation_level=None)
            try:
                _insert(c2, boundary_rows)
            finally:
                c2.close()

        thread = threading.Thread(target=book_later)
        thread.start()
        started = time.monotonic()
        retry = sv._reconcile_with_pending(
            db, 2, 'gold_oil',
            __import__('core.instrument_metadata', fromlist=['lookup']).lookup,
            __import__('core.funding_schedule',
                       fromlist=['get_default_service']).get_default_service(),
            deadline_s=5.0, retry_s=0.1,
            wait_until=time.monotonic() + 5.0, now_ms=bms + 2_000)
        thread.join()
        report['retry'] = {
            'boundary': label,
            'initial_pending': retry.get('initial_pending'),
            'pending_after': retry.get('pending_count'),
            'settled_after_s': retry.get('settled_after_s'),
            'attempts': retry.get('settle_attempts'),
            'ok': retry.get('ok'),
            'reconciled': retry.get('reconciled'),
            'elapsed_s': round(time.monotonic() - started, 3),
        }
        report['retry_ok'] = bool(
            retry.get('initial_pending') == 1
            and retry.get('pending_count') == 0
            and retry.get('ok') is True
            and len(retry.get('settle_attempts') or []) >= 2)
        all_ok = all_ok and report['retry_ok']

        # Overdue: no booking, past the deadline.
        _delete(con, boundary_rows)
        overdue = _reconcile(db, 2, bms + (DEADLINE_S + 1) * 1000)
        report['overdue'] = {
            'boundary': label, 'pending': overdue.get('pending_count'),
            'missing': overdue.get('missing_count'),
            'ok': overdue.get('ok'), 'reconciled': overdue.get('reconciled')}
        report['overdue_ok'] = bool(
            overdue.get('missing_count') == 1
            and overdue.get('pending_count') == 0
            and overdue.get('ok') is False)
        all_ok = all_ok and report['overdue_ok']
        _insert(con, future)
        report['ok'] = all_ok
        return report
    finally:
        con.close()
        db.Session.remove()
        db.engine.dispose()
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(report, indent=2,
                                            default=str) + '\n')


if __name__ == '__main__':
    result = main()
    print(json.dumps({'ok': result['ok'],
                      'boundaries': [(b['boundary'],
                                      b['pending_not_missing'])
                                     for b in result['boundaries']],
                      'retry_ok': result.get('retry_ok'),
                      'overdue_ok': result.get('overdue_ok')}, indent=2))
    sys.exit(0 if result['ok'] else 1)
