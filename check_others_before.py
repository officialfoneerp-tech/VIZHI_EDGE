import os
from sqlalchemy import text
from database.db_handler import DBHandler
from dotenv import load_dotenv
from datetime import datetime, timedelta

load_dotenv('.env')
db = DBHandler(os.environ.get('DATABASE_URL'))

live_switch = "2026-09-26 18:32:50"
live_start_dt = datetime.strptime(live_switch, '%Y-%m-%d %H:%M:%S')
paper_start_dt = live_start_dt - timedelta(hours=24)
paper_start = paper_start_dt.strftime('%Y-%m-%d %H:%M:%S')

with db.get_session() as s:
    u21_sigs_paper = s.execute(text(f"SELECT COUNT(*) FROM signal_events WHERE user_id=21 AND timestamp >= '{paper_start}' AND timestamp < '{live_switch}'")).scalar()
    u23_sigs_paper = s.execute(text(f"SELECT COUNT(*) FROM signal_events WHERE user_id=23 AND timestamp >= '{paper_start}' AND timestamp < '{live_switch}'")).scalar()

print(f"User 21 signals BEFORE switch: {u21_sigs_paper}")
print(f"User 23 signals BEFORE switch: {u23_sigs_paper}")
