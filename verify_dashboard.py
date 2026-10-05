import os
from dotenv import load_dotenv
load_dotenv('/home/ubuntu/trading-bot/.env')
from database.db_handler import DBHandler
from sqlalchemy import text

db = DBHandler(os.environ.get('DATABASE_URL'))
session = db.get_session()

# Fetch trade 723
trade = session.execute(text("SELECT id, pair, side, entry_price, stop_loss, take_profit, amount, status FROM trades WHERE id = 723")).fetchone()
if trade:
    print(f"--- Dashboard Render Data for #{trade.id} ---")
    print(f"Pair: {trade.pair} {trade.side}")
    print(f"Entry: {trade.entry_price}")
    print(f"Stop Loss: {trade.stop_loss}")
    print(f"Take Profit: {trade.take_profit}")
    print(f"Amount: {trade.amount}")
else:
    print("Trade 723 not found")
session.close()
