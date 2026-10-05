import os
import time
import yaml
import logging
from dotenv import load_dotenv
import threading
import concurrent.futures

load_dotenv()
os.makedirs("logs", exist_ok=True)
os.makedirs("database", exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.FileHandler("logs/bot.log"), logging.StreamHandler()]
)
logging.Formatter.converter = time.gmtime   # UTC timestamps in logs
logger = logging.getLogger(__name__)

from dashboard.app import start_dashboard
from core.exchange_handler import ExchangeHandler
from database.db_handler import DBHandler
from core.notifier import TelegramNotifier

# How many pairs an execution exchange OTHER than the platform's gets market
# data for. The platform keeps its full universe untouched; a second venue is
# capped because building it costs a whole extra OHLCV pass inside the same 60s
# cycle - measured 2026-10-03, the 470 Gate-tradable pairs took +29.6s cold and
# left the cycle no slack. Applied AFTER intersecting with what the venue can
# actually trade, and in the platform's own ranking order, so the user gets the
# highest-ranked pairs that venue lists. max_open_trades is 3, so 150 is ample.
NON_PLATFORM_MARKET_PAIR_CAP = 150

# Concurrency for that second pass. The platform's own pass keeps 5 workers.
# Gate throttles at 5 - measured 2026-10-03: 49 of 150 pairs came back
# TOO_MANY_REQUESTS (003) and were dropped, versus 149 of 150 at 2 workers
# (6.15s but two thirds complete, against 15.32s and complete).
NON_PLATFORM_MARKET_WORKERS = 2


def load_config():
    with open("config.yaml", "r") as f: return yaml.safe_load(f)

