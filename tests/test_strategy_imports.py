"""Import-chain guard for every strategy module (added 2026-10-28).

The engine registers these at startup; a broken import anywhere in the chain
would crash the trading engine on its next restart. Adaptive also inherits
from SupplyDemandPro (core/supply_demand_pro.py stays even though the PRO
strategy is no longer selectable - it is the base class).

Run: venv/bin/python -m pytest tests/test_strategy_imports.py -q
"""
import importlib


def test_strategy_modules_import():
    for mod in ('core.supply_demand', 'core.supply_demand_v2',
                'core.supply_demand_pro', 'core.adaptive_strategy',
                'core.supply_demand_unified',
                'core.strategy_access', 'core.pair_manager', 'core.gold_oil'):
        importlib.import_module(mod)


def test_unified_reuses_the_v2_zone_engine():
    from core.supply_demand_unified import SupplyDemandUnified
    from core.supply_demand_v2 import SupplyDemandV2
    assert issubclass(SupplyDemandUnified, SupplyDemandV2)


def test_adaptive_still_subclasses_pro_base():
    from core.adaptive_strategy import AdaptiveStrategy
    from core.supply_demand_pro import SupplyDemandPro
    assert issubclass(AdaptiveStrategy, SupplyDemandPro)


def test_engine_registrations_match_selected_strategies():
    """main.py may only register the strategies that exist: v2 + adaptive
    (V1 class kept for the shared run_live machinery and its history; the
    PRO strategy is no longer selectable)."""
    import types
    from pathlib import Path
    src = (Path(__file__).resolve().parent.parent / 'main.py').read_text(encoding='utf-8')
    assert "engines = {'supply_demand': sd, 'supply_demand_v2': sd_v2, ADAPTIVE: adaptive," in src
    assert "'gold_oil': gold_oil" in src
    assert 'supply_demand_pro' not in src, 'PRO must stay out of the engine'
