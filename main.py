import json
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
from core.market_validation import MarketValidation
from core.eval_counter import EvalCounter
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

# Strategies whose REAL-MONEY entries stay off until an operator switches them
# on. Paper entries are unaffected, and so is everything that is not an entry:
# a live position or resting order of such a strategy is managed like any
# other. Adaptive was switched on by the owner on 2026-10-17, with the
# reversal modes off (core/adaptive_strategy.py, adaptive.disabled_modes).
# Supply & Demand V1 and V2 were switched OFF for real money on 2026-11-21,
# on the owner's instruction to stop live losses: a 159-day replay of this
# engine on 78 Gate.io pairs, at a 3-slot account's limits, lost with every
# entry rule a live order can actually get (V1 100 USDT -> 12 as it traded,
# -> 43 fill-or-cancel; V2 -> 40 / -> 67). Both keep running on paper, now
# filled the way live would fill them, so the paper record is the evidence to
# switch one back on with: add it to LIVE_ENABLED_STRATEGIES, here and in the
# dashboard. On 2026-11-23 the owner switched Supply & Demand V1 back on for
# a live test, knowing the replay (fill-or-cancel entries stay); V2 stays off.
# What an account with no saved strategy runs - the dashboard's default too.
# 2026-11-26: one Supply & Demand strategy. V2 was retired on the owner's
# instruction (it ran the same way and earned less per trade on paper); a
# saved 'supply_demand_v2' is read as V1 below, and the V2 engine stays
# registered ONLY so a row it already opened is still managed and closed.
DEFAULT_STRATEGY = 'supply_demand'

# A saved strategy name that is no longer offered runs as the one that
# replaced it. Applied where the active strategy is read, so nothing has to
# be migrated in the database for an account to keep trading.
STRATEGY_ALIASES = {'supply_demand_v2': 'supply_demand'}

LIVE_OPT_IN_STRATEGIES = frozenset({'adaptive', 'supply_demand', 'gold_oil'})
LIVE_ENABLED_STRATEGIES = frozenset({'adaptive', 'supply_demand'})

# Strategies whose entries are sized from the account's own "Risk per trade
# (%)" when it has a usable one. Named one by one: a strategy that is not here
# - Adaptive - keeps its own risk_percent whatever the account has set.
PER_USER_RISK_STRATEGIES = frozenset({'supply_demand', 'supply_demand_v2'})
# Strategies whose PAPER book is kept by the corrected rules: a stop reached on
# the fill bar is booked, every entry risks its own % and is never shrunk,
# margin is worked out at the live leverage and capped over all open
# positions, and a close says its R. The other strategies' paper books are as
# they always were.
PAPER_BOOK_STRATEGIES = frozenset({'adaptive'})

# (user, strategy) -> the held pairs whose candles were last fetched outside
# the scan for paper management, so the log says when that list changes
# rather than every cycle.
_HELD_OUTSIDE_SCAN = {}


def paper_margin_leverage(exchange):
    """The leverage a paper position's margin is worked out at.

    Delegates to the shared implementation so the live engine and the
    paper-forward tool can never size margin at different leverage."""
    from core.exchange_handler import margin_leverage_for
    return margin_leverage_for(exchange)


def _fill_bar_ran_stop(t, df, timeframe_s):
    """Did the bar a paper position filled on reach its stop? From the candles
    alone - nothing here reads the row's metadata.

    The fill bar is the last candle that had closed when the row was written,
    which is exactly the bar manage_paper() refuses to judge. It is only taken
    when the row was written inside the bar that followed it; a frame that
    holds no such candle answers False, as does anything that cannot be read.
    """
    from datetime import timedelta
    try:
        et = getattr(t, 'entry_time', None)
        if df is None or et is None or not t.stop_loss or not len(df):
            return False
        # The stop the position was opened with. Once manage_paper() has moved
        # the stop to break-even it sits AT the entry, which the fill bar
        # traded through by definition - judged against that, every protected
        # winner was closed at its entry as a 'Stop Loss'.
        stop = float(getattr(t, 'original_stop_loss', None) or t.stop_loss)
        if et.tzinfo:
            et = et.replace(tzinfo=None)
        step = timedelta(seconds=timeframe_s)
        for j in range(len(df) - 1, -1, -1):
            bar_close = df['timestamp'].iloc[j] + step
            if getattr(bar_close, 'tzinfo', None) is not None:
                bar_close = bar_close.replace(tzinfo=None)
            if bar_close > et:
                continue
            if et >= bar_close + step:
                return False
            if t.side == 'LONG':
                return float(df['low'].iloc[j]) <= stop
            return float(df['high'].iloc[j]) >= stop
        return False
    except Exception:
        return False


def settle_paper_fill_bar_stops(strategy, user_id, db, market, notifier, strategy_name,
                                timeframe_s=3600):
    """Close, at its stop, a paper position whose stop was reached on the very
    bar its entry filled on.

    A resting order fills partway through a bar and the rest of that bar can
    run on through the stop. The strategy says so on the signal
    (`stop_hit_on_fill_bar`, kept in the row's signal_metadata), but the paper
    path opens whatever it is handed and manage_paper() never judges a
    position's entry bar - so the position would stay open as if the stop had
    held, and could go on to book a win a real account never saw.

    The flag is not the only witness: the candles in hand are read as well
    (_fill_bar_ran_stop), so a row whose metadata is missing or unreadable
    is still settled.

    Booked exactly as manage_paper() books a stop: the stop price, the same
    fee, 'Stop Loss', the same cooldown and the same card. It is found from the
    row, not from memory, so a restart between the open and this close simply
    settles it on the next cycle. Returns the pairs closed.
    """
    import json
    from core.supply_demand import TAKER_FEE, paper_r_multiple
    closed = []
    for t in db.get_open_trades(user_id=user_id, include_paper=True):
        if getattr(t, 'strategy', None) != strategy_name or not getattr(t, 'is_paper', False):
            continue
        if not t.stop_loss:
            continue
        try:
            meta = json.loads(getattr(t, 'signal_metadata', None) or '{}')
        except (TypeError, ValueError):
            meta = {}
        flagged = isinstance(meta, dict) and meta.get('stop_hit_on_fill_bar') is True
        # The flag is one field of the JSON written with the row. A row whose
        # metadata was lost, cut short or never written used to be passed over
        # here without a word, and its loss was never booked. The candles say
        # the same thing and do not depend on it.
        seen = False if flagged else _fill_bar_ran_stop(t, (market.get(t.pair) or {}).get('df'), timeframe_s)
        if not (flagged or seen):
            continue
        if not flagged:
            logger.warning(f"[user {user_id}][{strategy_name} PAPER] trade #{t.id} {t.pair}: its fill bar "
                           f"reached the stop and the row does not say so - booked from the candles")
        direction = 1.0 if t.side == 'LONG' else -1.0
        gross = (t.stop_loss - t.entry_price) * t.amount * direction
        fees = (t.entry_price + t.stop_loss) * t.amount * TAKER_FEE
        row = db.close_trade(t.id, t.stop_loss, gross - fees, 'Stop Loss', fees=fees)
        strategy.start_cooldown(user_id, t.pair, (market.get(t.pair) or {}).get('df'))
        closed.append(t.pair)
        r = paper_r_multiple(t, gross - fees)
        logger.info(f"[user {user_id}][{strategy_name} PAPER] {t.pair} stopped on its fill bar "
                    f"@ {t.stop_loss:.6g}, PnL ${gross - fees:+.4f}" + ("" if r is None else f" ({r:+.2f}R)"))
        if notifier and row:
            notifier.notify_trade_close(row, gross - fees, 'Stop Loss', 'PAPER', db=db)
    return closed


