"""V4 research runner: one honest pass per (venue, strategy, pair).

Writes per-trade records plus the cost/funding coverage that justifies each
number. Nothing is aggregated away: the JSON keeps every trade so that
concentration, regimes, exchange splits and windows can be recomputed without
re-running the expensive strategy pass.

Funding coverage rule: a trade counts as *funded* only when a settlement series
covers its whole holding period. Trades outside that range are still simulated
and marked `funding_complete=False`; headline metrics are computed separately
for covered and uncovered trades, so a venue that only serves 180 days of
funding (Gate.io) can never silently present four years of unfunded trades.

Usage:
    python -m tools.research_v4.runner --venue binance \
        --strategies adaptive,supply_demand,supply_demand_v2,supply_demand_unified \
        --pairs 8 --out docs/research_v4/evidence/binance_long.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone

import pandas as pd
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from tools.research_v4 import dataset  # noqa: E402

FACTORIES = {
    'adaptive': ('core.adaptive_strategy', 'AdaptiveStrategy', 'maker'),
    'supply_demand': ('core.supply_demand', 'SupplyDemand', 'taker'),
    'supply_demand_v2': ('core.supply_demand_v2', 'SupplyDemandV2', 'taker'),
    'supply_demand_unified': ('core.supply_demand_unified', 'SupplyDemandUnified', 'taker'),
}


def _factory(name):
    import importlib
    mod, cls, style = FACTORIES[name]
    return getattr(importlib.import_module(mod), cls), style


def _cfg(path=None):
    return yaml.safe_load(open(path or os.path.join(ROOT, 'config.yaml')))


def _run_one(job):
    """Worker: replay one pair with one strategy on the cached series."""
    name, venue, pair, leader_pair, stress, equity, risk_pct, bars = job
    from tools.research_v4.replay import replay_pair
    cfg = _cfg()
    try:
        raw = dataset.load_candles(venue, pair)
    except FileNotFoundError:
        return {'pair': pair, 'strategy': name, 'error': 'no candles'}
    if bars:
        raw = raw.tail(int(bars)).reset_index(drop=True)
    first, last = int(raw['ts'].iloc[0]), int(raw['ts'].iloc[-1])
    try:
        funding, finfo = dataset.fetch_funding(venue, pair, first, last + 3600000)
    except Exception as e:
        return {'pair': pair, 'strategy': name,
                'error': f'funding: {type(e).__name__}: {str(e)[:120]}'}
    audit = dataset.audit_funding(pair, funding, first, last, venue)
    leader = None
    if name == 'adaptive' and leader_pair:
        # BTC is its own market leader: without a leader frame the filter
        # rejects every setup, which would silently produce a zero-trade run.
        leader = raw if pair == leader_pair else dataset.load_candles(venue, leader_pair)
        if bars and pair != leader_pair:
            # The leader must cover the same calendar window as the pair, or
            # the filter would read a different history than the trade frame.
            leader = leader[leader['ts'] >= int(raw['ts'].iloc[0])].reset_index(drop=True)
    model_cls, style = _factory(name)
    t0 = time.time()
    try:
        out = replay_pair(
            model_cls(cfg), name, raw, cfg, venue=venue, leader=leader,
            pair=pair, entry_style=style, stress=stress,
            account_equity=equity, risk_pct=risk_pct, funding=funding,
            record_diagnostics=(name == 'adaptive'))
        trades, checks = out if isinstance(out, tuple) else (out, [])
    except Exception as e:
        import traceback
        return {'pair': pair, 'strategy': name,
                'error': f'replay: {type(e).__name__}: {str(e)[:200]}',
                'trace': traceback.format_exc()[-800:]}
    if name == 'adaptive':
        from tools.research_v4.replay import assert_leader_causality
        assert_leader_causality(checks)
    f_lo = int(funding[0][0]) if funding else None
    f_hi = int(funding[-1][0]) if funding else None
    for t in trades:
        e = int(pd.Timestamp(t['entry_dt']).timestamp() * 1000)
        x = int(pd.Timestamp(t['exit_available_dt']).timestamp() * 1000)
        t['funding_complete'] = bool(f_lo is not None and f_lo <= e and x <= f_hi)
    return {'pair': pair, 'strategy': name, 'venue': venue,
            'bars': len(raw), 'first': first, 'last': last,
            'funding_audit': audit, 'funding_first': f_lo,
            'funding_last': f_hi, 'entry_style': style,
            'stress': stress, 'seconds': round(time.time() - t0, 1),
            'leader_checks': len(checks) if name == 'adaptive' else 0,
            'trades': trades}


def run(venue, strategies, pairs, stress=1.0, equity=1000.0, risk_pct=1.0,
        workers=2, out=None, leader_pair='BTC/USDT:USDT', max_pairs=None,
        bars=0):
    cfg = _cfg()
    sys.path.insert(0, os.path.join(ROOT, 'tools'))
    from strategy_replay import DEFAULT_PAIRS
    plist = DEFAULT_PAIRS[:pairs]
    jobs = [(s, venue, p, leader_pair, stress, equity, risk_pct, bars)
            for s in strategies for p in plist]
    results = {s: {} for s in strategies}
    done = 0
    with ProcessPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(_run_one, j): j for j in jobs}
        for f in as_completed(futs):
            r = f.result()
            results[r['strategy']][r['pair']] = r
            done += 1
            if 'error' in r:
                print(f"[{done}/{len(jobs)}] {r['strategy']:24} {r['pair']:18} "
                      f"ERROR {r['error'][:90]}")
            else:
                n = len(r['trades'])
                tot = sum(x['r'] for x in r['trades'])
                print(f"[{done}/{len(jobs)}] {r['strategy']:24} {r['pair']:18} "
                      f"n={n:4d} totR={tot:+8.2f} {r['seconds']:6.1f}s "
                      f"funded={r['funding_audit']['complete']}")
            if out:
                payload = {
                    'generated': datetime.now(timezone.utc).isoformat(),
                    'venue': venue, 'stress': stress,
                    'account_equity': equity, 'risk_pct': risk_pct,
                    'pairs': plist, 'strategies': strategies,
                    'results': results,
                    'complete': done == len(jobs),
                }
                os.makedirs(os.path.dirname(out), exist_ok=True)
                tmp = out + '.tmp'
                json.dump(payload, open(tmp, 'w'), default=str)
                os.replace(tmp, out)
    return results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--venue', choices=('binance', 'gate'), default='binance')
    ap.add_argument('--strategies', default='adaptive')
    ap.add_argument('--pairs', type=int, default=8)
    ap.add_argument('--stress', type=float, default=1.0)
    ap.add_argument('--equity', type=float, default=1000.0)
    ap.add_argument('--risk-pct', type=float, default=1.0)
    ap.add_argument('--workers', type=int, default=2)
    ap.add_argument('--out', default=None)
    ap.add_argument('--leader', default='BTC/USDT:USDT')
    ap.add_argument('--bars', type=int, default=0,
                    help='tail of the cached series to replay (0 = all)')
    args = ap.parse_args()
    run(args.venue, [s.strip() for s in args.strategies.split(',') if s.strip()],
        args.pairs, stress=args.stress, equity=args.equity,
        risk_pct=args.risk_pct, workers=args.workers, out=args.out,
        leader_pair=args.leader, bars=args.bars)


if __name__ == '__main__':
    main()
