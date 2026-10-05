import os
import yaml
from dotenv import load_dotenv
load_dotenv('.env')
config=yaml.safe_load(open('config.yaml'))
from core.exchange_handler import ExchangeHandler
ex = ExchangeHandler(config)
from core.pair_manager import PairManager
pm = PairManager(ex, config.get('pair_filter', {}))
pairs = pm.get_tradeable_pairs()
print(f"Total tradeable pairs: {len(pairs)}")
