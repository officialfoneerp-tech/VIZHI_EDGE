#!/usr/bin/env python3
"""Insert the paperApiNote div into mybot.html if missing."""
path = '/home/ubuntu/trading-bot/dashboard/templates/mybot.html'

with open(path, 'r') as f:
    content = f.read()

if 'paperApiNote' in content and 'id="paperApiNote"' in content:
    print('HTML div already present.')
else:
    # JS reference exists but HTML div doesn't - insert it
    marker = '<div id="apiMsg" class="hidden rounded-lg text-[13px] p-3 mb-3 leading-relaxed"></div>'
    replacement = marker + '\n\n        <div id="paperApiNote" class="hidden bg-blue-500/10 border border-blue-500/25 rounded-xl p-3 mb-4 text-[12.5px] text-blue-300 leading-relaxed">You are currently on <b class="text-white">paper mode</b>. Connecting your API key now will only save and verify your credentials &mdash; it will <b class="text-white">not</b> enable live trading until you switch to real money above.</div>'
    
    if marker in content:
        content = content.replace(marker, replacement, 1)
        with open(path, 'w') as f:
            f.write(content)
        print('HTML div inserted successfully.')
    else:
        print('ERROR: marker not found')
