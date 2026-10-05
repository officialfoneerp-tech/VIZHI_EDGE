import os
import sys
from dotenv import load_dotenv
load_dotenv('.env')

from database.db_handler import DBHandler
from core.notifier import TelegramNotifier
import traceback

db = DBHandler(os.environ.get('DATABASE_URL'))
n = TelegramNotifier()

try:
    # Intentionally trigger an error
    x = 1 / 0
except Exception as e:
    tb = traceback.format_exc()
    n.notify_error_with_ai(str(e), tb, db=db)
    print("Called notify_error_with_ai. Waiting for threading to finish...")
    import time
    time.sleep(5)
    print("Done.")
