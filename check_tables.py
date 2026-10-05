import sqlite3
import pandas as pd
conn = sqlite3.connect('/home/ubuntu/trading-bot/database/tradingbot.db')
cursor = conn.cursor()
cursor.execute("SELECT name FROM sqlite_master WHERE type='table';")
print(cursor.fetchall())
df = pd.read_sql_query("SELECT * FROM zone_fills", conn) if ('zone_fills',) in cursor.fetchall() else "No table"
print(df)
