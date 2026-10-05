import os
from dotenv import load_dotenv
load_dotenv('.env')
from database.db_handler import DBHandler
from sqlalchemy import text
import ccxt

db = DBHandler(os.environ.get('DATABASE_URL'))
session = db.get_session()
START_TIME_UTC = "2026-09-24 13:43:52"

# 1. Get the first 20 signals
signals = session.execute(text(
    "SELECT s.*, t.status as trade_status, t.entry_price, t.stop_loss, t.take_profit, t.pnl, t.exit_reason, t.exit_time "
    "FROM signal_events s "
    "LEFT JOIN trades t ON s.trade_id = t.id "
    "WHERE s.timestamp >= :start_time "
    "ORDER BY s.timestamp ASC"
), {"start_time": START_TIME_UTC}).fetchall()

unique_signals = {}
for r in signals:
    key = f"{r.user_id}_{r.symbol}_{r.strategy}_{r.side}_{r.source_candle_time}"
    if key not in unique_signals:
        unique_signals[key] = dict(r._mapping)

first_20 = list(unique_signals.values())[:20]

trades_created = [s for s in first_20 if s['trade_id'] is not None]

ex = ccxt.binance({'options': {'defaultType': 'future'}})
try:
    ex.load_markets()
except:
    pass

print("CURRENT STATUS OF OPEN TRADES:")
for s in trades_created:
    if s['trade_status'] == 'OPEN':
        sym = s['symbol'].replace('/', '')
        try:
            ticker = ex.fetch_ticker(s['symbol'])
            current_px = ticker['last']
        except:
            current_px = "Unknown"
        print(f"Trade {s['trade_id']} ({s['symbol']}) | Strategy: {s['strategy']} | User: {s['user_id']}")
        print(f"  Entry: {s['entry_price']}  |  Current Price: {current_px}")
        print(f"  SL: {s['stop_loss']}  |  TP: {s['take_profit']}")
        print(f"  Side: {s['side']}  |  Exit Reason: None\n")
