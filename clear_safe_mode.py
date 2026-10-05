import os
from database.db_handler import DBHandler
from dotenv import load_dotenv

load_dotenv('.env')
db = DBHandler(os.environ.get('DATABASE_URL'))

success = db.set_user_health_status(1, 'READY', None)
print(f"Health status updated: {success}")
