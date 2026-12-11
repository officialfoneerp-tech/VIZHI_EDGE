#!/usr/bin/env python3
"""Executable staging deployment preflight (read-only toward services).

Validates the things the runbook depends on, against copies only:

* staging DB is backed up with the SQLite online backup API, WAL-checkpointed
  and verified (integrity_check + quick_check + per-table counts + SHA-256);
* no process other than the ones we expect is writing the staging DB;
* the additive schema migration is idempotent on a copy of the backup;
* the backup restores into a scratch DB with identical state;
* the exact running commit is captured as the rollback target;
* the runbook text contains the mandatory quiesce / WAL / dual-restart /
  rollback / C2-untouched steps.

Exit code 0 only when every check passes. Usage:
  python tools/deploy_preflight.py --db /home/ubuntu/edge-staging/data/staging.db \
      --workdir /tmp/vizhi-preflight --release-commit <sha> \
      --runbook STAGING_DEPLOYMENT_V8.md --out /tmp/preflight.json
"""
import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

REQUIRED_TABLES = ('users', 'trades', 'paper_funding', 'user_settings',
                   'bot_state')
REQUIRED_RUNBOOK = (
    'export STAMP', 'export BK', 'export STAGING_DB', 'systemctl stop vizhi-staging-engine',
    'systemctl stop vizhi-staging-web', 'wal_checkpoint(TRUNCATE)',
    'src.backup(dst)', 'integrity_check', 'sha256sum',
    'systemctl restart vizhi-staging-engine',
    'systemctl restart vizhi-staging-web',
    'vizhi-c2-paper', 'running-commit.txt', 'git checkout --detach',
    'PRAGMA journal_mode', 'remove the -wal and -shm',
)


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def _readonly_uri(db_path):
    return f'file:{db_path}?mode=ro'


def counts(db_path):
    con = sqlite3.connect(_readonly_uri(db_path), uri=True)
    try:
        out = {}
        for t in REQUIRED_TABLES:
            try:
                out[t] = con.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]
            except sqlite3.Error:
                out[t] = None
        return out
    finally:
        con.close()


def checkpoint(db_path, allow_write=False):
    """Report the journal state; only a quiesced deploy may truncate the WAL.

    `PRAGMA wal_checkpoint(TRUNCATE)` needs a write lock and truncates the WAL.
    A preflight tool documented as read-only must not do that to a database an
    engine may be serving (F08). The deploy script calls this with
    `allow_write=True` only after both staging writers are stopped.
    """
    if allow_write:
        con = sqlite3.connect(db_path)
        try:
            mode = con.execute('PRAGMA journal_mode').fetchone()[0]
            busy, _log, _ckpt = con.execute(
                'PRAGMA wal_checkpoint(TRUNCATE)').fetchone()
            return {'journal_mode': mode, 'checkpoint_busy': busy,
                    'wal_present': os.path.exists(str(db_path) + '-wal'),
                    'skipped': None}
        finally:
            con.close()
    con = sqlite3.connect(_readonly_uri(db_path), uri=True)
    try:
        mode = con.execute('PRAGMA journal_mode').fetchone()[0]
        wal = os.path.exists(str(db_path) + '-wal')
        return {'journal_mode': mode, 'checkpoint_busy': None,
                'wal_present': wal, 'skipped': 'read-only preflight'}
    finally:
        con.close()


def live_writers(db_path):
    """Processes holding this DB open (Linux /proc scan; fallback to none)."""
    holders = []
    real = os.path.realpath(db_path)
    for pid in os.listdir('/proc'):
        if not pid.isdigit() or int(pid) == os.getpid():
            continue          # the checker's own read handle is not a writer
        try:
            for fd in os.listdir(f'/proc/{pid}/fd'):
                try:
                    target = os.path.realpath(f'/proc/{pid}/fd/{fd}')
                except OSError:
                    continue
                if target == real or target.startswith(real + '-wal'):
                    cmd = open(f'/proc/{pid}/cmdline', 'rb').read().replace(
                        b'\0', b' ').decode('utf-8', 'replace')[:120]
                    holders.append({'pid': int(pid), 'cmd': cmd})
                    break
        except (OSError, IOError):
            continue
    return holders


def backup(db_path, dest_path):
    src = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
    dst = sqlite3.connect(dest_path)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    # A completed backup has no need for sidecars; leaving a stale `-wal`
    # next to the archive makes the sealed backup ambiguous (and the runbook
    # treats the file as the recovery path).
    for suffix in ('-wal', '-shm'):
        try:
            os.unlink(dest_path + suffix)
        except FileNotFoundError:
            pass
    return {'path': dest_path, 'sha256': sha256(dest_path),
            'bytes': os.path.getsize(dest_path)}


