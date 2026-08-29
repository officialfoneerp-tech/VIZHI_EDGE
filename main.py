import os
import time
import yaml
import logging
from dotenv import load_dotenv
import threading

load_dotenv()
os.makedirs("logs", exist_ok=True)
os.makedirs("database", exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.FileHandler("logs/bot.log"), logging.StreamHandler()]
)
logger = logging.getLogger(__name__)

from dashboard.app import start_dashboard
from core.exchange_handler import ExchangeHandler
from core.strategy import Strategy
from core.risk_manager import RiskManager
from database.db_handler import DBHandler
from core.notifier import TelegramNotifier

def load_config():
    with open("config.yaml", "r") as f: return yaml.safe_load(f)

class _ScopedDB:
    """Passes a DBHandler through to the risk manager with every trade lookup
    pinned to one user, and to that user's real mean-reversion positions only.

    This is a safety boundary, not a convenience. RiskManager calls
    db.get_open_trades() with no arguments, and an unscoped call would hand
    user A's positions to user B's exchange connection — which would try to
    close positions that do not exist on that account.

    The strategy filter matters just as much. Momentum positions carry no
    stop and are held to a rebalance clock, and paper positions do not exist
    on Binance at all; letting the mean-reversion manager see either would
    have it place stops against them, or "reconcile" them closed the instant
    it found no matching position on the exchange.
    """

    def __init__(self, db, user_id):
        self._db = db
        self._uid = user_id

    def get_open_trades(self, user_id=None):
        return [t for t in self._db.get_open_trades(user_id=self._uid)
                if (getattr(t, 'strategy', None) or 'mean_reversion') == 'mean_reversion'
                and not getattr(t, 'is_paper', False)]

    def get_daily_loss(self):
        return self._db.get_daily_loss(user_id=self._uid)

    def __getattr__(self, name):
        return getattr(self._db, name)


