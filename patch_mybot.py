#!/usr/bin/env python3
"""Patch mybot.html to show the Exchange Connect panel in paper mode."""
import glob, os

path = '/home/ubuntu/trading-bot/dashboard/templates/mybot.html'

# Restore from the latest backup first (undo broken sed)
baks = sorted(glob.glob(path + '.bak.*'))
if baks:
    os.system(f'cp {baks[-1]} {path}')
    print(f'Restored from {baks[-1]}')

with open(path, 'r') as f:
    content = f.read()

# 1. Replace the JS line that hides panelApi when paper=true
old_js = "document.getElementById('panelApi').style.display = paper ? 'none' : '';"
new_js = """document.getElementById('panelApi').style.display = '';  // Always show — keys can be saved while still on paper
  var paperNote = document.getElementById('paperApiNote'); if (paperNote) paperNote.style.display = paper ? '' : 'none';"""

if old_js in content:
    content = content.replace(old_js, new_js)
    print('JS line replaced.')
else:
    print('WARNING: JS line not found!')

# 2. Insert the paper-mode informational note div after the apiMsg div
marker = '<div id="apiMsg" class="hidden rounded-lg text-[13px] p-3 mb-3 leading-relaxed"></div>'
note_div = '''<div id="apiMsg" class="hidden rounded-lg text-[13px] p-3 mb-3 leading-relaxed"></div>

        <div id="paperApiNote" class="hidden bg-blue-500/10 border border-blue-500/25 rounded-xl p-3 mb-4 text-[12.5px] text-blue-300 leading-relaxed">You are currently on <b class="text-white">paper mode</b>. Connecting your API key now will only save and verify your credentials &mdash; it will <b class="text-white">not</b> enable live trading until you switch to real money above.</div>'''

if marker in content and 'paperApiNote' not in content:
    content = content.replace(marker, note_div)
    print('Paper note div inserted.')
elif 'paperApiNote' in content:
    print('Paper note already present.')
else:
    print('WARNING: apiMsg marker not found!')

with open(path, 'w') as f:
    f.write(content)

print('Patch complete.')
