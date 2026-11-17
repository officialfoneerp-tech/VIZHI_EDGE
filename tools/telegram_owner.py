"""Send the owner's alerts (engine errors, the watchdog) to the admin's own chat.

The admin links Telegram like any customer - with a one-time code from their
account - and this copies that chat into TELEGRAM_CHAT_ID in .env. Because
linking needs a code issued to the admin's account, a stranger who messages
the bot can never become the owner channel.

    venv/bin/python tools/telegram_owner.py

Exit 0: TELEGRAM_CHAT_ID is set (restart the services to use it).
Exit 3: not linked yet - it prints a code; send it to the bot and run again.
Exit 2: cannot run (no .env values, no admin account yet).
"""
import os
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def set_env(path, key, value):
    """Replace or add KEY=value; the rest of .env and its permissions stay."""
    p = pathlib.Path(path)
    text = p.read_text() if p.exists() else ''
    line = f'{key}={value}'
    text, n = re.subn(rf'(?m)^{re.escape(key)}=.*$', lambda m: line, text)
    if not n:
        text = text.rstrip('\n') + ('\n' if text else '') + line + '\n'
    p.write_text(text)


def bot_username(token):
    name = (os.environ.get('TELEGRAM_BOT_USERNAME') or '').strip().lstrip('@')
    if name or not token:
        return name or None
    try:
        import requests
        r = requests.get(f'https://api.telegram.org/bot{token}/getMe', timeout=8).json()
        return (r.get('result') or {}).get('username') if r.get('ok') else None
    except Exception as e:
        print(f'  (could not read the bot name: {type(e).__name__})')     # the URL holds the token
        return None


def main(env_path=None):
    env_path = pathlib.Path(env_path or ROOT / '.env')
    from dotenv import load_dotenv
    load_dotenv(env_path, override=True)
    email = (os.environ.get('ADMIN_EMAIL') or '').strip().lower()
    url = os.environ.get('DATABASE_URL')
    token = os.environ.get('TELEGRAM_BOT_TOKEN')
    if not (email and url and token):
        print('ADMIN_EMAIL, DATABASE_URL and TELEGRAM_BOT_TOKEN must be set in .env')
        return 2

    from sqlalchemy import text
    from database.db_handler import DBHandler
    db = DBHandler(url)
    with db.engine.connect() as c:
        row = c.execute(text('SELECT id FROM users WHERE LOWER(email) = :e'), {'e': email}).fetchone()
    if not row:
        print(f'No account for {email} yet - the dashboard creates it on its first start.')
        return 2
    uid = row[0]

    target = db.telegram_target(uid)
    if target:
        set_env(env_path, 'TELEGRAM_CHAT_ID', target['chat_id'])
        who = f"@{target['username']}" if target.get('username') else 'the admin chat'
        print(f'TELEGRAM_CHAT_ID set: owner alerts now go to {who} '
              f'(the chat linked to {email}). Restart the services to use it.')
        return 0

    code = db.issue_telegram_code(uid)
    print(f'The admin account ({email}) has no Telegram chat linked yet.')
    print(f'In Telegram, send this to the bot:  /start {code}')
    name = bot_username(token)
    if name:
        print(f'  or open https://t.me/{name}?start={code} and press Start.')
    print('Then run this again. The code works once.')
    return 3


if __name__ == '__main__':
    sys.exit(main())
