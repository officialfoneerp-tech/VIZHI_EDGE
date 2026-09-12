import sys
sys.path.append('/home/ubuntu/trading-bot')
from database.db_handler import DBHandler
from sqlalchemy import text

db = DBHandler()
session = db.get_session()

res1 = session.execute(text("SELECT DISTINCT strategy_mode FROM user_settings")).fetchall()
print("--- strategy_modes in DB ---")
for r in res1:
    print(r[0])

res2 = session.execute(text("SELECT id, pair, strategy FROM trades WHERE status='OPEN' AND strategy IN ('momentum', 'mean_reversion')")).fetchall()
print("--- orphan trades ---")
for r in res2:
    print(r)

session.close()

