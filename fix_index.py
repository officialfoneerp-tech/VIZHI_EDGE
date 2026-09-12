import re

with open('./dashboard/templates/index_vps.html', 'r', encoding='utf-8') as f:
    text = f.read()

replacement = '''      var winning = (t.pnl || 0) >= 0;
      var stopStr = (t.stop_pnl !== undefined && t.stop_pnl !== null) ? '<span class=\"neg\" style=\"font-weight:600\">-$' + Math.abs(t.stop_pnl).toFixed(2) + '</span>' : '<span>stop</span>';
      var tgtStr = (t.target_pnl !== undefined && t.target_pnl !== null) ? '<span class=\"pos\" style=\"font-weight:600\">+$' + Math.abs(t.target_pnl).toFixed(2) + '</span>' : '<span>target</span>';
      return '<div class=\"pbar\" title=\"stop ' + stop.toPrecision(6) +
             ' · entry ' + entry.toPrecision(6) +
             ' · target ' + tgt.toPrecision(6) + '\">' +
               '<div class=\"pbar-loss\" style=\"width:' + (ent * 100) + '%\"></div>' +
               '<div class=\"pbar-gain\" style=\"left:' + (ent * 100) +
                 '%;right:0\"></div>' +
               '<div class=\"pbar-entry\" style=\"left:' + (ent * 100) + '%\"></div>' +
               '<div class=\"pbar-now ' + (winning ? 'pos' : 'neg') +
                 '\" style=\"left:calc(' + (pos * 100) + '% - 1px)\"></div>' +
             '</div>' +
             '<div class=\"pbar-ends\" style=\"display:flex;justify-content:space-between;width:100%;\">' + stopStr + tgtStr + '</div>';'''

text = re.sub(r'      var winning = \(t\.pnl \|\| 0\) >= 0;.*?<div class="pbar-ends"><span>stop</span><span>target</span></div>\';', replacement, text, flags=re.DOTALL)

with open('./dashboard/templates/index_vps.html', 'w', encoding='utf-8') as f:
    f.write(text)

