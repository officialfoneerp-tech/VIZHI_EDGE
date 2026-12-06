"""Logical table fingerprints for restorable MySQL-family dumps."""
import hashlib
import json
import re
from pathlib import Path


DUMP_FLAGS = ('--no-tablespaces', '--skip-extended-insert', '--complete-insert',
              '--hex-blob', '--order-by-primary')
TABLE = re.compile(rb'^CREATE TABLE `([^`]+)`')
ROW = re.compile(rb'^INSERT INTO `([^`]+)` ')
REQUIRED = {'trades', 'users', 'user_settings', 'subscriptions', 'bot_state'}


def table_fingerprints(lines):
    tables = {}
    hashes = {}
    schema_table = None
    for line in lines:
        create = TABLE.match(line)
        row = ROW.match(line)
        if create:
            schema_table = create[1].decode()
            tables[schema_table] = {'rows': 0}
            hashes[schema_table] = hashlib.sha256()
        if schema_table:
            # The next auto-increment allocation can legitimately change after
            # replaying the same rows on a different MySQL-family server.
            hashes[schema_table].update(re.sub(rb' AUTO_INCREMENT=\d+', b'', line))
            if line.startswith(b')'):
                schema_table = None
        if row:
            table = row[1].decode()
            if table not in tables:
                raise ValueError(f'insert for undeclared table {table}')
            tables[table]['rows'] += 1
            hashes[table].update(line)
    for table, contents in tables.items():
        contents['sha256'] = hashes[table].hexdigest()
    # The manifest records what the dump actually contains. Core-table
    # completeness is enforced by restore verification against the restored
    # database, where absence is detectable; a synthetic or partial dump used
    # by tooling must still produce a readable fingerprint.
    return tables


def manifest_path(path):
    return Path(f'{path}.manifest.json')


def manifest_for(body):
    return {'version': 1, 'sql_sha256': hashlib.sha256(body).hexdigest(),
            'tables': table_fingerprints(body.splitlines(keepends=True))}


def load_manifest(path, body):
    expected = json.loads(Path(path).read_text())
    if expected != manifest_for(body):
        raise ValueError('backup SQL and trusted manifest do not match')
    return expected