def _account_entry_budget(rt, db, strategy, *, max_open,
                          max_same_side_positions,
                          max_total_stop_risk_pct, equity, paper):
    """Read the runtime's account-wide budget, with a safe fallback.

    Test/legacy runtimes may not implement it; the engine still gets the
    strategy-level values instead of crashing the account's cycle.
    """
    fn = getattr(rt, 'account_entry_budget', None)
    if callable(fn):
        return fn(db, strategy, max_open=max_open,
                  max_same_side_positions=max_same_side_positions,
                  max_total_stop_risk_pct=max_total_stop_risk_pct,
                  equity=equity, paper=paper)
    return {'ok': True, 'reason': None, 'other_positions': 0,
            'other_pending': 0, 'max_open': max_open,
            'max_same_side': max_same_side_positions,
            'max_total_stop_risk_pct': max_total_stop_risk_pct}


def settle_paper_funding_books(db, user_id, engines, config=None):
    """Book every pending funding settlement for this account's paper books.

    V13 booked none: the engine had no funding step at all, so every paper
    perp book was optimistic by exactly the funding it would have paid
    (audit defect H1). Settlement evidence comes from the venue's public
    funding-rate history per pair (`core.paper_funding`), never from an
    assumed grid, and a missing evidence source is reported, never booked as
    zero.

    Runs once per account per cycle. It is bounded, cached by the schedule
    service and never raises into the trading loop: a funding outage must not
    stop exits.
    """
    if config is not None and not bool((config.get('paper') or {}).get(
            'funding_settlement', True)):
        return {}
    # A05: settlement is venue I/O, so it runs on the funding worker thread.
    # The trading loop only enqueues (O(1), no lock held across a request).
    # V16.5 round-2 (audit N5): pass the config so paper.funding_budget_s can
    # actually reach the worker from the engine's call sites.
    worker = funding_worker(config=config, db=db)
    if worker is None:
        return {}
    try:
        books = [b['strategy'] for b in
                 db.books_needing_financials(user_id)] or []
    except Exception as e:                       # noqa: BLE001 - reported
        logger.warning(f"[user {user_id}] funding settlement skipped: {e}")
        return {}
    out = {}
    for strategy in books:
        queued = False
        try:
            queued = worker.enqueue(user_id, strategy)
        except Exception as e:                   # noqa: BLE001 - reported
            logger.warning(f"[user {user_id}][{strategy}] funding enqueue "
                           f"failed: {e}")
        out[strategy] = {'queued': bool(queued)}
    return out


def enqueue_paper_funding_books(db, config=None):
    """Enqueue every paper book with open or recently closed funding work.

    V15: this is deliberately independent of the runtime roster. An account
    that is disabled, has no runtime, switched strategy or switched exchange
    still owes funding on its positions and its recent closes; those books
    must not disappear from settlement because a setting changed.
    """
    if config is not None and not bool((config.get('paper') or {}).get(
            'funding_settlement', True)):
        return {}
    try:
        books = db.paper_books_with_funding_work()
    except Exception as e:                       # noqa: BLE001 - reported
        logger.warning(f'funding settlement sweep skipped: {e}')
        return {}
    if not books:
        return {}
    worker = funding_worker(config=config, db=db)
    if worker is None:
        return {}
    out = {}
    for book in books:
        uid, strategy = int(book['user_id']), book['strategy']
        try:
            out[f'{uid}/{strategy}'] = bool(worker.enqueue(uid, strategy))
        except Exception as e:                   # noqa: BLE001 - reported
            logger.warning(f"[user {uid}][{strategy}] funding enqueue "
                           f"failed: {e}")
            out[f'{uid}/{strategy}'] = False
    return out


_FUNDING_WORKER = {'instance': None, 'config': None}


