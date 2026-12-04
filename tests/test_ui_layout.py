"""Layout regressions seen on a phone.

The API-key instructions on My Bot ran off the right edge of the screen:
`.ve-alert` was a flex row, so every piece of a sentence inside it (text,
<b>, <span>, <br>) became its own column.
"""
import pathlib
import re
import shutil
import subprocess
import uuid

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / 'dashboard/templates'


def test_alert_is_a_block_not_a_flex_row():
    css = (ROOT / 'dashboard/static/style-tw.css').read_text(encoding='utf-8')
    rule = re.search(r'\.ve-alert\{([^}]*)\}', css).group(1)
    assert 'display:block' in rule and 'flex' not in rule
    assert '@apply block rounded-card' in (ROOT / 'src/tailwind.css').read_text(encoding='utf-8')


def test_an_alert_with_an_icon_lays_itself_out_as_a_row():
    for f in TEMPLATES.glob('*.html'):
        for m in re.finditer(r'<div class="([^"]*ve-alert[^"]*)">\s*<span class="material-symbols', f.read_text(encoding='utf-8')):
            assert 'flex' in m.group(1).split(), f.name


def test_api_permissions_are_one_per_row(env, client_for):
    uid = env.db.create_user(f'ui{uuid.uuid4().hex[:8]}@test.local', 'password-x1', 'UI')['user_id']
    page = client_for(uid).get('/mybot').get_data(as_text=True)
    box = page[page.index('id="apiSteps"'):]
    box = box[:box.index('</ul>')]
    rows = re.findall(r'<li[^>]*>\s*<span[^>]*>([^<]+)</span><span class="ve-pill (ve-pill-\w+)[^"]*">(ON|OFF)</span>', box)
    assert rows == [('Reading', 've-pill-profit', 'ON'), ('Futures trading', 've-pill-profit', 'ON'),
                    ('Withdrawals', 've-pill-loss', 'OFF')]


def test_error_text_never_ends_in_two_full_stops():
    src = (TEMPLATES / 'mybot.html').read_text(encoding='utf-8')
    line = next(l for l in src.splitlines() if 'Could not refresh your bot status' in l)
    assert "replace(/[.\\s]+$/, '')" in line


def _node_env():
    import os
    return dict(os.environ, NODE_PATH=str(ROOT / 'node_modules'))

def _has_playwright():
    node = shutil.which('node')
    return node and subprocess.run([node, '-e', "require('playwright')"],
                                   capture_output=True, env=_node_env()).returncode == 0


@pytest.mark.skipif(not _has_playwright(), reason='node + playwright not installed')
def test_my_bot_fits_a_phone_screen(env, client_for, tmp_path):
    """Rendered in a real browser at 390 px: nothing runs past the right edge."""
    uid = env.db.create_user(f'ui{uuid.uuid4().hex[:8]}@test.local', 'password-x1', 'UI')['user_id']
    env.db.update_user_settings(uid, paper_mode=True)
    html = client_for(uid).get('/mybot').get_data(as_text=True)
    static = (ROOT / 'dashboard/static').resolve()
    html = re.sub(r'(href|src)="/static/', rf'\1="file://{static}/', html)
    page = tmp_path / 'mybot.html'
    page.write_text(html, encoding='utf-8')
    script = tmp_path / 'check.js'
    script.write_text("""
const { chromium } = require('playwright');
(async () => {
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 390, height: 844 } });
  await p.goto('file://' + process.argv[2]);
  await p.waitForTimeout(400);
  document_ok = await p.evaluate(() => {
    const n = document.getElementById('paperApiNote'); if (n) n.classList.remove('hidden');
    return [...document.querySelectorAll('main *, #panelApi *')]
      .filter(e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.right > window.innerWidth + 1; })
      .map(e => e.tagName + '#' + e.id).slice(0, 5);
  });
  console.log(JSON.stringify(document_ok));
  await b.close();
})();
""")
    r = subprocess.run(['node', str(script), str(page)], capture_output=True, text=True, timeout=90,
                           env=_node_env())
    assert r.returncode == 0, r.stderr[-500:]
    assert r.stdout.strip() == '[]', f'past the right edge at 390 px: {r.stdout}'


