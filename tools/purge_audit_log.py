"""Delete audit_log rows older than the published 30-day retention.

Run daily from the ubuntu crontab. Exact predicate, counted before and after,
inside one transaction: if the post-delete count of old rows is not zero, or
the rows removed differ from the rows counted, it rolls back.

    venv/bin/python tools/purge_audit_log.py            # delete
    venv/bin/python tools/purge_audit_log.py --dry-run  # count only
"""
import logging
import os
import pathlib
import sys

from dotenv import load_dotenv
from sqlalchemy import create_engine, text

RETENTION_DAYS = 30
ROOT = pathlib.Path(__file__).resolve().parent.parent
logging.basicConfig(format='%(asctime)s [%(levelname)s] purge_audit_log: %(message)s',
                    level=logging.INFO)
log = logging.getLogger()

OLD = f"created_at < UTC_TIMESTAMP() - INTERVAL {RETENTION_DAYS} DAY"


def main(dry_run=False):
    load_dotenv(ROOT / '.env')
    engine = create_engine(os.environ['DATABASE_URL'])
    with engine.begin() as c:                    # one transaction; rolls back on raise
        before = c.execute(text(f"SELECT COUNT(*) FROM audit_log WHERE {OLD}")).scalar()
        if dry_run or not before:
            log.info(f"{before} row(s) older than {RETENTION_DAYS} days"
                     f"{' (dry run, nothing deleted)' if dry_run else ''}")
            return 0
        removed = c.execute(text(f"DELETE FROM audit_log WHERE {OLD}")).rowcount
        left = c.execute(text(f"SELECT COUNT(*) FROM audit_log WHERE {OLD}")).scalar()
        if removed != before or left:
            raise RuntimeError(f"counted {before}, deleted {removed}, {left} left - rolled back")
    log.info(f"deleted {removed} audit_log row(s) older than {RETENTION_DAYS} days")
    return 0


if __name__ == '__main__':
    sys.exit(main(dry_run='--dry-run' in sys.argv))
