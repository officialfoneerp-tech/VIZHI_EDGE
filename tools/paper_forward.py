"""Persistent PAPER forward test on real public market data — no orders.

Runs the REAL engine functions (`run_paper`/`manage_paper`) against a SQLite
paper book and live Binance USDT-M futures candles. It never builds a private
client, never reads `.env`, and cannot place an order: the strategy is called
with `is_paper=True` only.

This is a forward observation, not a backtest. The report must state the
actual elapsed observation time; a few hours are not a long-term test.

Run:
    .venv/bin/python tools/paper_forward.py --pairs 8
State:
    /tmp/ve-forward/forward.db, forward.log, status.json
Stop:
    kill the process (the DB keeps its book for the next start).
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone

import pandas as pd
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from core.exchange_handler import ExchangeHandler          # noqa: E402
from core.indicators import Indicators                     # noqa: E402
from core import supply_demand as sd_mod                   # noqa: E402
from core.supply_demand import SupplyDemand                # noqa: E402
from core.adaptive_strategy import AdaptiveStrategy        # noqa: E402
from database.db_handler import DBHandler                  # noqa: E402
from strategy_replay import DEFAULT_PAIRS, htf_frame       # noqa: E402

STATE = '/tmp/ve-forward'


def log(msg):
    line = f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {msg}"
    print(line, flush=True)
    with open(os.path.join(STATE, 'forward.log'), 'a') as f:
        f.write(line + '\n')


def market_for(ex, pairs):
    out = {}
    for pair in pairs:
        try:
            df = ex.fetch_ohlcv(pair, '1h', limit=300)
            if df is None or len(df) < 250:
                log(f'{pair}: no candles')
                continue
            df['timestamp'] = pd.to_datetime(df['timestamp'], utc=True)
            df = Indicators.add_all_indicators(df, CONFIG['strategy'])
            htf = htf_frame(pd.DataFrame({
                'ts': (df['timestamp'].astype('int64') // 10 ** 6),
                'open': df['open'], 'high': df['high'], 'low': df['low'],
                'close': df['close'], 'volume': df['volume']}),
                CONFIG.get('htf_timeframe', '4h'))
            htf['timestamp'] = pd.to_datetime(htf['dt'], utc=True)
            htf = Indicators.add_all_indicators(htf, CONFIG['strategy'])
            # The live engine keys the market by bot symbol (BTC/USDT), not the
            # ccxt settlement form (BTC/USDT:USDT). Adaptive's leader lookup
            # needs the bot symbol, so normalize here.
            out[pair.split(':')[0]] = {'df': df, 'htf': htf, 'volume_24h': 0,
                                       'volume_rank': 0,
                                       'pair_universe_size': len(pairs)}
        except Exception as e:
            log(f'{pair}: market data failed {type(e).__name__}: {str(e)[:100]}')
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pairs', type=int, default=8)
    ap.add_argument('--seconds', type=int, default=60, help='cycle wait')
    args = ap.parse_args()
    os.makedirs(STATE, exist_ok=True)
    global CONFIG
    CONFIG = yaml.safe_load(open(os.path.join(ROOT, 'config.yaml')))
    pairs = DEFAULT_PAIRS[:args.pairs]
    db = DBHandler(f"sqlite:///{os.path.join(STATE, 'forward.db')}")
    cfg = dict(CONFIG)
    cfg['exchange'] = 'binance'
    cfg['market_type'] = 'futures'
    cfg['dry_run'] = True
    ex = ExchangeHandler(cfg, allow_env_fallback=False)
    sd = SupplyDemand(CONFIG)
    ad = AdaptiveStrategy(CONFIG)
    log(f'start paper forward (S&D V1 + Adaptive): {len(pairs)} pairs, 1h, '
        f'trend_filter={getattr(sd, "trend_filter", None)}')

    start = time.time()
    cycles = 0
    while True:
        cycles += 1
        t0 = time.time()
        market = market_for(ex, pairs)
        try:
            closed = sd_mod.manage_paper(sd, 1, db, market, None,
                                         timeframe_s=3600, strategy_name='supply_demand',
                                         breakeven_at_r=float((CONFIG.get('risk') or {}).get('breakeven_at_r', 0) or 0),
                                         fill_through_atr=float((CONFIG.get('paper') or {}).get('fill_through_atr', 0.05)))
            opened = sd_mod.run_paper(
                sd, 1, db, market,
                db.paper_momentum_equity(1, sd.paper_start_equity, strategy='supply_demand'),
                notifier=None, timeframe_s=3600, closed=closed,
                max_open=int(CONFIG['risk'].get('max_open_trades', 5)),
                min_notional=float(CONFIG['risk'].get('min_trade_value', 5.0)),
                max_margin_usage_percent=float(CONFIG['risk'].get('max_margin_utilization_pct', 50.0)),
                max_margin_per_trade_pct=float(CONFIG['risk'].get('max_margin_per_trade_pct', 10.0)),
                max_total_stop_risk_pct=float(CONFIG['risk'].get('max_total_stop_risk_pct', 10.0)),
                strategy_name='supply_demand',
                risk_percent=float(CONFIG['risk'].get('risk_per_trade_percent', 2.0)),
                honest_fills=bool((CONFIG.get('paper') or {}).get('honest_fills', True)),
                fill_through_atr=float((CONFIG.get('paper') or {}).get('fill_through_atr', 0.05)))
        except Exception as e:
            log(f'cycle failed {type(e).__name__}: {str(e)[:160]}')
            opened = {'opened': []}
            closed = []
        # Adaptive: the only replay-positive crypto strategy. Same market,
        # same paper book, separate strategy scope. Still no private client.
        try:
            ad_closed = sd_mod.manage_paper(
                ad, 1, db, market, None, timeframe_s=3600,
                strategy_name='adaptive', breakeven_at_r=0.0,
                fill_through_atr=float((CONFIG.get('paper') or {}).get('fill_through_atr', 0.05)))
            ad_equity = db.paper_momentum_equity(1, ad.paper_start_equity,
                                                 strategy='adaptive')
            ad_opened = sd_mod.run_paper(
                ad, 1, db, market, ad_equity, notifier=None, timeframe_s=3600,
                closed=ad_closed,
                max_open=int(CONFIG['risk'].get('max_open_trades', 5)),
                min_notional=float(CONFIG['risk'].get('min_trade_value', 5.0)),
                max_margin_usage_percent=float(CONFIG['risk'].get('max_margin_utilization_pct', 50.0)),
                max_margin_per_trade_pct=float(CONFIG['risk'].get('max_margin_per_trade_pct', 10.0)),
                max_total_stop_risk_pct=float(CONFIG['risk'].get('max_total_stop_risk_pct', 10.0)),
                strategy_name='adaptive',
                risk_percent=float(CONFIG['risk'].get('risk_per_trade_percent', 2.0)),
                honest_fills=bool((CONFIG.get('paper') or {}).get('honest_fills', True)),
                fill_through_atr=float((CONFIG.get('paper') or {}).get('fill_through_atr', 0.05))) \
                if ad_equity > 0 else {'opened': []}
        except Exception as e:
            log(f'adaptive cycle failed {type(e).__name__}: {str(e)[:160]}')
            ad_opened, ad_closed = {'opened': []}, []
        equity = db.paper_momentum_equity(1, sd.paper_start_equity, strategy='supply_demand')
        ad_equity = db.paper_momentum_equity(1, ad.paper_start_equity, strategy='adaptive')
        now_utc = datetime.now(timezone.utc)
        status = {'updated': now_utc.isoformat(timespec='seconds'),
                  'heartbeat_at': now_utc.isoformat(timespec='seconds'),
                  'elapsed_seconds': round(time.time() - start, 1), 'cycles': cycles,
                  'pairs': pairs, 'open': len(db.get_open_trades(user_id=1, include_paper=True)),
                  'equity': round(equity, 2), 'opened': opened.get('opened', []),
                  'closed': closed, 'adaptive_equity': round(ad_equity, 2),
                  'adaptive_opened': ad_opened.get('opened', []),
                  'adaptive_closed': ad_closed,
                  'scan_seconds': round(time.time() - t0, 2)}
        json.dump(status, open(os.path.join(STATE, 'status.json'), 'w'), indent=2, default=str)
        log(f"cycle {cycles}: open={status['open']} equity={status['equity']} "
            f"opened={status['opened']} closed={closed} adaptive_eq={status['adaptive_equity']} "
            f"adaptive_opened={status['adaptive_opened']}")
        time.sleep(max(5, args.seconds))


if __name__ == '__main__':
    main()
