import os
import yaml
from dotenv import load_dotenv
load_dotenv('.env')
from database.db_handler import DBHandler
from core.exchange_handler import ExchangeHandler
from core.config_writer import ConfigWriter

db = DBHandler(os.environ.get('DATABASE_URL'))
config = yaml.safe_load(open('config.yaml'))
st = db.get_user_settings(1)

cw = ConfigWriter()
api_key = cw.decrypt_secret(st.get('api_key_enc'))
api_secret = cw.decrypt_secret(st.get('api_secret_enc'))

ex = ExchangeHandler(config, api_key=api_key, api_secret=api_secret, user_id=1)
positions = ex.fetch_positions_cached(max_age_s=0)
open_pos = [p for p in positions if float(p.get('contracts', 0) or 0) != 0]
print(f"Positions: {len(open_pos)}")

orders = ex.exchange.fetch_open_orders()
print(f"Orders: {len(orders)}")
