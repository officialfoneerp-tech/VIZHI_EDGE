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


def _has_playwright():
    node = shutil.which('node')
    return node and subprocess.run([node, '-e', "require('playwright')"], capture_output=True).returncode == 0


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
    r = subprocess.run(['node', str(script), str(page)], capture_output=True, text=True, timeout=90)
    assert r.returncode == 0, r.stderr[-500:]
    assert r.stdout.strip() == '[]', f'past the right edge at 390 px: {r.stdout}'
