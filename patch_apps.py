#!/usr/bin/env python3
import glob

files = [
    '/home/ubuntu/trading-bot/dashboard/app.py',
    '/home/ubuntu/trading-bot/dashboard/app_vps.py',
    '/home/ubuntu/trading-bot/core/app.py'
]

for path in files:
    try:
        with open(path, 'r') as f:
            content = f.read()
    except FileNotFoundError:
        continue

    # 1. Update /api/wallet_balance route
    old1 = "return jsonify({'success': True, 'connected': True, 'balance': ex.get_wallet_balance()})"
    new1 = "return jsonify({'success': True, 'connected': True, 'balance': ex.get_actual_wallet_balance()})"
    content = content.replace(old1, new1)

    # 2. Update /api/my_bot route
    old2 = "out['balance'] = round(ex.get_wallet_balance(), 2)"
    new2 = "out['balance'] = round(ex.get_actual_wallet_balance(), 2)"
    content = content.replace(old2, new2)

    old3 = "out['available'] = round(ex.get_balance(), 2)"
    new3 = "out['available'] = round(ex.get_actual_balance(), 2)"
    content = content.replace(old3, new3)

    with open(path, 'w') as f:
        f.write(content)
    print(f"Patched {path}")
