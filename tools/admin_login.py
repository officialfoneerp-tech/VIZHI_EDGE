"""Why can the owner not sign in? And, if asked, make the admin password the
one the owner chose (the ADMIN_PASSWORD secret).

    printf '%s' "$ADMIN_PASSWORD" | venv/bin/python tools/admin_login.py --set-from-stdin
    venv/bin/python tools/admin_login.py              # report only

The password arrives on stdin, never on the command line, and is never
printed. Reports: the admin account, whether the password in .env and the
one given match it, and the recent sign-in attempts. With --set-from-stdin
the given password (spaces and line breaks at its ends removed - a pasted
secret often carries them) becomes the admin password when it does not
match already; the dashboard must then be restarted to clear any lockout.

Exit 0: the given password signs in now. 1: it does not (report only).
2: cannot run.
"""
import argparse
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def mask_email(e):
    e = (e or '').strip()
    if '@' not in e:
        return (e[:2] + '…') if e else '-'
    name, dom = e.split('@', 1)
    return f'{name[:3]}…@{dom}'


def mask_ip(ip):
    ip = ip or ''
    if '.' in ip:
        return '.'.join(ip.split('.')[:3]) + '.x'
    return ip.split(':')[0] + ':…' if ip else '-'


def main(argv=None, stdin=None, env_path=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--set-from-stdin', action='store_true')
    args = ap.parse_args(argv)
    env_path = pathlib.Path(env_path or ROOT / '.env')
    from dotenv import dotenv_values
    env = dotenv_values(env_path)
    email = (env.get('ADMIN_EMAIL') or os.environ.get('ADMIN_EMAIL') or 'sk@vizhi.me').strip().lower()
    url = env.get('DATABASE_URL') or os.environ.get('DATABASE_URL')
    if not url:
        print('DATABASE_URL is not set in .env')
        return 2

    from sqlalchemy import text
    from werkzeug.security import check_password_hash
    from database.db_handler import DBHandler
    db = DBHandler(url)
    with db.engine.connect() as c:
        row = c.execute(text('SELECT id, email, role, status, created_at, last_login, password_hash '
                             'FROM users WHERE LOWER(email) = :e'), {'e': email}).fetchone()
        n_users = c.execute(text('SELECT COUNT(*) FROM users')).scalar()
        attempts = c.execute(text(
            "SELECT created_at, action, detail, ip, user_id FROM audit_log "
            "WHERE action IN ('login', 'login_failed', 'logout', 'accept_legal') "
            "ORDER BY id DESC LIMIT 12")).fetchall()

    print('== Admin account')
    if not row:
        print(f'  no account for {email} ({n_users} account(s) in total)')
        return 2
    uid, a_email, role, status, created, last_login, pw_hash = row
    print(f'  {a_email}  role {role}, status {status}, created {created}, last sign-in {last_login or "never"}')
    if role != 'admin' or status != 'active':
        print('  WARNING: this account is not an active admin')

    env_pw = env.get('DASHBOARD_PASSWORD') or ''
    print(f"  password in .env (DASHBOARD_PASSWORD) signs in: {'yes' if env_pw and check_password_hash(pw_hash, env_pw) else 'no'}")

    given = None
    if args.set_from_stdin:
        raw = (stdin if stdin is not None else sys.stdin).read()
        given = raw.strip()
        if raw != given:
            print('  note: the given password had spaces or line breaks at its ends - they are ignored')
        if len(given) < 8:
            print('  the given password is shorter than 8 characters - not used')
            return 2

    print('== Recent sign-in attempts (newest first, UTC)')
    if not attempts:
        print('  none recorded')
    for when, action, detail, ip, who in attempts:
        whom = mask_email(detail) if action == 'login_failed' else (a_email if who == uid else f'user {who}')
        print(f'  {when}  {action:<13} {whom:<28} from {mask_ip(ip)}')

    if given is None:
        return 0
    if check_password_hash(pw_hash, given):
        print('== The ADMIN_PASSWORD secret already signs in to this account.')
        print(f'   Sign in with the email {a_email} exactly (not another address).')
        return 0
    if not db.set_password(uid, given):
        print('== Could not set the password.')
        return 2
    db.log_action(uid, 'admin_password_set', 'from the ADMIN_PASSWORD secret (server workflow)', None)
    print(f'== The admin password is now the ADMIN_PASSWORD secret. Sign in as {a_email}.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
