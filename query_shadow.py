import os
from dotenv import load_dotenv
load_dotenv('.env')
from database.db_handler import DBHandler
db = DBHandler(os.environ.get('DATABASE_URL'))
session = db.get_session()
from sqlalchemy import text

q = text("""
SELECT COUNT(*) 
FROM signal_events 
WHERE timestamp >= '2026-09-24 13:43:52'
""")

count = session.execute(q).scalar()
print(f"Total signals since shadow daemon started: {count}")

q2 = text("""
SELECT COUNT(*) 
FROM signal_events 
WHERE timestamp >= '2026-09-24 13:43:52' 
  AND shadow_quality_status IS NOT NULL
""")
shadow = session.execute(q2).scalar()
print(f"Signals with shadow tracking: {shadow}")
