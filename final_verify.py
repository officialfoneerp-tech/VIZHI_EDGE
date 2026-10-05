import os
from dotenv import load_dotenv
load_dotenv('.env')
from database.db_handler import DBHandler
db = DBHandler(os.environ.get('DATABASE_URL'))

print("=== FINAL VERIFICATION ===")
for uid in [1, 16, 21, 23]:
    st = db.get_user_settings(uid)
    print(f"User {uid}: paper_mode={st.get('paper_mode')} | strategy={st.get('strategy_mode')} | api_key_present={bool(st.get('api_key_enc'))} | api_verified={st.get('api_verified')} | bot_enabled={st.get('bot_enabled')}")

import yaml
config = yaml.safe_load(open('config.yaml'))
print(f"\nGlobal dry_run: {config.get('dry_run')}")

import subprocess
tb = subprocess.check_output(["sudo", "systemctl", "is-active", "tradingbot"]).decode().strip()
sb = subprocess.check_output(["sudo", "systemctl", "is-active", "shadow-batch"]).decode().strip()
web = subprocess.check_output(["sudo", "systemctl", "is-active", "signaldeck-web"]).decode().strip()
print(f"tradingbot: {tb}")
print(f"shadow-batch: {sb}")
print(f"signaldeck-web: {web}")
