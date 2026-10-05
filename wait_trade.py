import os
import time
from dotenv import load_dotenv
load_dotenv('.env')
from database.db_handler import DBHandler
from core.exchange_handler import ExchangeHandler
from core.config_writer import ConfigWriter
import yaml
from sqlalchemy import text

db = DBHandler(os.environ.get('DATABASE_URL'))
cfg = yaml.safe_load(open('config.yaml'))
cw = ConfigWriter()
st = db.get_user_settings(1)
ex = ExchangeHandler(
    cfg,
    api_key=cw.decrypt_secret(st.get('api_key_enc')),
    api_secret=cw.decrypt_secret(st.get('api_secret_enc')),
    user_id=1
)

start_id = 793
print(f"Waiting for new trade for User 1 (ID > {start_id})...")

for _ in range(60):
    with db.get_session() as s:
        trade = s.execute(text(f"SELECT * FROM trades WHERE user_id=1 AND id > {start_id} ORDER BY id ASC LIMIT 1")).fetchone()
    
    if trade:
        print("\n=== NEW TRADE DETECTED ===")
        print(f"Trade ID: {trade.id}")
        print(f"Pair: {trade.pair}")
        print(f"Side: {trade.side}")
        print(f"Status: {trade.status}")
        print(f"Time: {trade.entry_time}")
        print(f"Entry Price: {trade.entry_price}")
        print(f"Stop Loss: {trade.stop_loss}")
        print(f"Take Profit: {trade.take_profit}")
        print(f"Binance Order ID: {trade.exchange_order_id}")
        print(f"Is Paper: {trade.is_paper}")
        
        if trade.exchange_order_id:
            try:
                order = ex.exchange.fetch_order(trade.exchange_order_id, trade.pair)
                print("\n--- Binance Order ---")
                print(f"Order ID: {order.get('id')}")
                print(f"Status: {order.get('status')}")
                print(f"Amount: {order.get('amount')}")
                print(f"Filled: {order.get('filled')}")
                print(f"Price: {order.get('price')}")
                print(f"Average: {order.get('average')}")
            except Exception as e:
                print(f"Binance Order Error: {e}")
            
        try:
            pos = ex.fetch_positions_cached(0)
            active_pos = [p for p in pos if float(p.get('contracts', 0) or 0) != 0 and p.get('symbol') == trade.pair]
            print("\n--- Current Binance Position ---")
            print(active_pos)
        except Exception as e:
            print(f"Binance Position Error: {e}")
            
        exit(0)
    time.sleep(10)
    
print("Timeout waiting for trade.")
