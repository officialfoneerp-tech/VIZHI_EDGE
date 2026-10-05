import os
from dotenv import load_dotenv
load_dotenv('.env')
from database.db_handler import DBHandler
db = DBHandler(os.environ.get('DATABASE_URL'))
session = db.get_session()
from sqlalchemy import text
r = session.execute(text("SELECT * FROM signal_events WHERE id = 220")).fetchone()
print(dict(r._mapping))
