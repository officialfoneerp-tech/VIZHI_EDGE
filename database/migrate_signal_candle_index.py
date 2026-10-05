"""Add the missing signal_events.source_candle_time index - manually, on purpose.

models.py declares `source_candle_time = Column(..., index=True)`, but
Base.metadata.create_all() never adds an index to a table that already
exists, so production has none and the per-signal dedup lookup
(DBHandler.has_signal_for_candle) scans the table.

This is NOT run at startup: a schema change must not ride along with a
service restart, and the engine and web processes would race to create it.
Run it by hand, once:

    venv/bin/python -m database.migrate_signal_candle_index            # dry run: show plan only
    venv/bin/python -m database.migrate_signal_candle_index --apply    # create the index

MySQL/MariaDB: ADD INDEX ... ALGORITHM=INPLACE, LOCK=NONE - an online
operation; if the server cannot do it without locking the table it refuses
instead of locking. Idempotent: an existing index on the column (any name)
means nothing is done.
"""
import argparse
import os
import sys

from sqlalchemy import create_engine, inspect, text

TABLE = 'signal_events'
COLUMN = 'source_candle_time'
INDEX_NAME = 'ix_signal_events_source_candle_time'   # SQLAlchemy's name for index=True


def plan(engine):
    """{'action': 'create'|'none'|'skip', 'reason': str, 'existing': [...]} - read-only."""
    insp = inspect(engine)
    if TABLE not in insp.get_table_names():
        return {'action': 'skip', 'reason': f'table {TABLE} does not exist', 'existing': []}
    cols = {c['name'] for c in insp.get_columns(TABLE)}
    if COLUMN not in cols:
        return {'action': 'skip', 'reason': f'column {TABLE}.{COLUMN} does not exist', 'existing': []}
    existing = [i['name'] for i in insp.get_indexes(TABLE)
                if (i.get('column_names') or [None])[0] == COLUMN]
    if existing:
        return {'action': 'none', 'reason': f'already indexed by {existing}', 'existing': existing}
    return {'action': 'create', 'reason': f'no index leads with {COLUMN}', 'existing': []}


def apply(engine):
    """Create the index if (and only if) plan() says so. Returns the plan used."""
    p = plan(engine)
    if p['action'] != 'create':
        return p
    if engine.dialect.name in ('mysql', 'mariadb'):
        ddl = (f'ALTER TABLE {TABLE} ADD INDEX {INDEX_NAME} ({COLUMN}), '
               f'ALGORITHM=INPLACE, LOCK=NONE')
    else:
        ddl = f'CREATE INDEX IF NOT EXISTS {INDEX_NAME} ON {TABLE} ({COLUMN})'
    with engine.begin() as conn:
        conn.execute(text(ddl))
    return p


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('--apply', action='store_true', help='create the index (default: dry run)')
    args = ap.parse_args(argv)
    try:
        from dotenv import load_dotenv
        load_dotenv(os.path.join(os.getcwd(), '.env'))
    except ImportError:
        pass
    engine = create_engine(os.environ.get('DATABASE_URL', 'sqlite:///database/tradingbot.db'))
    try:
        before = plan(engine)
        print(f'dialect={engine.dialect.name} plan: {before["action"]} ({before["reason"]})')
        if not args.apply:
            print('dry run - nothing changed. Re-run with --apply to create the index.')
            return 0
        apply(engine)
        after = plan(engine)
        print(f'after: {after["action"]} ({after["reason"]})')
        return 0 if after['action'] in ('none', 'skip') else 1
    finally:
        engine.dispose()


if __name__ == '__main__':
    sys.exit(main())
