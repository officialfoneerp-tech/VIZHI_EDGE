#!/bin/bash
cd /home/ubuntu/trading-bot

# Add the paper-mode informational note after apiMsg div (line 76)
sed -i '76 a\        <div id="paperApiNote" class="hidden bg-blue-500\/10 border border-blue-500\/25 rounded-xl p-3 mb-4 text-[12.5px] text-blue-300 leading-relaxed">You are currently on <b class="text-white">paper mode<\/b>. Connecting your API key now will only save and verify your credentials. It will <b class="text-white">not<\/b> enable live trading until you switch to real money above.<\/div>' dashboard/templates/mybot.html

echo "DONE"
