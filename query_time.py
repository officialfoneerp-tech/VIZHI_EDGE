import os
from dotenv import load_dotenv
load_dotenv('.env')
from database.db_handler import DBHandler
db = DBHandler(os.environ.get('DATABASE_URL'))
session = db.get_session()
from sqlalchemy import text
rows = session.execute(text("SELECT id, strategy, entry_time FROM trades WHERE id IN (670, 671)")).fetchall()
for r in rows:
    print(r)
