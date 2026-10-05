import os
from dotenv import load_dotenv
load_dotenv('.env')
from database.db_handler import DBHandler
from sqlalchemy import text
import subprocess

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

resolved = 0
unresolved = 0
previously_open_ids = [] # From my previous run, I didn't save the exact 3 IDs, but they were the ones where trade_id is not None and trade_status is/was OPEN. Let's just find the trades that were created. Wait, 10 trades were created.

# Find the 10 trades created
trades_created = [s for s in first_20 if s['trade_id'] is not None]

# We need to print current status of these trades
print("TRADES DETAILS:")
for s in trades_created:
    if s['trade_status'] == 'OPEN':
        unresolved += 1
        resolved_state = 'OPEN'
    else:
        resolved += 1
        resolved_state = 'CLOSED'
        
    print(f"Signal ID: {s['id']} | Trade ID: {s['trade_id']} | Symbol: {s['symbol']} | Strategy: {s['strategy']} | User: {s['user_id']} | Status: {s['trade_status']} | Entry: {s['entry_price']} | SL: {s['stop_loss']} | TP: {s['take_profit']} | Exit Reason: {s['exit_reason']} | PnL: {s['pnl']} | Closed At: {s['exit_time']}")

# Plus native rejections
native_rejection = 0
for s in first_20:
    if s['trade_id'] is None:
        native_rejection += 1
        resolved += 1

print(f"\nResolved: {resolved} / 20")
print(f"Unresolved: {unresolved} / 20")

# Check daemon status
daemon_status = subprocess.check_output(["sudo", "systemctl", "status", "shadow-batch"]).decode("utf-8")
print("\nDAEMON STATUS:")
print(daemon_status.splitlines()[2:4]) # Just the Active state

