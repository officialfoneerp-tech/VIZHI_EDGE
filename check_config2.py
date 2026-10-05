import os
import yaml
from dotenv import load_dotenv
load_dotenv('.env')
config = yaml.safe_load(open('config.yaml'))
from database.db_handler import DBHandler
db = DBHandler(os.environ.get('DATABASE_URL'))
settings = db.get_user_settings(1)
print(f"dry_run: {config.get('dry_run')}")
print(f"exchange: {config.get('exchange')}")
print(f"paper_mode: {settings.get('paper_mode')}")
print(f"strategy_mode: {settings.get('strategy_mode')}")
