import os
from dotenv import load_dotenv
load_dotenv('/home/ubuntu/trading-bot/.env')
from database.db_handler import DBHandler
from sqlalchemy import text

db = DBHandler(os.environ.get('DATABASE_URL'))
session = db.get_session()

print('--- TRADES ---')
trades = session.execute(text("SELECT id, user_id, pair, side, status, entry_price, created_at, is_paper FROM trades ORDER BY created_at DESC LIMIT 10")).fetchall()
for t in trades:
    print(t)

print('--- SIGNALS ---')
signals = session.execute(text("SELECT id, user_id, symbol, side, status, rejection_reason, created_at FROM signal_events ORDER BY created_at DESC LIMIT 10")).fetchall()
for s in signals:
    print(s)

print('--- OLD TRADES CHECK ---')
old = session.execute(text("SELECT count(*) FROM trades WHERE created_at < '2026-09-23'")).scalar()
print(f"Old trades before Sep 23: {old}")

session.close()
