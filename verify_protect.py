import os, yaml
from dotenv import load_dotenv
from database.db_handler import DBHandler
from core.exchange_handler import ExchangeHandler
from core.config_writer import ConfigWriter
from sqlalchemy import text

load_dotenv('.env')
db = DBHandler(os.environ.get('DATABASE_URL'))
cfg = yaml.safe_load(open('config.yaml'))
cw = ConfigWriter()
st1 = db.get_user_settings(1)

print(f"dry_run: {cfg.get('dry_run')}")
print(f"User 1 paper_mode: {bool(st1.get('paper_mode'))}")
print(f"User 1 SAFE_MODE: {st1.get('health_status')} / {st1.get('safe_mode_reason')}")

with db.get_session() as s:
    trades = s.execute(text("SELECT COUNT(*) FROM trades WHERE user_id=1 AND is_paper=0")).scalar()
    print(f"User 1 real orders ever: {trades}")

try:
    ex = ExchangeHandler(cfg, api_key=cw.decrypt_secret(st1.get('api_key_enc')),
                         api_secret=cw.decrypt_secret(st1.get('api_secret_enc')), user_id=1)
    bal = ex.exchange.fetch_balance()
    info = bal.get('info', {})
    print(f"Binance totalWalletBalance: {info.get('totalWalletBalance')}")
    print(f"Binance availableBalance: {info.get('availableBalance')}")
    pos = ex.fetch_positions_cached(0)
    active = [p for p in pos if float(p.get('contracts', 0) or 0) != 0]
    print(f"Binance positions: {len(active)}")
    for p in active:
        print(f"  {p['symbol']} {p['contracts']} contracts")
except Exception as e:
    print(f"Binance error: {e}")
