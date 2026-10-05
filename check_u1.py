import os
from database.db_handler import DBHandler
from dotenv import load_dotenv

load_dotenv('.env')
db = DBHandler(os.environ.get('DATABASE_URL'))
u1 = [u for u in db.list_trading_roster() if u['id'] == 1][0]
print(u1)
