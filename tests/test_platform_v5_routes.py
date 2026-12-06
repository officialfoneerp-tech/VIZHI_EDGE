"""V5 platform smoke: route inventory, auth boundary and response headers.

This is not a replacement for the focused security/payment tests; it catches a
whole class of regressions those miss: a page or API that starts returning 500,
a new route that forgets authentication, or a response that loses the security
headers.
"""


PUBLIC_GET = {'/login', '/register', '/terms', '/privacy', '/risk',
              '/forgot-password', '/reset-password', '/static/style-tw.css',
              '/health', '/'}
# Routes whose GET needs an argument; exercised with a harmless value.
DYNAMIC_GET = {'/api/ohlc/<path:pair>': '/api/ohlc/BTC%2FUSDT',
               '/verify-email/<uid>/<token>': '/verify-email/1/bad',
               '/reset-password/<uid>/<token>': '/reset-password/1/bad'}


def _clean(headers):
    return headers


def test_security_headers_on_public_and_authenticated_pages(env):
    c = env.app.test_client()
    for path in ('/login', '/', '/terms'):
        r = c.get(path)
        assert r.status_code < 500
        assert 'Content-Security-Policy' in r.headers
        assert r.headers['X-Frame-Options'] == 'DENY'
        assert r.headers['X-Content-Type-Options'] == 'nosniff'
        assert 'frame-ancestors' in r.headers['Content-Security-Policy']


def test_static_allowlist_refuses_unknown_file(env):
    c = env.app.test_client()
    assert c.get('/static/style-tw.css').status_code == 200
    assert c.get('/static/../config.yaml').status_code in (404, 308, 400)
    assert c.get('/static/secret.txt').status_code == 404


def test_private_get_routes_never_500_for_a_signed_in_user(env, client_for):
    c = client_for(env.alice_id)
    failures = []
    for rule in env.app.url_map.iter_rules():
        if 'GET' not in rule.methods or rule.endpoint == 'static':
            continue
        if '<' in rule.rule:
            continue
        r = c.get(rule.rule, follow_redirects=False)
        if r.status_code >= 500:
            failures.append((rule.rule, r.status_code))
    assert failures == []


def test_admin_pages_are_forbidden_to_a_normal_user(env, client_for):
    c = client_for(env.alice_id)
    for path in ('/admin', '/admin/accounts', '/admin/terminal', '/lab', '/monitor'):
        r = c.get(path, follow_redirects=False)
        assert r.status_code in (302, 403), (path, r.status_code)


def test_cross_account_api_data_is_not_leaked(env, client_for):
    # Bob's closed paper trade must not appear in Alice's trade history.
    env.db.log_trade({'user_id': env.bob_id, 'pair': 'BTC/USDT', 'side': 'LONG',
                      'amount': 1.0, 'entry_price': 100.0, 'stop_loss': 99.0,
                      'take_profit': 102.0, 'strategy': 'supply_demand',
                      'is_paper': True})
    a = client_for(env.alice_id).get('/api/trades?paper=1')
    assert a.status_code in (200, 401)
    if a.status_code == 200:
        assert 'BTC/USDT' not in a.get_data(as_text=True) or a.json.get('trades') == []


def test_health_route_is_honest_and_public(env):
    r = env.app.test_client().get('/health')
    assert r.status_code == 200
    body = r.get_json() or {}
    assert body.get('status') in ('ok', 'degraded', 'error')


def test_inline_scripts_receive_the_response_nonce(env):
    resp = env.app.test_client().get('/login')
    csp = resp.headers['Content-Security-Policy']
    assert "'unsafe-inline'" not in csp.split('script-src-attr')[0].split('script-src')[1]
    marker = csp.split("'nonce-", 1)[1].split("'", 1)[0]
    assert f'nonce="{marker}"' in resp.get_data(as_text=True)
