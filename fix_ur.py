import re

with open('/home/ubuntu/trading-bot/core/user_runtime.py', 'r') as f:
    text = f.read()

text = re.sub(r'u\[.*?email.*?\]', 'u[\"email\"]', text)

with open('/home/ubuntu/trading-bot/core/user_runtime.py', 'w') as f:
    f.write(text)

