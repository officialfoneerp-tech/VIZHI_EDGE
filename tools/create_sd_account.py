#!/usr/bin/env python3
"""Create an isolated Supply & Demand PAPER account (idempotent).

It is deliberately created STOPPED and without legal/subscription acceptance:
on-boarding stays a customer action, and the engine will not trade it until the
owner enables it through the normal flow. No existing account, position,
balance or trade row is touched.
"""
import argparse
import json
import os
import secrets
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from database.db_handler import DBHandler  # noqa: E402


def snapshot(db):
    s = db.get_session()
    try:
        from database.models import Trade, UserSettings
        return {'users': s.query(UserSettings).count(),
                'trades': s.query(Trade).count(),
                'settings': [dict(user_id=r.user_id, paper_mode=r.paper_mode,
                                  strategy=r.strategy_mode,
                                  bot_enabled=r.bot_enabled)
                             for r in s.query(UserSettings).all()]}
    finally:
        db.Session.remove()


def create(db_path, email, dry_run=False):
    db = DBHandler(f'sqlite:///{db_path}')
    try:
        before = snapshot(db)
        existing = next((u for u in db.list_users() if u['email'] == email), None)
        if existing:
            return {'ok': True, 'created': False, 'user_id': existing['id'],
                    'before': before, 'after': snapshot(db)}
        if dry_run:
            return {'ok': True, 'created': False, 'dry_run': True,
                    'would_create': email, 'before': before}
        # Random password is never printed or stored in evidence.
        password = secrets.token_urlsafe(24)
        uid = db.create_user(email, password, 'S&D Paper (isolated)')['user_id']
        db.update_user_settings(uid, paper_mode=True, strategy_mode='supply_demand',
                                bot_enabled=False)
        after = snapshot(db)
        return {'ok': True, 'created': True, 'user_id': uid,
                'paper_mode': True, 'strategy_mode': 'supply_demand',
                'bot_enabled': False,
                'legal_accepted': False,
                'before': before, 'after': after,
                'other_accounts_changed': [
                    a for a in after['settings']
                    if a['user_id'] != uid and a not in before['settings']]}
    finally:
        db.Session.remove()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', default=os.environ.get('STAGING_DB'))
    ap.add_argument('--email', default='sd-paper@staging.test')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--out')
    args = ap.parse_args()
    if not args.db:
        ap.error('set STAGING_DB or --db')
    rep = create(args.db, args.email, dry_run=args.dry_run)
    text = json.dumps(rep, indent=2)
    if args.out:
        open(args.out, 'w').write(text + '\n')
    print(text)
    return 0 if rep['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
