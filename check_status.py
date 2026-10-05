import os
import yaml
from database.db_handler import DBHandler
from dotenv import load_dotenv

load_dotenv('.env')
db = DBHandler(os.environ.get('DATABASE_URL'))
u1 = [u for u in db.list_trading_roster() if u['id'] == 1][0]
print("--- USER 1 ROSTER INFO ---")
for k, v in u1.items():
    if k not in ('api_key', 'api_secret'):
        print(f"{k}: {v}")

print("--- CONFIG DRY RUN ---")
c = yaml.safe_load(open('config.yaml'))
print(f"dry_run in config.yaml: {c['dry_run']}")
