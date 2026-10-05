import os
from dotenv import load_dotenv
load_dotenv('.env')

from database.db_handler import DBHandler
from core import ai_analyst

db = DBHandler(os.environ.get('DATABASE_URL'))
try:
    print("Generating AI Report natively...")
    report = ai_analyst.generate_insights(db)
    print("SUCCESS!")
    print("=" * 40)
    print(report)
    print("=" * 40)
except Exception as e:
    print("FAILED:", str(e))
