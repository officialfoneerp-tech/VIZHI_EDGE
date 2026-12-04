"""Backup tool: dump, completeness gate, retention — with a fake mysqldump.

The real tool shells out to `mysqldump`; these tests put a stub on PATH, so no
MySQL server and no credentials are needed. They check the properties that
matter in a disaster: a dump is only kept when it is complete, an incomplete
one is discarded, and dumps older than the published retention are deleted.

    PYTHONPATH=.:tests .venv/bin/python -m pytest tests/test_backup_db.py -q
"""
import gzip
import os
import stat
import time

from tools import backup_db


GOOD_DUMP = """\
-- MySQL dump 10.13
CREATE TABLE `trades` (
  `id` int NOT NULL
);
INSERT INTO `trades` VALUES (1);
-- Dump completed on 2026-12-04
"""

BAD_DUMP = """\
-- MySQL dump 10.13
CREATE TABLE `users` (`id` int);
mysqldump: Error 2013: Lost connection to MySQL server during query
"""


def _stub(tmp_path, body):
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir(exist_ok=True)
    p = bin_dir / 'mysqldump'
    p.write_text(f'#!/bin/sh\ncat <<\'SQL\'\n{body}SQL\n')
    p.chmod(p.stat().st_mode | stat.S_IXUSR)
    return bin_dir


def _env(tmp_path):
    (tmp_path / '.env').write_text(
        'DATABASE_URL=mysql+pymysql://vizhi:pw@127.0.0.1:3306/vizhi_edge\n')
    return tmp_path


def _run(tmp_path, monkeypatch, body):
    bin_dir = _stub(tmp_path, body)
    monkeypatch.setenv('PATH', f"{bin_dir}:{os.environ.get('PATH', '')}")
    monkeypatch.setattr(backup_db, 'ROOT', _env(tmp_path))
    dest = tmp_path / 'backups'
    monkeypatch.setattr(backup_db, 'DEST', dest)
    return dest


def test_complete_dump_is_kept_and_reads_back(tmp_path, monkeypatch):
    dest = _run(tmp_path, monkeypatch, GOOD_DUMP)
    assert backup_db.main() == 0
    dumps = list(dest.glob('vizhi_edge-*.sql.gz'))
    assert len(dumps) == 1
    assert not list(dest.glob('*.part'))
    with gzip.open(dumps[0], 'rb') as f:
        body = f.read()
    assert b'CREATE TABLE `trades`' in body and b'Dump completed' in body
    assert stat.S_IMODE(dumps[0].stat().st_mode) == 0o600


def test_incomplete_dump_is_discarded(tmp_path, monkeypatch):
    import pytest
    dest = _run(tmp_path, monkeypatch, BAD_DUMP)
    with pytest.raises(RuntimeError, match='incomplete'):
        backup_db.main()
    assert list(dest.glob('vizhi_edge-*.sql.gz')) == []
    assert list(dest.glob('*.part')) == []


def test_dumps_older_than_retention_are_deleted(tmp_path, monkeypatch):
    dest = _run(tmp_path, monkeypatch, GOOD_DUMP)
    dest.mkdir(parents=True)
    old = dest / 'vizhi_edge-20200101-000000.sql.gz'
    old.write_bytes(b'old')
    stale = time.time() - (backup_db.RETENTION_DAYS + 1) * 86400
    os.utime(old, (stale, stale))
    assert backup_db.main() == 0
    assert not old.exists(), 'a dump past the published retention must be deleted'
    assert len(list(dest.glob('vizhi_edge-*.sql.gz'))) == 1


def test_retention_reads_the_environment_not_a_hardcoded_host(tmp_path, monkeypatch):
    """The tool must dump the database DATABASE_URL names, never a guessed
    platform database: a backup of the wrong database is worse than none."""
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    p = bin_dir / 'mysqldump'
    p.write_text(f'#!/bin/sh\necho "$@" > {tmp_path}/args.txt\ncat <<\'SQL\'\n'
                 f'{GOOD_DUMP}SQL\n')
    p.chmod(0o755)
    monkeypatch.setenv('PATH', f"{bin_dir}:{os.environ.get('PATH', '')}")
    monkeypatch.setattr(backup_db, 'ROOT', _env(tmp_path))
    monkeypatch.setattr(backup_db, 'DEST', tmp_path / 'backups')
    assert backup_db.main() == 0
    args = (tmp_path / 'args.txt').read_text()
    assert 'vizhi_edge' in args and '--single-transaction' in args