def funding_worker(config=None, db=None):
    """The process's single funding worker (started on first use).

    `db` is the engine's own handler. Falling back to `DBHandler()` with no
    path silently used `database/tradingbot.db` instead of the configured
    staging database; the worker then booked nothing where the engine and the
    verifier look.
    """
    global _FUNDING_WORKER
    try:
        from core.funding_worker import DEFAULT_BUDGET_S, FundingWorker
        inst = _FUNDING_WORKER['instance']
        if inst is None:
            if db is None:
                from database.db_handler import DBHandler
                db = DBHandler()
            # V16.5 (audit H1): the budget comes from the module default the
            # report already advertises. The literal 5.0 here silently
            # overrode it, because config.yaml has no `paper:` section.
            inst = FundingWorker(db, service=None,
                                 budget_s=float((config or {}).get(
                                     'paper', {}).get(
                                         'funding_budget_s',
                                         DEFAULT_BUDGET_S)),)
            inst.start()
            _FUNDING_WORKER['instance'] = inst
        return inst
    except Exception as e:                       # noqa: BLE001 - reported
        logger.warning(f'funding worker unavailable: {e}')
        return None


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
    from core.gold_oil import (GoldOil, run_paper as gold_oil_run_paper,
                               manage_paper as gold_oil_manage_paper)
    from datetime import datetime, timezone as tz
    
    market_validation = MarketValidation()
    registry = RuntimeRegistry(config)
    pair_manager = PairManager(exchange, config.get('pair_filter', {}))
    # Gate-native universes (2026-10-28): one PairManager per non-platform
    # venue, so a Gate user is ranked by GATE's own volume instead of the
    # Binance-ranked 500 intersected with what Gate lists. Created lazily on
    # the venue's first cycle; PairManager caches with its own refresh, so
    # the venue's load_markets + fetch_tickers run hourly, not per cycle.
    # Config: pair_filter.gate_native (default true; false = old behaviour).
    pair_filter_cfg = config.get('pair_filter', {})
    # Owner-named instruments (gold/oil, later stocks). They must reach a venue
    # even when the platform universe does not list them - Gate's CL/USDT has no
    # Binance twin, so the platform-intersection alone would silently drop it.
    included_pairs = [PairManager._norm(s)
                      for s in (pair_filter_cfg.get('include') or [])]
    gate_native = bool(pair_filter_cfg.get('gate_native', True))
    venue_managers = {}
    
    sd = SupplyDemand(config)
    sd_v2 = SupplyDemandV2(config)
    # Use V2 when its config section is present
    use_sd_v2 = bool(config.get('supply_demand_v2'))
    if use_sd_v2:
        logger.info("Supply & Demand V2 engine enabled")
    from core.adaptive_strategy import AdaptiveStrategy, STRATEGY_NAME as ADAPTIVE
    from core.strategy_access import strategy_allowed
    from core.strategy_lifecycle import (
        SOURCE_FILES, code_fingerprint, config_fingerprint, live_entries_allowed,
        load as load_lifecycle, runtime_profile_fingerprint,
    )
    active_config_hash = config_fingerprint(config)
    try:
        active_code_hashes = {name: code_fingerprint(name) for name in SOURCE_FILES}
    except OSError as exc:
        logger.error("Cannot fingerprint active trading sources: %s", type(exc).__name__)
        active_code_hashes = {}
    adaptive = AdaptiveStrategy(config)
    # Gold & Oil is a strategy of its own: its own engine, pairs and levels.
    # It never receives crypto pairs and Supply & Demand never receives gold
    # or oil. Paper only until the owner switches it on.
    gold_oil = GoldOil(config)
    if gold_oil.enabled:
        logger.info(f"Gold & Oil engine enabled for {', '.join(gold_oil.pairs)} "
                    f"({gold_oil.timeframe}, SL {gold_oil.sl_pct*100:g}% / "
                    f"TP {gold_oil.tp_pct*100:g}%)")

    gold_oil_pairs = set(gold_oil.pairs)

    # Actual strategy evaluations this cycle, per strategy. A wrapper records
    # every symbol the engine reads; this is NOT the downloaded dataset size
    # (a 500-pair download may lead to 40 judged setups).
    eval_seen = {}
    eval_cache = {}

    def strategy_market(market_data, s_name):
        """Gold/oil candles go only to the gold/oil engine - and it takes
        nothing else - so the two strategies can never trade one another's
        pairs, whatever the shared universe contains. The same dict object is
        returned when there is nothing to hide (the shared cache stays shared).
        The returned object counts which symbols the strategy actually reads.
        """
        seen = eval_seen.setdefault(s_name, set())
        key = (s_name, id(market_data))
        cached = eval_cache.get(key)
        if cached is not None:
            return cached
        # One wrapper per (strategy, market object) per cycle: the same cached
        # market handed to two users stays the same object (identity is part of
        # the single-build guarantee these tests pin), and its reads are
        # counted once.
        if s_name == 'gold_oil' or not gold_oil_pairs:
            wrapped = EvalCounter(market_data, seen)
        elif not any(p in market_data for p in gold_oil_pairs):
            wrapped = EvalCounter(market_data, seen)
        else:
            wrapped = EvalCounter({p: m for p, m in market_data.items()
                                   if p not in gold_oil_pairs}, seen)
        eval_cache[key] = wrapped
        return wrapped

    # The ONE place a strategy name becomes the code that runs it. A name that
    # is not here runs nothing at all: it is never handed to another
    # strategy's engine, because that engine would manage - and could close -
    # positions it knows nothing about.
    engines = {'supply_demand': sd, 'supply_demand_v2': sd_v2, ADAPTIVE: adaptive,
               'gold_oil': gold_oil}
    unknown_logged = set()       # (user_id, name) already warned about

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
        # Adaptive counts every row a setup ever produced, whatever became of
        # it: still resting, filled, cancelled by the TTL, rejected by the
        # exchange, never confirmed placed. A running engine judges a bar once
        # and so never returns to a setup it has acted on; a restart inside
        # the hour forgets the bar and judges it again. Counting only filled
        # rows (the query above, which the S&D engines keep) would let that
        # second look re-place an order that was cancelled or refused the
        # first time. Its own (_ADP_) keys only; the rest are ignored.
        acted_on = session.execute(text("""
            SELECT is_paper, zone_key, COUNT(*)
            FROM trades
            WHERE zone_key LIKE :tag
            GROUP BY is_paper, zone_key
        """), {'tag': '%ADP%'}).fetchall()
        adaptive.hydrate_zone_fills(acted_on)
        # Adaptive's cooldowns are held in memory, so a restart forgot which
        # pairs had just exited - and with that, for the paper replay, which
        # setups formed while a position was still open. Rebuilt from each
        # pair's latest exit. In its own try: a failure here must neither
        # look like, nor undo, the hydration above.
        try:
            exits = session.execute(text("""
                SELECT user_id, pair, MAX(exit_time)
                FROM trades
                WHERE strategy = :name AND status = 'CLOSED' AND exit_time IS NOT NULL
                GROUP BY user_id, pair
            """), {'name': ADAPTIVE}).fetchall()
            logger.info(f"Adaptive cooldowns rebuilt from {adaptive.hydrate_cooldowns(exits, timeframe)} pair exit(s)")
        except Exception as e:
            logger.error(f"Failed to rebuild Adaptive cooldowns: {e}")
    except Exception as e:
        logger.error(f"Failed to hydrate zone fills: {e}")
    finally:
        session.close()

    while True:
        try:
            cycle_start = time.time()
            cycle_day = datetime.now(tz.utc).strftime('%Y-%m-%d')
            eval_seen.clear()
            eval_cache.clear()
            try:
                gold_oil._cycle_seen.clear()
            except Exception:
                pass
            bot_state = db.get_bot_state()          # global kill switch (admin)

            # Who should be trading this cycle
            runtimes = registry.sync(db)

            # Funding settlement is account-wide and independent of the
            # runtime roster: disabled, closed-only and exchange-switched
            # books still carry outstanding obligations (V15).
            try:
                enqueue_paper_funding_books(db, config)
            except Exception as e:               # noqa: BLE001 - reported
                logger.warning(f'funding settlement sweep failed: {e}')

            # (Messages and button presses to the bot are read by the
            # TelegramPoller thread, not here.)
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
            # A strategy that reads the market as a whole (Adaptive's leader
            # filter) is judged against ONE leader pair. If the ranked
            # universe did not include it - a missing ticker that cycle, a
            # filter, the cap - the filter reads "leader data unavailable"
            # and holds every entry: a total silence that looks like the
            # strategy having nothing to do. Fetch the leader explicitly.
            # Only when an account is actually running Adaptive this cycle:
            # the leader is that strategy's input, not a trading pair, and
            # every other account must not pay for it.
            _adaptive_running = (ADAPTIVE in {
                (getattr(rt, 'settings', {}) or {}).get('strategy_mode')
                for rt in runtimes} or config.get('strategy_mode') == ADAPTIVE)
            _leader_pair = getattr(adaptive, 'mf_leader', None) if _adaptive_running else None
            if _leader_pair and _leader_pair not in trading_pairs:
                trading_pairs = list(trading_pairs) + [_leader_pair]
                logger.warning(f"market leader {_leader_pair} was not in the ranked "
                               f"universe - fetched explicitly so the Adaptive "
                               f"leader filter can read it")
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
                if not market_validation.guard(src, pair):
                    return pair, None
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
                    kind = market_validation.note_error(src, pair, e)
                    if kind != 'unsupported':
                        logger.error(f"[{pair}] market data error: {e}")
                    return pair, None


            def build_market(src, pairs, workers=5):
                """The shared market-data dict, sourced from `src`.

                Identical to the inline loop this replaces: the same default
                worker count, the same completion handling, the same
                skip-on-None filter. A venue that throttles harder than the
                platform's gets fewer workers, never more.

                Every pair's entry also carries the venue that produced it
                (`exchange`), so a trade or signal row written from this data
                records WHERE its candles came from. Prices, stops and
                notional rules are venue-native; a row without provenance is
                a row nobody can reconcile.
                """
                venue = getattr(src, 'exchange_id', None) or str(
                    config.get('exchange', 'binance'))
                out = {}
                with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
                    u_size = len(pairs)
                    futures = {executor.submit(fetch_market_data, src, p, pair_meta.get(p, {}), u_size): p for p in pairs}
                    for future in concurrent.futures.as_completed(futures):
                        pair, result = future.result()
                        if result:
                            try:
                                result['exchange'] = venue
                            except TypeError:
                                pass          # a read-only mapping is still usable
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
                    # Gate-native first: the venue's own ranked universe
                    # (its PairManager, capped at this venue's pair cap),
                    # narrowed by tradable_market as the fail-closed filter.
                    # Falls back to the platform-ranked intersection when the
                    # native universe is empty (fetch failed) or the flag is
                    # off - data keeps flowing either way.
                    pairs = None
                    if gate_native:
                        mgr = venue_managers.get(ex_id)
                        if mgr is None:
                            mgr = PairManager(rt.exchange, dict(pair_filter_cfg,
                                                                max_pairs=NON_PLATFORM_MARKET_PAIR_CAP))
                            venue_managers[ex_id] = mgr
                        native = [p['symbol'] for p in (mgr.get_tradeable_pairs() or [])]
                        if native:
                            pairs = [p for p in native
                                     if p in tradable][:NON_PLATFORM_MARKET_PAIR_CAP]
                            logger.info(f"Universe for {ex_id}: native ranking "
                                        f"({len(native)} listed -> {len(pairs)} capped)")
                    if not pairs:
                        # Ranking order comes from trading_pairs (PairManager's
                        # ordered universe), NOT from market's key order - that is
                        # ThreadPoolExecutor completion order. Intersect first, cap
                        # second, so the cap keeps the best pairs the venue lists.
                        pairs = [p for p in trading_pairs
                                 if p in tradable][:NON_PLATFORM_MARKET_PAIR_CAP]
                    # Owner-named instruments are added even when the platform
                    # universe does not carry them. supports_symbol is the
                    # venue's own fail-closed answer; no key from another
                    # exchange is ever assumed.
                    supports = getattr(rt.exchange, 'supports_symbol', None)
                    # Same reason as the platform list above: the leader pair
                    # must be present on THIS venue too, or its Adaptive
                    # filter cannot read a trend and blocks every entry.
                    leader = (getattr(adaptive, 'mf_leader', None)
                              if _adaptive_running else None)
                    if (leader and leader not in pairs
                            and len(pairs) < NON_PLATFORM_MARKET_PAIR_CAP):
                        ok = supports(leader) if callable(supports) else (leader in tradable)
                        if ok:
                            pairs.append(leader)
                            logger.info(f"Universe for {ex_id}: +{leader} "
                                        f"(market leader for Adaptive)")
                    for p in included_pairs:
                        if p in pairs or len(pairs) >= NON_PLATFORM_MARKET_PAIR_CAP:
                            continue
                        ok = supports(p) if callable(supports) else (p in tradable)
                        if ok:
                            pairs.append(p)
                            logger.info(f"Universe for {ex_id}: +{p} (owner include list)")
                    t0 = time.time()
                    market_cache[ex_id] = build_market(rt.exchange, pairs,
                                                       workers=NON_PLATFORM_MARKET_WORKERS)
                    logger.info(f"Market data for {ex_id}: {len(market_cache[ex_id])} of "
                                f"{len(pairs)} pairs ({len(tradable)} tradable, capped at "
                                f"{NON_PLATFORM_MARKET_PAIR_CAP}) in {time.time() - t0:.1f}s")
                return market_cache[ex_id]

            # A paper position is closed by manage_paper() from the candles in
            # the market it is handed, and a pair this cycle's scan does not
            # list has none - so its position was never judged again, however
            # far past its stop or target the price went. Gate's market is the
            # 150 best-ranked of its tradable pairs: on 2026-10-18 a position
            # sat five days past its stop after its pair fell out of that 150.
            # For paper MANAGEMENT only, the candles of every pair the account
            # still holds an open paper position on are added - fetched once per
            # venue per cycle. Entries are still looked for on the scanned
            # pairs alone (run_paper is handed the unchanged market).
            held_fetched = {}

            def with_held(rt, base, uid, s_name):
                missing = sorted({t.pair for t in db.get_open_trades(user_id=uid, include_paper=True)
                                  if getattr(t, 'is_paper', False)
                                  and getattr(t, 'strategy', None) == s_name and t.pair not in base})
                key = (uid, s_name)
                if not missing:
                    _HELD_OUTSIDE_SCAN.pop(key, None)
                    return base
                ex_id = getattr(rt.exchange, 'exchange_id', platform_ex)
                src = exchange if ex_id == platform_ex else rt.exchange
                out = dict(base)                 # a new dict - the shared one is never changed
                for p in missing:
                    if (ex_id, p) not in held_fetched:
                        held_fetched[(ex_id, p)] = fetch_market_data(
                            src, p, pair_meta.get(p, {}), len(trading_pairs))[1]
                    if held_fetched[(ex_id, p)]:
                        out[p] = held_fetched[(ex_id, p)]
                if _HELD_OUTSIDE_SCAN.get(key) != tuple(missing):
                    _HELD_OUTSIDE_SCAN[key] = tuple(missing)
                    got = [p for p in missing if p in out]
                    logger.info(f"[user {uid}][{s_name}] paper positions on pairs outside this "
                                f"cycle's scan, managed from their own candles: {', '.join(got) or 'none'}"
                                + (f"; no candles for {', '.join(p for p in missing if p not in out)}"
                                   if len(got) < len(missing) else ''))
                return out

            market_fetch_time = time.time() - cycle_start
            logger.info(f"Market data fetched in {market_fetch_time:.1f}s")
            
            latest_candles = {p: m['last'] for p, m in market.items()}

            # ---------- 2. Per-user management and execution ----------
            for rt in runtimes:
                uid = rt.user_id
                try:
                    rt.reconcile_startup(db, notifier=notifier)
                    rt.refresh_balances()
                    # One equity point per live cycle, so the drawdown brake
                    # can tell trading from a deposit/withdrawal
                    # (database.equity_snapshots). Paper books use their own
                    # stake and never need it; an unreadable curve is skipped
                    # rather than recorded as a made-up baseline.
                    # Bookkeeping must never be able to stop a user's cycle:
                    # every attribute and every DB call here is optional, and
                    # the whole block including its condition is guarded. A
                    # snapshot that cannot be taken is skipped, not fatal.
                    try:
                        if not getattr(rt, 'paper', False) and \
                                not getattr(rt, 'credentialless', False):
                            _curve = db.realized_pnl_curve(uid)
                            if _curve is not None:
                                db.record_equity_snapshot(uid, rt.wallet_balance,
                                                          realized_total=sum(_curve))
                    except Exception as e:
                        logger.debug(f"[user {uid}] equity snapshot skipped: {e}")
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

                    # Daily loss limit: once today's realized real-money loss
                    # reaches the account's limit, no NEW entry for that
                    # account. can_enter only, like the checks above -
                    # positions and resting entries are still managed.
                    if rt.can_enter and rt.daily_loss_limit_reached(db):
                        rt.can_enter = False

                    # Losing-streak brake: the last N closed real trades all
                    # lost. A courtesy hold like the daily limit (entries
                    # only), but it catches slow bleeds that never trip a
                    # same-day percentage. Config: risk.losing_streak_limit
                    # (0 or absent = off). Fails open on bad data - it is not
                    # a safety gate.
                    if rt.can_enter and rt.losing_streak_reached(db):
                        rt.can_enter = False

                    # Peak-to-trough drawdown hold: catches a slow bleed that
                    # never trips the same-day limit. Entries only; management
                    # below still runs. Config: risk.max_drawdown_percent.
                    # Paper books are guarded below with their OWN start
                    # equity and strategy scope. Running the real-money form
                    # here (no start equity) made every paper account fail
                    # closed before its strategy was reached.
                    if (rt.can_enter and not rt.paper
                            and rt.peak_drawdown_limit_reached(
                                db, current_equity=getattr(rt, 'marked_equity', None))):
                        rt.can_enter = False

                    # ---- the user's own strategy ----
                    # A new account has no strategy saved. The dashboard shows
                    # it as Supply & Demand V2 and Start now saves that choice;
                    # the engine reads an unsaved one the same way. On real
                    # money, though, it opens nothing until a strategy has been
                    # saved: real orders only for a strategy someone chose.
                    strategy_saved = bool(rt.settings.get('strategy_mode'))
                    strat_mode = rt.settings.get('strategy_mode') or DEFAULT_STRATEGY
                    strat_mode = STRATEGY_ALIASES.get(strat_mode, strat_mode)
                    
                    # 1. First, find all strategies this user has open positions for
                    user_open_trades = db.get_open_trades(user_id=uid, include_paper=True)
                    open_strats = {getattr(t, 'strategy', None) for t in user_open_trades if getattr(t, 'strategy', None) in engines}

                    # A resting LIVE entry belongs to the strategy that placed
                    # it, exactly as an open position does: only that strategy's
                    # run_live settles its fill and brackets it. Left out, a
                    # strategy switch stranded the old strategy's entry orders -
                    # a later fill stayed PENDING with no stop.
                    live_pending = []
                    if not rt.settings.get('paper_mode', True):
                        live_pending = [t for t in db.get_pending_trades(user_id=uid)
                                        if not getattr(t, 'is_paper', False)]
                        open_strats |= {getattr(t, 'strategy', None) for t in live_pending
                                        if getattr(t, 'strategy', None) in engines}
                        if callable(getattr(type(db), 'get_pending_cleanup', None)):
                            open_strats |= {t.strategy for t in db.get_pending_cleanup(uid)
                                            if t.strategy in engines}

                    # 2. Add the active strategy to the list of strategies to run this cycle
                    strats_to_run = set(open_strats)
                    if strat_mode in engines:
                        strats_to_run.add(strat_mode)
                    elif strat_mode and (uid, strat_mode) not in unknown_logged:
                        # Fail closed: nothing is run for a name the registry
                        # does not know. Said once, not every cycle.
                        unknown_logged.add((uid, strat_mode))
                        logger.warning(f"[user {uid}] strategy '{strat_mode}' is not a strategy "
                                       f"this engine runs - no entries, nothing managed under it")
                    # The same for a row already on the books under such a
                    # name: no engine will manage it, and that needs a person.
                    for t in list(user_open_trades) + live_pending:
                        name = getattr(t, 'strategy', None)
                        if name not in engines and (uid, name, 'row') not in unknown_logged:
                            unknown_logged.add((uid, name, 'row'))
                            logger.warning(f"[user {uid}] trade #{t.id} {t.pair} belongs to strategy "
                                           f"'{name}', which this engine does not run - it is NOT "
                                           f"being managed")

                    # Pairs Adaptive must leave alone this cycle: the ones this
                    # account holds LIVE under another strategy, as a position
                    # or a resting entry. The exchange nets a symbol (one-way
                    # mode), so an Adaptive order there would shrink or flip
                    # that position rather than open its own. Passed every
                    # cycle, so it empties itself when they are gone.
                    live_rows = [t for t in list(user_open_trades) + live_pending
                                 if not getattr(t, 'is_paper', False)]
                    # Cross-strategy pair ownership, for EVERY strategy (2026-12-05).
                    # The exchange nets a symbol in one-way mode, so no strategy
                    # may open on a pair another strategy already holds live or
                    # has resting. This used to be special-cased for Adaptive
                    # only, which left every other pair of strategies free to
                    # collide on the same symbol. run_live also enforces this at
                    # the engine boundary; hiding the pairs here just saves the
                    # cycle from evaluating entries it must refuse.
                    foreign_owned = {}
                    for s_name in strats_to_run:
                        foreign_owned[s_name] = {
                            t.pair for t in live_rows
                            if getattr(t, 'strategy', None) != s_name}
                    if ADAPTIVE in strats_to_run:
                        # Defense in depth: Adaptive also refuses them inside
                        # its own entry path.
                        adaptive.set_blocked_pairs(uid, foreign_owned.get(ADAPTIVE, set()))

                    # The active strategy runs LAST. strats_to_run is a set, so
                    # the order used to vary from one engine start to the next;
                    # a loss booked by a strategy being wound down must be on
                    # the books before the active one's entry step re-checks
                    # the daily loss limit.
                    for s_name in sorted(strats_to_run, key=lambda s: s == strat_mode):
                        try:
                            is_active = (s_name == strat_mode)
                            tf_s = {'1m': 60, '5m': 300, '15m': 900, '30m': 1800,
                                    '1h': 3600, '4h': 14400, '1d': 86400}.get(timeframe, 3600)
                            
                            s_inst = engines.get(s_name)
                            if s_inst is None:
                                continue        # never another strategy's engine
                            live_mode = not rt.settings.get('paper_mode', True)
                            pending_cancel_reason = None
                            # This account's own risk %, for the strategies
                            # sized from it. None - always, for any other
                            # strategy - leaves sizing on the strategy's own.
                            user_risk = (getattr(rt, 'risk_percent', None)
                                         if s_name in PER_USER_RISK_STRATEGIES else None)

                            # If it's an old strategy, force can_enter=False so it only manages/closes
                            # existing trades and never opens new ones.
                            # Also enforce safety gate preconditions. The
                            # reason is kept, not just the boolean: when an
                            # account does not trade for days, "which gate"
                            # is the whole answer (core/entry_diagnostics.py).
                            # A gate never opens here - it only says why it
                            # held.
                            gate_reason = None
                            if not is_active:
                                run_can_enter, gate_reason = False, 'strategy_inactive'
                            elif bot_state == 'paused':
                                run_can_enter, gate_reason = False, 'paused'
                            elif not rt.can_enter:
                                run_can_enter, gate_reason = False, 'account_cannot_enter'
                            elif not rt.startup_preflight_complete:
                                run_can_enter, gate_reason = False, 'preflight_incomplete'
                            elif rt.health_status == 'SAFE':
                                run_can_enter, gate_reason = False, 'safe_mode'
                            else:
                                run_can_enter = True
                            # A Pro-only strategy opens nothing for an account
                            # that is not Pro right now (rt.pro is refreshed
                            # every cycle and is False whenever it could not
                            # be worked out). Entries only: what the account
                            # already holds is still managed below.
                            if run_can_enter and not strategy_allowed(s_name, getattr(rt, 'pro', False)):
                                run_can_enter, gate_reason = False, 'pro_required'
                            # Real-money entries of an opt-in strategy stay
                            # off until it is switched on. Entries only, again.
                            if (run_can_enter and live_mode and s_name in LIVE_OPT_IN_STRATEGIES
                                    and s_name not in LIVE_ENABLED_STRATEGIES):
                                run_can_enter, gate_reason = False, 'live_opt_in'
                            if run_can_enter and live_mode and not strategy_saved:
                                if (uid, 'unsaved') not in unknown_logged:
                                    unknown_logged.add((uid, 'unsaved'))
                                    logger.warning(f"[user {uid}] real-money account has no saved strategy - "
                                                   f"no new entries until one is chosen (press Start or pick one)")
                                run_can_enter, gate_reason = False, 'strategy_unsaved'

                            # Persistent lifecycle: only an explicitly approved
                            # strategy may OPEN a real-money position. Rejected,
                            # suspended, validation and paper-test strategies
                            # keep managing what they already hold.
                            if run_can_enter and live_mode:
                                lifecycle_registry, lc_err = load_lifecycle(db)
                                # live_entries_allowed(registry, s_name, verify_code=True)
                                if not live_entries_allowed(
                                        lifecycle_registry, s_name, verify_code=True,
                                        active_fingerprints=(active_code_hashes.get(s_name),
                                                             active_config_hash),
                                        profile_fingerprint=runtime_profile_fingerprint(
                                            rt.config, rt.settings, s_name),
                                ):
                                    state = (lifecycle_registry.get(s_name) or {}).get('state', 'PAPER_TEST')
                                    if (uid, s_name, 'lifecycle') not in unknown_logged:
                                        unknown_logged.add((uid, s_name, 'lifecycle'))
                                        logger.warning(
                                            f"[user {uid}] real-money entries for "
                                            f"'{s_name}' blocked by lifecycle state "
                                            f"{state}" + (f" ({lc_err})" if lc_err else "")
                                            + " - existing positions still managed")
                                    run_can_enter, gate_reason = False, 'lifecycle'
                                    pending_cancel_reason = (
                                        f'Strategy {s_name} lifecycle {state} '
                                        f'does not permit entries')

                            # Record WHY entries were held, once per cycle.
                            # Counters are per account and strategy, kept in
                            # bot_state, and read by tools/no_trade_diagnostics.py.
                            if not run_can_enter and gate_reason:
                                try:
                                    from core.entry_diagnostics import record_block
                                    record_block(db, uid, s_name, gate_reason)
                                except Exception as e:
                                    logger.debug(f"[user {uid}] diagnostics: {e}")

                            if live_mode and s_name == 'gold_oil' and not gold_oil.live_enabled:
                                # Paper-only release: this engine has no
                                # real-money order path yet, so it is never
                                # handed a live cycle.
                                if (uid, 'gold_oil_live') not in unknown_logged:
                                    unknown_logged.add((uid, 'gold_oil_live'))
                                    logger.info(f"[user {uid}] gold_oil is paper only - "
                                                f"no real-money entries")
                                continue
                            if live_mode:
                                # Market data is shared; an adapter that trades a
                                # different market list (Gate.io) is only offered
                                # the pairs it can actually trade.
                                live_market = strategy_market(market_for(rt), s_name)
                                hidden = foreign_owned.get(s_name, set()) if run_can_enter else set()
                                if hidden:
                                    # run_live looks for entries on every pair
                                    # it is handed, so a pair ANOTHER strategy
                                    # owns is simply not handed over. A pair
                                    # this strategy holds itself stays in: its
                                    # own row is managed from that data and is
                                    # already closed to a second entry. A new
                                    # dict - the shared one is never changed.
                                    if hidden:
                                        live_market = {p: m for p, m in live_market.items()
                                                       if p not in hidden}
                                # Account-wide caps, not per-strategy: a
                                # retired strategy's live row still counts
                                # against this account's slots, side cap and
                                # total stop risk.
                                entry_budget = _account_entry_budget(
                                    rt, db, s_name,
                                    max_open=int(rt.config['risk'].get(
                                        'max_open_trades', 3)),
                                    max_same_side_positions=rt.config['risk'].get(
                                        'max_same_side_positions'),
                                    max_total_stop_risk_pct=float(
                                        rt.config['risk'].get(
                                            'max_total_stop_risk_pct', 10.0)),
                                    equity=rt.wallet_balance, paper=False)
                                if run_can_enter and not entry_budget['ok']:
                                    run_can_enter = False
                                    gate_reason = entry_budget['reason']
                                res = sd_mod.run_live(
                                    s_inst, uid, db, live_market, rt.exchange,
                                    rt.wallet_balance, notifier=notifier,
                                    max_open=entry_budget['max_open'],
                                    min_notional=float(rt.config['risk'].get('min_trade_value', 5.0)),
                                    can_enter=run_can_enter,
                                    max_margin_utilization_pct=float(rt.config['risk'].get('max_margin_utilization_pct', 50.0)),
                                    max_margin_per_trade_pct=float(rt.config['risk'].get('max_margin_per_trade_pct', 10.0)),
                                    margin_reserve_pct=float(rt.config['risk'].get('margin_reserve_pct', 5.0)),
                                    strategy_name=s_name,
                                    risk_percent=user_risk,
                                    # Liquidation-distance buffer: the stop must
                                    # sit inside this fraction of the estimated
                                    # distance to liquidation (0.2 -> stop no
                                    # further than 80% of the way to liq).
                                    liq_stop_buffer=float(rt.config['risk'].get('liq_stop_buffer', 0.2)),
                                    maintenance_margin_rate=float(rt.config['risk'].get('maintenance_margin_rate', 0.005)),
                                    # Correlation guard: cap on open+pending
                                    # positions on one side. The account-wide
                                    # budget has already narrowed it.
                                    max_same_side_positions=entry_budget['max_same_side'],
                                    # Owner rule 2026-10-28: every open position
                                    # stopping out at once loses <= this % of equity.
                                    max_total_stop_risk_pct=(
                                        entry_budget['max_total_stop_risk_pct']),
                                    # Asked again inside run_live, after it has
                                    # booked this cycle's closes: a loss booked
                                    # there is not visible to the check above.
                                    entry_hold=lambda: (rt.daily_loss_limit_reached(db)
                                                       or rt.peak_drawdown_limit_reached(db, current_equity=getattr(rt, 'marked_equity', None))),
                                    # Entry timeframe: the break-even trigger
                                    # excludes the entry bar, as paper does.
                                    timeframe_s=tf_s,
                                    cancel_pending_reason=pending_cancel_reason)
                                if res and res.get('safe_mode_trigger'):
                                    trigger = res['safe_mode_trigger']
                                    if rt.health_status != 'SAFE':
                                        rt._trigger_safe_mode(trigger, f"Runtime triggered: {trigger}", notifier, db)

                            else:
                                if s_name == 'gold_oil':
                                    gold_oil_manage_paper(
                                        s_inst, uid, db, rt.exchange, notifier,
                                        strategy_name=s_name)
                                    if run_can_enter:
                                        equity = db.paper_momentum_equity(
                                            uid, s_inst.paper_start_equity, strategy=s_name)
                                        if equity <= 0:
                                            logger.warning(f"[user {uid}][{s_name}] paper account busted")
                                        elif rt.peak_drawdown_limit_reached(
                                                db, s_inst.paper_start_equity, equity,
                                                strategy=s_name, paper=True):
                                            logger.warning(f"[user {uid}][{s_name}] paper drawdown hold")
                                        else:
                                            gold_oil_run_paper(
                                                s_inst, uid, db, rt.exchange, equity,
                                                notifier=notifier,
                                                max_open=int(rt.config['risk'].get('max_open_trades', 3)),
                                                risk_percent=user_risk,
                                                min_notional=float(rt.config['risk'].get('min_trade_value', 5.0)),
                                                strategy_name=s_name,
                                                max_margin_usage_percent=float(rt.config['risk'].get('max_margin_utilization_pct', 50.0)),
                                                max_margin_per_trade_pct=float(rt.config['risk'].get('max_margin_per_trade_pct', 10.0)))
                                    continue
                                sd_closed = sd_mod.manage_paper(
                                    s_inst, uid, db, with_held(rt, strategy_market(market_for(rt), s_name), uid, s_name), notifier,
                                    timeframe_s=tf_s, strategy_name=s_name,
                                    report_r=(s_name in PAPER_BOOK_STRATEGIES),
                                    # U4 is scoped to the S&D books, so
                                    # enabling it cannot move an Adaptive
                                    # paper/real stop by surprise.
                                    breakeven_at_r=(float(config.get('risk', {}).get('breakeven_at_r', 0.0))
                                                    if s_name in ('supply_demand', 'supply_demand_v2')
                                                    else 0.0),
                                    # Same trade-through rule resting paper
                                    # entries fill by (U1).
                                    fill_through_atr=float(config.get('paper', {}).get('fill_through_atr', 0.05)))
                                    
                                if run_can_enter:
                                    equity = db.paper_momentum_equity(
                                        uid, s_inst.paper_start_equity, strategy=s_name)
                                    if equity <= 0:
                                        logger.warning(f"[user {uid}][{s_name}] paper account busted")
                                    elif rt.peak_drawdown_limit_reached(
                                            db, s_inst.paper_start_equity, equity,
                                            strategy=s_name, paper=True):
                                        logger.warning(f"[user {uid}][{s_name}] paper drawdown hold")
                                    elif (
                                        float(rt.config['risk'].get(
                                            'daily_loss_limit_percent', 0.0) or 0.0) > 0
                                        and db.paper_daily_loss(uid, s_name)
                                        <= -abs(float(s_inst.paper_start_equity))
                                        * float(rt.config['risk'].get(
                                            'daily_loss_limit_percent')) / 100.0
                                    ):
                                        # The real-money daily brake is
                                        # deliberately REAL_ONLY; paper needs
                                        # its own, per book, or a paper book can
                                        # lose indefinitely in one UTC day.
                                        logger.warning(
                                            f"[user {uid}][{s_name}] paper daily "
                                            f"loss limit hold")
                                    else:
                                        paper_budget = _account_entry_budget(
                                            rt, db, s_name,
                                            max_open=int(rt.config['risk'].get(
                                                'max_open_trades', 3)),
                                            max_same_side_positions=rt.config['risk'].get(
                                                'max_same_side_positions'),
                                            max_total_stop_risk_pct=float(
                                                rt.config['risk'].get(
                                                    'max_total_stop_risk_pct', 10.0)),
                                            equity=equity, paper=True)
                                        if not paper_budget['ok']:
                                            paper_budget['max_open'] = 0
                                        sd_mod.run_paper(
                                            s_inst, uid, db, strategy_market(market_for(rt), s_name), equity, notifier=notifier,
                                            timeframe_s=tf_s, closed=sd_closed,
                                            max_open=paper_budget['max_open'],
                                            min_notional=float(rt.config['risk'].get('min_trade_value', 5.0)),
                                            # Paper = live: the same total and
                                            # per-trade margin caps run_live gets.
                                            max_margin_usage_percent=float(rt.config['risk'].get('max_margin_utilization_pct', 50.0)),
                                            max_margin_per_trade_pct=float(rt.config['risk'].get('max_margin_per_trade_pct', 10.0)),
                                            max_total_stop_risk_pct=(
                                                paper_budget['max_total_stop_risk_pct']),
                                            # ... and the same one-side cap
                                            max_same_side_positions=paper_budget['max_same_side'],
                                            strategy_name=s_name,
                                            risk_percent=user_risk,
                                            # Honest paper fills: an entry fills only
                                            # once price trades through the level -
                                            # the paper book then predicts the live one.
                                            honest_fills=bool(config.get('paper', {}).get('honest_fills', True)),
                                            fill_through_atr=float(config.get('paper', {}).get('fill_through_atr', 0.05)),
                                            # Every strategy: margin at the leverage
                                            # live uses, capped as live caps it.
                                            margin_leverage=paper_margin_leverage(rt.exchange))
                                if s_name in PAPER_BOOK_STRATEGIES:
                                    # After the entries, and whether or not any
                                    # were allowed: a fill whose own bar ran
                                    # the stop is a loss, booked now.
                                    settle_paper_fill_bar_stops(
                                        s_inst, uid, db, strategy_market(market_for(rt), s_name), notifier, s_name,
                                        timeframe_s=tf_s)
                        except Exception as e:
                            logger.error(f"[user {uid}][{s_name}] cycle failed: {e}")
                            if notifier:
                                import traceback
                                notifier.notify_error(f"User {uid} [{s_name}] cycle failed: {e}", traceback.format_exc(), db=db)
                        
                except Exception as e:
                    # One user's failure must never stop the others trading
                    logger.error(f"[user {uid}] cycle failed: {e}")
                    if notifier:
                        import traceback
                        notifier.notify_error(f"User {uid} cycle failed: {e}", traceback.format_exc(), db=db)
                    continue

                # Funding settlement (V14, audit H1): book what the venue
                # actually charged on every cross the open/closed book made.
                # V15 enqueues it once per cycle for every account, before the
                # runtime loop, so this block only publishes the money view.
                if bool(rt.settings.get('paper_mode')):
                    # Publish realised vs mark-to-market money (audit M3):
                    # equity, fees, funding and unrealised P&L side by side.
                    try:
                        from core.funding_summary import publish_book_financials
                        # B03: every price is scoped to the venue it came
                        # from. A position opened on another exchange is left
                        # unmarked (and reported) instead of being valued at
                        # this account's price.
                        marks = {}
                        try:
                            from core.paper_funding import venue_for_exchange
                            _mkt_venue = venue_for_exchange(
                                getattr(rt.exchange, 'exchange_id',
                                        platform_ex))
                        except Exception:        # noqa: BLE001 - reported
                            _mkt_venue = None
                        for _p, _m in (market_for(rt) or {}).items():
                            try:
                                _df = (_m or {}).get('df')
                                if _df is not None and len(_df):
                                    _px = float(_df['close'].iloc[-1])
                                    if _mkt_venue:
                                        marks[(_mkt_venue, _p)] = _px
                                    # Without a venue identity the price has
                                    # no provenance, so it is not published
                                    # as a financial mark (B03).
                            except Exception:
                                continue
                        try:
                            from core.instrument_metadata import lookup as _im_lookup
                            _instrument_lookup = _im_lookup
                        except Exception:            # noqa: BLE001 - reported
                            _instrument_lookup = None
                        start_map = {
                            _n: float(getattr(_i, 'paper_start_equity', 100.0))
                            for _n, _i in engines.items()}
                        # Historical/inactive strategy names may not have a
                        # live engine object. Their own configured stake is
                        # still their original book capital; a constant 100
                        # would misstate every such book.
                        for _n, _blk in (config or {}).items():
                            if (_n not in start_map and isinstance(_blk, dict)
                                    and _blk.get('paper_start_equity')
                                    is not None):
                                start_map[_n] = float(
                                    _blk['paper_start_equity'])
                        try:
                            book_list = db.books_needing_financials(uid)
                        except Exception:            # noqa: BLE001 - reported
                            book_list = []
                        for _book in book_list:
                            _s_name = _book['strategy']
                            doc = publish_book_financials(
                                db, uid, _s_name,
                                start_map.get(_s_name, 100.0), marks,
                                instrument_lookup=_instrument_lookup)
                            if doc.get('ok') is False:
                                logger.warning(
                                    f"[user {uid}][{_s_name}] financials "
                                    f"inconsistent: {doc.get('problems')}")
                    except Exception as e:           # noqa: BLE001 - reported
                        logger.debug(f"[user {uid}] financials publish failed: {e}")

                # Publish this account's Adaptive leader reading so the
                # dashboard can say "blocked by market filter" instead of
                # guessing RUNNING.
                try:
                    if adaptive.mf_enabled:
                        _ms = adaptive.market_state(uid)
                        if _ms:
                            db.set_meta(f'adaptive_market:{uid}', json.dumps(_ms, default=str))
                    # Per-stage rejection counts: which stage refused this
                    # account's Adaptive setups since the engine started.
                    _stages = adaptive.stage_counts(uid) if hasattr(adaptive, 'stage_counts') else {}
                    if _stages:
                        db.set_meta(f'adaptive_stages:{uid}', json.dumps(_stages, default=str))
                except Exception as e:
                    logger.debug(f"[user {uid}] could not publish adaptive market state: {e}")

                # Publish the risk-entry restrictions the engine actually
                # evaluated, so status never reports RUNNING while a limit
                # holds new entries.
                try:
                    _paper = bool(rt.settings.get('paper_mode'))
                    _risk = {
                        'daily_loss_limit_percent': rt.config.get('risk', {}).get(
                            'daily_loss_limit_percent'),
                        'max_drawdown_percent': rt.config.get('risk', {}).get(
                            'max_drawdown_percent'),
                        'max_open_trades': rt.config.get('risk', {}).get('max_open_trades'),
                        'risk_per_trade_percent': getattr(rt, 'risk_percent', None),
                        'daily_loss_limit_reached': False,
                        'losing_streak_reached': False,
                        'peak_drawdown_limit_reached': False,
                        'published_at': datetime.now(tz.utc).isoformat(
                            timespec='seconds'),
                    }
                    if not _paper:
                        registry_snapshot, _ = load_lifecycle(db)
                        profile = runtime_profile_fingerprint(rt.config, rt.settings, strat_mode)
                        _risk['live_approval_active'] = live_entries_allowed(
                            registry_snapshot, strat_mode, verify_code=True,
                            active_fingerprints=(active_code_hashes.get(strat_mode), active_config_hash),
                            profile_fingerprint=profile,
                        )
                        _risk['runtime_profile_sha256'] = profile
                        _risk['daily_loss_limit_reached'] = bool(rt.daily_loss_limit_reached(db))
                        _risk['losing_streak_reached'] = bool(rt.losing_streak_reached(db))
                        _risk['peak_drawdown_limit_reached'] = bool(
                            rt.peak_drawdown_limit_reached(db, current_equity=getattr(rt, 'marked_equity', None)))
                    else:
                        _s_inst = engines.get(strat_mode)
                        if _s_inst is not None:
                            _eq = db.paper_momentum_equity(
                                uid, _s_inst.paper_start_equity, strategy=strat_mode)
                            _risk['peak_drawdown_limit_reached'] = bool(
                                rt.peak_drawdown_limit_reached(
                                    db, _s_inst.paper_start_equity, _eq,
                                    strategy=strat_mode, paper=True))
                    db.set_meta(f'entry_risk:{uid}', json.dumps(_risk, default=str))
                except Exception as e:
                    logger.debug(f"[user {uid}] could not publish entry risk state: {e}")
                    try:
                        db.set_meta(f'entry_risk:{uid}', json.dumps(
                            {'error': f'risk check failed ({type(e).__name__})',
                             'published_at': datetime.now(tz.utc).isoformat(
                                 timespec='seconds'),
                             'daily_loss_limit_reached': True,
                             'losing_streak_reached': True,
                             'peak_drawdown_limit_reached': True}, default=str))
                    except Exception:
                        pass

                # Genuine per-account scan receipt: which markets this
                # account's runtime just evaluated and under which strategy.
                # The dashboard shows it instead of a global guess.
                try:
                    _scan_pairs = sorted(market_for(rt).keys())
                    db.set_meta(f'last_scan:{uid}', json.dumps({
                        'at': datetime.now(tz.utc).isoformat(timespec='seconds'),
                        'strategy': strat_mode,
                        'paper': _paper,
                        'pairs': len(_scan_pairs),
                        'sample': _scan_pairs[:8],
                    }, default=str))
                except Exception as e:
                    logger.debug(f"[user {uid}] could not publish scan receipt: {e}")

                # The legacy engine publishes its own status surfaces;
                # everything above already ran for it this cycle.
                if strat_mode in ('supply_demand',):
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

            # Per-customer status: heartbeat, evaluated markets, strategy and
            # why entries were refused. Publication failures never stop the
            # loop; the global heartbeat stays the authoritative one.
            from core import user_status as user_status_mod
            for rt in runtimes:
                try:
                    uid = rt.user_id
                    strategy_now = rt.settings.get('strategy_mode')
                    downloaded = len(market_for(rt) or {})
                    if strategy_now == 'gold_oil':
                        evaluated = len({p for (u, p) in
                                         getattr(gold_oil, '_cycle_seen', set())
                                         if u == uid})
                    else:
                        evaluated = len(eval_seen.get(strategy_now, ()))
                    rejections = {}
                    diag = db.get_meta(f'entry_diag:{uid}:'
                                       f"{rt.settings.get('strategy_mode')}")
                    if diag:
                        try:
                            d = json.loads(diag)
                            rejections = {'last': d.get('last'),
                                          'total': d.get('total')}
                        except (TypeError, ValueError):
                            pass
                    stages = {}
                    if strategy_now == 'adaptive' and hasattr(adaptive,
                                                              'stage_counts'):
                        stages = adaptive.stage_counts(uid)
                    # V14 (audit M3/M4): publish what this account's venue
                    # actually lists for its strategy and what its book is
                    # worth, so the dashboard never has to guess either.
                    instruments = []
                    try:
                        inst = engines.get(strategy_now)
                        if inst is not None and hasattr(inst,
                                                        'instrument_report'):
                            instruments = inst.instrument_report(
                                getattr(rt, 'exchange', None))
                            unavailable = [i['pair'] for i in instruments
                                           if i.get('available') is False]
                            if unavailable:
                                logger.info(
                                    f'[user {uid}][{strategy_now}] venue does not '
                                    f'list {", ".join(unavailable)} - reported '
                                    f'as unavailable, no venue fallback')
                    except Exception as e:           # noqa: BLE001 - reported
                        logger.debug(f'[user {uid}] instrument report failed: {e}')
                    book_fin = None
                    try:
                        from core.funding_summary import read_book_financials
                        book_fin = read_book_financials(db, uid, strategy_now)
                    except Exception:
                        book_fin = None
                    user_status_mod.publish(
                        db, uid, rt.settings,
                        open_trades=len(db.get_open_trades(user_id=uid,
                                                           include_paper=True)),
                        can_enter=bool(getattr(rt, 'can_enter', True)),
                        evaluated=evaluated,
                        downloaded=downloaded,
                        available=len(active_pairs or []),
                        rejections=rejections,
                        stage_counts=stages,
                        instruments=instruments,
                        financials=book_fin)
                except Exception as e:
                    logger.warning(f'[user {rt.user_id}] status publish failed: '
                                   f'{type(e).__name__}')
            try:
                db.set_meta('market_validation',
                            json.dumps(market_validation.snapshot(), default=str))
            except Exception:
                pass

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
                notifier.notify_error(f"Critical error in trading loop: {e}", traceback.format_exc(), db=db)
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
    # vizhi-edge-web.service). Set SERVE_DASHBOARD=1 to run it in-process for
    # local development instead.
    if os.environ.get('SERVE_DASHBOARD') == '1' and config['system'].get('dashboard_port'):
        threading.Thread(
            target=start_dashboard,
            args=(config['system']['dashboard_port'], db, config['system'].get('dashboard_password', 'admin')),
            kwargs={'exchange': exchange, 'notifier': notifier},
            daemon=True
        ).start()
        logger.info("Dashboard served in-process (development mode).")

    # Telegram: long polling, so a command or a button press is answered at
    # once (Telegram holds the request open until something arrives).
    def telegram_poller():
        if notifier and notifier.enabled:
            notifier.register_commands()
        while True:
            try:
                if notifier and notifier.enabled:
                    notifier.poll_link_requests(db, wait=25)
                    time.sleep(0.2)
                else:
                    time.sleep(30)
            except Exception as e:
                logger.error(f"Telegram poller error: {type(e).__name__}")
                time.sleep(3)

    threading.Thread(target=telegram_poller, daemon=True, name="TelegramPoller").start()
    logger.info("Telegram background polling started (long polling).")

    trading_loop(config, db, exchange, notifier)

if __name__ == "__main__":
    main()

