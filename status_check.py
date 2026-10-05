import os
import yaml
from dotenv import load_dotenv
load_dotenv('.env')
from database.db_handler import DBHandler

config = yaml.safe_load(open('config.yaml'))
db = DBHandler(os.environ.get('DATABASE_URL'))
st = db.get_user_settings(1)

print("=== RUNTIME CONFIG ===")
print(f"dry_run: {config.get('dry_run')}")
print(f"paper_mode: {bool(st.get('paper_mode'))}")
print(f"exchange: {config.get('exchange', 'binance')}")
print(f"strategy: {st.get('strategy_mode')}")
print(f"bot_enabled: {bool(st.get('bot_enabled'))}")
print(f"health_status: {st.get('health_status')}")
print(f"safe_mode_reason: {st.get('safe_mode_reason')}")

print("\n=== BINANCE CONNECTIVITY ===")
if True:
    from core.exchange_handler import ExchangeHandler
    from core.config_writer import ConfigWriter
    cw = ConfigWriter()
    enc_key = st.get('api_key_enc')
    enc_secret = st.get('api_secret_enc')
    api_key = cw.decrypt_secret(enc_key) if enc_key else None
    api_secret = cw.decrypt_secret(enc_secret) if enc_secret else None
    
    if not api_key:
        print("API_KEY is MISSING!")
    else:
        try:
            ex = ExchangeHandler(config, api_key=api_key, api_secret=api_secret, user_id=1)
            bal = ex.exchange.fetch_balance()
            info = bal.get('info', {})
            print(f"Auth API: OK")
            print(f"totalWalletBalance: {info.get('totalWalletBalance')}")
            print(f"availableBalance: {info.get('availableBalance')}")
            
            positions = ex.fetch_positions_cached(max_age_s=0)
            open_pos = [p for p in positions if float(p.get('contracts', 0) or 0) != 0]
            print(f"Current Positions: {len(open_pos)}")
            for p in open_pos:
                print(f"  {p['symbol']} - {p['contracts']} contracts")
                
            orders = ex.exchange.fetch_open_orders()
            print(f"Current Open Orders: {len(orders)}")
        except Exception as e:
            print(f"Binance connectivity error: {e}")
