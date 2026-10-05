import os
from dotenv import load_dotenv
load_dotenv('/home/ubuntu/trading-bot/.env')
from database.db_handler import DBHandler
from sqlalchemy import text

db = DBHandler(os.environ.get('DATABASE_URL'))
session = db.get_session()

try:
    print("Archiving old paper positions from before Sep 23...")
    # Get count of open trades before Sep 23
    old_open = session.execute(text("SELECT count(*) FROM trades WHERE status = 'OPEN' AND entry_time < '2026-09-23'")).scalar()
    print(f"Found {old_open} old OPEN trades. Marking them as CLOSED (archive)...")
    
    # Update them to CLOSED
    session.execute(text("UPDATE trades SET status = 'CLOSED', exit_reason = 'ARCHIVED_MANUAL', exit_time = NOW() WHERE status = 'OPEN' AND entry_time < '2026-09-23'"))
    session.commit()
    print("Successfully archived old trades.")
    
    print("\n--- Recent TRADES ---")
    trades = session.execute(text("SELECT id, pair, side, status, entry_time FROM trades ORDER BY entry_time DESC LIMIT 5")).fetchall()
    for t in trades: print(t)
    
    print("\n--- Recent SIGNALS ---")
    signals = session.execute(text("SELECT id, symbol, side, status, rejection_reason, timestamp FROM signal_events ORDER BY timestamp DESC LIMIT 5")).fetchall()
    for s in signals: print(s)

except Exception as e:
    session.rollback()
    print(f"Error: {e}")
finally:
    session.close()
