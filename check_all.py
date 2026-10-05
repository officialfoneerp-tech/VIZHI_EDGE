import sqlite3
import pandas as pd
conn = sqlite3.connect('/home/ubuntu/trading-bot/database/tradingbot.db')
df = pd.read_sql_query("SELECT entry_time, pair, side, is_paper, status FROM trades ORDER BY entry_time DESC LIMIT 5", conn)
print(df)
