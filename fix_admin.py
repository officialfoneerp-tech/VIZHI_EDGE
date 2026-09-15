import re

with open('./dashboard/templates/admin.html', 'r', encoding='utf-8') as f:
    text = f.read()

# Fix encoding
text = text.replace('Â·', '·')
text = text.replace('â€”', '—')
text = text.replace('ðŸŽ ', '🎁 ')
text = text.replace('ðŸ”‘', '🔑')

# Replace Bot column
bot_replacement = '''<td data-label="Bot">
                {% if u.status != 'active' %}<span class="pill off">suspended</span>
                {% elif not u.bot_enabled %}<span class="pill neutral">off</span>
                {% elif u.paper_mode %}<span class="pill" style="background:#555;color:#fff;border:none;">paper</span>
                {% else %}<span class="pill on">live</span>{% endif %}
              </td>'''
text = re.sub(r'<td data-label="Bot">.*?</td>', bot_replacement, text, flags=re.DOTALL)

# Replace Trades column
trades_replacement = '''<td data-label="Trades" class="mono" style="line-height:1.4;">
                <div title="Live">L: {{ u.trades_live }}</div>
                <div title="Paper" style="color:var(--text-faint);font-size:0.9em;">P: {{ u.trades_paper }}</div>
              </td>'''
text = re.sub(r'<td data-label="Trades" class="mono">.*?</td>', trades_replacement, text, flags=re.DOTALL)

# Replace PnL column
pnl_replacement = '''<td data-label="P&amp;L" class="mono" style="line-height:1.4;">
                <div class="{{ 'pos' if u.pnl_live > 0 else ('neg' if u.pnl_live < 0 else '') }}" title="Live">${{ u.pnl_live }}</div>
                <div class="{{ 'pos' if u.pnl_paper > 0 else ('neg' if u.pnl_paper < 0 else '') }}" style="font-size:0.9em;opacity:0.8;" title="Paper">${{ u.pnl_paper }}</div>
              </td>'''
text = re.sub(r'<td data-label="P&amp;L" class="mono.*?</td>', pnl_replacement, text, flags=re.DOTALL)


with open('./dashboard/templates/admin.html', 'w', encoding='utf-8') as f:
    f.write(text)

