"""Realistic concurrency/load probe against the real engine and MariaDB.

Refuses anything but a local staging database. It seeds synthetic paper
accounts (no exchange keys), runs the real paper entry/management path for
each account over the same cached 20-pair market, and measures per-account
cycle latency plus concurrent DB writes. It cannot place an order.

    STAGING_DATABASE_URL=mysql+pymysql://...@127.0.0.1/vizhi_edge_staging \
      .venv/bin/python tools/load_test.py --accounts 50 --pairs 20
"""
import argparse
import json
import os
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

import pandas as pd
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from core.supply_demand import SupplyDemand               # noqa: E402
from core import supply_demand as sd_mod                  # noqa: E402
from core.indicators import Indicators                    # noqa: E402
from database.db_handler import DBHandler                 # noqa: E402
from strategy_replay import DEFAULT_PAIRS, htf_frame, load_cached  # noqa: E402


def check_target(url):
    if not url:
        raise SystemExit('STAGING_DATABASE_URL is required (never production)')
    low = url.lower()
    if '127.0.0.1' not in low and 'localhost' not in low:
        raise SystemExit('refusing non-local database')
    if 'staging' not in low and 'test' not in low:
        raise SystemExit('refusing a database name that is not staging/test')


def market(pairs, cfg):
    out = {}
    for p in pairs:
        raw = load_cached(p, '1h', 3000, refresh=False)
        df = raw.tail(260).reset_index(drop=True)      # live cycle asks for 250
        df['timestamp'] = pd.to_datetime(df['ts'], unit='ms', utc=True)
        df = Indicators.add_all_indicators(df, cfg['strategy'])
        h = htf_frame(raw, cfg.get('htf_timeframe', '4h')).tail(220).reset_index(drop=True)
        h['timestamp'] = pd.to_datetime(h['dt'], utc=True)
        h = Indicators.add_all_indicators(h, cfg['strategy'])
        out[p] = {'df': df, 'htf': h, 'volume_24h': 0, 'volume_rank': 0,
                  'pair_universe_size': len(pairs)}
    return out


def one_cycle(db, cfg, market_data, uid, email):
    t0 = time.perf_counter()
    sd = SupplyDemand(cfg)
    closed = sd_mod.manage_paper(
        sd, uid, db, market_data, None, timeframe_s=3600,
        strategy_name='supply_demand', breakeven_at_r=0.0,
        fill_through_atr=0.05)
    equity = db.paper_momentum_equity(uid, sd.paper_start_equity,
                                      strategy='supply_demand')
    opened = sd_mod.run_paper(
        sd, uid, db, market_data, equity, notifier=None, timeframe_s=3600,
        closed=closed, max_open=3, min_notional=5.0,
        max_margin_usage_percent=80.0, max_margin_per_trade_pct=30.0,
        max_total_stop_risk_pct=10.0, strategy_name='supply_demand',
        risk_percent=2.0, honest_fills=True, fill_through_atr=0.05) \
        if equity > 0 else {'opened': []}
    return time.perf_counter() - t0, len(opened.get('opened', [])), len(closed or [])


def write_probe(db, uid):
    t0 = time.perf_counter()
    t = db.log_trade({'user_id': uid, 'pair': 'BTC/USDT', 'side': 'LONG',
                      'amount': 0.001, 'entry_price': 60000.0,
                      'stop_loss': 58200.0, 'take_profit': 64500.0,
                      'strategy': 'supply_demand', 'is_paper': True,
                      'entry_atr': 600.0, 'entry_reason': 'load probe',
                      'zone_key': f'load-{uid}'})
    # A write probe that swallows a failed close measures nothing: it reports
    # the same latency as a healthy write, so an outage looks like a fast one.
    # A probe exists to surface failure - raise it.
    closed = db.close_trade(t['id'], 64500.0, 0.5, 'Take Profit', fees=0.1)
    if closed is None:
        raise Exception('write probe: close_trade failed')
    return time.perf_counter() - t0


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(len(xs) * p / 100.0))] if xs else 0.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--accounts', type=int, default=50)
    ap.add_argument('--pairs', type=int, default=20)
    ap.add_argument('--workers', type=int, default=20)
    ap.add_argument('--json', default='/tmp/ve/load_test.json')
    args = ap.parse_args()
    url = os.environ.get('STAGING_DATABASE_URL')
    check_target(url)
    cfg = yaml.safe_load(open(os.path.join(ROOT, 'config.yaml')))
    db = DBHandler(url)
    pairs = DEFAULT_PAIRS[:args.pairs]
    market_data = market(pairs, cfg)
    tag = datetime.now(timezone.utc).strftime('%H%M%S')
    uids = []
    for i in range(args.accounts):
        r = db.create_user(f'load-{tag}-{i}@test.local', 'load-pass-1', 'Load', trial_days=30)
        if not r['ok']:
            raise SystemExit(r)
        uids.append(r['user_id'])

    t0 = time.perf_counter()
    lat, opened, closed = [], 0, 0
    errs = []
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(one_cycle, db, cfg, market_data, uid,
                          f'load-{uid}@test.local'): uid for uid in uids}
        for f in as_completed(futs):
            try:
                dt, op, cl = f.result()
                lat.append(dt); opened += op; closed += cl
            except Exception as e:
                errs.append(f'{type(e).__name__}: {str(e)[:120]}')
    scan_wall = time.perf_counter() - t0

    t1 = time.perf_counter()
    werrs = []
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(write_probe, db, uid) for uid in uids]
        wlat = []
        for f in as_completed(futs):
            try:
                wlat.append(f.result())
            except Exception as e:
                werrs.append(f'{type(e).__name__}: {str(e)[:120]}')
    write_wall = time.perf_counter() - t1

    out = {'generated': datetime.now(timezone.utc).isoformat(),
           'accounts': args.accounts, 'pairs': len(pairs),
           'workers': args.workers, 'scan_wall_s': round(scan_wall, 3),
           'scan_per_account_ms': {
               'mean': round(statistics.mean(lat) * 1000, 2) if lat else None,
               'p50': round(pct(lat, 50) * 1000, 2),
               'p95': round(pct(lat, 95) * 1000, 2),
               'max': round(max(lat) * 1000, 2) if lat else None},
           'scan_errors': errs, 'opened': opened, 'closed': closed,
           'write_wall_s': round(write_wall, 3),
           'write_per_account_ms': {
               'mean': round(statistics.mean(wlat) * 1000, 2) if wlat else None,
               'p95': round(pct(wlat, 95) * 1000, 2)},
           'write_errors': werrs}
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    json.dump(out, open(args.json, 'w'), indent=2)
    print(json.dumps(out, indent=2))
    return 0 if not errs and not werrs else 1


if __name__ == '__main__':
    sys.exit(main())
