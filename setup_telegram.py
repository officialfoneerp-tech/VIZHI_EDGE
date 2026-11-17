"""Finish Telegram setup by reading the chat id from the bot's updates.

Run this after sending any message to the bot. It finds the chat that spoke
to it, writes TELEGRAM_CHAT_ID into .env, and sends a confirmation message.

Usage: ./venv/bin/python setup_telegram.py

Only before the engine runs: the running engine reads the same updates (long
polling), so this would find none. On a running server use
tools/telegram_owner.py, which takes the admin account's linked chat instead.
"""
import os
import re
import sys
import requests
from dotenv import load_dotenv

ENV_PATH = '.env'


def upsert_env(key, value):
    lines = []
    if os.path.exists(ENV_PATH):
        with open(ENV_PATH) as f:
            lines = f.readlines()
    out, seen = [], False
    for line in lines:
        if re.match(rf'^\s*{key}\s*=', line):
            out.append(f'{key}="{value}"\n')
            seen = True
        else:
            out.append(line)
    if not seen:
        if out and not out[-1].endswith('\n'):
            out.append('\n')
        out.append(f'{key}="{value}"\n')
    with open(ENV_PATH, 'w') as f:
        f.writelines(out)


def main():
    load_dotenv()
    token = os.getenv('TELEGRAM_BOT_TOKEN')
    if not token:
        print('TELEGRAM_BOT_TOKEN is not set in .env')
        sys.exit(1)

    api = f'https://api.telegram.org/bot{token}'
    r = requests.get(f'{api}/getUpdates', timeout=15).json()
    if not r.get('ok'):
        print('Telegram rejected the token:', r)
        sys.exit(1)

    chats = {}
    for upd in r.get('result', []):
        msg = upd.get('message') or upd.get('channel_post') or {}
        chat = msg.get('chat') or {}
        if chat.get('id'):
            who = chat.get('username') or chat.get('title') or chat.get('first_name') or ''
            chats[chat['id']] = f"{chat.get('type')} {who}".strip()

    if not chats:
        print('No messages yet. Open the bot in Telegram and send /start, then re-run.')
        sys.exit(2)

    for cid, desc in chats.items():
        print(f'  found chat {cid}  ({desc})')

    chat_id = list(chats)[-1]
    upsert_env('TELEGRAM_CHAT_ID', chat_id)
    print(f'\nWrote TELEGRAM_CHAT_ID={chat_id} to .env')

    send = requests.post(f'{api}/sendMessage', json={
        'chat_id': chat_id,
        'parse_mode': 'HTML',
        'text': ('<b>✅ VIZHI EDGE alerts connected</b>\n'
                 'You will get a message here when a trade opens or closes, '
                 'and immediately if a position is found without a stop-loss.'),
    }, timeout=15).json()
    print('Test message sent:', send.get('ok'))
    print('\nNow restart the services so they pick up the new value:')
    print('  sudo systemctl restart tradingbot vizhi-edge-web')


if __name__ == '__main__':
    main()

