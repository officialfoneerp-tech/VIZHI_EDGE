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

enc_key = st.get('api_key_enc')
enc_secret = st.get('api_secret_enc')

api_key = cw.decrypt_secret(enc_key)
api_secret = cw.decrypt_secret(enc_secret)

eh = ExchangeHandler(cfg, api_key=api_key, api_secret=api_secret, user_id=1)

print("Sandbox mode:", getattr(eh.exchange, 'sandbox', False))
print("Urls:", eh.exchange.urls.get('api', {}).get('fapiPrivate', 'N/A') if isinstance(eh.exchange.urls.get('api'), dict) else eh.exchange.urls.get('api', 'N/A'))

bal = eh.exchange.fetch_balance()
info = bal.get('info', {})
print("totalWalletBalance:", info.get('totalWalletBalance'))
print("availableBalance:", info.get('availableBalance'))
print("totalUnrealizedProfit:", info.get('totalUnrealizedProfit'))
print("marginType:", info.get('marginType', 'UNKNOWN'))
