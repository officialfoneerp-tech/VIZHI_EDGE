import os
from dotenv import load_dotenv
load_dotenv('.env')
from database.db_handler import DBHandler
db = DBHandler(os.environ.get('DATABASE_URL'))
session = db.get_session()
from sqlalchemy import text
rows = session.execute(text("SELECT user_id, status, exit_reason FROM trades WHERE exit_reason = 'ACCOUNT_ARCHIVED'")).fetchall()
print("ACCOUNT_ARCHIVED TRADES:")
for r in rows:
    print(r)
