import os
from database.db_handler import DBHandler
from sqlalchemy import text
from dotenv import load_dotenv

load_dotenv('.env')
db = DBHandler(os.environ.get('DATABASE_URL'))
with db.get_session() as s:
    val = s.execute(text("SELECT bot_enabled FROM user_settings WHERE user_id=1")).scalar()
    print(f"DB bot_enabled: {val}")
