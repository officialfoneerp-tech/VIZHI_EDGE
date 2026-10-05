import os
from sqlalchemy import text
from database.db_handler import DBHandler
from dotenv import load_dotenv

load_dotenv('.env')
db = DBHandler(os.environ.get('DATABASE_URL'))

with db.get_session() as s:
    cohort = s.execute(text("SELECT COUNT(*) FROM signal_events WHERE id BETWEEN 220 AND 239")).scalar()
    print(f"Signal events cohort 220-239 count: {cohort}")
