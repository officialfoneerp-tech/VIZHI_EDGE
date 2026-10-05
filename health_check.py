import os
import yaml
from dotenv import load_dotenv
load_dotenv('.env')
config = yaml.safe_load(open('config.yaml'))
from database.db_handler import DBHandler
db = DBHandler(os.environ.get('DATABASE_URL'))
session = db.get_session()
from sqlalchemy import text

print(f"dry_run: {config.get('dry_run')}")
print("Quality Gate mode: SHADOW MODE (hardcoded in supply_demand.py)")

users = session.execute(text("SELECT id, status FROM users WHERE status='active'")).fetchall()
print("Active Users:")
for u in users:
    print(u)

open_trades = session.execute(text("SELECT id, user_id, pair, strategy FROM trades WHERE status='OPEN'")).fetchall()
print("Open Trades:", len(open_trades))

last_sig = session.execute(text("SELECT timestamp FROM signal_events ORDER BY id DESC LIMIT 1")).scalar()
print("Latest signal_event timestamp:", last_sig)

# shadow daemon batch count
q = text("""
SELECT s.* 
FROM signal_events s 
WHERE s.timestamp >= '2026-09-24 13:43:52'
""")
signals = session.execute(q).fetchall()
unique = {}
for r in signals:
    key = f"{r.user_id}_{r.symbol}_{r.strategy}_{r.side}_{r.source_candle_time}"
    unique[key] = True
print("Unique Shadow Batch Count:", len(unique))
