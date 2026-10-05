import os
from sqlalchemy import text
from database.db_handler import DBHandler
from dotenv import load_dotenv

load_dotenv('.env')
db = DBHandler(os.environ.get('DATABASE_URL'))

live_switch = "2026-09-26 18:32:50"

with db.get_session() as s:
    u21_sigs = s.execute(text(f"SELECT COUNT(*) FROM signal_events WHERE user_id=21 AND timestamp >= '{live_switch}'")).scalar()
    u23_sigs = s.execute(text(f"SELECT COUNT(*) FROM signal_events WHERE user_id=23 AND timestamp >= '{live_switch}'")).scalar()

print(f"User 21 signals since live switch: {u21_sigs}")
print(f"User 23 signals since live switch: {u23_sigs}")
