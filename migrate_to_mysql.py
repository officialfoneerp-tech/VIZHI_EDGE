"""One-time copy of the SQLite database into MariaDB.

Creates the schema from the SQLAlchemy models, copies every row table by
table, then verifies the counts match before reporting success. Safe to
re-run: it refuses to touch a target that already holds data unless --force.

Usage: ./venv/bin/python migrate_to_mysql.py <mysql_url> [--force]
"""
import sys
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker
from database.models import Base

SQLITE_URL = 'sqlite:///database/tradingbot.db'
# Order matters only for readability here — no FK constraints are declared.
TABLES = ['users', 'subscriptions', 'user_settings', 'trades',
          'bot_state', 'daily_stats', 'audit_log']


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    target_url = sys.argv[1]
    force = '--force' in sys.argv

    src = create_engine(SQLITE_URL)
    dst = create_engine(target_url, pool_pre_ping=True)

    print('Creating schema in target...')
    Base.metadata.create_all(dst)

    dst_insp = inspect(dst)
    existing = {}
    with dst.connect() as c:
        for t in TABLES:
            if t in dst_insp.get_table_names():
                existing[t] = c.execute(text(f'SELECT COUNT(*) FROM `{t}`')).scalar()
    if any(v for v in existing.values()) and not force:
        print(f'Target already has rows: { {k:v for k,v in existing.items() if v} }')
        print('Refusing to overwrite. Re-run with --force if that is intended.')
        sys.exit(2)

    src_insp = inspect(src)
    summary = {}
    with src.connect() as sc, dst.begin() as dc:
        if force:
            dc.execute(text('SET FOREIGN_KEY_CHECKS=0'))
            for t in reversed(TABLES):
                if t in dst_insp.get_table_names():
                    dc.execute(text(f'DELETE FROM `{t}`'))
            dc.execute(text('SET FOREIGN_KEY_CHECKS=1'))

        for t in TABLES:
            if t not in src_insp.get_table_names():
                print(f'  {t:16s} not in source, skipped')
                continue
            cols = [c['name'] for c in src_insp.get_columns(t)]
            rows = sc.execute(text(f'SELECT {", ".join(cols)} FROM {t}')).fetchall()
            if not rows:
                summary[t] = 0
                print(f'  {t:16s} 0 rows')
                continue
            collist = ', '.join(f'`{c}`' for c in cols)
            placeholders = ', '.join(f':{c}' for c in cols)
            stmt = text(f'INSERT INTO `{t}` ({collist}) VALUES ({placeholders})')
            dc.execute(stmt, [dict(zip(cols, r)) for r in rows])
            summary[t] = len(rows)
            print(f'  {t:16s} {len(rows)} rows')

    print('\nVerifying...')
    ok = True
    with dst.connect() as c:
        for t, n in summary.items():
            got = c.execute(text(f'SELECT COUNT(*) FROM `{t}`')).scalar()
            mark = 'OK ' if got == n else 'MISMATCH'
            if got != n:
                ok = False
            print(f'  {t:16s} source={n:<6} target={got:<6} {mark}')

    # Keep AUTO_INCREMENT ahead of the copied ids so new inserts don't collide
    with dst.begin() as c:
        for t in ['users', 'subscriptions', 'trades', 'audit_log']:
            try:
                mx = c.execute(text(f'SELECT COALESCE(MAX(id),0) FROM `{t}`')).scalar()
                c.execute(text(f'ALTER TABLE `{t}` AUTO_INCREMENT = {int(mx) + 1}'))
            except Exception as e:
                print(f'  (could not bump AUTO_INCREMENT on {t}: {e})')

    print('\nMIGRATION OK' if ok else '\nMIGRATION FAILED — counts do not match')
    sys.exit(0 if ok else 3)


if __name__ == '__main__':
    main()

