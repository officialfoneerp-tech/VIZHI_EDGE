"""Read-only per-customer status and start/stop verification (V7).

Reads the status documents the engine publishes (`user_status:<uid>`), plus the
stored settings and the independent start/stop check. It never starts, stops or
changes an account.

    .venv/bin/python tools/user_status_probe.py --db sqlite:///... --json out.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import user_status  # noqa: E402
from database.db_handler import DBHandler  # noqa: E402


def probe(db: DBHandler, stale_after_s=180) -> dict:
    out = {'generated': datetime.now(timezone.utc).isoformat(),
           'customers': [], 'problems': []}
    session = db.get_session()
    try:
        from database.models import User
        users = [u.id for u in session.query(User).all()]
    finally:
        db.Session.remove()
    for uid in users:
        s = db.get_user_settings(uid) or {}
        doc = user_status.read(db, uid) or {}
        age = user_status.age_seconds(doc) if doc else None
        check = user_status.verify_start_stop(db, uid, stale_after_s)
        row = {'user_id': uid, 'state': doc.get('state'),
               'paper': bool(s.get('paper_mode')),
               'strategy': s.get('strategy_mode'),
               'bot_enabled': bool(s.get('bot_enabled')),
               'heartbeat_age_s': None if age is None else round(age, 1),
               'evaluated_markets': doc.get('evaluated_markets'),
               'available_markets': doc.get('available_markets'),
               'rejections': doc.get('rejections'),
               'start_stop_ok': check['ok'],
               'start_stop_problems': check['problems']}
        out['customers'].append(row)
        if s.get('bot_enabled') and not doc:
            out['problems'].append(f'user {uid}: enabled but no status published')
        if s.get('bot_enabled') and age is not None and age > stale_after_s:
            out['problems'].append(f'user {uid}: status stale ({age:.0f}s)')
        if not check['ok']:
            out['problems'].append(f'user {uid}: {check["problems"]}')
    out['ok'] = not out['problems']
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', default=None)
    ap.add_argument('--stale-after', type=float, default=180)
    ap.add_argument('--json', default=os.path.join(tempfile.gettempdir(), 've', 'user_status.json'))
    args = ap.parse_args(argv)
    url = args.db or os.environ.get('DATABASE_URL', 'sqlite:///database/tradingbot.db')
    db = DBHandler(url, read_only=True)
    out = probe(db, args.stale_after)
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    json.dump(out, open(args.json, 'w'), indent=2, default=str)
    print(json.dumps(out['customers'], indent=1, default=str)[:2500])
    print('ok', out['ok'], 'problems', out['problems'])
    print('written', args.json)
    return 0 if out['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
