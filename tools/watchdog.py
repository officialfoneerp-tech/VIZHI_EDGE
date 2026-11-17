"""Tell the owner on Telegram when the bot stops working.

Run every 5 minutes from cron (deploy/install.sh adds it):

    venv/bin/python -B tools/watchdog.py

Checks, all read-only:
  - both services are running (tradingbot, vizhi-edge-web)
  - the engine finished a cycle recently (bot_state.last_cycle)
  - the dashboard answers on 127.0.0.1:5000/login

One message when something breaks, a reminder every hour while it stays
broken, and one message when it is healthy again. State is kept in
logs/watchdog_state.json so cron runs do not repeat themselves.
"""
import json
import os
import pathlib
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parent.parent
STATE = ROOT / 'logs' / 'watchdog_state.json'
SERVICES = ('tradingbot', 'vizhi-edge-web')
STALE_AFTER_S = 10 * 60          # a cycle runs every ~60 s; ten minutes is a stall
REMIND_EVERY_S = 60 * 60


def service_problems(run=subprocess.run):
    out = []
    for unit in SERVICES:
        try:
            state = run(['systemctl', 'is-active', unit], capture_output=True, text=True,
                        timeout=10).stdout.strip()
        except Exception as e:
            state = f'unknown ({type(e).__name__})'
        if state != 'active':
            out.append(f'service {unit} is {state or "not running"}')
    return out


def heartbeat_problem(last_cycle, now=None):
    """None when the engine's last finished cycle is recent, else a sentence."""
    now = now or datetime.now(timezone.utc)
    if not last_cycle:
        return 'the engine has not finished a cycle yet'
    try:
        t = datetime.fromisoformat(str(last_cycle))
    except ValueError:
        return f'the engine heartbeat is unreadable ({str(last_cycle)[:40]})'
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    age = (now - t).total_seconds()
    if age > STALE_AFTER_S:
        return f'the engine has not finished a cycle for {int(age // 60)} min'
    return None


def read_last_cycle(url):
    """bot_state.last_cycle, read-only. No schema work, no writes, and no
    database is created: DBHandler would do all three every 5 minutes."""
    if not url:
        raise RuntimeError('DATABASE_URL is not set in .env')
    from sqlalchemy import create_engine, text
    engine = create_engine(url, pool_pre_ping=True)
    try:
        with engine.connect() as c:
            row = c.execute(text("SELECT value FROM bot_state WHERE `key` = 'last_cycle'"
                                 if engine.dialect.name in ('mysql', 'mariadb')
                                 else "SELECT value FROM bot_state WHERE key = 'last_cycle'")).fetchone()
        return row[0] if row else None
    finally:
        engine.dispose()


def dashboard_problem(url='http://127.0.0.1:5000/login', opener=urllib.request.urlopen):
    try:
        with opener(url, timeout=10) as r:
            return None if r.status == 200 else f'the dashboard answers HTTP {r.status}'
    except Exception as e:
        return f'the dashboard does not answer ({type(e).__name__})'


def decide(problems, state, now):
    """(message or None, new state). Pure: no I/O, so it can be tested."""
    was_down = bool(state.get('down'))
    if problems:
        last = float(state.get('alerted_at') or 0)
        if not was_down or now - last >= REMIND_EVERY_S:
            head = 'VIZHI EDGE: still not healthy' if was_down else 'VIZHI EDGE: PROBLEM'
            msg = head + '\n' + '\n'.join('- ' + p for p in problems)
            msg += '\nCheck: bash deploy/health.sh  |  journalctl -u tradingbot -n 80'
            return msg, {'down': True, 'alerted_at': now, 'since': state.get('since') or now}
        return None, state
    if was_down:
        mins = int((now - float(state.get('since') or now)) // 60)
        return f'VIZHI EDGE: healthy again (was down about {mins} min)', {'down': False}
    return None, {'down': False}


def main():
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    from dotenv import load_dotenv
    load_dotenv(ROOT / '.env', override=True)      # .env is the truth, not a stray shell variable

    problems = service_problems()
    try:
        p = heartbeat_problem(read_last_cycle(os.environ.get('DATABASE_URL')))
        if p:
            problems.append(p)
    except Exception as e:
        problems.append(f'the database cannot be read ({type(e).__name__}: {str(e)[:80]})')
    p = dashboard_problem()
    if p:
        problems.append(p)

    try:
        state = json.loads(STATE.read_text())
    except Exception:
        state = {}
    msg, new_state = decide(problems, state, time.time())
    if msg:
        from core.notifier import TelegramNotifier
        sent = TelegramNotifier().send_message(msg, wait=True)    # before this process exits
        print(msg if sent else 'NOT SENT (Telegram not configured): ' + msg)
        if not sent and problems:
            new_state['alerted_at'] = 0          # try again next run
    STATE.parent.mkdir(exist_ok=True)
    STATE.write_text(json.dumps(new_state))
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
