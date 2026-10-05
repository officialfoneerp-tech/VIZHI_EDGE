import sqlite3
import pandas as pd
conn = sqlite3.connect('/home/ubuntu/trading-bot/database/tradingbot.db')
df = pd.read_sql_query("SELECT id, user_id, pair, side, is_paper, entry_time FROM trades WHERE pair LIKE '%UNI%'", conn)
print(df)
