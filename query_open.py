import os
from dotenv import load_dotenv
load_dotenv('.env')
from database.db_handler import DBHandler
db = DBHandler(os.environ.get('DATABASE_URL'))
session = db.get_session()
from sqlalchemy import text
rows = session.execute(text("SELECT id, user_id, pair, side, entry_price, stop_loss, take_profit, amount, strategy FROM trades WHERE status = 'OPEN'")).fetchall()
print("OPEN TRADES:")
for r in rows:
    print(r)
