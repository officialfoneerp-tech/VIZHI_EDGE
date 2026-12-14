#!/usr/bin/env python3
"""Strategy qualification harness — 30/90/365-day replays on one venue.

Purpose
-------
Run the *shipped* strategy code over a fixed, reproducible history with real
costs, and write one JSON per window that the final report cites. This tool
does not add a strategy, change a parameter or touch a live path. It reuses:

  * `tools/strategy_matrix.replay_pair` for the execution frame,
  * `strategy_replay.htf_frame` / `funding_cost_r` for the higher timeframe
    and funding accounting,
  * `core.*` strategy classes with `config.yaml` unchanged.

Venue
-----
Candles and funding both come from Binance USD-M (the exchange named in
`config.yaml`), so price and funding belong to the same market. Gate candles
are available through `--venue gate` as an independence cross-check.

Funding history
---------------
Binance publishes settled funding for the full year; every event inside a
trade's holding window is charged. Gate rejects a `since` older than 180 days,
so `--venue gate` reports the covered fraction instead of pretending the
older trades were free.

Run:
    .venv/bin/python tools/strategy_qualification.py --bars 8760 \
        --json research/external_tech/evidence/strategy/win365.json
"""
import argparse
import json
import math
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

import ccxt  # noqa: E402

from core.adaptive_strategy import AdaptiveStrategy        # noqa: E402
from core.supply_demand import SupplyDemand                # noqa: E402
from core.supply_demand_unified import SupplyDemandUnified  # noqa: E402
from core.supply_demand_v2 import SupplyDemandV2           # noqa: E402
from strategy_matrix import replay_pair                     # noqa: E402
from strategy_replay import (DEFAULT_PAIRS, TIMEFRAMES, htf_frame,  # noqa: E402
                             funding_cost_r, metrics)

CACHE = Path('/tmp/ve-qual')
BAR_MS = TIMEFRAMES['1h'] * 1000
WINDOWS = {'30d': 720, '90d': 2160, '180d': 4320, '365d': 8760,
           '730d': 17520}
FUNDING_MS = 8 * 3600 * 1000


