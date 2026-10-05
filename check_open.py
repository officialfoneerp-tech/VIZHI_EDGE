import os
from dotenv import load_dotenv
load_dotenv('.env')
from database.db_handler import DBHandler
db = DBHandler(os.environ.get('DATABASE_URL'))
with db.get_session() as s:
    res = s.execute("SELECT COUNT(*) FROM trades WHERE user_id=16 AND status='OPEN'").scalar()
    print("User 16 open trades:", res)
    res2 = s.execute("SELECT COUNT(*) FROM trades WHERE user_id=1 AND status='OPEN'").scalar()
    print("User 1 open trades:", res2)
