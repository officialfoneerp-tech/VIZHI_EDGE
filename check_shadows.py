import os
from sqlalchemy import text
from database.db_handler import DBHandler
from dotenv import load_dotenv

load_dotenv('.env')
db = DBHandler(os.environ.get('DATABASE_URL'))

live_switch = "2026-09-26 18:32:50"

with db.get_session() as s:
    shadows = s.execute(text(f"SELECT COUNT(*) FROM shadow_signals WHERE user_id=1 AND generation_candle_timestamp >= '{live_switch}'")).scalar()

print(f"User 1 shadow signals since live switch: {shadows}")
