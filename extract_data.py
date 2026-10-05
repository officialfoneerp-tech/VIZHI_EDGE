"""Extract ALL trade + signal data for quality-gate simulation."""
import os, json
from dotenv import load_dotenv
load_dotenv('/home/ubuntu/trading-bot/.env')
from database.db_handler import DBHandler
from sqlalchemy import text

db = DBHandler(os.environ.get('DATABASE_URL'))
session = db.get_session()

# 1. ALL trades (open + closed) with full metadata
print("=== TRADES_START ===")
trades = session.execute(text(
    "SELECT id, user_id, pair, side, amount, entry_price, exit_price, "
    "stop_loss, take_profit, pnl, exit_reason, strategy, is_paper, "
    "status, entry_time, exit_time, signal_score, entry_reason, "
    "market_regime, signal_metadata, original_stop_loss, fees, entry_atr, zone_key "
    "FROM trades ORDER BY id"
)).fetchall()
for t in trades:
    meta = None
    if t.signal_metadata:
        try:
            meta = json.loads(t.signal_metadata)
        except:
            meta = str(t.signal_metadata)[:200]
    row = {
        'id': t.id, 'user_id': t.user_id, 'pair': t.pair, 'side': t.side,
        'amount': float(t.amount) if t.amount else None,
        'entry_price': float(t.entry_price) if t.entry_price else None,
        'exit_price': float(t.exit_price) if t.exit_price else None,
        'stop_loss': float(t.stop_loss) if t.stop_loss else None,
        'take_profit': float(t.take_profit) if t.take_profit else None,
        'pnl': float(t.pnl) if t.pnl else None,
        'exit_reason': t.exit_reason, 'strategy': t.strategy,
        'is_paper': bool(t.is_paper), 'status': t.status,
        'entry_time': str(t.entry_time), 'exit_time': str(t.exit_time),
        'signal_score': float(t.signal_score) if t.signal_score else None,
        'entry_reason': t.entry_reason, 'market_regime': t.market_regime,
        'original_stop_loss': float(t.original_stop_loss) if t.original_stop_loss else None,
        'fees': float(t.fees) if t.fees else None,
        'entry_atr': float(t.entry_atr) if t.entry_atr else None,
        'zone_key': t.zone_key,
        'metadata': meta,
    }
    print(json.dumps(row))
print("=== TRADES_END ===")

# 2. ALL signal events with full metadata
print("=== SIGNALS_START ===")
sig_cols = session.execute(text("DESCRIBE signal_events")).fetchall()
col_names = [c[0] for c in sig_cols]
print(f"COLUMNS: {json.dumps(col_names)}")

signals = session.execute(text(
    "SELECT * FROM signal_events ORDER BY id"
)).fetchall()
for s in signals:
    row = {}
    for i, col in enumerate(col_names):
        val = s[i]
        if val is None:
            row[col] = None
        elif hasattr(val, 'isoformat'):
            row[col] = val.isoformat()
        elif isinstance(val, (int, float)):
            row[col] = val
        else:
            row[col] = str(val)
    print(json.dumps(row))
print("=== SIGNALS_END ===")

session.close()
print("EXTRACTION COMPLETE")
