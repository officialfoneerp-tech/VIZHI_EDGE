import os
from dotenv import load_dotenv
load_dotenv('.env')
from database.db_handler import DBHandler
from sqlalchemy import text
db = DBHandler(os.environ.get('DATABASE_URL'))
session = db.get_session()
for r in session.execute(text("SELECT user_id, api_key_enc FROM user_settings")).fetchall():
    print(r.user_id, bool(r.api_key_enc))
