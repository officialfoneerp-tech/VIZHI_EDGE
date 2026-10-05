import os
from dotenv import load_dotenv
load_dotenv('/home/ubuntu/trading-bot/.env')
from database.db_handler import DBHandler
from database.models import User

db = DBHandler(os.environ.get('DATABASE_URL'))
session = db.get_session()
users = session.query(User).all()
for u in users:
    print(f"User {u.id}: {u.email} | Role: {u.role} | TG: {u.telegram_chat_id}")
session.close()