def trading_loop(config, db, exchange, notifier):
    logger.info("Starting multi-user trading loop...")
    timeframe = config['timeframe']
    htf_timeframe = config.get('htf_timeframe', '1h')
    untracked_alerted = {}   # (user_id, symbol) -> day already alerted

    from core.indicators import Indicators
    from core.user_runtime import RuntimeRegistry
    from core.pair_manager import PairManager
    from core.market_snapshot import publish_pair_snapshot
    from core import supply_demand as sd_mod
    from core.supply_demand import SupplyDemand
    from core.supply_demand_v2 import SupplyDemandV2
    from datetime import datetime, timezone as tz
    
    registry = RuntimeRegistry(config)
    pair_manager = PairManager(exchange, config.get('pair_filter', {}))
    
    sd = SupplyDemand(config)
    sd_v2 = SupplyDemandV2(config)
    # Use V2 when its config section is present
    use_sd_v2 = bool(config.get('supply_demand_v2'))
    if use_sd_v2:
        logger.info("Supply & Demand V2 engine enabled")
    from core.supply_demand_pro import SupplyDemandPro
    sd_pro = SupplyDemandPro(config)

    logger.info("Hydrating zone fills from DB...")
    session = db.get_session()
    try:
        from sqlalchemy import text
        q = text("""
            SELECT is_paper, zone_key, COUNT(*) 
            FROM trades 
            WHERE zone_key IS NOT NULL 
              AND status IN ('OPEN', 'CLOSED') 
            GROUP BY is_paper, zone_key
        """)
        rows = session.execute(q).fetchall()
        for is_paper, zkey_raw, count in rows:
            suffix = '_PAPER' if is_paper else '_LIVE'
            zkey = zkey_raw if zkey_raw.endswith(suffix) else zkey_raw + suffix
            if '_SD_' in zkey:
                sd._zone_fills[zkey] = count
                sd_v2._zone_fills[zkey] = count
            elif '_SDP_' in zkey:
                sd_pro._zone_fills[zkey] = count
    except Exception as e:
        logger.error(f"Failed to hydrate zone fills: {e}")
    finally:
        session.close()

    while True:
        try:
            cycle_start = time.time()
            cycle_day = datetime.now(tz.utc).strftime('%Y-%m-%d')
            bot_state = db.get_bot_state()          # global kill switch (admin)

            # Who should be trading this cycle
            runtimes = registry.sync(db)

            # Pick up anyone who sent their link code to the Telegram bot, or
            # asked it a question (/today, /open, /status).
            if notifier:
                # Yesterday's card, once, after the UTC day rolls over. The
                # last-sent date lives in the database, so neither a restart
                # nor an engine that was down at midnight can double-send.
                notifier.maybe_send_daily_reports(
                    db, balances={rt.user_id: rt.wallet_balance
                                  for rt in runtimes if not rt.settings.get('paper_mode', True)})

            # ---------- 1. Market data: fetched ONCE, shared by everyone ----------
            active_pairs = pair_manager.get_tradeable_pairs()
            trading_pairs = [p['symbol'] for p in active_pairs] if active_pairs else config.get('trading_pairs', [])
            # PairManager names the field volume_24h; reading 'volume' stored 0
            # for every signal's volume_24h. Recorded on signals only — no
            # entry, sizing or filter decision reads it.
            pair_meta = {p['symbol']: {'vol': p.get('volume_24h', 0), 'rank': i+1} for i, p in enumerate(active_pairs)} if active_pairs else {}
            
            if not trading_pairs:
                logger.error("No tradeable pairs discovered. Skipping cycle.")
                time.sleep(10)
                continue
                
            # the shared market-data dict: pair -> {'df','htf','price','atr',...}
            
            def fetch_market_data(src, pair, p_meta, universe_size):
                try:
                    # Cache the primary timeframe for 55 seconds to halve the API load 
                    # since cycle is 30s, and binance futures limits to 2400 weight/min.
                    # 500 pairs * 2 timeframes * 2 weight = 2000 weight per cycle (4000/min).
                    df = src.fetch_ohlcv_cached(pair, timeframe, limit=250, max_age_s=55)
                    if df is None or len(df) < 200:
                        return pair, None
                    df = Indicators.add_all_indicators(df, config['strategy'])
                    htf_df = src.fetch_ohlcv_cached(pair, htf_timeframe, limit=200)
                    last = df.iloc[-1]
                    price = float(last['close'])
                    atr = float(last['atr'])
                    return pair, {
                        'df': df, 'htf': htf_df, 'last': last,
                        'price': price, 'atr': atr,
                        'atr_pct': (atr / price * 100) if price > 0 else 0,
                        'volume_24h': p_meta.get('vol', 0),
                        'volume_rank': p_meta.get('rank', 0),
                        'pair_universe_size': universe_size
                    }
                except Exception as e:
                    logger.error(f"[{pair}] market data error: {e}")
                    return pair, None


            def build_market(src, pairs, workers=5):
                """The shared market-data dict, sourced from `src`.

                Identical to the inline loop this replaces: the same default
                worker count, the same completion handling, the same
                skip-on-None filter. A venue that throttles harder than the
                platform's gets fewer workers, never more.
                """
                out = {}
                with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
                    u_size = len(pairs)
                    futures = {executor.submit(fetch_market_data, src, p, pair_meta.get(p, {}), u_size): p for p in pairs}
                    for future in concurrent.futures.as_completed(futures):
                        pair, result = future.result()
                        if result:
                            out[pair] = result
                return out

            market = build_market(exchange, trading_pairs)

            # Market data per EXECUTION exchange. The platform's own exchange
            # (config `exchange:`) is fetched once, exactly as before. A user
            # who trades somewhere else gets THAT venue's candles, because a
            # level derived from one exchange's book means nothing on another's
            # - ONE/USDT traded 18% apart on Binance and Gate on 2026-10-03,
            # and the Binance-derived stop was placed into the Gate book.
            # Built at most once per exchange per cycle, never once per user.
            platform_ex = str(config.get('exchange', 'binance'))
            market_cache = {platform_ex: market}

            def market_for(rt):
                ex_id = getattr(rt.exchange, 'exchange_id', platform_ex)
                if ex_id == platform_ex:
                    return market            # the SAME object: Binance path untouched
                if ex_id not in market_cache:
                    # Only pairs this venue can actually trade. tradable_market
                    # fails closed (empty dict) when its market list cannot be
                    # read, so this user simply gets no data for the cycle.
                    narrow = getattr(rt.exchange, 'tradable_market', None)
                    tradable = narrow(market) if callable(narrow) else market
                    # Ranking order comes from trading_pairs (PairManager's
                    # ordered universe), NOT from market's key order - that is
                    # ThreadPoolExecutor completion order. Intersect first, cap
                    # second, so the cap keeps the best pairs the venue lists.
                    pairs = [p for p in trading_pairs
                             if p in tradable][:NON_PLATFORM_MARKET_PAIR_CAP]
                    t0 = time.time()
                    market_cache[ex_id] = build_market(rt.exchange, pairs,
                                                       workers=NON_PLATFORM_MARKET_WORKERS)
                    logger.info(f"Market data for {ex_id}: {len(market_cache[ex_id])} of "
                                f"{len(pairs)} pairs ({len(tradable)} tradable, capped at "
                                f"{NON_PLATFORM_MARKET_PAIR_CAP}) in {time.time() - t0:.1f}s")
                return market_cache[ex_id]

            market_fetch_time = time.time() - cycle_start
            logger.info(f"Market data fetched in {market_fetch_time:.1f}s")
            
            latest_candles = {p: m['last'] for p, m in market.items()}

            # ---------- 2. Per-user management and execution ----------
            for rt in runtimes:
                uid = rt.user_id
                try:
                    rt.reconcile_startup(db, notifier=notifier)
                    rt.refresh_balances()
                    # Account-level orphan check on EVERY cycle, not only at
                    # startup: a position or order that is not the bot's
                    # raises SAFE_MODE; an unreadable account holds entries
                    # for this cycle. Management below still runs either way.
                    if not rt.reconcile_cycle(db, notifier=notifier):
                        rt.can_enter = False


                    # The roster was read at the top of a cycle that takes about
                    # a minute to come round. If the account holder changed
                    # strategy or mode in that minute, this runtime is stale and
                    # the strategy it is about to run is the one they just left —
                    # which would open positions the new strategy never manages.
                    # It happened: a switch at 11:50:36 saw supply/demand open
                    # three fresh positions at 11:50:38, on an account that was
                    # already on momentum.
                    #
                    # Re-read is one cheap query, and only ENTRY is skipped:
                    # everything above this line still runs, because a stale
                    # runtime must never stop a position being managed.
                    live_st = db.get_user_settings(uid) or {}
                    if (live_st.get('strategy_mode') != rt.settings.get('strategy_mode')
                            or bool(live_st.get('paper_mode'))
                            != bool(rt.settings.get('paper_mode'))):
                        logger.info(
                            f"[user {uid}] settings changed mid-cycle "
                            f"({rt.settings.get('strategy_mode')} -> "
                            f"{live_st.get('strategy_mode')}) — winding down "
                            f"only, no new positions until the runtime rebuilds")
                        # can_enter, NOT continue. The branches below run their
                        # management before consulting it, so the old strategy
                        # still winds its own book down — which is exactly what
                        # should happen to positions the new strategy will never
                        # know about. Skipping the branch outright would strand
                        # them open for good, which is the trap the ordering in
                        # those branches exists to avoid.
                        rt.can_enter = False

                    # ---- supply & demand (the user's own strategy) ----
                    # Paper only. It has never come out positive in a backtest
                    # once fills had to trade past the order, so it is here to
                    # let forward data settle that — not because it is proven.
                    strat_mode = rt.settings.get('strategy_mode') or ''
                    
                    # 1. First, find all strategies this user has open positions for
                    user_open_trades = db.get_open_trades(user_id=uid, include_paper=True)
                    open_strats = {getattr(t, 'strategy', None) for t in user_open_trades if getattr(t, 'strategy', None) in ('supply_demand', 'supply_demand_v2', 'supply_demand_pro')}
                    
                    # 2. Add the active strategy to the list of strategies to run this cycle
                    strats_to_run = set(open_strats)
                    if strat_mode in ('supply_demand', 'supply_demand_v2', 'supply_demand_pro'):
                        strats_to_run.add(strat_mode)
                        
                    for s_name in strats_to_run:
                        try:
                            is_active = (s_name == strat_mode)
                            tf_s = {'1m': 60, '5m': 300, '15m': 900, '30m': 1800,
                                    '1h': 3600, '4h': 14400, '1d': 86400}.get(timeframe, 3600)
                            
                            s_inst = None
                            if s_name == 'supply_demand_v2':
                                s_inst = sd_v2
                            elif s_name == 'supply_demand_pro':
                                s_inst = sd_pro
                            else:
                                s_inst = sd
                            
                            # If it's an old strategy, force can_enter=False so it only manages/closes
                            # existing trades and never opens new ones.
                            # Also enforce safety gate preconditions:
                            run_can_enter = (is_active and bot_state != 'paused' and rt.can_enter 
                                             and rt.startup_preflight_complete and rt.health_status != 'SAFE')
    
                            if not rt.settings.get('paper_mode', True):
                                # Market data is shared; an adapter that trades a
                                # different market list (Gate.io) is only offered
                                # the pairs it can actually trade.
                                live_market = market_for(rt)
                                res = sd_mod.run_live(
                                    s_inst, uid, db, live_market, rt.exchange,
                                    rt.wallet_balance, notifier=notifier,
                                    max_open=int(rt.config['risk'].get('max_open_trades', 3)),
                                    min_notional=float(rt.config['risk'].get('min_trade_value', 5.0)),
                                    can_enter=run_can_enter,
                                    max_margin_utilization_pct=float(rt.config['risk'].get('max_margin_utilization_pct', 50.0)),
                                    max_margin_per_trade_pct=float(rt.config['risk'].get('max_margin_per_trade_pct', 10.0)),
                                    margin_reserve_pct=float(rt.config['risk'].get('margin_reserve_pct', 5.0)),
                                    strategy_name=s_name)
                                if res and res.get('safe_mode_trigger'):
                                    trigger = res['safe_mode_trigger']
                                    if rt.health_status != 'SAFE':
                                        rt._trigger_safe_mode(trigger, f"Runtime triggered: {trigger}", notifier, db)

                            else:
                                sd_closed = sd_mod.manage_paper(
                                    s_inst, uid, db, market_for(rt), notifier, timeframe_s=tf_s, strategy_name=s_name)
                                    
                                if run_can_enter:
                                    equity = db.paper_momentum_equity(
                                        uid, s_inst.paper_start_equity, strategy=s_name)
                                    if equity <= 0:
                                        logger.warning(f"[user {uid}][{s_name}] paper account busted")
                                    else:
                                        sd_mod.run_paper(
                                            s_inst, uid, db, market_for(rt), equity, notifier=notifier,
                                            timeframe_s=tf_s, closed=sd_closed,
                                            max_open=int(rt.config['risk'].get('max_open_trades', 3)),
                                            min_notional=float(rt.config['risk'].get('min_trade_value', 5.0)),
                                            max_margin_usage_percent=float(rt.config['risk'].get('max_margin_usage_percent', 10.0)),
                                            strategy_name=s_name)
                        except Exception as e:
                            logger.error(f"[user {uid}][{s_name}] cycle failed: {e}")
                            if notifier:
                                import traceback
                                notifier.notify_error_with_ai(f"User {uid} [{s_name}] cycle failed: {e}", traceback.format_exc(), db=db)
                        
                    if strat_mode in ('supply_demand',):
                        continue

                except Exception as e:
                    # One user's failure must never stop the others trading
                    logger.error(f"[user {uid}] cycle failed: {e}")
                    if notifier:
                        import traceback
                        notifier.notify_error_with_ai(f"User {uid} cycle failed: {e}", traceback.format_exc(), db=db)
                    continue

            # Heartbeat for dashboard "last scan" indicator
            _now = datetime.now(tz.utc).isoformat()
            db.set_meta('last_cycle', _now)
            db.set_meta('last_heartbeat', _now)
            db.set_meta('last_market_update', _now)
            db.set_meta('pair_count', str(len(trading_pairs)))
            db.set_meta('dry_run', str(config.get('dry_run', True)))
            # The dashboard is a separate process: publish this cycle's pair
            # universe for /api/ticker and /api/available_pairs. Never raises.
            publish_pair_snapshot(db, pair_manager, active_pairs)

            if bot_state == 'paused':
                logger.info("Bot is paused (Managing open positions only). Sleeping 60s...")

            # Smart sleep: maintain consistent 60s cadence regardless of scan duration
            elapsed = time.time() - cycle_start
            sleep_time = max(0, 60 - elapsed)
            if elapsed > 60:
                logger.warning(f"Cycle took {elapsed:.1f}s (>60s). No sleep, starting next cycle immediately.")
            else:
                logger.info(f"Cycle finished in {elapsed:.1f}s. Sleeping for {sleep_time:.1f}s.")
            time.sleep(sleep_time)

        except Exception as e:
            logger.error(f"Critical error in trading loop: {e}", exc_info=True)
            if notifier:
                import traceback
                notifier.notify_error_with_ai(f"Critical error in trading loop: {e}", traceback.format_exc(), db=db)
            time.sleep(60)

