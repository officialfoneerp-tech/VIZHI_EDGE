from core.supply_demand import _serialize_metadata

sig = {
    'rvol': 2.54,
    'volume_24h': 150000.0,
    'volume_rank': 5,
    'pair_universe_size': 50,
    'zone_low': 0.5123,
    'zone_high': 0.6234,
    'zone': 'Demand 0.5123-0.6234'
}

print(_serialize_metadata(sig, 'supply_demand_v2'))
