import os
from dotenv import load_dotenv
load_dotenv('.env')
from database.db_handler import DBHandler
db = DBHandler(os.environ.get('DATABASE_URL'))
session = db.get_session()
from sqlalchemy import text

q = text("""
SELECT strategy, 
       COUNT(*) as closed_trades,
       SUM(CASE WHEN pnl > 0 THEN 1 ELSE 0 END) as wins,
       SUM(CASE WHEN pnl <= 0 THEN 1 ELSE 0 END) as losses,
       SUM(pnl) as net_pnl
FROM trades 
WHERE status = 'CLOSED' AND exit_reason != 'ACCOUNT_ARCHIVED'
GROUP BY strategy
""")

rows = session.execute(q).fetchall()
print("PERFORMANCE METRICS:")
for r in rows:
    strategy = r[0]
    closed = r[1]
    wins = r[2]
    losses = r[3]
    net_pnl = r[4] or 0.0
    win_rate = (wins / closed * 100) if closed > 0 else 0
    print(f"Strategy: {strategy} | Closed: {closed} | Wins: {wins} | Losses: {losses} | Win Rate: {win_rate:.2f}% | Net PnL: {net_pnl:.2f}")

q_open = text("""
SELECT strategy, COUNT(*) as open_trades
FROM trades
WHERE status = 'OPEN'
GROUP BY strategy
""")
print("\nOPEN TRADES:")
open_rows = session.execute(q_open).fetchall()
for r in open_rows:
    print(f"Strategy: {r[0]} | Open: {r[1]}")
