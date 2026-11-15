"""V2 Phase 1: the global shell renders on every page, carries no fake
values, and shows admin navigation only to admins."""
import re

import pytest

PAGES = ['/', '/mybot', '/reports', '/settings', '/billing']
ADMIN_PAGES = ['/admin', '/lab', '/monitor', '/admin/terminal', '/welcome']

# Values that used to be hard-coded into the shell with nothing behind them.
FAKE = ['24ms', 'Institutional Grade', 'v2.4.0', 'logo-icon.png', 'Running smoothly']


@pytest.mark.parametrize('path', PAGES)
def test_pages_render_with_shell(env, client_for, path):
    resp = client_for(env.alice_id).get(path)
    assert resp.status_code == 200, path
    html = resp.get_data(as_text=True)
    assert 'data-status-cluster' in html          # desktop header status
    assert 'data-status-headline' in html         # mobile headline pill
    assert 'id="veBanner"' in html                # safety banner slot
    assert 'js/ve-core.js' in html
    assert 'Bot &amp; Safety' in html             # nav from NAV_SECTIONS
    for fake in FAKE:
        assert fake not in html, (path, fake)


@pytest.mark.parametrize('path', ADMIN_PAGES)
def test_every_other_template_still_renders(env, client_for, path):
    assert client_for(env.admin_id).get(path).status_code == 200, path


def test_admin_nav_hidden_from_users(env, client_for):
    html = client_for(env.alice_id).get('/reports').get_data(as_text=True)
    assert 'System Monitor' not in html
    assert 'href="/admin"' not in html


def test_admin_nav_shown_to_admins(env, client_for):
    html = client_for(env.admin_id).get('/reports').get_data(as_text=True)
    assert 'System Monitor' in html
    assert 'href="/admin"' in html


def test_active_nav_item_and_title(env, client_for):
    html = client_for(env.alice_id).get('/reports').get_data(as_text=True)
    active = re.findall(r'href="(/[a-z]*)"[^>]*class="[^"]*is-active', html)
    assert '/reports' in active
    assert '>Reports</h1>' in html


def test_single_version_string(env, client_for):
    html = client_for(env.alice_id).get('/reports').get_data(as_text=True)
    assert f'v{env.mod.APP_VERSION}' in html
    assert 'VIZHI EDGE v3<' not in html


def test_paper_stake_comes_from_config(env, client_for):
    html = client_for(env.alice_id).get('/mybot').get_data(as_text=True)
    assert 'Practice with $250' in html
    assert 'Practice with $100' not in html


def test_status_endpoint_shape(env, client_for):
    data = client_for(env.alice_id).get('/api/status').get_json()
    for key in ('status', 'platform_status', 'paper_mode', 'dry_run',
                'health_status', 'safe_mode_reason', 'daily_pnl', 'last_cycle',
                'max_open_trades', 'daily_loss_limit_percent'):
        assert key in data, key


def test_admin_terminal_shows_real_platform_state(env, client_for):
    env.db.set_bot_state('paused')
    try:
        html = client_for(env.admin_id).get('/admin/terminal').get_data(as_text=True)
        assert 'Platform trading: paused' in html
    finally:
        env.db.set_bot_state('running')
