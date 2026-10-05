import os
import yaml
import json
from dotenv import load_dotenv
load_dotenv('.env')
from database.db_handler import DBHandler

config = yaml.safe_load(open('config.yaml'))
db = DBHandler(os.environ.get('DATABASE_URL'))
session = db.get_session()

print("--- PRECHECKS ---")
print(f"Global dry_run: {config.get('dry_run')}")

users = [1, 21, 23]
for u in users:
    settings = db.get_user_settings(u)
    print(f"User {u} paper_mode: {settings.get('paper_mode')}")
    print(f"User {u} strategy: {settings.get('strategy_mode')}")

# Instantiate Runtime Registry to get the user's ExchangeHandler
import sys
sys.path.append('/home/ubuntu/trading-bot')
class DummyRegistry: pass
from core.user_runtime import UserRuntime

runtimes = []
def get_decrypted_keys(uid):
    row = session.execute(text("SELECT api_key_enc, api_secret_enc FROM user_settings WHERE user_id=:u"), {"u": uid}).fetchone()
    if not row or not row.api_key_enc: return None, None
    from core.crypto import decrypt_credentials
    return decrypt_credentials(row.api_key_enc, row.api_secret_enc, os.environ.get('ENCRYPTION_KEY'))

from sqlalchemy import text
ak, ask = get_decrypted_keys(1)

settings = db.get_user_settings(1)
rt = UserRuntime(1, "admin", config, ak, ask, settings)

eh = rt.exchange
eh.dry_run = False

print("\n--- BINANCE API PRECHECKS ---")
try:
    eh.exchange.check_required_credentials()
    print("1. Credentials loaded: OK")
except Exception as e:
    print(f"1. Credentials Error: {e}")

try:
    bal = eh.exchange.fetch_balance()
    wallet = bal.get('info', {}).get('totalWalletBalance')
    if wallet is not None:
         print(f"2/3/4. API Connection & Futures Wallet: OK (Balance: ${wallet})")
    else:
         print("2/3/4. Could not retrieve Futures wallet balance.")
except Exception as e:
    print(f"2/3/4. API Error: {e}")

try:
    positions = eh.fetch_positions_cached(max_age_s=0)
    pos_syms = [p.get('symbol') for p in positions if abs(float(p.get('contracts', 0) or 0)) > 0]
    print(f"5/7. Current Live Positions: {pos_syms}")
except Exception as e:
    print(f"5/7. Positions Error: {e}")

try:
    orders = eh.exchange.fetch_open_orders()
    order_syms = [o.get('symbol') for o in orders]
    print(f"6/7. Current Live Orders: {order_syms}")
except Exception as e:
    print(f"6/7. Orders Error: {e}")
