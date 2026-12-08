#!/usr/bin/env python3
"""Authenticated Start/Stop check using a legitimately entitled account.

Uses the operator account from staging.env (active subscription, admin) through
the real dashboard endpoints and CSRF. It never inserts a subscription, bypasses
legal acceptance, or writes settings on the account's behalf. The account is
returned to its original enabled state.
"""
import argparse, http.cookiejar, json, os, re, sys, time
import urllib.parse, urllib.request
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from database.db_handler import DBHandler  # noqa: E402
from core import user_status  # noqa: E402
from tools.staging_verify import env_file, BOT_LOG  # noqa: E402
from datetime import datetime, timezone  # noqa: E402


def opener():
    return urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def token(op, base, path='/'):
    page = op.open(urllib.request.Request(f'{base}{path}', headers={
        'User-Agent': 'vizhi-startstop'}), timeout=15).read().decode('utf-8', 'replace')
    m = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', page) or \
        re.search(r'name="csrf-token"\s+content="([^"]+)"', page)
    return m.group(1) if m else None


def post(op, base, action):
    csrf = token(op, base)
    data = json.dumps({'action': action, 'csrf_token': csrf}).encode()
    req = urllib.request.Request(f'{base}/api/my_bot', data=data, headers={
        'User-Agent': 'vizhi-startstop', 'Referer': f'{base}/',
        'Origin': base, 'Content-Type': 'application/json',
        'X-CSRFToken': csrf or ''})
    try:
        return json.load(op.open(req, timeout=20))
    except urllib.error.HTTPError as e:
        return {'success': False, 'http': e.code,
                'body': e.read().decode('utf-8', 'replace')[:300]}


def now_stamp():
    return datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')


def log_since(ts):
    out = []
    try:
        for line in open(BOT_LOG, encoding='utf-8', errors='replace'):
            if line[:19] >= ts:
                out.append(line.rstrip())
    except OSError:
        return None
    return out


def wait_log(uid, needle, since, timeout=180):
    end = time.time() + timeout
    while time.time() < end:
        lines = log_since(since)
        if lines is None:
            return None
        for line in lines:
            if f'[user {uid}]' in line and needle in line:
                return line
        time.sleep(5)
    return None


def heartbeat_value(db, uid):
    try:
        return db.get_meta(f'user_heartbeat:{uid}')
    except Exception:
        return None


def wait_doc(db, uid, want, timeout=240):
    end = time.time() + timeout
    doc = None
    while time.time() < end:
        doc = user_status.read(db, uid)
        if doc and ((doc.get('state') != 'STOPPED') == want):
            return doc
        time.sleep(8)
    return doc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', default=os.environ.get('STAGING_DB'))
    ap.add_argument('--out')
    args = ap.parse_args()
    env = env_file()
    base, email, pw = env.get('PUBLIC_URL'), env.get('ADMIN_EMAIL'), env.get('DASHBOARD_PASSWORD')
    db = DBHandler(f'sqlite:///{args.db}')
    out = {'base': base, 'email': email, 'steps': []}
    try:
        user = next((u for u in db.list_users() if u['email'] == email), None)
        if not user:
            raise SystemExit('operator account not found')
        uid = user['id']
        s = db.get_user_settings(uid) or {}
        import sqlite3
        con = sqlite3.connect(f'file:{args.db}?mode=ro', uri=True)
        try:
            sub = con.execute(
                "SELECT plan,status FROM subscriptions WHERE user_id=? "
                "AND status='active' ORDER BY id DESC", (uid,)).fetchone()
        finally:
            con.close()
        out['account'] = {'user_id': uid, 'paper': bool(s.get('paper_mode')),
                          'strategy': s.get('strategy_mode'),
                          'initially_enabled': bool(s.get('bot_enabled')),
                          'active_subscription': sub[0] if sub else None}
        op = opener()
        data = urllib.parse.urlencode({'email': email, 'password': pw,
                                       'csrf_token': token(op, base, '/login')}).encode()
        op.open(urllib.request.Request(f'{base}/login', data=data, headers={
            'User-Agent': 'vizhi-startstop', 'Referer': f'{base}/login',
            'Origin': base}), timeout=20)
        # STOP (must take effect in engine state, not only settings)
        t_stop = now_stamp()
        stop = post(op, base, 'stop')
        out['steps'].append({'stop': stop})
        if not stop.get('success'):
            raise SystemExit('stop refused: %s' % stop)
        s_stop = db.get_user_settings(uid) or {}
        stop_line = wait_log(uid, 'stopped trading', t_stop, timeout=180)
        hb_after_stop = heartbeat_value(db, uid)
        time.sleep(20)
        doc_stop = user_status.read(db, uid)
        no_new_heartbeat = heartbeat_value(db, uid) == hb_after_stop
        out['steps'].append({'after_stop': doc_stop,
                             'db_bot_enabled': bool(s_stop.get('bot_enabled')),
                             'engine_stop_line': stop_line,
                             'heartbeat_frozen': no_new_heartbeat})
        stopped = (not s_stop.get('bot_enabled') and no_new_heartbeat)
        # START (must take effect, legitimate subscription)
        t_start = now_stamp()
        start = post(op, base, 'start')
        out['steps'].append({'start': start})
        if not start.get('success'):
            # restore original state before failing
            post(op, base, 'start' if out['account']['initially_enabled'] else 'stop')
            raise SystemExit('start refused: %s' % start)
        s_start = db.get_user_settings(uid) or {}
        start_line = wait_log(uid, 'runtime started', t_start, timeout=240)
        doc_start = wait_doc(db, uid, want=True, timeout=240)
        hb = heartbeat_value(db, uid)
        fresh_hb = bool(hb and hb[:19] >= t_start)
        out['steps'].append({'after_start': doc_start,
                             'db_bot_enabled': bool(s_start.get('bot_enabled')),
                             'engine_start_line': start_line,
                             'fresh_engine_heartbeat': fresh_hb,
                             'heartbeat': hb})
        started = bool(s_start.get('bot_enabled') and fresh_hb
                       and doc_start and doc_start.get('state') not in (None, 'STOPPED')
                       and (doc_start.get('evaluated_markets') or 0) > 0)
        s2 = db.get_user_settings(uid) or {}
        out['final'] = {'bot_enabled': bool(s2.get('bot_enabled')),
                        'paper': bool(s2.get('paper_mode')),
                        'open_after': len(db.get_open_trades(user_id=uid,
                                                             include_paper=True))}
        out['ok'] = bool(stopped and started and s2.get('bot_enabled'))
        # restore original enabled state if it differs
        if out['final']['bot_enabled'] != out['account']['initially_enabled']:
            post(op, base, 'start' if out['account']['initially_enabled'] else 'stop')
    finally:
        db.Session.remove()
        try:
            db.engine.dispose()
        except Exception:
            pass
    text = json.dumps(out, indent=2, default=str)
    if args.out:
        open(args.out, 'w').write(text + '\n')
    print(text)
    sys.exit(0 if out.get('ok') else 1)


if __name__ == '__main__':
    main()
