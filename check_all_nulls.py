import sys
sys.path.append('/home/ubuntu/trading-bot')
from database.db_handler import DBHandler
from sqlalchemy import text

db = DBHandler()
session = db.get_session()

res = session.execute(text("SELECT user_id, strategy_mode, paper_mode FROM user_settings WHERE strategy_mode IS NULL OR paper_mode IS NULL")).fetchall()
print("--- NULL state users across entire roster ---")
if not res:
    print("(Empty - No users found in this state)")
else:
    for r in res:
        print(f"User {r[0]} | Strategy: {r[1]} | Paper Mode: {r[2]}")

session.close()

