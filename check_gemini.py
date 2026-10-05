import os
from dotenv import load_dotenv
load_dotenv('.env')
from database.db_handler import DBHandler
db = DBHandler(os.environ.get('DATABASE_URL'))
enc_key = db.get_meta('gemini_api_key')
print(f"Encrypted Key in DB: {bool(enc_key)}")

if enc_key:
    from core import config_writer as cw
    cw_inst = cw.ConfigWriter()
    api_key = cw_inst.decrypt_secret(enc_key)
    print(f"Decrypted successfully: {bool(api_key)}")
    if api_key:
        print(f"Key preview: {api_key[:5]}...{api_key[-5:]}")
else:
    print("No key found in DB.")
