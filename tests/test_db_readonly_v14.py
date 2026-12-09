"""V14 — a reporting path cannot write to a database it is only reading.

The V13 audit was executed with ``mode=ro`` SQLite connections on purpose. A
V14 reporting probe accidentally used the default ``DBHandler`` instead, and
``Base.metadata.create_all`` created the new ``funding_coverage`` table inside
the LIVE staging database. Nothing was lost, but a read path must not be able
to do that. These tests pin the guard.
"""
import sqlite3
import sys
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from database.db_handler import DBHandler  # noqa: E402


def _bare_db(path):
    con = sqlite3.connect(path)
    con.execute('CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT)')
    con.execute("INSERT INTO users (id, email) VALUES (1, 'a@b.c')")
    con.commit()
    con.close()


def test_read_only_handler_creates_no_schema(tmp_path):
    path = tmp_path / 'live.db'
    _bare_db(path)
    before = {r[0] for r in sqlite3.connect(path).execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    DBHandler(f'sqlite:///{path}', read_only=True)
    after = {r[0] for r in sqlite3.connect(path).execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    assert after == before, 'a read-only open must add no table'
    assert 'funding_coverage' not in after


def test_read_only_handler_refuses_writes(tmp_path):
    path = tmp_path / 'live.db'
    _bare_db(path)
    db = DBHandler(f'sqlite:///{path}', read_only=True)
    # A raw write must be refused by SQLite itself (PRAGMA query_only), not
    # merely discouraged by a wrapper that swallows the error.
    with pytest.raises(OperationalError):
        with db.engine.connect() as con:
            con.execute(text("INSERT INTO users (id, email) VALUES (2, 'x@y.z')"))
    # And the convenience writer must not have written anything either.
    db.set_meta('x', 'y')
    con = sqlite3.connect(path)
    try:
        assert con.execute('SELECT COUNT(*) FROM users').fetchone()[0] == 1
    finally:
        con.close()
    db.Session.remove()


def test_write_handler_still_migrates(tmp_path):
    path = tmp_path / 'fresh.db'
    db = DBHandler(f'sqlite:///{path}')
    tables = {r[0] for r in sqlite3.connect(path).execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    assert 'funding_coverage' in tables
    assert db.get_bot_state() is not None
    db.Session.remove()


def test_env_switch_blocks_migration_globally(tmp_path, monkeypatch):
    path = tmp_path / 'locked.db'
    _bare_db(path)
    monkeypatch.setenv('VIZHI_DB_READONLY', '1')
    db = DBHandler(f'sqlite:///{path}')
    tables = {r[0] for r in sqlite3.connect(path).execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    assert 'funding_coverage' not in tables
    db.Session.remove()


def test_reporting_tools_open_read_only():
    from tools import (daily_paper_report, funding_reconcile,
                       stability_monitor, staging_verify)
    for module in (daily_paper_report, funding_reconcile, stability_monitor,
                   staging_verify):
        text = Path(module.__file__).read_text()
        assert 'read_only=True' in text, module.__name__
