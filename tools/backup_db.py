"""Daily dump of the vizhi_edge database, kept for the published 30 days.

Run from the ubuntu crontab. The password is read from .env and handed to
mysqldump through a 0600 options file that exists only for the run, so it
never appears on a command line or in `ps`. A dump is kept only if it
decompresses and contains the trades table; dumps older than RETENTION_DAYS
are then deleted.

    venv/bin/python tools/backup_db.py
"""
import gzip
import json
import logging
import os
import pathlib
import subprocess
import sys
import tempfile
import time

from dotenv import dotenv_values
from sqlalchemy.engine import make_url

try:
    from .backup_manifest import DUMP_FLAGS, manifest_for, manifest_path
except ImportError:
    from backup_manifest import DUMP_FLAGS, manifest_for, manifest_path

RETENTION_DAYS = 30
ROOT = pathlib.Path(__file__).resolve().parent.parent
DEST = pathlib.Path.home() / 'db-backups'
logging.basicConfig(format='%(asctime)s [%(levelname)s] backup_db: %(message)s', level=logging.INFO)
log = logging.getLogger()


def main():
    url = make_url(dotenv_values(ROOT / '.env')['DATABASE_URL'])
    DEST.mkdir(mode=0o700, exist_ok=True)
    os.chmod(DEST, 0o700)
    stamp = time.strftime('%Y%m%d-%H%M%S', time.gmtime())
    out = DEST / f'{url.database}-{stamp}.sql.gz'
    part = out.with_suffix('.gz.part')

    fd, cnf = tempfile.mkstemp(prefix='.mydump-', suffix='.cnf')
    try:
        with os.fdopen(fd, 'w') as f:
            f.write(f"[client]\nuser={url.username}\npassword={url.password}\n"
                    f"host={url.host or '127.0.0.1'}\nport={url.port or 3306}\n")
        os.umask(0o077)
        with open(part, 'wb') as raw, gzip.GzipFile(fileobj=raw, mode='wb') as gz:
            p = subprocess.Popen(['mysqldump', f'--defaults-extra-file={cnf}', '--single-transaction',
                                  *DUMP_FLAGS, '--routines', '--triggers', url.database],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            for chunk in iter(lambda: p.stdout.read(1 << 16), b''):
                gz.write(chunk)
            err = p.stderr.read().decode(errors='replace').strip()
            if p.wait() != 0:
                raise RuntimeError(f'mysqldump exited {p.returncode}: {err[:300]}')
    finally:
        os.remove(cnf)

    with gzip.open(part, 'rb') as g:
        body = g.read()
    if b'CREATE TABLE `trades`' not in body or b'Dump completed' not in body[-300:]:
        part.unlink()
        raise RuntimeError('dump is incomplete - discarded')
    manifest = manifest_path(out)
    manifest_part = manifest.with_suffix('.json.part')
    try:
        manifest_part.write_text(json.dumps(manifest_for(body), indent=2, sort_keys=True) + '\n')
        manifest_part.rename(manifest)
        part.rename(out)
    finally:
        manifest_part.unlink(missing_ok=True)
        part.unlink(missing_ok=True)
    os.chmod(out, 0o600)
    log.info(f'wrote {out} ({out.stat().st_size} bytes, {len(body)} uncompressed)')

    cutoff = time.time() - RETENTION_DAYS * 86400
    for old in DEST.glob(f'{url.database}-*.sql.gz'):
        if old.stat().st_mtime < cutoff:
            old.unlink()
            manifest_path(old).unlink(missing_ok=True)
            log.info(f'deleted {old.name} (older than {RETENTION_DAYS} days)')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as e:
        log.error(str(e))
        sys.exit(1)