def funding_coverage(rows, since_ms, until_ms):
    """How much of the holding window the funding series actually covers.

    A cache written for a 30-day run must never be reused for a 365-day run:
    that silently under-charges funding for every trade before the cache
    starts.  Coverage is the overlap of the first/last event with the window,
    and the caller refuses a window whose coverage is below 98 %.
    """
    if not rows:
        return {'ok': False, 'events': 0, 'expected':
                max(1, (int(until_ms) - int(since_ms)) // FUNDING_MS),
                'coverage': 0.0, 'first_utc': None, 'last_utc': None}
    stamps = sorted(int(ts) for ts, _rate in rows)
    first, last = stamps[0], stamps[-1]
    lo = max(int(since_ms), first)
    hi = min(int(until_ms), last)
    span = max(0, hi - lo)
    total = max(1, int(until_ms) - int(since_ms))
    expected = max(1, (int(until_ms) - int(since_ms)) // FUNDING_MS)
    # Endpoint span alone accepts a cache with a missing middle (4 of 541
    # events at the ends passes the span test). Completeness requires the
    # events themselves to be there, with two events of boundary tolerance.
    span_ok = span / total >= 0.98
    count_ok = len(stamps) >= 0.98 * expected - 2
    return {'ok': span_ok and count_ok,
            'events': len(stamps),
            'expected': expected,
            'coverage': round(span / total, 4),
            'event_coverage': round(len(stamps) / expected, 4),
            'first_utc': pd.to_datetime(first, unit='ms', utc=True).isoformat(),
            'last_utc': pd.to_datetime(last, unit='ms', utc=True).isoformat()}


def _exchange(venue):
    if venue == 'binance':
        return ccxt.binanceusdm({'enableRateLimit': True, 'timeout': 30000})
    Ex = getattr(ccxt, 'gateio', None) or ccxt.gate
    return Ex({'enableRateLimit': True, 'timeout': 30000,
               'options': {'defaultType': 'future'}})


def _fetch_candles(ex, pair, bars):
    now = ex.milliseconds()
    since = now - (bars + 10) * BAR_MS
    rows = {}
    while since < now:
        batch = ex.fetch_ohlcv(pair, '1h', since=since, limit=1000)
        if not batch:
            break
        for b in batch:
            rows[b[0]] = b
        nxt = batch[-1][0] + BAR_MS
        if nxt <= since:
            break
        since = nxt
        time.sleep(ex.rateLimit / 1000.0)
    df = pd.DataFrame(sorted(rows.values()),
                      columns=['ts', 'open', 'high', 'low', 'close', 'volume'])
    return df.tail(bars).reset_index(drop=True)


def load_candles(venue, pair, bars, refresh=False):
    path = CACHE / venue / f"{pair.replace('/', '_').replace(':', '-')}_1h_{bars}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not refresh:
        return pd.read_csv(path)
    ex = _exchange(venue)
    ex.load_markets()
    df = _fetch_candles(ex, pair, bars)
    df.to_csv(path, index=False)
    return df


def _fetch_funding_binance(pair, since_ms, until_ms):
    """Full pagination; Binance publishes settled funding far beyond ccxt's
    default page, so the cursor advances on the last timestamp."""
    ex = ccxt.binanceusdm({'enableRateLimit': True, 'timeout': 30000})
    ex.load_markets()
    rows = {}
    cursor = int(since_ms)
    pages = 0
    while cursor < until_ms and pages < 40:
        pages += 1
        batch = ex.fetch_funding_rate_history(pair, since=cursor, limit=1000)
        if not batch:
            break
        for r in batch:
            ts = int(r['timestamp'])
            if r.get('fundingRate') is not None:
                rows[ts] = float(r['fundingRate'])
        nxt = int(batch[-1]['timestamp']) + 1
        if nxt <= cursor:
            break
        cursor = nxt
        time.sleep(ex.rateLimit / 1000.0)
    return pd.DataFrame(sorted(rows.items()), columns=['ts', 'rate'])


def _funding_binance(pair, since_ms, until_ms, refresh=False):
    path = CACHE / 'funding' / f"binance_{pair.replace('/', '_').replace(':', '-')}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not refresh:
        cached = pd.read_csv(path)
        have = [(int(r.ts), float(r.rate)) for r in cached.itertuples()
                if int(since_ms) <= int(r.ts) <= int(until_ms)]
        # A cache written for a shorter window is refetched, never reused:
        # reusing it silently under-charged funding in the first V16.8 run.
        if funding_coverage(have, since_ms, until_ms)['ok']:
            return have
    f = _fetch_funding_binance(pair, since_ms, until_ms)
    f.to_csv(path, index=False)
    return [(int(r.ts), float(r.rate)) for r in f.itertuples()
            if since_ms <= int(r.ts) <= until_ms]


def _funding_gate(pair, since_ms, until_ms, refresh=False):
    """Gate rejects a `since` older than 180 days; coverage is reported, never
    papered over. A 365-day window is therefore explicitly partial on Gate."""
    path = CACHE / 'funding' / f"gate_{pair.replace('/', '_').replace(':', '-')}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    Ex = getattr(ccxt, 'gateio', None) or ccxt.gate
    floor_ms = Ex().milliseconds() - 179 * 86400000
    have = None
    if path.exists() and not refresh:
        cached = pd.read_csv(path)
        have = [(int(r.ts), float(r.rate)) for r in cached.itertuples()
                if int(since_ms) <= int(r.ts) <= int(until_ms)]
        if funding_coverage(have, since_ms, until_ms)['ok']:
            return have
    exo = _exchange('gate')
    exo.load_markets()
    rows = {}
    cursor = max(int(since_ms), floor_ms)
    pages = 0
    while cursor < until_ms and pages < 20:
        pages += 1
        batch = exo.fetch_funding_rate_history(pair, since=cursor, limit=1000)
        if not batch:
            break
        for r in batch:
            ts = int(r['timestamp'])
            if r.get('fundingRate') is not None:
                rows[ts] = float(r['fundingRate'])
        nxt = int(batch[-1]['timestamp']) + 1
        if nxt <= cursor:
            break
        cursor = nxt
        time.sleep(exo.rateLimit / 1000.0)
    f = pd.DataFrame(sorted(rows.items()), columns=['ts', 'rate'])
    f.to_csv(path, index=False)
    return [(int(r.ts), float(r.rate)) for r in f.itertuples()
            if since_ms <= int(r.ts) <= until_ms]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--venue', choices=('binance', 'gate'), default='binance')
    ap.add_argument('--bars', type=int, default=8760)
    ap.add_argument('--pairs', type=int, default=20)
    ap.add_argument('--fee', type=float, default=0.0007)
    ap.add_argument('--refresh', action='store_true')
    ap.add_argument('--json', required=True)
    args = ap.parse_args(argv)

    cfg = __import__('yaml').safe_load(open(ROOT / 'config.yaml'))
    pairs = DEFAULT_PAIRS[:args.pairs]
    models = {
        'supply_demand_v1': SupplyDemand(cfg),
        'supply_demand_v2': SupplyDemandV2(cfg),
        'supply_demand_unified': SupplyDemandUnified(cfg),
        'adaptive_pro': AdaptiveStrategy(cfg),
    }
    out = {'generated_utc': datetime.now(timezone.utc).isoformat(),
           'tool': 'tools/strategy_qualification.py',
           'venue': args.venue, 'bars_requested': args.bars,
           'fee_per_side': args.fee,
           'fee_note': '0.07%/side = 0.05% taker + 0.02% slippage',
           'config_sha256': __import__('hashlib').sha256(
               (ROOT / 'config.yaml').read_bytes()).hexdigest(),
           'window_days': round(args.bars / 24, 1),
           'pairs': pairs, 'data': {}, 'funding_errors': [],
           'strategies': {}}

    frames = {}
    funding_map = {}
    for pair in pairs:
        try:
            raw = load_candles(args.venue, pair, args.bars, refresh=args.refresh)
        except Exception as exc:                       # noqa: BLE001
            out['data'][pair] = {'error': f'{type(exc).__name__}: {str(exc)[:120]}'}
            print(f'{pair:20} candles unavailable: {type(exc).__name__}', flush=True)
            continue
        if len(raw) < 400:
            out['data'][pair] = {'error': f'only {len(raw)} bars'}
            continue
        start_ms = int(raw['ts'].iloc[0])
        end_ms = int(raw['ts'].iloc[-1])
        expected = args.bars
        gaps = int(expected - len(raw))
        frames[pair] = raw
        entry = {'bars': len(raw),
                 'start_utc': pd.to_datetime(start_ms, unit='ms', utc=True).isoformat(),
                 'end_utc': pd.to_datetime(end_ms, unit='ms', utc=True).isoformat(),
                 'missing_bars': gaps,
                 'candle_sha256': __import__('hashlib').sha256(
                     raw.to_csv(index=False).encode()).hexdigest()}
        fetch_funding = (_funding_binance if args.venue == 'binance'
                         else _funding_gate)
        try:
            fund = fetch_funding(pair, start_ms, end_ms, refresh=args.refresh)
            funding_map[pair] = fund
            cov = funding_coverage(fund, start_ms, end_ms)
            entry['funding_events'] = len(fund)
            entry['funding_expected'] = cov['expected']
            entry['funding_coverage'] = cov['coverage']
            entry['funding_covered'] = cov['ok']
            entry['funding_first_utc'] = cov['first_utc']
            entry['funding_last_utc'] = cov['last_utc']
            if not cov['ok'] and args.venue == 'binance':
                out['funding_errors'].append(
                    f'{pair}: funding covers {cov["coverage"]:.1%} of the window')
        except Exception as exc:                       # noqa: BLE001
            out['funding_errors'].append(f'{pair}: {type(exc).__name__}: {str(exc)[:100]}')
            funding_map[pair] = []
            entry['funding_events'] = 0
            entry['funding_coverage'] = 0.0
            entry['funding_covered'] = False
        out['data'][pair] = entry
        print(f'{pair:20} bars={len(raw)} funding={entry["funding_events"]}',
              flush=True)

    leader = frames.get('BTC/USDT:USDT')
    for name, model in models.items():
        pooled = []
        per_pair = {}
        for pair, raw in frames.items():
            htf = htf_frame(raw, cfg.get('htf_timeframe', '4h'))
            ld = leader if name == 'adaptive_pro' else None
            try:
                trades = replay_pair(model, 'adaptive' if name == 'adaptive_pro' else name,
                                     raw, htf, ld, cfg, args.fee, pair=pair)
            except Exception as exc:                   # noqa: BLE001
                per_pair[pair] = {'error': f'{type(exc).__name__}: {str(exc)[:120]}'}
                print(f'{name} {pair}: replay failed {type(exc).__name__}', flush=True)
                continue
            fund = funding_map.get(pair, [])
            charged = 0
            for t in trades:
                if fund:
                    fr = funding_cost_r(
                        t['side'], float(t['entry']), float(t['risk0']),
                        int(pd.Timestamp(t['entry_dt']).timestamp() * 1000),
                        int(pd.Timestamp(t.get('exit_available_dt', t['dt'])).timestamp() * 1000),
                        fund)
                    t['r'] = float(t['r']) - fr
                    t['funding_r'] = fr
                    charged += 1
                else:
                    t['funding_r'] = None
            m = metrics(trades)
            per_pair[pair] = {'metrics': m, 'trades': len(trades),
                              'funding_charged_trades': charged}
            pooled.extend(trades)
            if m:
                print(f'{name:20} {pair:16} n={m["n"]:3d} win={m["win"]:5.1f}% '
                      f'exp={m["exp"]:+.3f}R pf={m["pf"]:4.2f}', flush=True)
        pooled.sort(key=lambda t: (str(t['dt']), str(t.get('pair'))))
        pm = metrics(pooled)
        out['strategies'][name] = {
            'pooled': pm, 'per_pair': per_pair, 'trades': pooled,
            'funding_covered': bool(funding_map),
        }
        print(f'=== {name}: {pm}', flush=True)

    loaded_pairs = [p for p, v in out['data'].items() if 'bars' in v]
    out['requested_pairs'] = len(pairs)
    out['loaded_pairs'] = len(loaded_pairs)
    out['validation_ok'] = (
        len(loaded_pairs) == len(pairs)
        and not out['funding_errors']
        and all(v.get('missing_bars', 1) <= 0
                for v in out['data'].values() if 'missing_bars' in v)
        # Complete funding is part of the contract, not a bonus: a window
        # whose funding starts late is not a valid qualification window.
        and all(v.get('funding_covered') is True
                for v in out['data'].values() if 'funding_coverage' in v))
    path = Path(args.json)
    path.parent.mkdir(parents=True, exist_ok=True)
    json.dump(out, open(path, 'w'), default=str, indent=2)
    print('written:', path, flush=True)
    return 0 if out['validation_ok'] else 2


if __name__ == '__main__':
    sys.exit(main())