def trading_loop(config, db, exchange, strategy, risk_manager, notifier):
    logger.info("Starting multi-user trading loop...")
    trading_pairs = config.get('trading_pairs', [config.get('trading_pair', 'BTC/USDT')])
    timeframe = config['timeframe']
    htf_timeframe = config.get('htf_timeframe', '1h')
    untracked_alerted = {}   # (user_id, symbol) -> day already alerted

    from core.indicators import Indicators
    from core.user_runtime import RuntimeRegistry
    from core import momentum
    from core.momentum import MomentumPortfolio
    from core import supply_demand as sd_mod
    from core.supply_demand import SupplyDemand
    from datetime import datetime, timezone as tz
    registry = RuntimeRegistry(config)
    portfolio = MomentumPortfolio(config)
    sd = SupplyDemand(config)

    while True:
        try:
            cycle_start = time.time()
            cycle_day = time.strftime('%Y-%m-%d')
            bot_state = db.get_bot_state()          # global kill switch (admin)

            # Who should be trading this cycle
            runtimes = registry.sync(db)

            # Pick up anyone who sent their link code to the Telegram bot, or
            # asked it a question (/today, /open, /status).
            if notifier:
                notifier.poll_link_requests(db)
                # Yesterday's card, once, after the UTC day rolls over. The
                # last-sent date lives in the database, so neither a restart
                # nor an engine that was down at midnight can double-send.
                notifier.maybe_send_daily_reports(
                    db, balances={rt.user_id: rt.wallet_balance
                                  for rt in runtimes if not rt.paper})

            # ---------- 1. Market data: fetched ONCE, shared by everyone ----------
            market = {}          # pair -> {'df':..., 'htf':..., 'price':.., 'atr':..}
            for pair in trading_pairs:
                try:
                    df = exchange.fetch_ohlcv(pair, timeframe, limit=250)
                    if df is None or len(df) < 200:
                        continue
                    df = Indicators.add_all_indicators(df, config['strategy'])
                    htf_df = exchange.fetch_ohlcv_cached(pair, htf_timeframe, limit=200)
                    last = df.iloc[-1]
                    price = float(last['close'])
                    atr = float(last['atr'])
                    market[pair] = {
                        'df': df, 'htf': htf_df, 'last': last,
                        'price': price, 'atr': atr,
                        'atr_pct': (atr / price * 100) if price > 0 else 0,
                    }
                except Exception as e:
                    logger.error(f"[{pair}] market data error: {e}")
                    continue

            latest_candles = {p: m['last'] for p, m in market.items()}

            # ---------- 2. Per-user management and execution ----------
            for rt in runtimes:
                uid = rt.user_id
                try:
                    rt.refresh_balances()
                    scoped = _ScopedDB(db, uid)

                    # Positions this user's bot opened are always managed, even
                    # when their bot is stopped or the platform is paused —
                    # the registry keeps a runtime alive for anyone holding one.
                    #
                    # This runs for momentum users too, and must stay ahead of
                    # the momentum branch below. `scoped` only ever yields real
                    # mean-reversion rows, so for a momentum user it manages
                    # exactly the positions their old strategy left behind.
                    # Skipping it would abandon those: no stop management, no
                    # exit ever recorded, the row stuck OPEN for good.
                    rt.risk_manager.manage_open_positions(
                        rt.exchange, scoped, latest_candles, rt.strategy, notifier)

                    # Close DB rows whose position has left the exchange
                    rt.risk_manager.reconcile_open_trades(rt.exchange, scoped, notifier,
                                                          strategy=rt.strategy)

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
                    if (rt.settings.get('strategy_mode') or '') == 'supply_demand':
                        tf_s = {'1m': 60, '5m': 300, '15m': 900, '30m': 1800,
                                '1h': 3600, '4h': 14400, '1d': 86400}.get(
                                    timeframe, 3600)

                        if not rt.settings.get('paper_mode', True):
                            # Real money. Settling resting orders and
                            # bracketing anything already open runs FIRST and
                            # unconditionally — a filled order with no stop
                            # must never wait on a permission check.
                            sd_mod.run_live(
                                sd, uid, db, market, rt.exchange,
                                rt.wallet_balance, notifier=notifier,
                                max_open=int(rt.config['risk'].get(
                                    'max_open_trades', 3)),
                                min_notional=float(rt.config['risk'].get(
                                    'min_trade_value', 5.0)),
                                can_enter=(bot_state != 'paused' and rt.can_enter))
                            continue
                        # Exits ALWAYS run, before any permission check. Gating
                        # this behind can_enter would strand an open book with
                        # no stop, no target and no exit ever recorded the
                        # moment a user stops their bot or a subscription
                        # lapses — the same trap the mean-reversion path above
                        # is deliberately ordered to avoid.
                        sd_closed = sd_mod.manage_paper(
                            sd, uid, db, market, notifier, timeframe_s=tf_s)
                        if bot_state == 'paused' or not rt.can_enter:
                            continue
                        equity = db.paper_momentum_equity(
                            uid, sd.paper_start_equity, strategy='supply_demand')
                        if equity <= 0:
                            logger.warning(f"[user {uid}][SD] paper account busted")
                            continue
                        sd_mod.run_paper(
                            sd, uid, db, market, equity, notifier=notifier,
                            timeframe_s=tf_s, closed=sd_closed,
                            max_open=int(rt.config['risk'].get('max_open_trades', 3)))
                        continue

                    # ---- momentum users take a different path from here ----
                    # It is a portfolio decision across every pair at once on a
                    # fixed clock, so none of the per-pair signal machinery
                    # below applies to them.
                    if (rt.settings.get('strategy_mode') or 'mean_reversion') == 'momentum':
                        paper = bool(rt.settings.get('paper_mode', True))
                        key = f'momentum_last_rebalance_{uid}'
                        # An account that may no longer open positions still
                        # has to have its book wound down on the next
                        # rebalance. Skipping outright would leave momentum
                        # positions with nobody to close them and DB rows that
                        # never record an exit.
                        winding_down = bot_state == 'paused' or not rt.can_enter
                        if winding_down and not db.get_open_trades(
                                user_id=uid, include_paper=True):
                            continue
                        if not portfolio.due(db.get_meta(key)):
                            continue
                        if paper:
                            # Not limited by the real wallet — a paper account
                            # sized off $0.47 would tell us nothing. Compounds
                            # on realised paper PnL so drawdown shows up.
                            equity = db.paper_momentum_equity(
                                uid, portfolio.paper_start_equity)
                        else:
                            equity = rt.wallet_balance or rt.available_balance
                        # Equity only sizes NEW legs. A wind-down closes and
                        # opens nothing, so a zero balance must not stop it —
                        # that would be the very case (busted account, revoked
                        # key) where the book most needs closing.
                        if equity <= 0 and not winding_down:
                            logger.warning(
                                f"[user {uid}][momentum] no equity to size a "
                                f"rebalance from (${equity:.2f})"
                                + (" — the paper account has busted" if paper else ""))
                            continue
                        # Stamp the clock BEFORE rebalancing. If a rebalance
                        # throws half way through, the per-user try/except
                        # catches it and the next 60s cycle would otherwise
                        # find the clock still due and re-enter on top of legs
                        # it had already opened.
                        db.set_meta(key, datetime.now(tz.utc).isoformat())
                        momentum.rebalance(
                            portfolio, uid, db, market, equity,
                            paper=paper, exchange=rt.exchange, notifier=notifier,
                            close_only=winding_down,
                            min_notional=float(rt.config['risk'].get(
                                'min_trade_value', 5.0)))
                        continue

                    # Mean reversion places real orders through execute_trade
                    # and has no simulated path. A paper account reaching here
                    # would log exchange errors every cycle while appearing to
                    # run — the same trap as a green state the bot cannot act
                    # on. Say so once a cycle instead.
                    if rt.settings.get('paper_mode'):
                        logger.warning(
                            f"[user {uid}] mean reversion has no paper mode — "
                            f"this account is set to paper, so nothing will "
                            f"trade. Choose Momentum or Supply & Demand for "
                            f"paper, or switch this account to real money.")
                        continue

                    open_pairs = [t.pair for t in db.get_open_trades(user_id=uid)]
                    # Symbols the bot must keep its hands off this cycle.
                    # Binance one-way mode nets everything per symbol, so an
                    # entry order on a symbol the user already holds manually
                    # would REDUCE or CLOSE their position instead of opening
                    # an independent one.
                    hands_off = set()
                    for orphan in rt.exchange.get_untracked_positions(open_pairs):
                        sym = orphan['symbol'].replace(':USDT', '')
                        hands_off.add(sym)
                        hands_off.add(sym.replace('/', ''))
                        key = (uid, orphan['symbol'])
                        msg = (f"[user {uid}] UNTRACKED POSITION {orphan['symbol']}: "
                               f"notional ${orphan['notional']:.2f}, "
                               f"uPnL ${orphan['unrealized']:+.2f} — no bot-managed stop.")
                        logger.critical(msg)
                        if notifier and untracked_alerted.get(key) != cycle_day:
                            notifier.notify_alert(msg, 'critical')
                            untracked_alerted[key] = cycle_day

                    # Managing is done; opening new positions needs permission
                    if bot_state == 'paused' or not rt.can_enter:
                        continue

                    committed_margin = 0.0
                    for pair, m in market.items():
                        try:
                            if pair in hands_off or pair.replace('/', '') in hands_off:
                                logger.warning(f"[user {uid}][{pair}] skipped — an untracked "
                                               f"position exists on this symbol; entering would "
                                               f"modify it rather than open a new trade")
                                continue

                            signal = rt.strategy.generate_signal(m['df'], pair, htf_df=m['htf'])
                            if signal not in ('LONG', 'SHORT'):
                                continue

                            # These used to be silent. A signal that fires and
                            # then produces no trade, with nothing in the log,
                            # is indistinguishable from the bot being broken.
                            available = rt.available_balance - committed_margin
                            if available <= 0:
                                logger.warning(
                                    f"[user {uid}][{pair}] {signal} signal skipped — no free "
                                    f"margin (${rt.available_balance:.2f} available, "
                                    f"${committed_margin:.2f} committed this cycle). "
                                    f"Other positions are using it.")
                                continue

                            if not rt.risk_manager.can_open_new_trade(
                                    _ScopedDB(db, uid), signal, pair, available,
                                    equity=rt.wallet_balance):
                                # scoped, not raw: the limit this message is
                                # explaining counts real mean-reversion
                                # positions, so the number must match.
                                open_n = len(scoped.get_open_trades())
                                logger.warning(
                                    f"[user {uid}][{pair}] {signal} signal skipped by risk "
                                    f"rules — {open_n}/{rt.config['risk'].get('max_open_trades')} "
                                    f"bot positions open, ${available:.2f} available, "
                                    f"today's PnL ${db.get_daily_loss(user_id=uid):+.2f}")
                                continue

                            if not rt.exchange.setup_futures_symbol(pair, m['atr_pct']):
                                logger.warning(f"[user {uid}][{pair}] leverage setup failed — skipping")
                                continue

                            # The bracket is a function of the entry price, so
                            # hand it over and let execute_trade rebuild it
                            # from the price actually filled.
                            is_mr = config['strategy'].get('strategy_mode') == 'mean_reversion'
                            ema_long = float(m['last']['ema_long'])
                            atr = m['atr']

                            def bracket(entry, _s=signal, _mr=is_mr, _atr=atr, _ema=ema_long):
                                if _mr:
                                    return rt.risk_manager.calculate_sl_tp_mr(_s, entry, _atr, _ema)
                                return rt.risk_manager.calculate_sl_tp(_s, entry, _atr)

                            sl, tp = bracket(m['price'])

                            trade = rt.exchange.execute_trade(
                                signal, pair, rt.config['risk'], m['last'],
                                stop_loss=sl, take_profit=tp,
                                cached_balance=available,
                                wallet_balance=rt.wallet_balance,
                                bracket_fn=bracket)
                            if not trade:
                                logger.warning(f"[user {uid}][{pair}] {signal} signal did not "
                                               f"become a trade — see the reason above")
                                continue

                            trade['user_id'] = uid
                            leverage = rt.exchange.get_leverage(pair)
                            committed_margin += (trade['amount'] * trade['entry_price']) / leverage
                            db.log_trade(trade)
                            logger.info(f"[user {uid}][{pair}] ✅ {signal} opened: {trade['id']}")
                            if notifier:
                                notifier.notify_trade_open(
                                    trade, "DRY RUN" if rt.exchange.dry_run else "LIVE",
                                    db=db, balance=rt.wallet_balance)
                        except Exception as e:
                            logger.error(f"[user {uid}][{pair}] execution error: {e}")
                            continue
                except Exception as e:
                    # One user's failure must never stop the others trading
                    logger.error(f"[user {uid}] cycle failed: {e}")
                    continue

            # Heartbeat for dashboard "last scan" indicator
            db.set_meta('last_cycle', datetime.now(tz.utc).isoformat())

            if bot_state == 'paused':
                logger.info("Bot is paused (Managing open positions only). Sleeping 60s...")

            # Smart sleep: maintain consistent 60s cadence regardless of scan duration
            elapsed = time.time() - cycle_start
            sleep_time = max(0, 60 - elapsed)
            if elapsed > 60:
                logger.warning(f"Cycle took {elapsed:.1f}s (>60s). No sleep, starting next cycle immediately.")
            time.sleep(sleep_time)

        except Exception as e:
            logger.error(f"Critical error in trading loop: {e}", exc_info=True)
            time.sleep(60)

def main():
    logger.info("=" * 60)
    logger.info("  Crypto Trading Bot v3.2 - Futures & Margin Safety")
    logger.info("=" * 60)
    config = load_config()

    db = DBHandler(os.environ.get('DATABASE_URL', 'sqlite:///database/tradingbot.db'))
    exchange = ExchangeHandler(config)
    strategy = Strategy(config)  # Pass full config here!
    risk_manager = RiskManager(config['risk'])
    notifier = TelegramNotifier(config, exchange=exchange)

    # The dashboard normally runs as its own gunicorn service (see wsgi.py and
    # signaldeck-web.service). Set SERVE_DASHBOARD=1 to run it in-process for
    # local development instead.
    if os.environ.get('SERVE_DASHBOARD') == '1' and config['system'].get('dashboard_port'):
        threading.Thread(
            target=start_dashboard,
            args=(config['system']['dashboard_port'], db, config['system'].get('dashboard_password', 'admin')),
            kwargs={'exchange': exchange, 'risk_manager': risk_manager, 'notifier': notifier},
            daemon=True
        ).start()
        logger.info("Dashboard served in-process (development mode).")

    trading_loop(config, db, exchange, strategy, risk_manager, notifier)

if __name__ == "__main__":
    main()
