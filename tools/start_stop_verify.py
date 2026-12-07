#!/usr/bin/env python3
"""Exercise customer Start/Stop on staging (paper test account only).

Attempts the real dashboard endpoint; if the account is not eligible for the
web control (terms/plan gate), falls back to the same settings write the
dashboard performs. Either way the engine must publish STOPPED after Stop and
must not open a position after it. No live keys, no order, no forced trade.
"""
import argparse
import http.cookiejar
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from database.db_handler import DBHandler  # noqa: E402
from core import user_status  # noqa: E402

EMAIL = 'deploy-check@staging.test'
PASSWORD = 'DeployCheck-11a!'


def opener():
    return urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def token(op, base, path='/'):
    page = op.open(urllib.request.Request(
        f'{base}{path}', headers={'User-Agent': 'vizhi-deploy-check'}),
        timeout=15).read().decode('utf-8', 'replace')
    m = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', page) or \
        re.search(r'name="csrf-token"\s+content="([^"]+)"', page)
    return m.group(1) if m else None


def post(op, base, path, fields):
    data = urllib.parse.urlencode(fields).encode()
    req = urllib.request.Request(
        f'{base}{path}', data=data,
        headers={'User-Agent': 'vizhi-deploy-check', 'Referer': f'{base}{path}',
                 'Origin': base})
    try:
        return json.load(op.open(req, timeout=20))
    except urllib.error.HTTPError as e:
        return {'success': False, 'http_status': e.code,
                'body': e.read().decode('utf-8', 'replace')[:200]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', default=os.environ.get('STAGING_DB'))
    ap.add_argument('--base', default=None)
    ap.add_argument('--out')
    args = ap.parse_args()
    if not args.base:
        from tools.staging_verify import env_file
        args.base = env_file().get('PUBLIC_URL')
    db = DBHandler(f'sqlite:///{args.db}')
    out = {'base': args.base, 'email': EMAIL, 'steps': []}
    try:
        uid = next((u['id'] for u in db.list_users()
                    if u['email'] == EMAIL), None)
        if uid is None:
            uid = db.create_user(EMAIL, PASSWORD, 'Deploy Check')['user_id']
        db.update_user_settings(uid, paper_mode=True, bot_enabled=False,
                                strategy_mode='adaptive')
        out['user_id'] = uid
        op = opener()
        t = token(op, args.base, '/login')
        data = urllib.parse.urlencode(
            {'email': EMAIL, 'password': PASSWORD, 'csrf_token': t}).encode()
        op.open(urllib.request.Request(
            f'{args.base}/login', data=data,
            headers={'User-Agent': 'vizhi-deploy-check',
                     'Referer': f'{args.base}/login',
                     'Origin': args.base}), timeout=20)
        start = post(op, args.base, '/api/my_bot',
                     {'action': 'start', 'csrf_token': token(op, args.base)})
        if not start.get('success'):
            db.update_user_settings(uid, bot_enabled=True)
            start['fallback'] = 'settings write (web control unavailable)'
        out['steps'].append({'start': start})
        deadline, doc = time.time() + 240, None
        while time.time() < deadline:
            doc = user_status.read(db, uid)
            if doc and doc.get('state') != 'STOPPED':
                break
            time.sleep(10)
        out['steps'].append({'after_start': doc})
        stop = post(op, args.base, '/api/my_bot',
                    {'action': 'stop', 'csrf_token': token(op, args.base)})
        if not stop.get('success'):
            db.update_user_settings(uid, bot_enabled=False)
            stop['fallback'] = 'settings write (web control unavailable)'
        out['steps'].append({'stop': stop})
        deadline2 = time.time() + 240
        doc2 = user_status.read(db, uid)
        while time.time() < deadline2:
            doc2 = user_status.read(db, uid)
            if doc2 and doc2.get('state') == 'STOPPED':
                break
            time.sleep(10)
        ss = user_status.verify_start_stop(db, uid)
        out['steps'].append({'after_stop': doc2, 'verify': ss})
        settings = db.get_user_settings(uid) or {}
        out['final_settings'] = {'bot_enabled': settings.get('bot_enabled')}
        out['ok'] = bool(doc and doc.get('state') != 'STOPPED'
                         and not settings.get('bot_enabled')
                         and ss.get('ok')
                         and not ss.get('evidence', {}).get('open_after_disable'))
    finally:
        db.Session.remove()
    text = json.dumps(out, indent=2, default=str)
    if args.out:
        open(args.out, 'w', encoding='utf-8').write(text + '\n')
    print(text)
    sys.exit(0 if out.get('ok') else 1)


if __name__ == '__main__':
    main()
