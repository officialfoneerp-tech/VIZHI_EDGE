"""Lifecycle registry: persistence, legal transitions, fail-closed live gate."""
import json
import uuid

from core import strategy_lifecycle as L


def _admin(env):
    return {'id': env.admin_id, 'role': 'admin', 'email': 'admin@test.local'}


def test_defaults_block_live_for_unapproved_strategies(env):
    L.save(env.db, L.defaults())
    reg, err = L.load(env.db)
    assert err is None
    assert reg['supply_demand']['state'] == L.REJECTED
    assert reg['supply_demand_v2']['state'] == L.REJECTED
    assert reg['adaptive']['state'] == L.PAPER_TEST
    assert L.live_entries_allowed(reg, 'supply_demand') is False
    assert L.live_entries_allowed(reg, 'supply_demand_v2') is False
    assert L.live_entries_allowed(reg, 'adaptive') is False
    assert L.live_entries_allowed(reg, 'does_not_exist') is False


def test_transitions_require_admin_reason_and_confirmation(env):
    reg = L.defaults()
    L.save(env.db, reg)
    ok, _, msg = L.transition(env.db, 'adaptive', L.APPROVED_FOR_LIVE,
                              {'id': 1, 'role': 'user'}, 'looks good', confirm='adaptive')
    assert not ok and 'admin' in msg
    ok, _, msg = L.transition(env.db, 'adaptive', L.APPROVED_FOR_LIVE,
                              _admin(env), '', confirm='adaptive')
    assert not ok and 'reason' in msg
    ok, _, msg = L.transition(env.db, 'adaptive', L.APPROVED_FOR_LIVE,
                              _admin(env), 'forward record', confirm='wrong')
    assert not ok and 'confirm' in msg


def test_promotion_requires_admin_valid_reason_and_confirm(env):
    L.save(env.db, L.defaults())
    ok, reg, msg = L.transition(env.db, 'adaptive', L.REVIEW_REQUIRED,
                                _admin(env), 'forward record review')
    assert ok, msg
    ok, reg, msg = L.transition(env.db, 'adaptive', L.APPROVED_FOR_LIVE,
                                _admin(env), 'approved after review',
                                evidence='forward-2027-01', confirm='adaptive')
    assert ok, msg
    assert reg['adaptive']['state'] == L.APPROVED_FOR_LIVE
    assert reg['adaptive']['history'][-1]['from'] == L.REVIEW_REQUIRED
    assert L.live_entries_allowed(reg, 'adaptive') is True
    # persisted across a fresh read
    again, err = L.load(env.db)
    assert err is None and again['adaptive']['state'] == L.APPROVED_FOR_LIVE


def test_illegal_transition_is_refused(env):
    L.save(env.db, L.defaults())
    ok, _, msg = L.transition(env.db, 'supply_demand', L.APPROVED_FOR_LIVE,
                              _admin(env), 'bad', confirm='supply_demand')
    assert not ok and 'illegal' in msg


def test_invalid_json_falls_back_to_conservative_defaults(env):
    env.db.set_meta(L.KEY, '{not json')
    reg, err = L.load(env.db)
    assert err and err.startswith('invalid')
    assert reg['supply_demand']['state'] == L.REJECTED
    assert L.live_entries_allowed(reg, 'adaptive') is False


def test_unknown_strategy_defaults_to_paper_test(env):
    L.save(env.db, L.defaults())
    ok, reg, msg = L.transition(env.db, 'new_candidate', L.VALIDATION,
                                _admin(env), 'research start')
    assert not ok and 'illegal' in msg
    assert L.state_of(reg, 'new_candidate') == L.PAPER_TEST


def test_engine_reads_lifecycle_before_real_entries():
    import pathlib
    src = (pathlib.Path(__file__).resolve().parents[1] / 'main.py').read_text()
    assert 'load_lifecycle(db)' in src
    assert 'live_entries_allowed(registry, s_name)' in src
    assert 'existing positions still managed' in src


def test_lifecycle_api_admin_only_and_transition(client_for, env):
    L.save(env.db, L.defaults())
    assert client_for(env.alice_id).get('/api/strategy_lifecycle').status_code == 403
    r = client_for(env.admin_id).get('/api/strategy_lifecycle')
    assert r.status_code == 200 and r.get_json()['ok'] is True
    r = client_for(env.alice_id).post('/api/strategy_lifecycle', json={
        'strategy': 'adaptive', 'state': L.REVIEW_REQUIRED, 'reason': 'x'})
    assert r.status_code == 403
    r = client_for(env.admin_id).post('/api/strategy_lifecycle', json={
        'strategy': 'adaptive', 'state': L.REVIEW_REQUIRED,
        'reason': 'forward record review'})
    assert r.status_code == 200 and r.get_json()['ok'] is True
    r = client_for(env.admin_id).post('/api/strategy_lifecycle', json={
        'strategy': 'adaptive', 'state': L.APPROVED_FOR_LIVE,
        'reason': 'approved', 'confirm': 'wrong'})
    assert r.status_code == 400 and 'confirm' in r.get_json()['message']