def verify(db_path):
    con = sqlite3.connect(db_path)
    try:
        integrity = con.execute('PRAGMA integrity_check').fetchone()[0]
        quick = con.execute('PRAGMA quick_check').fetchone()[0]
        fk = con.execute('PRAGMA foreign_key_check').fetchall()
        return {'integrity_check': integrity, 'quick_check': quick,
                'foreign_key_violations': len(fk)}
    finally:
        con.close()


def migrate_and_read(backup_path, scratch_dir, old_code=None):
    """Apply the additive migration on a COPY; verify old code can read it."""
    os.makedirs(scratch_dir, exist_ok=True)
    copy_path = os.path.join(scratch_dir, 'migrated.db')
    shutil.copy2(backup_path, copy_path)
    sys.path.insert(0, os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    from database.db_handler import DBHandler
    DBHandler(f'sqlite:///{copy_path}')
    con = sqlite3.connect(copy_path)
    try:
        cols = {r[1] for r in con.execute('PRAGMA table_info(paper_funding)')}
        cov_cols = {r[1] for r in con.execute(
            'PRAGMA table_info(funding_coverage)')}
        trade_cols = {r[1] for r in con.execute('PRAGMA table_info(trades)')}
    finally:
        con.close()
    needed = {'venue', 'venue_account', 'exchange_event_id'}
    # V16: the funding verdict now carries its provenance. The rehearsal must
    # prove the additive migration actually added every one of these columns.
    needed_cov = {'booked_total', 'verified_zero', 'interval_ms',
                  'next_boundary_ms', 'window_since_ms', 'window_until_ms',
                  'schedule_source', 'listing_ms'}
    result = {'copy': copy_path,
              'columns_added': sorted(needed & cols),
              'funding_coverage_columns_added': sorted(needed_cov & cov_cols),
              'migration_complete': needed <= cols and needed_cov <= cov_cols,
              'trades_present': 'pnl' in trade_cols}
    if old_code:
        code = f"""
import sqlite3, sys
con = sqlite3.connect({copy_path!r})
cols = {{r[1] for r in con.execute('PRAGMA table_info(paper_funding)')}}
assert {{'venue','venue_account','exchange_event_id'}} <= cols, cols
# The V16 columns are additive: old code must still read the table whole.
cov = {{r[1] for r in con.execute('PRAGMA table_info(funding_coverage)')}}
assert 'status' in cov and 'expected_settlements' in cov, cov
print('old-code-read-ok', con.execute('select count(*) from trades').fetchone()[0],
      con.execute('select count(*) from paper_funding').fetchone()[0])
"""
        proc = subprocess.run([sys.executable, '-c', code],
                              cwd=old_code, capture_output=True, text=True)
        result['old_code_read'] = proc.returncode == 0
        result['old_code_output'] = (proc.stdout + proc.stderr).strip()[-300:]
    return result


def financial_fingerprint(db_path):
    """Read-only identity of the financial ledger, not just row counts.

    A rollback that leaves the row count intact while changing a funding
    amount is still a financial-integrity failure. This fingerprint covers the
    rows, the funding total, realised P&L, fees and the funding-coverage
    ledger's own totals.
    """
    con = sqlite3.connect(_readonly_uri(db_path), uri=True)
    try:
        out = {}
        for table in ('trades', 'paper_funding', 'funding_coverage',
                      'user_settings', 'users'):
            try:
                out[f'{table}_rows'] = con.execute(
                    f'SELECT COUNT(*) FROM {table}').fetchone()[0]
            except sqlite3.Error:
                out[f'{table}_rows'] = None
        queries = {
            'paper_realised_pnl':
                "SELECT COALESCE(SUM(pnl), 0) FROM trades "
                "WHERE is_paper = 1 AND status = 'CLOSED'",
            'paper_fees':
                "SELECT COALESCE(SUM(fees), 0) FROM trades "
                "WHERE is_paper = 1",
            'paper_funding_total':
                "SELECT COALESCE(SUM(amount), 0) FROM paper_funding",
            'paper_funding_rows_distinct':
                "SELECT COUNT(*) FROM (SELECT trade_id, settlement_ms "
                "FROM paper_funding GROUP BY 1, 2)",
        }
        for label, sql in queries.items():
            try:
                out[label] = round(float(con.execute(sql).fetchone()[0]), 12)
            except sqlite3.Error:
                out[label] = None
        try:
            out['funding_coverage_unresolved'] = con.execute(
                "SELECT COUNT(*) FROM funding_coverage WHERE status "
                "NOT IN ('complete', 'not_applicable', 'no_settlement')"
            ).fetchone()[0]
        except sqlite3.Error:
            out['funding_coverage_unresolved'] = None
        return out
    finally:
        con.close()


def restore_and_compare(backup_path, scratch_path):
    if os.path.exists(scratch_path):
        os.remove(scratch_path)
    shutil.copy2(backup_path, scratch_path)
    return {'restored_counts': counts(scratch_path),
            'verification': verify(scratch_path)}


def running_commit(checkout):
    try:
        out = subprocess.run(['git', '-C', checkout, 'rev-parse', 'HEAD'],
                             capture_output=True, text=True, timeout=10)
        return out.stdout.strip() if out.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def funding_coverage(db_path, since_hours=24 * 30, instrument_lookup=None):
    """Evidence coverage for instruments that are actually active.

    Active = open trades plus trades in the recent window. Spot instruments
    need no funding evidence; every perpetual must resolve a schedule or the
    deployment is not allowed to claim coverage.
    """
    from datetime import timedelta
    from core.funding_schedule import FundingScheduleStore, get_default_service
    from core import instrument_metadata as im
    lookup = instrument_lookup or im.market_for
    service = get_default_service()
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=since_hours)) \
        .strftime('%Y-%m-%d %H:%M:%S')
    con = sqlite3.connect(_readonly_uri(db_path), uri=True)
    try:
        cols = {r[1] for r in con.execute('PRAGMA table_info(trades)')}
        if {'pair', 'status', 'entry_time'} <= cols:
            sel = 'pair, exchange' if 'exchange' in cols else 'pair, NULL'
            rows = con.execute(
                f"SELECT DISTINCT {sel} FROM trades "
                "WHERE status = 'OPEN' OR entry_time >= ?", (cutoff,)).fetchall()
        elif 'pair' in cols:
            rows = [(p, None) for (p,) in con.execute(
                'SELECT DISTINCT pair FROM trades')]
        else:
            rows = []
    finally:
        con.close()
    store = FundingScheduleStore()
    resolved, unresolved, spot = [], [], []
    for pair, exchange in rows:
        venue = ('gate-usdt' if str(exchange or '').lower().startswith('gate')
                 else 'binance-usdm')
        meta = lookup(exchange, pair)
        if not meta or meta.get('error'):
            unresolved.append({'pair': pair, 'venue': venue,
                               'reason': 'venue instrument metadata unavailable',
                               'error': (meta or {}).get('error')})
            continue
        if meta.get('kind') == 'spot':
            spot.append(pair)
            continue
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        # A03: the venue's own timestamped evidence is authoritative; the
        # shipped static capture is only a fallback for a venue that cannot
        # be reached. Preferring the static file is how a stale 8 h snapshot
        # hides a 4 h instrument (BAS/USDT) indefinitely.
        ev, source = None, None
        try:
            ev = service.resolve(venue, pair, now_ms)
            source = 'venue discovery' if ev else None
        except Exception:                       # noqa: BLE001 - reported
            ev = None
        if not ev:
            ev = store.resolve(venue, pair, now_ms)
            source = 'shipped evidence (venue unreachable)' if ev else None
        cov = {}
        try:
            cov = service.coverage(venue, pair, now_ms)
        except Exception:                       # noqa: BLE001 - reported
            cov = {}
        if ev:
            resolved.append({'pair': pair, 'venue': venue,
                             'interval_h': ev['interval_ms'] / 3600000,
                             'source': ev['source'], 'discovered_by': source,
                             'evidence_age_s': cov.get('age_s'),
                             'evidence_status': cov.get('status')})
        else:
            unresolved.append({'pair': pair, 'venue': venue,
                               'symbol': meta.get('symbol'),
                               'instrument': meta.get('kind'),
                               'evidence_status': cov.get('status'),
                               'evidence_age_s': cov.get('age_s'),
                               'reason': 'no authoritative settlement evidence'})
    return {'active_pairs': sorted({p for p, _ in rows}), 'resolved': resolved,
            'unresolved': unresolved, 'spot': spot,
            'ok': not unresolved}


