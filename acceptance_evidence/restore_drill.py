"""Exercise a verified restore and reject altered SQL before import."""
import gzip
import hashlib
import json
import os
from pathlib import Path
from secrets import token_urlsafe
from tempfile import TemporaryDirectory

from sqlalchemy import inspect, text
from sqlalchemy.engine import make_url
from database.db_handler import DBHandler
from tools import backup_db, restore_db


def snapshot(db):
    result = {}
    with db.engine.connect() as conn:
        for name in inspect(conn).get_table_names():
            rows = [json.dumps(list(r), default=str, separators=(',', ':'))
                    for r in conn.execute(text(f'SELECT * FROM `{name}`'))]
            result[name] = {'rows':len(rows), 'sha256':hashlib.sha256(
                '\n'.join(sorted(rows)).encode()).hexdigest()}
    return result


def main():
    source, dest = (os.environ[k] for k in ('AUDIT_RESTORE_SOURCE','AUDIT_RESTORE_TARGET'))
    for address, schema in ((source,'vizhi_drill_source'),(dest,'vizhi_drill_target')):
        u=make_url(address)
        assert (u.host,u.port,u.database)==('127.0.0.1',43368,schema)
    src, target = DBHandler(source), DBHandler(dest)
    account = src.create_user('sample@example.test', token_urlsafe(22))
    assert account['ok']
    assert src.log_trade(dict(user_id=account['user_id'], pair='TEST/USDT',
                              side='LONG', amount=1, entry_price=100, is_paper=True))
    with TemporaryDirectory(prefix='vizhi-postfix-restore-') as tmp:
        folder = Path(tmp)
        (folder/'.env').write_text('DATABASE_URL='+source+'\n')
        (folder/'.env').chmod(0o600)
        backup_db.ROOT, backup_db.DEST = folder, folder/'dumps'
        assert backup_db.main()==0
        dump, = backup_db.DEST.glob('*.sql.gz')
        good = restore_db.restore(dump, dest, yes=True)
        expected = snapshot(src)
        restored = snapshot(target)
        assert expected==restored
        corrupt = folder/'omitted-user.sql.gz'
        body = gzip.decompress(dump.read_bytes())
        prefix, marker, suffix = body.rpartition(b'-- Dump completed')
        assert marker
        corrupt.write_bytes(gzip.compress(prefix+b'DELETE FROM users;\n'+marker+suffix))
        assert good['verified']
        sidecar = Path(f'{dump}.manifest.json')
        try:
            restore_db.restore(corrupt, dest, yes=True, manifest=sidecar)
        except ValueError as exc:
            assert 'manifest do not match' in str(exc)
        else:
            raise AssertionError('altered dump accepted under trusted manifest')
        assert snapshot(target) == restored
        print(json.dumps({'tables_verified': len(expected), 'row_counts': {k: v['rows'] for k, v in expected.items()},
                          'restore_verified': good['verified'],
                          'altered_dump_rejected_before_import': True}, indent=2))



if __name__=='__main__':
    main()
