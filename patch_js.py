#!/usr/bin/env python3

html_path = '/home/ubuntu/trading-bot/dashboard/templates/mybot.html'
with open(html_path, 'r') as f:
    html = f.read()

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

if "data.real_balance ===" not in html:
    html = html.replace(old_js, new_js)
    with open(html_path, 'w') as f:
        f.write(html)
    print("Patched JS in frontend")
else:
    print("JS already patched in frontend")
