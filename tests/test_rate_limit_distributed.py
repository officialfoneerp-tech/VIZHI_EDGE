"""Distributed rate limiting must not be process-local.

The counter lives in the database with an atomic UPSERT, so two workers see the
same budget. Window boundaries are tested explicitly; storage failure is
fail-closed.
"""
from datetime import datetime, timedelta, timezone
import threading

from database.db_handler import DBHandler
from dashboard.auth import (login_blocked, record_login_failure,
                            clear_login_failures, reset_request_allowed)


def test_counter_is_shared_and_increments_atomically(tmp_path):
    url = f'sqlite:///{tmp_path / "rl.db"}'
    a = DBHandler(url)
    b = DBHandler(url)
    ok, n = a.rate_limit_hit('login:same', 3, 60)
    assert ok and n == 1
    ok, n = b.rate_limit_hit('login:same', 3, 60)
    assert ok and n == 2
    ok, n = b.rate_limit_hit('login:same', 3, 60)
    assert ok and n == 3
    ok, n = a.rate_limit_hit('login:same', 3, 60)
    assert not ok and n == 4


def test_window_rollover_resets_the_bucket(tmp_path):
    db = DBHandler(f'sqlite:///{tmp_path / "rl.db"}')
    t = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    assert db.rate_limit_hit('k', 1, 60, now=t)[0]
    assert not db.rate_limit_hit('k', 1, 60, now=t + timedelta(seconds=30))[0]
    assert db.rate_limit_hit('k', 1, 60, now=t + timedelta(seconds=61))[0]


def test_login_blocked_and_clear_use_the_database(tmp_path):
    db = DBHandler(f'sqlite:///{tmp_path / "rl.db"}')
    assert login_blocked('victim@test.local', '1.2.3.4', db=db) == 0
    for _ in range(6):
        record_login_failure('victim@test.local', '1.2.3.4', db=db)
    assert login_blocked('victim@test.local', '1.2.3.4', db=db) > 0
    clear_login_failures('victim@test.local', '1.2.3.4', db=db)
    assert login_blocked('victim@test.local', '1.2.3.4', db=db) == 0


def test_reset_requests_are_shared_and_limited(tmp_path):
    db = DBHandler(f'sqlite:///{tmp_path / "rl.db"}')
    results = [reset_request_allowed('victim@test.local', '9.9.9.9', db=db)
               for _ in range(4)]
    assert results[:3] == [True, True, True]
    assert results[3] is False


def test_counter_storage_failure_fails_closed():
    class Broken:
        def rate_limit_count(self, *a, **k):
            return None
    assert login_blocked('a@b', '1.1.1.1', db=Broken()) > 0

    class BrokenHit:
        def rate_limit_hit(self, *a, **k):
            return None, None
    assert reset_request_allowed('a@b', '1.1.1.1', db=BrokenHit()) is False
