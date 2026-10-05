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

    # 1. Update /api/my_bot logic to get real balance regardless of paper mode
    old_my_bot = """    if paper:
        # A paper account has no exchange balance to read, and asking for one
        # would surface a credential error for a mode that needs no
        # credentials. Its equity is the simulated stake plus realised
        # simulated PnL — the same number the engine sizes from.
        start = paper_start_equity(strategy)
        out['balance'] = round(
            db_instance.paper_momentum_equity(uid, start, strategy=strategy), 2)
        out['available'] = out['balance']
        out['start_equity'] = start
        out['open_positions'] = len([
            t for t in db_instance.get_open_trades(uid, include_paper=True)
            if getattr(t, 'is_paper', False)])
        blockers = []
        if not out['bot_enabled']:
            blockers.append('Your bot is stopped — press Start.')
        if db_instance.get_bot_state() == 'paused':
            blockers.append('Trading is paused platform-wide by the administrator.')
        out['blockers'] = blockers
        out['can_trade'] = not blockers
        out['min_balance'] = 0
        return jsonify(out)

    if connected:
        try:
            ex = _user_exchange(uid)
            out['balance'] = round(ex.get_actual_wallet_balance(), 2)
            out['available'] = round(ex.get_actual_balance(), 2)
        except Exception as e:
            out['balance_error'] = str(e)[:180]"""

    new_my_bot = """    # Always fetch real balance if connected, regardless of mode
    out['real_balance'] = None
    out['real_available'] = None
    if connected:
        try:
            ex = _user_exchange(uid)
            if ex:
                out['real_balance'] = round(ex.get_actual_wallet_balance(), 2)
                out['real_available'] = round(ex.get_actual_balance(), 2)
        except Exception as e:
            out['balance_error'] = str(e)[:180]
            
    if paper:
        # Paper simulated balance for trading logic
        start = paper_start_equity(strategy)
        out['paper_balance'] = round(
            db_instance.paper_momentum_equity(uid, start, strategy=strategy), 2)
        out['balance'] = out['paper_balance']  # fallback for old JS
        out['available'] = out['paper_balance']
        out['start_equity'] = start
        out['open_positions'] = len([
            t for t in db_instance.get_open_trades(uid, include_paper=True)
            if getattr(t, 'is_paper', False)])
        blockers = []
        if not out['bot_enabled']:
            blockers.append('Your bot is stopped — press Start.')
        if db_instance.get_bot_state() == 'paused':
            blockers.append('Trading is paused platform-wide by the administrator.')
        out['blockers'] = blockers
        out['can_trade'] = not blockers
        out['min_balance'] = 0
        return jsonify(out)

    if connected:
        # If in real mode, make the main balance fields the real balance
        out['balance'] = out['real_balance']
        out['available'] = out['real_available']"""

    if "out['real_balance'] = None" not in content:
        content = content.replace(old_my_bot, new_my_bot)
        with open(path, 'w') as f:
            f.write(content)
        print(f"Patched backend {path}")
    else:
        print(f"Backend already patched {path}")

# Now patch the frontend JS and HTML
html_path = '/home/ubuntu/trading-bot/dashboard/templates/mybot.html'
with open(html_path, 'r') as f:
    html = f.read()

old_html = """        <div id="apiLinked" style="display:none;">
          <div class="flex flex-wrap gap-6 py-4">
            <div><div class="text-[10.5px] font-mono tracking-widest uppercase text-slate-500">Futures wallet</div><div class="font-mono text-xl font-semibold text-white mt-1" id="balWallet">--</div></div>
            <div><div class="text-[10.5px] font-mono tracking-widest uppercase text-slate-500">Available</div><div class="font-mono text-xl font-semibold text-white mt-1" id="balAvail">--</div></div>"""

new_html = """        <div id="apiLinked" style="display:none;">
          <div class="flex flex-wrap gap-6 py-4">
            <div><div class="text-[10.5px] font-mono tracking-widest uppercase text-slate-500" id="labelWallet">Exchange Balance</div><div class="font-mono text-xl font-semibold text-white mt-1" id="balWallet">--</div></div>
            <div><div class="text-[10.5px] font-mono tracking-widest uppercase text-slate-500" id="labelAvail">Available</div><div class="font-mono text-xl font-semibold text-white mt-1" id="balAvail">--</div></div>
            <div id="paperBalContainer" style="display:none;"><div class="text-[10.5px] font-mono tracking-widest uppercase text-slate-500 text-blue-400">Paper Sim Balance</div><div class="font-mono text-xl font-semibold text-blue-400 mt-1" id="balPaper">--</div></div>"""

if 'paperBalContainer' not in html:
    html = html.replace(old_html, new_html)
    
old_js = """  document.getElementById('balWallet').textContent = (data.balance === null) ? 'Error' : '$' + data.balance.toFixed(2);
  document.getElementById('balAvail').textContent = (data.available === null) ? 'Error' : '$' + data.available.toFixed(2);"""

new_js = """  if (paper) {
    document.getElementById('labelWallet').textContent = 'Real Exchange Balance';
    document.getElementById('labelAvail').textContent = 'Real Available';
    document.getElementById('balWallet').textContent = (data.real_balance === null) ? 'Unavailable' : '$' + data.real_balance.toFixed(2);
    document.getElementById('balAvail').textContent = (data.real_available === null) ? 'Unavailable' : '$' + data.real_available.toFixed(2);
    document.getElementById('paperBalContainer').style.display = '';
    document.getElementById('balPaper').textContent = '$' + data.paper_balance.toFixed(2);
  } else {
    document.getElementById('labelWallet').textContent = 'Exchange Balance';
    document.getElementById('labelAvail').textContent = 'Available';
    document.getElementById('balWallet').textContent = (data.balance === null) ? 'Unavailable' : '$' + data.balance.toFixed(2);
    document.getElementById('balAvail').textContent = (data.available === null) ? 'Unavailable' : '$' + data.available.toFixed(2);
    document.getElementById('paperBalContainer').style.display = 'none';
  }"""

if 'labelWallet' not in html:
    html = html.replace(old_js, new_js)
    with open(html_path, 'w') as f:
        f.write(html)
    print("Patched frontend")
else:
    print("Frontend already patched")
