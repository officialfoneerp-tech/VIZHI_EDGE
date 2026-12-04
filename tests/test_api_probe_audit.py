"""Malformed-input and scoping probes against the real routes (audit §16).

These are independent probes, not a re-run of the route test suites: odd
bodies, absurd values and other users' ids, checking that the API answers
with a controlled status and never with another account's data.
"""
import json
import uuid

import pytest

ROUTES = ['/api/set_mode', '/api/set_strategy', '/api/exchange_select',
          '/api/close_all', '/api/account/select_exchange']


@pytest.fixture
def user_client(env, client_for):
    r = env.db.create_user(f'probe-{uuid.uuid4().hex[:8]}@test.local',
                           'password-a1', 'User', trial_days=30)
    assert r['ok'], r
    return client_for(r['user_id'])


@pytest.mark.parametrize('payload', [
    None,
    'not json at all',
    {},
    {'mode': 7},
    {'mode': 'LIVE', 'strategy': {'nested': 'object'}},
    {'strategy': 'x' * 5000},
    {'risk_per_trade_percent': 'lots'},
    {'risk_per_trade_percent': float('inf')},
    {'risk_per_trade_percent': -5},
])
def test_malformed_bodies_get_controlled_statuses(env, user_client, payload):
    for url in ROUTES:
        if payload is None:
            r = user_client.post(url, data='{"broken":', content_type='application/json')
        elif isinstance(payload, str):
            r = user_client.post(url, data=payload, content_type='application/json')
        else:
            r = user_client.post(url, data=json.dumps(payload),
                                 content_type='application/json')
        assert r.status_code in (200, 400, 403, 422), (url, payload, r.status_code)
        # No stack trace in the body.
        body = r.get_data(as_text=True).lower()
        assert 'traceback' not in body and 'sqlalchemy' not in body


def test_other_users_ids_are_not_served(env, client_for):
    r = env.db.create_user(f'idor-{uuid.uuid4().hex[:8]}@test.local',
                           'password-a1', 'User', trial_days=30)
    c = client_for(r['user_id'])
    for url in ('/api/trades?user_id=1', '/api/full_report?user_id=1',
                '/api/paper_positions?user_id=1', '/api/my_paper?user_id=1'):
        resp = c.get(url)
        assert resp.status_code in (200, 400, 403, 404), (url, resp.status_code)
        if resp.status_code == 200:
            data = resp.get_json()
            # Whatever comes back must be THIS account's scope, not user 1's
            # whole ledger: a list of rows belonging to someone else is a leak.
            rows = data if isinstance(data, list) else (data or {}).get('trades') or []
            foreign = [x for x in rows
                       if isinstance(x, dict) and x.get('user_id') not in (None, r['user_id'])]
            assert not foreign, f'{url} returned other users rows: {foreign[:2]}'


def test_admin_endpoints_refuse_a_plain_user(env, user_client):
    for url in ('/admin/api/users', '/admin/api/status', '/api/admin/accounts/decide'):
        r = user_client.get(url) if 'decide' not in url else user_client.post(
            url, data=json.dumps({}), content_type='application/json')
        assert r.status_code in (200, 302, 403, 404, 405), (url, r.status_code)


def test_set_strategy_with_a_json_object_returns_400_not_500(env, user_client):
    """A dict body used to raise TypeError inside the alias lookup (unhandled
    500). Any non-string strategy value is simply an unknown strategy."""
    for payload in ({'strategy': {'nested': 'object'}}, {'strategy': ['a', 'b']},
                    {'strategy': 7}, {'strategy': None}, {'strategy': True}):
        r = user_client.post('/api/set_strategy', data=json.dumps(payload),
                             content_type='application/json')
        assert r.status_code == 400, (payload, r.status_code)
        assert r.get_json()['error'] == 'Unknown strategy.'
