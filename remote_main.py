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
            pair_meta = {p['symbol']: {'vol': p.get('volume', 0), 'rank': i+1} for i, p in enumerate(active_pairs)} if active_pairs else {}
            
            if not trading_pairs:
                logger.error("No tradeable pairs discovered. Skipping cycle.")
                time.sleep(10)
                continue
                
            market = {}          # pair -> {'df':..., 'htf':..., 'price':.., 'atr':..}
            
            def fetch_market_data(pair, p_meta, universe_size):
                try:
                    # Cache the primary timeframe for 55 seconds to halve the API load 
                    # since cycle is 30s, and binance futures limits to 2400 weight/min.
                    # 500 pairs * 2 timeframes * 2 weight = 2000 weight per cycle (4000/min).
                    df = exchange.fetch_ohlcv_cached(pair, timeframe, limit=250, max_age_s=55)
                    if df is None or len(df) < 200:
                        return pair, None
                    df = Indicators.add_all_indicators(df, config['strategy'])
                    htf_df = exchange.fetch_ohlcv_cached(pair, htf_timeframe, limit=200)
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


            with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
                u_size = len(trading_pairs)
                futures = {executor.submit(fetch_market_data, p, pair_meta.get(p, {}), u_size): p for p in trading_pairs}
                for future in concurrent.futures.as_completed(futures):
                    pair, result = future.result()
                    if result:
                        market[pair] = result

            market_fetch_time = time.time() - cycle_start
            logger.info(f"Market data fetched in {market_fetch_time:.1f}s")
            
            latest_candles = {p: m['last'] for p, m in market.items()}

            # ---------- 2. Per-user management and execution ----------
            for rt in runtimes:
                uid = rt.user_id
                try:
                    rt.reconcile_startup(db, notifier=notifier)
                    rt.refresh_balances()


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
                                res = sd_mod.run_live(
                                    s_inst, uid, db, market, rt.exchange,
                                    rt.wallet_balance, notifier=notifier,
                                    max_open=int(rt.config['risk'].get('max_open_trades', 3)),
                                    min_notional=float(rt.config['risk'].get('min_trade_value', 5.0)),
                                    can_enter=run_can_enter,
                                    strategy_name=s_name)
                                if res and res.get('safe_mode_trigger'):
                                    trigger = res['safe_mode_trigger']
                                    if rt.health_status != 'SAFE':
                                        rt._trigger_safe_mode(trigger, f"Runtime triggered: {trigger}", notifier, db)

                            else:
                                sd_closed = sd_mod.manage_paper(
                                    s_inst, uid, db, market, notifier, timeframe_s=tf_s, strategy_name=s_name)
                                    
                                if run_can_enter:
                                    equity = db.paper_momentum_equity(
                                        uid, s_inst.paper_start_equity, strategy=s_name)
                                    if equity <= 0:
                                        logger.warning(f"[user {uid}][{s_name}] paper account busted")
                                    else:
                                        sd_mod.run_paper(
                                            s_inst, uid, db, market, equity, notifier=notifier,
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

