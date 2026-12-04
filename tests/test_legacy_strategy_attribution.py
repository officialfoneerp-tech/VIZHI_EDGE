"""Legacy V2 names route to V1 without rewriting old trade attribution."""
import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _assign(name):
    tree = ast.parse((ROOT / 'main.py').read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) \
                and node.targets[0].id == name:
            return ast.literal_eval(node.value)
    raise AssertionError(f'{name} not found')


def test_saved_v2_is_routed_to_v1():
    assert _assign('STRATEGY_ALIASES').get('supply_demand_v2') == 'supply_demand'
    assert _assign('DEFAULT_STRATEGY') == 'supply_demand'


def test_supply_demand_v2_is_not_a_live_engine():
    # The alias is the only path back to V2 names. The literal lines must not
    # name the retired V2 engine in the live gates.
    src = (ROOT / 'main.py').read_text()
    gates = [ln.split('=', 1)[1] for ln in src.splitlines()
             if ln.startswith('LIVE_OPT_IN_STRATEGIES') or
             ln.startswith('LIVE_ENABLED_STRATEGIES')]
    assert gates and all('supply_demand_v2' not in g for g in gates)


def test_historical_attribution_is_part_of_the_query_contract():
    src = (ROOT / 'database/db_handler.py').read_text()
    assert 'COALESCE(strategy' in src
    assert 'strategy_trades' in src
