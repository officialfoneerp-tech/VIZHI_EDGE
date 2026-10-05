import os
import yaml
from datetime import datetime, timedelta
from dotenv import load_dotenv
from sqlalchemy import text
from database.db_handler import DBHandler
from core.exchange_handler import ExchangeHandler
from core.config_writer import ConfigWriter
import subprocess

load_dotenv('.env')

db = DBHandler(os.environ.get('DATABASE_URL'))
cfg = yaml.safe_load(open('config.yaml'))
cw = ConfigWriter()

utc_now = datetime.utcnow()
utc_24h = utc_now - timedelta(hours=24)
time_str = utc_24h.strftime('%Y-%m-%d %H:%M:%S')

st1 = db.get_user_settings(1)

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
        print(f"  {p['symbol']} - {p['contracts']} contracts, PnL: {p.get('unrealizedPnl')}")
    
    orders = ex.exchange.fetch_open_orders()
    print(f"Current Open Orders: {len(orders)}")
    for o in orders:
        print(f"  {o.get('symbol')} {o.get('side')} {o.get('type')} {o.get('amount')}")
except Exception as e:
    print(f"Binance connectivity error: {e}")

print("\n=== 3. SIGNAL PIPELINE & DB ===")
with db.get_session() as s:
    signals = s.execute(text(f"SELECT * FROM signal_events WHERE user_id=1 AND timestamp >= '{time_str}' ORDER BY id ASC")).fetchall()
    print(f"Signals detected in last 24h: {len(signals)}")
    for sig in signals:
        print(f" ID: {sig.id}, Time: {sig.timestamp}, Symbol: {sig.symbol}, Side: {sig.side}, Entry: {sig.entry_price}, RVOL: {sig.rvol}")
        print(f"    Status: {sig.signal_status}, Reject Reason: {sig.rejection_reason}, TradeID: {sig.trade_id}, Shadow: {sig.shadow_quality_status}")
    
    trades = s.execute(text(f"SELECT * FROM trades WHERE user_id=1 AND entry_time >= '{time_str}' ORDER BY id ASC")).fetchall()
    print(f"\nReal trades created in last 24h: {len(trades)}")
    for t in trades:
        print(f" ID: {t.id}, {t.pair} {t.side}, is_paper: {t.is_paper}, Binance ID: {t.order_id if hasattr(t, 'order_id') else getattr(t, 'exchange_order_id', 'N/A')}")
        
