"""Restore tool: integrity gate, --yes guard, and the actual mysql call.

Uses a stub `mysql` on PATH, so no server and no credentials are needed. The
properties tested are the ones a restore drill depends on: a truncated dump is
refused before the database is touched, and a good dump is decompressed into
the database named by DATABASE_URL.
"""
import gzip
import os
import stat

import pytest

from tools import restore_db


GOOD_DUMP = """\
-- MySQL dump 10.13
CREATE TABLE `trades` (`id` int);
INSERT INTO `trades` VALUES (1);
-- Dump completed on 2026-12-04
"""


def _dump(tmp_path, body=GOOD_DUMP):
    p = tmp_path / 'backup.sql.gz'
    with gzip.open(p, 'wt') as f:
        f.write(body)
    return p


def _url():
    return 'mysql+pymysql://vizhi:pw@db.example:3307/vizhi_edge'


class _Result:
    def __init__(self, returncode=0, stdout='', stderr=''):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


def _stub_mysql(tmp_path):
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    p = bin_dir / 'mysql'
    p.write_text(
        '#!/bin/sh\n'
        'for a in "$@"; do\n'
        '  if [ "$a" = "--batch" ]; then echo 42; exit 0; fi\n'
        'done\n'
        f'cat > {tmp_path}/loaded.sql\n'
        'cat <<\'SQL\'\n42\nSQL\n')
    p.chmod(p.stat().st_mode | stat.S_IXUSR)
    return bin_dir


def test_truncated_dump_is_refused_before_any_write(tmp_path):
    bad = _dump(tmp_path, GOOD_DUMP.replace('-- Dump completed on 2026-12-04', ''))
    with pytest.raises(ValueError, match='truncated'):
        restore_db.restore(bad, _url(), yes=True)
    assert not (tmp_path / 'loaded.sql').exists()


def test_dump_without_trades_table_is_refused(tmp_path):
    bad = _dump(tmp_path, '-- MySQL dump\nCREATE TABLE `users` (`id` int);\n-- Dump completed\n')
    with pytest.raises(ValueError, match='trades'):
        restore_db.restore(bad, _url(), yes=True)


def test_restore_needs_explicit_yes(tmp_path):
    good = _dump(tmp_path)
    with pytest.raises(ValueError, match='--yes'):
        restore_db.restore(good, _url())


def test_restore_loads_the_dump_into_the_named_database(tmp_path, monkeypatch):
    good = _dump(tmp_path)
    bin_dir = _stub_mysql(tmp_path)
    monkeypatch.setenv('PATH', f"{bin_dir}:{os.environ.get('PATH', '')}")
    out = restore_db.restore(good, _url(), yes=True)
    assert out['target'] == 'db.example:3307/vizhi_edge'
    assert 'CREATE TABLE `trades`' in (tmp_path / 'loaded.sql').read_text()
    assert out['after'] == 42


def test_mysql_failure_is_reported(tmp_path):
    good = _dump(tmp_path)
    def run(args, **kw):
        if '--batch' in args:
            return _Result(0, '42\n', '')
        return _Result(1, '', b'ERROR 1045: access denied')
    with pytest.raises(RuntimeError, match='1045'):
        restore_db.restore(good, _url(), yes=True, run=run)
