import os
from dotenv import load_dotenv
load_dotenv('.env')
from database.db_handler import DBHandler

db = DBHandler(os.environ.get('DATABASE_URL'))
st = db.get_user_settings(1)

paper = bool(st.get('paper_mode'))
strategy = st.get('strategy_mode') or 'supply_demand'

print(f"paper_mode: {paper}")
print(f"strategy: {strategy}")

if paper:
    from core.config_writer import ConfigWriter
    cfg = ConfigWriter().load_config()
    block = (cfg.get(strategy) or {}) if isinstance(cfg.get(strategy), dict) else {}
    start = float(block.get('paper_start_equity', 100.0))
    equity = db.paper_momentum_equity(1, start, strategy=strategy)
    print(f"paper_start_equity: {start}")
    print(f"paper_momentum_equity: {equity}")
    print(f"Dashboard will show: {round(equity, 2)}")
else:
    print("User 1 is in REAL mode - dashboard will call Binance")
