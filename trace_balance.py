import os
from dotenv import load_dotenv
load_dotenv('.env')
from database.db_handler import DBHandler
from core.config_writer import ConfigWriter
from core.exchange_handler import ExchangeHandler

db = DBHandler(os.environ.get('DATABASE_URL'))
cw = ConfigWriter()
cfg = cw.load_config()
st = db.get_user_settings(1)

print("=== CHECK 1: BINANCE API BALANCE ===")
enc_key = st.get('api_key_enc')
enc_secret = st.get('api_secret_enc')
if not enc_key or not enc_secret:
    print("ERROR: No keys stored for User 1")
    exit(1)

api_key = cw.decrypt_secret(enc_key)
api_secret = cw.decrypt_secret(enc_secret)

# Build ExchangeHandler exactly as the bot does
eh = ExchangeHandler(cfg, api_key=api_key, api_secret=api_secret, user_id=1)

# 1. Raw balance from Binance
try:
    bal = eh.exchange.fetch_balance()
    info = bal.get('info', {})
    print(f"totalWalletBalance: {info.get('totalWalletBalance')}")
    print(f"totalUnrealizedProfit: {info.get('totalUnrealizedProfit')}")
    print(f"totalMarginBalance: {info.get('totalMarginBalance')}")
    print(f"availableBalance: {info.get('availableBalance')}")
    print(f"totalCrossWalletBalance: {info.get('totalCrossWalletBalance')}")
    print(f"canTrade: {info.get('canTrade')}")
    print(f"canDeposit: {info.get('canDeposit')}")
    print(f"canWithdraw: {info.get('canWithdraw')}")
    
    # Check for testnet/demo indicators
    print(f"\nExchange sandbox: {eh.exchange.sandbox}")
    print(f"Exchange urls base: {eh.exchange.urls.get('api', {}).get('fapiPrivate', 'N/A')[:80] if isinstance(eh.exchange.urls.get('api'), dict) else eh.exchange.urls.get('api', 'N/A')[:80]}")
    
    free_usdt = bal.get('free', {}).get('USDT')
    total_usdt = bal.get('total', {}).get('USDT')
    print(f"\nCCXT free USDT: {free_usdt}")
    print(f"CCXT total USDT: {total_usdt}")
except Exception as e:
    print(f"Balance fetch error: {e}")

# 2. What ExchangeHandler methods return
print("\n=== CHECK 2: EXCHANGEHANDLER METHODS ===")
# get_balance (available/free)
eh.dry_run = False  # Temporarily for this read-only check
gb = eh.get_balance()
print(f"get_balance(): {gb}")

# get_wallet_balance (totalWalletBalance)
wb = eh.get_wallet_balance()
print(f"get_wallet_balance(): {wb}")

# Now check what dry_run=True returns
eh.dry_run = True
gb_dry = eh.get_balance()
wb_dry = eh.get_wallet_balance()
print(f"\nget_balance() [dry_run=True]: {gb_dry}")
print(f"get_wallet_balance() [dry_run=True]: {wb_dry}")
