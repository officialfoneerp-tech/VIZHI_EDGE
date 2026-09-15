"""One-time: move the platform owner's API keys from .env into their
user_settings row, so the multi-user engine treats the owner like any other
subscriber instead of needing a special case.

Usage: ./venv/bin/python migrate_owner_keys.py
"""
import os
from dotenv import load_dotenv

load_dotenv()

from core.config_writer import ConfigWriter
from database.db_handler import DBHandler


def main():
    db = DBHandler(os.environ.get('DATABASE_URL', 'sqlite:///database/tradingbot.db'))
    cw = ConfigWriter()

    admins = [u for u in db.list_users() if u['role'] == 'admin']
    if not admins:
        print('No admin user found — nothing to do.')
        return
    owner = admins[0]

    st = db.get_user_settings(owner['id'])
    if st.get('api_key_enc'):
        print(f"Owner {owner['email']} already has stored keys. Nothing to do.")
        return

    exchange_id = cw.load_config().get('exchange', 'binance').upper()
    raw_key = os.getenv(f'{exchange_id}_API_KEY')
    raw_secret = os.getenv(f'{exchange_id}_API_SECRET')
    if not raw_key or not raw_secret:
        print(f'No {exchange_id}_API_KEY / _API_SECRET in .env — nothing to migrate.')
        return

    # .env values are already Fernet-encrypted; decrypt then re-encrypt so the
    # stored form matches what the dashboard writes.
    key = cw.decrypt_secret(raw_key)
    secret = cw.decrypt_secret(raw_secret)

    ok = db.update_user_settings(owner['id'],
                                 api_key_enc=cw.encrypt_secret(key),
                                 api_secret_enc=cw.encrypt_secret(secret),
                                 api_verified=True,
                                 bot_enabled=True)
    print(f"Migrated owner keys for {owner['email']}: {'OK' if ok else 'FAILED'}")
    print(f"  key ends ...{key[-6:]}  (bot_enabled=True)")


if __name__ == '__main__':
    main()

