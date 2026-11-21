"""Which pairs does a Gate.io account scan, and which would it scan without
the Binance filter? Read-only, public market data only - no key is used.

    venv/bin/python tools/gate_universe.py

Prints the settings the Supply & Demand book trades with (the supply_demand
section of config.yaml and the risk limits it reads - no keys live there),
then the engine's Gate-native ranking (Gate's own top pairs by 24h volume,
capped as main.py caps it) split in two: the pairs also in the platform
(Binance) universe - the ones a Gate account scans today - and the Gate-only
ones it skips. Lists are comma-separated in rank order.

Exit 0: report printed. 2: cannot run.
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

RISK_KEYS = ('max_open_trades', 'max_resting_hours', 'max_total_stop_risk_pct', 'breakeven_at_r',
             'max_stop_loss_percent', 'max_same_side_positions', 'risk_per_trade_percent')


def venue_cap(main_py=None):
    """NON_PLATFORM_MARKET_PAIR_CAP as main.py sets it (read, not imported:
    importing main starts nothing, but it is the engine)."""
    src = pathlib.Path(main_py or ROOT / 'main.py').read_text(encoding='utf-8')
    m = re.search(r'^NON_PLATFORM_MARKET_PAIR_CAP\s*=\s*(\d+)', src, re.M)
    return int(m.group(1)) if m else 150


def split(native, platform, supported, cap):
    """(scanned, gate_only) exactly as main.py's market_for() narrows the
    native ranking: tradable on Gate, and in the platform universe."""
    plat = set(platform)
    scanned = [p for p in native if p in plat and p in supported][:cap]
    gate_only = [p for p in native if p not in plat and p in supported]
    return scanned, gate_only


def main(argv=None, config=None, binance=None, gate=None):
    import yaml
    from core.pair_manager import PairManager
    if config is None:
        with open(ROOT / 'config.yaml') as f:
            config = yaml.safe_load(f)
    print('== Settings (config.yaml)')
    print(f"  supply_demand: {config.get('supply_demand') or {}}")
    risk = config.get('risk') or {}
    print('  risk: ' + ', '.join(f'{k}={risk[k]}' for k in RISK_KEYS if k in risk))
    print(f"  timeframe {config.get('timeframe')}, htf_timeframe {config.get('htf_timeframe')}")
    pf = config.get('pair_filter') or {}
    cap = venue_cap()
    try:
        if binance is None:
            from core.exchange_handler import ExchangeHandler
            binance = ExchangeHandler(config)
        if gate is None:
            from core.gateio_handler import GateioHandler
            gate = GateioHandler(config)
        platform = [p['symbol'] for p in PairManager(binance, pf).get_tradeable_pairs() or []]
        native = [p['symbol'] for p in PairManager(gate, dict(pf, max_pairs=cap)).get_tradeable_pairs() or []]
        supported = gate.supported_pairs()
    except Exception as e:
        print(f'cannot read the market lists: {type(e).__name__}: {str(e)[:200]}')
        return 2
    scanned, gate_only = split(native, platform, supported, cap)
    print(f'== Gate-native ranking: {len(native)} pairs (cap {cap}); platform (Binance) universe {len(platform)}')
    print(f'  scanned now (also in the Binance universe): {len(scanned)}')
    print(f'  Gate-only (skipped now): {len(gate_only)}')
    print('SCANNED: ' + ','.join(scanned))
    print('GATE_ONLY: ' + ','.join(gate_only))
    return 0


if __name__ == '__main__':
    sys.exit(main())
