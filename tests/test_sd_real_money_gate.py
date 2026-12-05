"""Supply & Demand V1 and V2: real money off by default (2026-11-21); the
owner switched V1 back on for a live test on 2026-11-23, V2 stays off.

A 159-day replay of this engine on 78 Gate.io pairs, at a 3-slot account's
limits, lost with every entry rule a live order can get. Until a strategy's
paper record says otherwise, neither opens real-money positions: the
dashboard refuses the switch and the engine skips the entries (positions
already held are still managed). Paper is unaffected.
"""
import ast
import pathlib
import uuid

from core.supply_demand import SupplyDemand
from core.supply_demand_v2 import SupplyDemandV2

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _sets(path):
    out = {}
    for node in ast.parse(path.read_text(encoding='utf-8')).body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) \
                and node.targets[0].id in ('LIVE_OPT_IN_STRATEGIES', 'LIVE_ENABLED_STRATEGIES'):
            out[node.targets[0].id] = set(ast.literal_eval(node.value.args[0]))
    return out


def test_engine_and_dashboard_hold_the_same_gate():
    engine, dash = _sets(ROOT / 'main.py'), _sets(ROOT / 'dashboard/app.py')
    assert engine == dash
    # One S&D strategy since 2026-11-26; V2 is retired (read as supply_demand)
    # and must not be in either gate set.
    assert {'supply_demand'} <= engine['LIVE_OPT_IN_STRATEGIES']
    assert 'supply_demand' in engine['LIVE_ENABLED_STRATEGIES']       # the owner's 2026-11-23 switch
    assert 'supply_demand_v2' not in engine['LIVE_OPT_IN_STRATEGIES']
    assert 'supply_demand_v2' not in engine['LIVE_ENABLED_STRATEGIES']
    assert 'adaptive' in engine['LIVE_ENABLED_STRATEGIES']          # the owner's 2026-10-17 switch stays
    # Gold & Oil (2026-11-26): offered, but real money is off until switched on.
    assert 'gold_oil' in engine['LIVE_OPT_IN_STRATEGIES']
    assert 'gold_oil' not in engine['LIVE_ENABLED_STRATEGIES']


def test_the_engine_skips_real_entries_of_a_switched_off_strategy():
    src = (ROOT / 'main.py').read_text(encoding='utf-8')
    # The gate is unchanged; 2026-12-05 it also records WHY it held
    # (gate_reason, read by tools/no_trade_diagnostics.py).
    assert ("if (run_can_enter and live_mode and s_name in LIVE_OPT_IN_STRATEGIES\n"
            "                                    and s_name not in LIVE_ENABLED_STRATEGIES):\n"
            "                                run_can_enter, gate_reason = False, 'live_opt_in'"
            ) in src


def _paper_user(env, strategy):
    uid = env.db.create_user(f'g{uuid.uuid4().hex[:8]}@test.local', 'password-x1', 'G')['user_id']
    env.db.update_user_settings(uid, paper_mode=True, strategy_mode=strategy, bot_enabled=False)
    return uid


def test_a_saved_v2_account_is_read_as_supply_demand(env, client_for):
    """V2 is retired: a saved 'supply_demand_v2' runs V1, so switching it to
    real money reaches the ordinary checks rather than a V2 paper-only stop."""
    uid = _paper_user(env, 'supply_demand_v2')
    r = client_for(uid).post('/api/set_mode', json={'mode': 'real'})
    assert (r.get_json() or {}).get('code') != 'strategy_paper_only'
    assert 'API key' in r.get_json()['error']
    assert env.db.get_user_settings(uid)['paper_mode']


def test_v1_reaches_the_usual_real_money_checks(env, client_for):
    uid = _paper_user(env, 'supply_demand')
    r = client_for(uid).post('/api/set_mode', json={'mode': 'real'})
    assert (r.get_json() or {}).get('code') != 'strategy_paper_only'
    assert 'API key' in r.get_json()['error']                         # no key on this account


def test_paper_is_unaffected(env, client_for):
    uid = _paper_user(env, 'supply_demand')
    r = client_for(uid).post('/api/my_bot', json={'action': 'start'})
    assert r.status_code == 200 and env.db.get_user_settings(uid)['bot_enabled']


def test_switching_back_on_is_one_set(env, client_for, sd_live_switched_on):
    uid = _paper_user(env, 'supply_demand_v2')
    r = client_for(uid).post('/api/set_mode', json={'mode': 'real'})
    assert (r.get_json() or {}).get('code') != 'strategy_paper_only'


def test_both_strategies_fill_or_cancel_by_default():
    assert SupplyDemand({}).entry_fill_or_cancel is True
    assert SupplyDemandV2({}).entry_fill_or_cancel is True
    assert SupplyDemandV2({'supply_demand_v2': {'entry_fill_or_cancel': False}}).entry_fill_or_cancel is False