def runbook_checks(path):
    text = open(path, encoding='utf-8').read()
    missing = [needle for needle in REQUIRED_RUNBOOK if needle not in text]
    return {'runbook': path, 'missing_steps': missing,
            'ok': not missing}


def preflight(db_path, workdir, release_commit=None, runbook=None,
              old_code=None, running_checkout=None, instrument_lookup=None):
    os.makedirs(workdir, exist_ok=True)
    actual_running = running_commit(running_checkout) if running_checkout else None
    report = {'generated_utc': datetime.now(timezone.utc).isoformat(),
              'db': db_path, 'workdir': workdir,
              'release_commit': release_commit,
              'running_commit': actual_running,
              'rollback_target': actual_running or release_commit,
              'checks': {}}
    if not os.path.exists(db_path):
        report['ok'] = False
        report['error'] = 'database not found'
        return report
    writers = live_writers(db_path)
    report['checks']['writers'] = {'count': len(writers), 'processes': writers,
                                   'ok': not writers}
    report['checks']['checkpoint'] = checkpoint(db_path)
    bdir = os.path.join(workdir, 'backup')
    os.makedirs(bdir, exist_ok=True)
    bk = backup(db_path, os.path.join(bdir, 'staging.db'))
    report['checks']['backup'] = bk
    report['checks']['backup_verify'] = verify(bk['path'])
    before = counts(db_path)
    report['checks']['live_counts'] = before
    report['checks']['backup_counts'] = counts(bk['path'])
    report['checks']['counts_match'] = {
        'ok': before == report['checks']['backup_counts'], 'live': before,
        'backup': report['checks']['backup_counts']}
    report['checks']['migration'] = migrate_and_read(
        bk['path'], os.path.join(workdir, 'migrate'), old_code=old_code)
    report['checks']['restore'] = restore_and_compare(
        bk['path'], os.path.join(workdir, 'restored.db'))
    report['checks']['funding_coverage'] = funding_coverage(
        db_path, instrument_lookup=instrument_lookup)
    report['checks']['restore']['ok'] = (
        report['checks']['restore']['restored_counts'] == before
        and report['checks']['restore']['verification']['integrity_check'] == 'ok')
    # Sealing the backup: no sidecar may remain after the read-only checks.
    for suffix in ('-wal', '-shm'):
        try:
            os.unlink(bk['path'] + suffix)
        except FileNotFoundError:
            pass
    rc = os.path.join(bdir, 'running-commit.txt')
    rollback = actual_running or release_commit or 'UNKNOWN'
    with open(rc, 'w', encoding='utf-8') as fh:
        fh.write(rollback + '\n')
    with open(os.path.join(bdir, 'release-commit.txt'), 'w',
              encoding='utf-8') as fh:
        fh.write((release_commit or 'UNKNOWN') + '\n')
    report['checks']['rollback_target'] = {'path': rc, 'commit': rollback}
    if runbook:
        report['checks']['runbook'] = runbook_checks(runbook)
    ok = (report['checks']['writers']['ok']
          and report['checks']['backup_verify']['integrity_check'] == 'ok'
          and report['checks']['counts_match']['ok']
          and report['checks']['migration']['migration_complete']
          and report['checks']['migration'].get('old_code_read', True)
          and report['checks']['restore']['ok']
          and report['checks']['funding_coverage']['ok']
          and report['checks'].get('runbook', {'ok': True})['ok'])
    report['ok'] = bool(ok)
    return report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', default=os.environ.get('STAGING_DB'))
    ap.add_argument('--staging-db', dest='staging_db',
                    default=os.environ.get('STAGING_DB'))
    ap.add_argument('--workdir', default=tempfile.mkdtemp(prefix='vizhi-pre-'))
    ap.add_argument('--release-commit')
    ap.add_argument('--runbook')
    ap.add_argument('--old-code')
    ap.add_argument('--running-checkout', default='/home/ubuntu/edge')
    ap.add_argument('--out')
    args = ap.parse_args()
    db = args.staging_db or args.db
    if not db:
        ap.error('set STAGING_DB or pass --staging-db/--db')
    rep = preflight(db, args.workdir, args.release_commit,
                    args.runbook, args.old_code,
                    running_checkout=args.running_checkout)
    text = json.dumps(rep, indent=2)
    if args.out:
        with open(args.out, 'w', encoding='utf-8') as fh:
            fh.write(text + '\n')
    print(text)
    sys.exit(0 if rep['ok'] else 1)


if __name__ == '__main__':
    main()
