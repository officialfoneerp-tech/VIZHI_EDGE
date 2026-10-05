import os
from dotenv import load_dotenv
load_dotenv('/home/ubuntu/trading-bot/.env')
from database.db_handler import DBHandler
from sqlalchemy import text

db = DBHandler(os.environ.get('DATABASE_URL'))
session = db.get_session()
try:
    print("Cleaning database for fresh start...")
    
    # 1. Delete all signal events
    res_sig = session.execute(text("DELETE FROM signal_events"))
    print(f"Deleted {res_sig.rowcount} old signal events.")
    
    # 2. Delete all trades (both paper and real)
    res_trades = session.execute(text("DELETE FROM trades"))
    print(f"Deleted {res_trades.rowcount} old trades.")
    
    # 3. Delete shadow signals (if any)
    res_shadow = session.execute(text("DELETE FROM shadow_signals"))
    print(f"Deleted {res_shadow.rowcount} old shadow signals.")
    
    session.commit()
    print("Database is completely clean. Ready for fresh official testing.")
    
except Exception as e:
    session.rollback()
    print(f"Error cleaning DB: {e}")
finally:
    session.close()
