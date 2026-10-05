import sqlite3
conn = sqlite3.connect('/home/ubuntu/trading-bot/database/tradingbot.db')
cursor = conn.cursor()
cursor.execute("SELECT COUNT(*) FROM trades")
print("Total rows in trades:", cursor.fetchone()[0])
