import os
from dotenv import load_dotenv
load_dotenv('.env')
from database.db_handler import DBHandler
from sqlalchemy import text
db = DBHandler(os.environ.get('DATABASE_URL'))
session = db.get_session()
r = session.execute(text("SELECT id, pair, status, pnl, exit_reason FROM trades WHERE id IN (741, 748, 749)")).fetchall()
for x in r:
    print(dict(x._mapping))
