import os
from dotenv import load_dotenv
load_dotenv('.env')
from database.db_handler import DBHandler
db = DBHandler(os.environ.get('DATABASE_URL'))
session = db.get_session()
from sqlalchemy import text
rows = session.execute(text("SELECT id, symbol, strategy, side, source_candle_time, signal_status FROM signal_events ORDER BY id DESC LIMIT 5")).fetchall()
print("RECENT SIGNALS:")
for r in rows:
    print(r)
