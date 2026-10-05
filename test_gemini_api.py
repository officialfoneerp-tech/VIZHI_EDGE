import os
from dotenv import load_dotenv
load_dotenv('.env')
from database.db_handler import DBHandler

try:
    db = DBHandler(os.environ.get('DATABASE_URL'))
    enc_key = db.get_meta('gemini_api_key')
    from core import config_writer as cw
    cw_inst = cw.ConfigWriter()
    api_key = cw_inst.decrypt_secret(enc_key)
    
    from google import genai
    from google.genai import types
    client = genai.Client(api_key=api_key)
    
    res = client.models.generate_content(
        model='gemini-2.5-flash',
        contents="Say 'API works'",
        config=types.GenerateContentConfig(temperature=0.1)
    )
    print("Success:", res.text)
except Exception as e:
    import traceback
    print("API Error:", str(e))
    traceback.print_exc()
