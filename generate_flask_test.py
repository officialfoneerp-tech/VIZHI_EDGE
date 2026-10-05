import os
from dotenv import load_dotenv
load_dotenv('.env')

from database.db_handler import DBHandler
db_instance = DBHandler(os.environ.get('DATABASE_URL'))

from dashboard.app import app
import dashboard.app
dashboard.app.db_instance = db_instance

# We don't know the admin password, but we can bypass the login check
# by replacing the view function temporarily for the test client.

app.config['WTF_CSRF_ENABLED'] = False

with app.test_client() as client:
    # Inject the user straight into the session
    with client.session_transaction() as sess:
        sess['uid'] = 1
        
    print("Sending POST request to /admin/api/gemini_report...")
    resp = client.post('/admin/api/gemini_report')
    print(f"Status Code: {resp.status_code}")
    print(f"Response data: {resp.get_data(as_text=True)[:500]}")
