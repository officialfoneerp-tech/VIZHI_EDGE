import os
from sqlalchemy import text
from database.db_handler import DBHandler
from dotenv import load_dotenv
from datetime import datetime, timedelta, timezone

load_dotenv('.env')
db = DBHandler(os.environ.get('DATABASE_URL'))

since_time = (datetime.now(timezone.utc) - timedelta(minutes=15)).strftime('%Y-%m-%d %H:%M:%S')

with db.get_session() as s:
    u1_sigs = s.execute(text(f"SELECT COUNT(*) FROM signal_events WHERE user_id=1 AND timestamp >= '{since_time}'")).scalar()
    u1_shadows = s.execute(text(f"SELECT COUNT(*) FROM shadow_signals WHERE user_id=1 AND generation_candle_timestamp >= '{since_time}'")).scalar()
    u1_trades = s.execute(text(f"SELECT COUNT(*) FROM trades WHERE user_id=1 AND entry_time >= '{since_time}' AND is_paper=0")).scalar()
    
    u21_sigs = s.execute(text(f"SELECT COUNT(*) FROM signal_events WHERE user_id=21 AND timestamp >= '{since_time}'")).scalar()

print(f"User 1 signals since {since_time}: {u1_sigs}")
print(f"User 1 shadows since {since_time}: {u1_shadows}")
print(f"User 1 trades since {since_time}: {u1_trades}")
print(f"User 21 signals since {since_time}: {u21_sigs}")
