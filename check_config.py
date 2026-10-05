import yaml, json
config = yaml.safe_load(open('config.yaml'))
print("dry_run:", config.get('dry_run'))
print("exchange:", config.get('exchange'))
import os
from dotenv import load_dotenv
load_dotenv('.env')
from database.db_handler import DBHandler
from sqlalchemy import text
db = DBHandler(os.environ.get('DATABASE_URL'))
session = db.get_session()
r = session.execute(text("SELECT id, settings FROM users WHERE id=1")).fetchone()
print("User 1 paper_mode:", json.loads(r.settings).get('paper_mode'))
print("User 1 strategy:", json.loads(r.settings).get('strategy_mode'))
