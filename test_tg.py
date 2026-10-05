import os
from dotenv import load_dotenv
load_dotenv('.env')
from core.notifier import TelegramNotifier

print(f"Token present: {bool(os.environ.get('TELEGRAM_BOT_TOKEN'))}")
print(f"Chat ID present: {bool(os.environ.get('TELEGRAM_ADMIN_CHAT_ID'))}")

n = TelegramNotifier()
n.send_message("🚨 <b>Telegram Delivery Test</b>\nVerifying notification system for Shadow Batch daemon.")
import time
time.sleep(2)
print("Sent message.")
