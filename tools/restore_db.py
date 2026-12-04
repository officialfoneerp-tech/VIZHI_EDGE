"""Restore a gzipped `mysqldump` backup into the database DATABASE_URL names.

The counterpart of tools/backup_db.py. It is deliberately manual and noisy:

  * it refuses a dump that fails its integrity check (gzip, the trades table
    marker, the trailing "Dump completed" line) - the same gate the backup
    writer applies, so a half-written file is never loaded;
  * it prints the target host/database and requires --yes: restoring is
    destructive and must never happen by accident;
  * credentials go to a 0600 temporary options file, never a command line or
    the environment of the child process;
  * it reports the trades row count before and after.

Run:
    venv/bin/python tools/restore_db.py ~/db-backups/vizhi_edge-20261201-000000.sql.gz
    venv/bin/python tools/restore_db.py <dump> --yes

Restore drill (safe, no production data):
    see docs/recovery/BACKUP_RESTORE.md
"""
import argparse
import gzip
import logging
import os
import pathlib
import subprocess
import sys
import tempfile

from dotenv import dotenv_values
from sqlalchemy.engine import make_url

ROOT = pathlib.Path(__file__).resolve().parent.parent
logging.basicConfig(format='%(asctime)s [%(levelname)s] restore_db: %(message)s',
                    level=logging.INFO)
log = logging.getLogger()


def verify_dump(path):
    """Read the whole dump and check it looks complete. Raises ValueError.

    Reading it once up front is not wasted: it proves the gzip stream and the
    SQL both exist before the database is touched."""
    path = pathlib.Path(path)
    if not path.exists():
        raise ValueError(f'dump not found: {path}')
    try:
        with gzip.open(path, 'rb') as f:
            body = f.read()
    except (OSError, EOFError) as e:
        raise ValueError(f'not a readable gzip dump: {type(e).__name__}: {e}')
    if b'CREATE TABLE `trades`' not in body:
        raise ValueError('dump has no trades table - refusing to restore it')
    if b'Dump completed' not in body[-500:]:
        raise ValueError('dump is truncated (no "Dump completed" trailer) - refusing')
    return body


def _mysql_cnf(url):
    fd, cnf = tempfile.mkstemp(prefix='.myrestore-', suffix='.cnf')
    with os.fdopen(fd, 'w') as f:
        f.write(f"[client]\nuser={url.username}\npassword={url.password}\n"
                f"host={url.host or '127.0.0.1'}\nport={url.port or 3306}\n")
    os.chmod(cnf, 0o600)
    return cnf


def _target(url):
    return f"{url.host or '127.0.0.1'}:{url.port or 3306}/{url.database}"


def _count(cnf, database, run=subprocess.run):
    p = run(['mysql', f'--defaults-extra-file={cnf}', '--batch', '--skip-column-names',
             database, '-e', 'SELECT COUNT(*) FROM trades'],
            capture_output=True, text=True)
    if p.returncode != 0:
        return None
    try:
        return int((p.stdout or '').strip().splitlines()[0])
    except (ValueError, IndexError):
        return None


def restore(path, database_url, yes=False, run=subprocess.run):
    body = verify_dump(path)
    url = make_url(database_url)
    database = url.database
    if not database:
        raise ValueError('DATABASE_URL has no database name')
    target = _target(url)
    if not yes:
        raise ValueError(f'this would overwrite {target} - re-run with --yes to confirm')

    cnf = _mysql_cnf(url)
    try:
        before = _count(cnf, database, run=run)
        log.info(f'restoring {path} -> {target} (trades rows before: {before})')
        p = run(['mysql', f'--defaults-extra-file={cnf}', database],
                input=body, capture_output=True)
        if p.returncode != 0:
            err = p.stderr or b''
            if isinstance(err, bytes):
                err = err.decode(errors='replace')
            raise RuntimeError(f'mysql exited {p.returncode}: {str(err)[:400]}')
        after = _count(cnf, database, run=run)
        if after is None:
            # An import whose row count cannot be VERIFIED is not a verified
            # restore: the mysql client exits 0 on a truncated or failed
            # script just as it does on a complete one. Reporting success on
            # an unverifiable import is how a half-restored book gets called
            # whole. Fail loudly; the dump is still on disk.
            raise RuntimeError(
                f'restore could not verify the post-import row count of '
                f'{target} - treat the database as unverified')
        log.info(f'restore complete: trades rows now {after}')
        return {'target': target, 'before': before, 'after': after}
    finally:
        os.remove(cnf)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('dump')
    ap.add_argument('--yes', action='store_true',
                    help='confirm overwriting the database DATABASE_URL names')
    args = ap.parse_args(argv)
    env = dotenv_values(ROOT / '.env')
    database_url = env.get('DATABASE_URL') or os.environ.get('DATABASE_URL')
    if not database_url:
        log.error('DATABASE_URL is not set in .env')
        return 1
    try:
        restore(args.dump, database_url, yes=args.yes)
    except Exception as e:
        log.error(str(e))
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
