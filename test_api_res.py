import os
from dotenv import load_dotenv
load_dotenv('.env')
from database.db_handler import DBHandler

db = DBHandler(os.environ.get('DATABASE_URL'))
st = db.get_user_settings(1)

paper = bool(st.get('paper_mode'))
strategy = st.get('strategy_mode') or 'supply_demand'

out = {}
if True: # simulate connected=True
    from core.exchange_handler import ExchangeHandler
    from core.config_writer import ConfigWriter
    cw = ConfigWriter()
    cfg = cw.load_config()
    
    enc_key = st.get('api_key_enc')
    enc_secret = st.get('api_secret_enc')
    api_key = cw.decrypt_secret(enc_key)
    api_secret = cw.decrypt_secret(enc_secret)
    ex = ExchangeHandler(cfg, api_key=api_key, api_secret=api_secret, user_id=1)
    
    out['real_balance'] = round(ex.get_actual_wallet_balance(), 2)
    out['real_available'] = round(ex.get_actual_balance(), 2)
    
    if paper:
        start = float(cfg.get(strategy, {}).get('paper_start_equity', 100.0))
        out['paper_balance'] = round(db.paper_momentum_equity(1, start, strategy=strategy), 2)
        out['balance'] = out['paper_balance']
        out['available'] = out['paper_balance']
    else:
        out['balance'] = out['real_balance']
        out['available'] = out['real_available']
        
print("Final simulated API response fields:")
print(out)
