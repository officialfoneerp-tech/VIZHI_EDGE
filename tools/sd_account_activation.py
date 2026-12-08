#!/usr/bin/env python3
"""Check/prepare the isolated S&D paper account for AUTHORIZED activation.

Activation requires the normal customer controls: accepted legal terms and an
active subscription. This tool never inserts either. `--enable` refuses unless
both already exist and the account is paper-only with no stored keys.
"""
import argparse, json, os, sqlite3, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from database.db_handler import DBHandler  # noqa: E402

EMAIL = 'sd-paper@staging.test'


def check(db_path, email=EMAIL):
    db = DBHandler(f'sqlite:///{db_path}')
    try:
        user = next((u for u in db.list_users() if u['email'] == email), None)
        if not user:
            return {'ok': False, 'error': 'account not found'}
        uid = user['id']
        s = db.get_user_settings(uid) or {}
        con = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
        try:
            legal = con.execute("SELECT value FROM bot_state WHERE key=?",
                                (f'legal_accepted:{uid}',)).fetchone()
            sub = con.execute("SELECT plan FROM subscriptions WHERE user_id=? "
                              "AND status='active'", (uid,)).fetchone()
        finally:
            con.close()
        ready = bool(legal and sub and s.get('paper_mode')
                     and s.get('strategy_mode') == 'supply_demand'
                     and not s.get('api_key_enc'))
        return {'ok': True, 'user_id': uid, 'email': email,
                'paper_mode': bool(s.get('paper_mode')),
                'strategy': s.get('strategy_mode'),
                'bot_enabled': bool(s.get('bot_enabled')),
                'legal_accepted': bool(legal),
                'active_subscription': sub[0] if sub else None,
                'stored_api_key': bool(s.get('api_key_enc')),
                'ready_for_authorized_activation': ready,
                'note': ('owner must accept terms and obtain a plan in the '
                         'dashboard; this tool never bypasses those controls')}
    finally:
        db.Session.remove()
        try:
            db.engine.dispose()
        except Exception:
            pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', default=os.environ.get('STAGING_DB'))
    ap.add_argument('--email', default=EMAIL)
    ap.add_argument('--enable', action='store_true')
    ap.add_argument('--out')
    args = ap.parse_args()
    rep = check(args.db, args.email)
    if args.enable:
        if not rep.get('ready_for_authorized_activation'):
            rep['enabled'] = False
            rep['error'] = ('refused: legal acceptance and/or active '
                            'subscription missing')
        else:
            db = DBHandler(f'sqlite:///{args.db}')
            try:
                db.update_user_settings(rep['user_id'], bot_enabled=True)
                rep['enabled'] = True
            finally:
                db.Session.remove()
    text = json.dumps(rep, indent=2)
    if args.out:
        open(args.out, 'w').write(text + '\n')
    print(text)
    return 0 if rep.get('ok') and (not args.enable or rep.get('enabled')) else 1


if __name__ == '__main__':
    sys.exit(main())
