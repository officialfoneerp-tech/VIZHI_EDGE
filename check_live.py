import os as _os
from dotenv import load_dotenv as _load_dotenv
from sqlalchemy.engine import make_url as _make_url
_load_dotenv('/home/ubuntu/trading-bot/.env')
_DB_URL = _os.environ['DATABASE_URL']          # secrets come from .env, never literals
_DB_PASSWORD = _make_url(_DB_URL).password
import pymysql
import pandas as pd
conn = pymysql.connect(
    host='127.0.0.1', user='signaldeck', password=_DB_PASSWORD, database='signaldeck'
)
df = pd.read_sql_query("SELECT * FROM trades WHERE is_paper = 0 AND entry_time > '2026-09-20'", conn)
print("LIVE TRADES:", len(df))
