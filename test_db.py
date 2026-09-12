import sqlite3
import pandas as pd

conn = sqlite3.connect('database/tradingbot.db')
query = """
SELECT id, pair, side, amount, entry_price, stop_loss, pnl, entry_time 
FROM trades 
WHERE status='CLOSED' AND exit_reason='Stop Loss' 
ORDER BY id DESC LIMIT 20;
"""
df = pd.read_sql_query(query, conn)
print(df)

