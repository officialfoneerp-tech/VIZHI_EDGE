import os
from dotenv import load_dotenv
load_dotenv('.env')
from database.db_handler import DBHandler
from sqlalchemy import text
db = DBHandler(os.environ.get('DATABASE_URL'))
session = db.get_session()
row = session.execute(text("SELECT api_key_enc, api_secret_enc FROM user_settings WHERE user_id=1")).fetchone()
print(bool(row.api_key_enc), bool(row.api_secret_enc))
