#!/bin/bash
# Fix: Show the Exchange Connect panel regardless of paper_mode.
# The old line hid it completely when paper=true, creating a chicken-and-egg
# problem: you could not verify your keys without first enabling real mode.
# Now the panel is always visible. A note tells paper users that connecting
# only saves + verifies keys — it does NOT enable live trading.

cd /home/ubuntu/trading-bot

# Backup first
cp dashboard/templates/mybot.html dashboard/templates/mybot.html.bak.$(date +%s)

# 1. Replace the line that hides panelApi when paper=true
#    Old:  document.getElementById('panelApi').style.display = paper ? 'none' : '';
#    New:  document.getElementById('panelApi').style.display = '';
sed -i "s|document.getElementById('panelApi').style.display = paper ? 'none' : '';|document.getElementById('panelApi').style.display = '';  // Always show — keys can be saved while still on paper|" dashboard/templates/mybot.html

echo "DONE"
