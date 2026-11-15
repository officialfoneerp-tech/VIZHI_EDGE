"""Approve Trial Live for the LOCAL Gate.io canary user, through the real admin flow.

Signs in as the local canary admin and POSTs /admin/api/live, so the approval is
recorded by the product's own code and audited the way a real approval is.

    python tools/gateio_canary_approve.py              # approve + verify
    python tools/gateio_canary_approve.py --revoke     # undo

LOCAL ONLY: refuses unless the database is the SQLite file under
scratch/gateio-canary/. Places no order and contacts no exchange.
"""
import argparse
import sys

import os
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from gateio_canary_user import EMAIL, app_and_db, report, setup_home     # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--revoke', action='store_true')
    args = ap.parse_args(argv)

    setup_home()
    appmod, db = app_and_db()
    from dashboard import accounts
    from sqlalchemy import text

    with db.engine.connect() as c:
        uid = c.execute(text('SELECT id FROM users WHERE email=:e'), {'e': EMAIL}).scalar()
        admin_id = c.execute(text("SELECT id FROM users WHERE role='admin' ORDER BY id")).scalar()
    if not uid:
        raise SystemExit('the canary user does not exist - run tools/gateio_canary_user.py first')

    user = db.get_user(uid)
    print(f'canary user {uid} ({user["email"]})   local admin {admin_id}')

    before = accounts.live_state(db, user)
    report('live allowed before', before['allowed'])
    report('live status before', before['status'])

    admin = appmod.app.test_client()
    with admin.session_transaction() as s:
        s['uid'] = admin_id
    db.set_meta(f'legal_accepted:{admin_id}', appmod.LEGAL_VERSION)

    action = 'revoke' if args.revoke else 'approve'
    print(f'\nPOST /admin/api/live  action={action}  (the real admin route)')
    r = admin.post('/admin/api/live', json={'user_id': uid, 'action': action,
                                            'note': 'Gate.io canary - local test account'})
    body = r.get_json() or {}
    report('response', f"{r.status_code} {body.get('status')} {body.get('error') or ''}")
    if r.status_code != 200 or not body.get('success'):
        raise SystemExit('the approval was not accepted')

    after = accounts.live_state(db, db.get_user(uid))
    print('\nresulting Live state')
    for k in ('allowed', 'reason', 'status', 'requested_at', 'decided_at'):
        report(k, after.get(k))

    print('\nis this account LIVE-eligible now?')
    status = accounts.live_exchange_status('gateio', __import__('yaml').safe_load(
        open('config.yaml', encoding='utf-8')))
    report('entitlement (admin/paid/approved)', after['allowed'])
    report('gateio live enabled locally', status['available'])
    report('refusal if any', status['message'])
    report('LIVE-eligible overall', bool(after['allowed'] and status['available']))

    print('\nMEXC must stay disabled')
    mexc = accounts.live_exchange_status('mexc', __import__('yaml').safe_load(
        open('config.yaml', encoding='utf-8')))
    report('mexc live available', mexc['available'])
    report('mexc code', mexc['code'])

    print('\naudit log for this account')
    with db.engine.connect() as c:
        rows = c.execute(text('SELECT created_at, user_id, action, detail FROM audit_log '
                              'WHERE user_id=:u OR detail LIKE :d ORDER BY id'),
                         {'u': uid, 'd': f'user={uid}%'}).all()
    for row in rows:
        print(f'  {row[0]}  actor={row[1]}  {row[2]:28} {row[3] or ""}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
