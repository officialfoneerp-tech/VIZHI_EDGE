import os
from sqlalchemy import text
from database.db_handler import DBHandler
from dotenv import load_dotenv

load_dotenv('.env')
db = DBHandler(os.environ.get('DATABASE_URL'))

with db.get_session() as s:
    shadows = s.execute(text("SELECT discard_reason FROM shadow_signals WHERE user_id=1 ORDER BY created_at DESC LIMIT 5")).fetchall()
    print(f"Recent shadows: {shadows}")
