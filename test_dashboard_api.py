import os
import yaml
from database.db_handler import DBHandler
from core.exchange_handler import ExchangeHandler
from core.notifier import TelegramNotifier
from dashboard.app import wire
from dotenv import load_dotenv

load_dotenv('.env')

with open('config.yaml') as f:
    config = yaml.safe_load(f)

db = DBHandler(os.environ.get('DATABASE_URL'))
exchange = ExchangeHandler(config)
notifier = TelegramNotifier(config, exchange=exchange)

app = wire(db=db, password='dummy', exchange=exchange, notifier=notifier)
app.config['TESTING'] = True
app.config['WTF_CSRF_ENABLED'] = False
client = app.test_client()

print("--- TESTING CONNECT EXCHANGE (MOCK KEYS) ---")
with client.session_transaction() as sess:
    sess['uid'] = 1

res = client.post('/api/connect_exchange', json={
    'exchange': 'binance',
    'api_key': 'MOCK_API_KEY_123',
    'api_secret': 'MOCK_API_SECRET_456'
})
print(f"Status Code: {res.status_code}")
print(f"Response: {res.get_json() if res.is_json else res.data}")

print("\n--- TESTING DISCONNECT EXCHANGE ---")
res2 = client.post('/api/disconnect_exchange', json={})
print(f"Status Code: {res2.status_code}")
print(f"Response: {res2.get_json() if res2.is_json else res2.data}")

print("\n--- VERIFYING DB AFTER DISCONNECT ---")
st2 = db.get_user_settings(1)
print(f"api_verified: {st2.get('api_verified')}")
print(f"bot_enabled: {st2.get('bot_enabled')}")
print(f"api_key_enc: {st2.get('api_key_enc')}")
print(f"api_secret_enc: {st2.get('api_secret_enc')}")
