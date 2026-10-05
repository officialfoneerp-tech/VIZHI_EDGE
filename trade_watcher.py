import os
import time
import yaml
from dotenv import load_dotenv
load_dotenv('.env')
from database.db_handler import DBHandler
from core.exchange_handler import ExchangeHandler
from core.config_writer import ConfigWriter
from core.notifier import TelegramNotifier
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
notifier = TelegramNotifier(cfg, exchange=ex)

start_id = 793
print(f"Waiting for new trade for User 1 (ID > {start_id})...")

while True:
    try:
        with db.get_session() as s:
            trade = s.execute(text(f"SELECT * FROM trades WHERE user_id=1 AND id > {start_id} ORDER BY id ASC LIMIT 1")).fetchone()
        
        if trade:
            msg = "🚨 **FIRST LIVE ORDER REPORT** 🚨\n\n"
            msg += f"• **Signal Timestamp:** {trade.entry_time}\n"
            msg += f"• **Symbol:** {trade.pair}\n"
            msg += f"• **Side:** {trade.side}\n"
            msg += f"• **DB Trade ID:** {trade.id}\n"
            msg += f"• **Binance Order ID:** {trade.exchange_order_id or 'NONE'}\n"
            msg += f"• **Requested Amount:** {trade.amount}\n"
            
            if trade.exchange_order_id:
                try:
                    order = ex.exchange.fetch_order(trade.exchange_order_id, trade.pair)
                    msg += f"• **Order Status:** {order.get('status')}\n"
                    msg += f"• **Filled Amount:** {order.get('filled')}\n"
                    msg += f"• **Actual Fill Price:** {order.get('average') or order.get('price')}\n"
                except Exception as e:
                    msg += f"• **Order Status Error:** {e}\n"
            else:
                msg += "• **Order Status:** NO ORDER PLACED (exchange_order_id missing)\n"
                
            msg += f"• **TP Order ID/Status:** {trade.tp_order_id or 'Pending'}\n"
            msg += f"• **SL Order ID/Status:** {trade.stop_order_id or 'Pending'}\n"
            
            try:
                pos = ex.fetch_positions_cached(0)
                active_pos = [p for p in pos if float(p.get('contracts', 0) or 0) != 0 and p.get('symbol') == trade.pair]
                if active_pos:
                    msg += f"• **Current Exchange Position:** {active_pos[0].get('contracts')} contracts\n"
                else:
                    msg += "• **Current Exchange Position:** 0\n"
            except Exception as e:
                msg += f"• **Position Error:** {e}\n"
                
            msg += "• **Reconciliation Status:** Bot continues to scan\n"
            
            notifier.send_message(msg)
            print("Report sent!")
            break
            
    except Exception as e:
        print(f"Loop error: {e}")
        
    time.sleep(10)
