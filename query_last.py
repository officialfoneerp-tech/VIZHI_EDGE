import os
from dotenv import load_dotenv
load_dotenv('.env')
from database.db_handler import DBHandler
db = DBHandler(os.environ.get('DATABASE_URL'))
session = db.get_session()
from sqlalchemy import text
rows = session.execute(text("SELECT id, timestamp, shadow_quality_status, signal_status, symbol, source_candle_time FROM signal_events ORDER BY id DESC LIMIT 10")).fetchall()
print("LAST 10 SIGNALS:")
for r in rows:
    print(r)
