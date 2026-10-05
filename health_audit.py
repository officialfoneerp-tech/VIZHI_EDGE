import os
import time
import yaml
from datetime import datetime, timedelta
from dotenv import load_dotenv
load_dotenv('.env')
from database.db_handler import DBHandler
from core.exchange_handler import ExchangeHandler
from core.config_writer import ConfigWriter
from sqlalchemy import text
import subprocess

db = DBHandler(os.environ.get('DATABASE_URL'))
cfg = yaml.safe_load(open('config.yaml'))
cw = ConfigWriter()

st1 = db.get_user_settings(1)
st21 = db.get_user_settings(21)
st23 = db.get_user_settings(23)

print("=== 1. LIVE RUNTIME ===")
print(f"User 1 paper_mode: {bool(st1.get('paper_mode'))}")
print(f"global dry_run: {cfg.get('dry_run')}")
print(f"User 1 SAFE_MODE: {st1.get('health_status')} / {st1.get('safe_mode_reason')}")
print(f"User 21 paper_mode: {bool(st21.get('paper_mode'))}")
print(f"User 23 paper_mode: {bool(st23.get('paper_mode'))}")
print(f"Quality Gate Mode: {cfg.get('ai', {}).get('mode', 'shadow')}")

out = subprocess.run(["systemctl", "is-active", "tradingbot"], capture_output=True, text=True)
print(f"tradingbot.service status: {out.stdout.strip()}")

print("\n=== 2. BINANCE CONNECTIVITY ===")
try:
    ex = ExchangeHandler(
        cfg,
        api_key=cw.decrypt_secret(st1.get('api_key_enc')),
        api_secret=cw.decrypt_secret(st1.get('api_secret_enc')),
        user_id=1
    )
    bal = ex.exchange.fetch_balance()
    info = bal.get('info', {})
    print(f"Auth API: OK")
    print(f"totalWalletBalance: {info.get('totalWalletBalance')}")
    print(f"availableBalance: {info.get('availableBalance')}")
    
    pos = ex.fetch_positions_cached(0)
    active_pos = [p for p in pos if float(p.get('contracts', 0) or 0) != 0]
    print(f"Current Positions: {len(active_pos)}")
    for p in active_pos:
        print(f"  {p['symbol']} - {p['contracts']} contracts")
        
    orders = ex.exchange.fetch_open_orders()
    print(f"Current Open Orders: {len(orders)}")
except Exception as e:
    print(f"Binance connectivity error: {e}")

print("\n=== 3. SIGNAL ACTIVITY (Last 60 Min) ===")
# UTC Time 60 mins ago
utc_now = datetime.utcnow()
utc_60 = utc_now - timedelta(minutes=60)
time_str = utc_60.strftime('%Y-%m-%d %H:%M:%S')
with db.get_session() as s:
    signals = s.execute(text(f"SELECT * FROM signal_events WHERE user_id=1 AND timestamp >= '{time_str}' ORDER BY id ASC")).fetchall()
    print(f"Signals detected: {len(signals)}")
    for sig in signals:
        print(f" ID: {sig.id}, Symbol: {sig.symbol}, Side: {sig.side}, Status: {sig.signal_status}, Block Reason: {sig.rejection_reason}, TradeID: {sig.trade_id}, Shadow: {sig.shadow_quality_status}")

print("\n=== 4. LIVE TRADING ACTIVITY ===")
with db.get_session() as s:
    trades = s.execute(text(f"SELECT * FROM trades WHERE user_id=1 AND entry_time >= '{time_str}' ORDER BY id ASC")).fetchall()
    print(f"Real trades created: {len(trades)}")
    for t in trades:
        print(f" ID: {t.id}, {t.pair} {t.side}, is_paper: {t.is_paper}, Binance ID: {t.exchange_order_id}")

print("\n=== 5. WATCHER STATUS ===")
out = subprocess.run(["ps", "aux"], capture_output=True, text=True)
watcher_active = "trade_watcher.py" in out.stdout
print(f"trade_watcher.py running: {watcher_active}")

