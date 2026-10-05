import os
from dotenv import load_dotenv
load_dotenv('/home/ubuntu/trading-bot/.env')
from database.db_handler import DBHandler
db = DBHandler(os.environ.get('DATABASE_URL'))

sigs = db.get_recent_signals(limit=20)
print(f"Total signals in DB: {len(sigs)}")
for s in sigs:
    print(f"  [{s['timestamp']}] {s['symbol']} {s['side']} | Status: {s['signal_status']} | Reason: {s['rejection_reason']} | RVOL: {s['rvol']} | TradeID: {s['trade_id']}")

# Check real order count
session = db.get_session()
try:
    from sqlalchemy import text
    result = session.execute(text("SELECT COUNT(*) FROM trades WHERE is_paper = 0")).scalar()
    print(f"\nReal order count: {result}")
    
    result2 = session.execute(text("SELECT COUNT(*) FROM trades WHERE is_paper = 1 AND status = 'OPEN'")).scalar()
    print(f"Open paper trades: {result2}")
    
    dry_run = db.get_meta('dry_run')
    print(f"dry_run: {dry_run}")
    
    heartbeat = db.get_meta('last_heartbeat')
    print(f"last_heartbeat: {heartbeat}")
    
    pair_count = db.get_meta('pair_count')
    print(f"pair_count: {pair_count}")
except Exception as e:
    print(f"Error: {e}")
finally:
    session.close()
