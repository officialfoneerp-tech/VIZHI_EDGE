import sys, os
sys.path.append('/home/ubuntu/trading-bot')
from dotenv import load_dotenv
load_dotenv('.env')
from database.db_handler import DBHandler
from sqlalchemy import text
from core.crypto import decrypt_credentials
db = DBHandler(os.environ.get('DATABASE_URL'))
session = db.get_session()
r = session.execute(text("SELECT api_key_enc, api_secret_enc FROM user_settings WHERE user_id=16")).fetchone()
ak, ask = decrypt_credentials(r.api_key_enc, r.api_secret_enc, os.environ.get('ENCRYPTION_KEY'))
print("User 16 keys:")
print(f"Key: {ak[:5]}...{ak[-5:]}" if ak else "None")
