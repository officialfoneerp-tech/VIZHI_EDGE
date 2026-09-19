import sys
sys.path.append('/home/ubuntu/trading-bot')
from database.db_handler import DBHandler
from sqlalchemy import text

db = DBHandler()
session = db.get_session()

res = session.execute(text("SELECT id, pair, side, amount, entry_price FROM trades WHERE user_id=1 AND strategy='supply_demand_v2' AND is_paper=0")).fetchall()
print("--- LIVE trades for User 1 ---")
if not res:
    print("(Empty)")
else:
    for r in res:
        print(r)

session.close()

