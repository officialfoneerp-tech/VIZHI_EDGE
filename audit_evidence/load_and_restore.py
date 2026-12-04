"""Run the shipped load harness on synthetic candles, then verify a local restore."""
import hashlib
import json
import os
import pathlib
import sys
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd
from sqlalchemy import inspect, text

from database.db_handler import DBHandler
from tools import backup_db, load_test, restore_db
from core.indicators import Indicators

OUT = pathlib.Path(os.environ.get(
    "AUDIT_OUTPUT_DIR", pathlib.Path(__file__).resolve().parent
)).resolve()


def synthetic_market(pairs, cfg):
    frames = {}
    for i, pair in enumerate(pairs):
        rng = np.random.default_rng(701 + i)
        count = 1200
        close = (50 + i) * np.exp(np.cumsum(rng.normal(0, .009, count)))
        opening = np.r_[close[0], close[:-1]]
        periods = pd.date_range('2026-01-01', periods=count, freq='h', tz='UTC')
        raw = pd.DataFrame({
            'ts': periods.astype('int64') // 10**6,
            'open': opening, 'high': np.maximum(opening, close) * 1.005,
            'low': np.minimum(opening, close) * .995, 'close': close,
            'volume': rng.lognormal(6, .3, count),
        })
        df = raw.tail(260).reset_index(drop=True)
        df['timestamp'] = pd.to_datetime(df['ts'], unit='ms', utc=True)
        htf = load_test.htf_frame(raw, '4h').tail(220).reset_index(drop=True)
        htf['timestamp'] = htf['dt']
        frames[pair] = {'df': Indicators.add_all_indicators(df, cfg['strategy']),
                        'htf': Indicators.add_all_indicators(htf, cfg['strategy']),
                        'volume_24h': 0, 'volume_rank': 0,
                        'pair_universe_size': len(pairs)}
    return frames


def snapshot(db):
    tables = {}
    with db.engine.connect() as conn:
        for table in inspect(conn).get_table_names():
            entries = [json.dumps(list(r), default=str, separators=(',', ':'))
                       for r in conn.execute(text(f'SELECT * FROM `{table}`'))]
            blob = '\n'.join(sorted(entries)).encode()
            tables[table] = {'rows': len(entries), 'sha256': hashlib.sha256(blob).hexdigest()}
    return tables


def main():
    source = os.environ['STAGING_DATABASE_URL']
    target = os.environ['AUDIT_RESTORE_DB_URL']
    from sqlalchemy.engine import make_url
    assert make_url(source).database == 'vizhi_load_test'
    assert make_url(target).database == 'vizhi_restore_test'
    assert all(make_url(url).host == '127.0.0.1' and make_url(url).port == 43367
               for url in (source, target))
    load_test.market = synthetic_market
    sys.argv = ['load_test', '--accounts', '250', '--pairs', '20', '--workers', '40',
                '--json', str(OUT / 'load-250-synthetic.json')]
    if load_test.main() != 0:
        raise RuntimeError('load harness returned failure')
    db = DBHandler(source)
    with db.engine.connect() as conn:
        writes = dict(conn.execute(text(
            "SELECT status, COUNT(*) FROM trades WHERE entry_reason='load probe' GROUP BY status"
        )).all())
    assert writes == {'CLOSED': 250}, writes
    with TemporaryDirectory(prefix='vizhi-audit-export-') as temp:
        root = pathlib.Path(temp)
        (root / '.env').write_text(f'DATABASE_URL={source}\n')
        (root / '.env').chmod(0o600)
        backup_db.ROOT, backup_db.DEST = root, root / 'backups'
        assert backup_db.main() == 0
        dump, = backup_db.DEST.glob('*.sql.gz')
        before = snapshot(db)
        result = restore_db.restore(dump, target, yes=True)
        restored = DBHandler(target)
        after = snapshot(restored)
        evidence = {'write_probe_status_counts': writes, 'source_tables': before,
                    'restored_tables': after, 'identical': before == after,
                    'restore_runner': result,
                    'dump_sha256': hashlib.sha256(dump.read_bytes()).hexdigest()}
        (OUT / 'restore-manifest.json').write_text(json.dumps(evidence, indent=2) + '\n')
        assert before == after
        print(f'Restore independently matched {len(before)} table row counts and digests')


if __name__ == '__main__':
    main()
