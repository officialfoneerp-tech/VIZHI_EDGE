"""Supply & Demand Unified — one candidate from the V1/V2 evidence.

This is deliberately a *candidate*, not a live strategy. It reuses the V2
structure/zone book and V1-style execution choices, but adds one fundamental
confirmation the losing versions lack: an entry is taken only after a
confirmed break of market structure, with the same-side HTF trend, and a
structure-based target. It never opens real money until the owner promotes it
with artifact-backed evidence.

The implementation is intentionally thin: the zone, scoring and execution
interfaces are the ones already tested for V2. Duplicating them would create a
third divergent implementation of the same strategy, which is exactly what the
consolidation is meant to remove.
"""
from __future__ import annotations

from core.supply_demand_v2 import SupplyDemandV2

STRATEGY_NAME = 'supply_demand_unified'
CONFIG_KEY = STRATEGY_NAME


class SupplyDemandUnified(SupplyDemandV2):
    """V2 zone book + V1 near-edge entry + BOS confirmation + structure TP."""

    def __init__(self, config):
        merged = dict(config or {})
        c = dict((merged.get(CONFIG_KEY) or {}))
        # Shared zone/risk sections; V2 falls back to supply_demand when a
        # value is missing, so there is one source of truth for shared inputs.
        c.setdefault('swing_len', 15)
        c.setdefault('min_zone_distance', 44)
        c.setdefault('zone_height_atr', 1.0)
        c.setdefault('zone_ttl_bars', 200)
        c.setdefault('max_zones', 40)
        c.setdefault('trend_ema', 50)
        c.setdefault('min_zone_score', 65)
        c.setdefault('min_trade_score', 70)
        c.setdefault('require_bos', True)
        c.setdefault('entry_mode', 'near')
        c.setdefault('use_structure_tp', True)
        c.setdefault('tp_atr_mult', 2.5)
        c.setdefault('stop_buffer_atr', 0.5)
        c.setdefault('max_fills_per_zone', 1)
        c.setdefault('entry_fill_or_cancel', True)
        merged[CONFIG_KEY] = c
        # V2 reads `supply_demand_v2`; point it at the unified block without
        # mutating the caller's configuration.
        merged['supply_demand_v2'] = {**(merged.get('supply_demand_v2') or {}),
                                      **c}
        super().__init__(merged)
