import os
from dotenv import load_dotenv
load_dotenv('/home/ubuntu/trading-bot/.env')
from database.db_handler import DBHandler
from sqlalchemy import text
db = DBHandler(os.environ.get('DATABASE_URL'))
session = db.get_session()
trades = session.execute(text("SELECT id, pair, is_paper, entry_time FROM trades WHERE is_paper = 0 OR is_paper = False")).fetchall()
print(f'Found {len(trades)} real trades in DB:')
for t in trades: print(t)
session.close()