@pytest.mark.skipif(not _has_playwright(), reason='node + playwright not installed')
def test_real_money_card_is_off_while_the_strategy_is_paper_only(env, client_for, tmp_path, monkeypatch):
    """Seen on a phone (2026-11-23): on paper with a paper-only strategy, tapping
    Real money showed a red refusal. The card now says up front that this
    strategy is paper only, looks disabled, and a tap explains instead of
    asking the server - which still refuses on its own."""
    import json
    import os
    import socket
    import threading
    from functools import partial
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
    uid = env.db.create_user(f'ui{uuid.uuid4().hex[:8]}@test.local', 'password-x1', 'UI')['user_id']
    # Real money for Supply & Demand switched off, as an operator does it (V2,
    # the paper-only strategy this used, was retired on 2026-11-26)
    monkeypatch.setattr(env.mod, 'LIVE_ENABLED_STRATEGIES', env.mod.LIVE_ENABLED_STRATEGIES - {'supply_demand'})
    env.db.update_user_settings(uid, paper_mode=True, strategy_mode='supply_demand', bot_enabled=False)
    c = client_for(uid)
    (tmp_path / 'mybot.html').write_text(c.get('/mybot').get_data(as_text=True), encoding='utf-8')
    (tmp_path / 'api.json').write_text(c.get('/api/my_bot').get_data(as_text=True), encoding='utf-8')
    os.symlink(ROOT / 'dashboard/static', tmp_path / 'static')
    srv = ThreadingHTTPServer(('127.0.0.1', 0), partial(SimpleHTTPRequestHandler, directory=str(tmp_path)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    script = tmp_path / 'check.js'
    script.write_text("""
const { chromium } = require('playwright');
const fs = require('fs');
(async () => {
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 390, height: 844 } });
  const api = fs.readFileSync(process.argv[3], 'utf8');
  let setModeCalls = 0;
  await p.route('**/api/**', r => {
    const u = r.request().url();
    if (u.endsWith('/api/my_bot')) return r.fulfill({ contentType: 'application/json', body: api });
    if (u.endsWith('/api/set_mode')) setModeCalls++;
    return r.fulfill({ contentType: 'application/json', body: '{}' });
  });
  await p.goto(process.argv[2]);
  await p.waitForFunction(() => document.getElementById('realOffNote').textContent.length > 0, null, { timeout: 15000 });
  const before = await p.evaluate(() => {
    const rc = document.getElementById('modeReal'), n = document.getElementById('realOffNote');
    return { disabled: rc.getAttribute('aria-disabled'), dim: rc.className.includes('opacity-60'),
             note: n.textContent, shown: !n.className.includes('hidden') };
  });
  // aria-disabled: Playwright waits for 'enabled'; a finger does not
  await p.click('#modeReal', { force: true });
  const after = await p.evaluate(() => {
    const m = document.getElementById('modeMsg');
    return { msg: m.textContent, warn: m.className.includes('ve-alert-warn') };
  });
  console.log(JSON.stringify({ before, after, setModeCalls }));
  await b.close();
})();
""")
    try:
        r = subprocess.run(['node', str(script), f'http://127.0.0.1:{port}/mybot.html', str(tmp_path / 'api.json')],
                           capture_output=True, text=True, timeout=90, env=_node_env())
    finally:
        srv.shutdown()
    assert r.returncode == 0, r.stderr[-800:]
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert out['before'] == {'disabled': 'true', 'dim': True, 'shown': True,
                             'note': 'Supply & Demand zones runs on paper only for now - real money for it '
                                     'opens once its paper results have proven it.'}
    assert out['after']['warn'] and 'you stay on paper' in out['after']['msg']
    assert out['setModeCalls'] == 0
