import sqlite3
conn = sqlite3.connect('/home/ubuntu/trading-bot/database/tradingbot.db')
cursor = conn.cursor()
cursor.execute("PRAGMA table_info(trades)")
columns = [info[1] for info in cursor.fetchall()]
print(columns)