def main():
    logger.info("=" * 60)
    logger.info("  Crypto Trading Bot v3.2 - Futures & Margin Safety")
    logger.info("=" * 60)
    config = load_config()

    db = DBHandler(os.environ.get('DATABASE_URL', 'sqlite:///database/tradingbot.db'))
    exchange = ExchangeHandler(config)
    exchange.ensure_one_way_position_mode()     # engine-only; was inside the constructor
    notifier = TelegramNotifier(config, exchange=exchange)

    # The dashboard normally runs as its own gunicorn service (see wsgi.py and
    # signaldeck-web.service). Set SERVE_DASHBOARD=1 to run it in-process for
    # local development instead.
    if os.environ.get('SERVE_DASHBOARD') == '1' and config['system'].get('dashboard_port'):
        threading.Thread(
            target=start_dashboard,
            args=(config['system']['dashboard_port'], db, config['system'].get('dashboard_password', 'admin')),
            kwargs={'exchange': exchange, 'notifier': notifier},
            daemon=True
        ).start()
        logger.info("Dashboard served in-process (development mode).")

    # Start Telegram background polling thread for instant responses
    def telegram_poller():
        while True:
            try:
                if notifier:
                    notifier.poll_link_requests(db)
            except Exception as e:
                logger.error(f"Telegram poller error: {e}")
            time.sleep(3)
            
    threading.Thread(target=telegram_poller, daemon=True, name="TelegramPoller").start()
    logger.info("Telegram background polling started (3s interval).")

    trading_loop(config, db, exchange, notifier)

if __name__ == "__main__":
    main()

