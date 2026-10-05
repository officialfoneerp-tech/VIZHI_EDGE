import os as _os
from dotenv import load_dotenv as _load_dotenv
from sqlalchemy.engine import make_url as _make_url
_load_dotenv('/home/ubuntu/trading-bot/.env')
_DB_URL = _os.environ['DATABASE_URL']          # secrets come from .env, never literals
_DB_PASSWORD = _make_url(_DB_URL).password
import requests
import re

session = requests.Session()
url = "http://127.0.0.1:5000"

print("1. Fetching login page to get CSRF token...")
res = session.get(f"{url}/login")
csrf_token = re.search(r'name="csrf_token" value="([^"]+)"', res.text).group(1)

print("2. Logging in...")
login_data = {
    'email': 'admin@signaldeck.local',
    'password': _os.environ.get('DASHBOARD_TEST_PASSWORD', ''),
    'csrf_token': csrf_token,
    'next': ''
}
res2 = session.post(f"{url}/login", data=login_data, headers={'Referer': f"{url}/login"})
print("Login HTTP status:", res2.status_code)

print("3. Fetching dashboard page to get JSON CSRF token...")
res3 = session.get(f"{url}/")
csrf_meta = re.search(r'name="csrf-token" content="([^"]+)"', res3.text).group(1)

print("4. Testing /api/connect_exchange")
headers = {'Content-Type': 'application/json', 'X-CSRFToken': csrf_meta, 'Referer': f"{url}/"}

res_conn = session.post(f"{url}/api/connect_exchange", json={
    'exchange': 'binance',
    'api_key': 'MOCK_API_KEY_123',
    'api_secret': 'MOCK_API_SECRET_456'
}, headers=headers)
print(f"Connect Exchange Status: {res_conn.status_code}")
print(f"Connect Exchange Response: {res_conn.text}")

print("5. Testing /api/disconnect_exchange")
res_disc = session.post(f"{url}/api/disconnect_exchange", json={}, headers=headers)
print(f"Disconnect Exchange Status: {res_disc.status_code}")
print(f"Disconnect Exchange Response: {res_disc.text}")
