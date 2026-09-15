import sys
sys.path.append('/home/ubuntu/trading-bot')
from database.db_handler import DBHandler
from core.exchange_handler import ExchangeHandler

db = DBHandler()
roster = db.list_trading_roster()
u1 = next((u for u in roster if u['id'] == 1), None)
print(f"User 1 API Connected: {u1['api_connected'] if u1 else 'Not Found'}")
print(f"User 1 Paper Mode: {u1['paper_mode'] if u1 else 'Not Found'}")

if u1 and u1['api_connected']:
    settings = db.get_user_settings(1)
    exch = ExchangeHandler(
        api_key=settings.get('api_key_enc'),
        api_secret=settings.get('api_secret_enc'),
        testnet=False
    )
    if exch.exchange:
        try:
            pos = exch.exchange.fetch_positions()
            real_pos = [p for p in pos if float(p.get('contracts', 0)) > 0]
            print(f"User 1 Live Exchange Positions: {real_pos}")
        except Exception as e:
            print(f"Failed to fetch positions: {e}")
    else:
        print("Failed to init exchange handler.")

