import os
from sqlalchemy import text
from database.db_handler import DBHandler
from dotenv import load_dotenv

load_dotenv('.env')
db = DBHandler(os.environ.get('DATABASE_URL'))

with db.get_session() as s:
    s.execute(text("UPDATE user_settings SET health_status='READY', safe_mode_reason=NULL WHERE user_id=1"))
    s.commit()
print("SAFE_MODE cleared.")
