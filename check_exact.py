import sqlite3
import pandas as pd
conn = sqlite3.connect('/home/ubuntu/trading-bot/database/tradingbot.db')
df = pd.read_sql_query("SELECT entry_time, pair, side, is_paper, zone_key FROM trades WHERE is_paper = 1 ORDER BY entry_time DESC LIMIT 10", conn)
print(df)
