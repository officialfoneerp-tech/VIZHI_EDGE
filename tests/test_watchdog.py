"""tools/watchdog.py: alerts once, reminds hourly, says when it recovers."""
import types
from datetime import datetime, timedelta, timezone

from tools import watchdog as wd

NOW = 1_800_000_000.0


def test_a_recent_heartbeat_is_healthy():
    now = datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc)
    assert wd.heartbeat_problem((now - timedelta(minutes=2)).isoformat(), now) is None


def test_a_stale_missing_or_garbled_heartbeat_is_a_problem():
    now = datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc)
    assert '25 min' in wd.heartbeat_problem((now - timedelta(minutes=25)).isoformat(), now)
    assert wd.heartbeat_problem(None, now)
    assert wd.heartbeat_problem('not-a-time', now)
    assert wd.heartbeat_problem('2026-11-17T11:00:00', now)          # naive = UTC, 60 min old


def test_one_alert_then_quiet_then_hourly_reminder_then_recovery():
    msg, st = wd.decide(['service tradingbot is failed'], {}, NOW)
    assert msg.startswith('VIZHI EDGE: PROBLEM') and 'tradingbot' in msg and st['down']
    msg, st2 = wd.decide(['service tradingbot is failed'], st, NOW + 300)
    assert msg is None and st2 == st                                  # no spam every 5 min
    msg, st3 = wd.decide(['service tradingbot is failed'], st2, NOW + 3600)
    assert msg.startswith('VIZHI EDGE: still not healthy')
    msg, st4 = wd.decide([], st3, NOW + 3900)
    assert msg.startswith('VIZHI EDGE: healthy again') and '65 min' in msg and st4 == {'down': False}
    assert wd.decide([], st4, NOW + 4200) == (None, {'down': False})


def test_services_are_checked_by_systemctl():
    calls = []

    def run(cmd, **kw):
        calls.append(cmd[-1])
        return types.SimpleNamespace(stdout='active\n' if cmd[-1] == 'tradingbot' else 'failed\n')
    assert wd.service_problems(run) == ['service vizhi-edge-web is failed']
    assert calls == ['tradingbot', 'vizhi-edge-web']


def test_dashboard_check():
    class Resp:
        def __init__(self, status):
            self.status = status

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    assert wd.dashboard_problem(opener=lambda u, timeout: Resp(200)) is None
    assert 'HTTP 502' in wd.dashboard_problem(opener=lambda u, timeout: Resp(502))

    def down(u, timeout):
        raise ConnectionRefusedError()
    assert 'does not answer' in wd.dashboard_problem(opener=down)


def test_heartbeat_is_read_without_creating_or_changing_anything(tmp_path):
    import sqlite3
    db = tmp_path / 'live.db'
    con = sqlite3.connect(db)
    con.execute('CREATE TABLE bot_state (key VARCHAR(64) PRIMARY KEY, value VARCHAR(255))')
    con.execute("INSERT INTO bot_state VALUES ('last_cycle', '2026-11-17T12:00:00+00:00')")
    con.commit()
    con.close()
    assert wd.read_last_cycle(f'sqlite:///{db}') == '2026-11-17T12:00:00+00:00'
    tables = sqlite3.connect(db).execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    assert tables == [('bot_state',)]                                  # no schema created


def test_missing_database_url_is_reported_not_invented(tmp_path):
    import pytest
    with pytest.raises(RuntimeError, match='DATABASE_URL'):
        wd.read_last_cycle(None)


def test_the_alert_is_sent_before_the_process_exits(monkeypatch):
    """send_message queues on a daemon thread, which dies with a short-lived
    process; the watchdog must wait for the send."""
    import inspect
    src = inspect.getsource(wd.main)
    assert 'send_message(msg, wait=True)' in src
    from core.notifier import TelegramNotifier
    n = TelegramNotifier.__new__(TelegramNotifier)
    n.enabled, n.token, n.chat_id = True, 'T', '1'

    class R:
        text = '{"ok": true}'

        def json(self):
            return {'ok': True}
    import core.notifier as cn
    calls = []
    monkeypatch.setattr(cn.requests, 'post', lambda *a, **k: calls.append(k['json']['text']) or R())
    assert n.send_message('hello', wait=True) is True and calls == ['hello']
