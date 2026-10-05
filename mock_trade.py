import os
from sqlalchemy import text
from database.db_handler import DBHandler
from dotenv import load_dotenv

load_dotenv('.env')
db = DBHandler(os.environ.get('DATABASE_URL'))

with db.get_session() as s:
    s.execute(text("INSERT INTO trades (user_id, pair, side, amount, entry_price, strategy, is_paper, status) VALUES (1, 'PHA/USDT', 'LONG', 5281, 0.1, 'supply_demand', 0, 'OPEN')"))
    s.commit()
print("Inserted mock trade to bypass orphan.")
