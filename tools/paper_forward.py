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
import math
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone

import pandas as pd
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from core.exchange_handler import (ExchangeHandler,        # noqa: E402
                                   margin_leverage_for)
from core.order_constraints import market_rules_from_ccxt  # noqa: E402
from core.paper_risk import PaperRiskBook                  # noqa: E402
from core.indicators import Indicators                     # noqa: E402
from core import supply_demand as sd_mod                   # noqa: E402
from core.supply_demand import SupplyDemand                # noqa: E402
from core.adaptive_strategy import AdaptiveStrategy        # noqa: E402
from core.risk_profiles import get_profile                 # noqa: E402
from database.db_handler import DBHandler
from database.models import Trade                  # noqa: E402
from strategy_replay import DEFAULT_PAIRS, htf_frame       # noqa: E402

STATE = '/tmp/ve-forward'
DEFAULT_STATE = STATE


def log(msg):
    line = f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {msg}"
    print(line, flush=True)
    with open(os.path.join(STATE, 'forward.log'), 'a') as f:
        f.write(line + '\n')


FUNDING_MAX_INTERVAL_S = 8 * 3600      # longest Binance USDT-perp cadence
FUNDING_SUSPECT_AFTER_S = 9 * 3600     # 8h + one bar of grace


def fetch_settlements(ex, pair, since_ms, now_ms):
    """Actual funding settlements for a pair after `since_ms`.

    Returns (events, error). Each event is (settlement_ms, rate). The
    timestamps come from the exchange, so no funding interval is assumed:
    a pair that settles every 1h or 4h is charged at its own cadence.
    An error is returned, never swallowed into "no funding happened".
    """
    try:
        symbol = ex.get_exchange_symbol(pair)
        events = {}
        cursor = since_ms
        page_size = 200
        for _ in range(32):
            rows = ex.exchange.fetch_funding_rate_history(symbol, since=cursor, limit=page_size)
            if rows is None:
                raise ValueError('funding source unavailable')
            newest = cursor
            for row in rows:
                stamp = int(row['timestamp'])
                rate = float(row['fundingRate'])
                if not math.isfinite(rate):
                    raise ValueError('non-finite funding rate')
                newest = max(newest, stamp)
                if since_ms < stamp <= now_ms:
                    if stamp in events and events[stamp] != rate:
                        raise ValueError(f'conflicting funding rates at {stamp}')
                    events[stamp] = rate
            if len(rows) < page_size or newest >= now_ms:
                return sorted(events.items()), None
            if newest <= cursor:
                raise ValueError('funding pagination failed to advance')
            cursor = newest + 1
        raise ValueError('funding history exceeds backfill page budget')
    except Exception as exc:
        return [], f'{type(exc).__name__}: {str(exc)[:120]}'


def mark_at(market, pair, settlement_ms):
    """Return a recent observable 1h close at the settlement time."""
    m = {}
    for key in (pair, pair.split(':')[0]):
        m = (market or {}).get(key) or {}
        if m.get('df') is not None:
            break
    df = m.get('df')
    if df is None or not len(df) or 'timestamp' not in df.columns:
        return None
    try:
        settlement = pd.Timestamp(settlement_ms, unit='ms', tz='UTC')
        closed_at = pd.to_datetime(df['timestamp'], utc=True) + pd.Timedelta(hours=1)
        mask = (closed_at <= settlement) & (closed_at > settlement - pd.Timedelta(hours=1))
        closed = df.loc[mask].sort_values('timestamp')
        if not len(closed):
            return None
        value = float(closed['close'].iloc[-1])
        return value if math.isfinite(value) and value > 0 else None
    except Exception:
        return None


def venue_mark_at(exchange, pair, settlement_ms):
    """Read the last completed historical mark-price candle as of settlement."""
    hour = 60 * 60 * 1000
    expected = (settlement_ms // hour - 1) * hour
    symbol = exchange.get_exchange_symbol(pair)
    recent = exchange.exchange.fetch_mark_ohlcv(symbol, '1h', since=expected, limit=2)
    for candle in recent or ():
        if int(candle[0]) == expected and math.isfinite(float(candle[4])) and float(candle[4]) > 0:
            return float(candle[4])
    return None


def apply_paper_funding(db, ex, market, scopes, user_id=1, backfill_from=None):
    """Charge funding to every paper position that was open at a settlement.

    For each pair: fetch the settlements the exchange actually published since
    each trade's entry, then charge every paper trade in scope
    whose entry precedes the settlement and which was still open at it (a
    position that closed before the settlement is not eligible; one that
    closed after it is, even if the close already happened - the exchange
    would have charged it too).

    Returns a per-scope summary including `valid`: False when the exchange
    could not be asked or a position crossed a full settlement interval with
    nothing recorded. Missing funding is never read as zero.
    """
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    summary = {}
    open_trades = [t for t in db.get_open_trades(user_id=user_id, include_paper=True)
                   if getattr(t, 'is_paper', False)]
    # Closed trades can still owe funding if the exchange published the
    # settlement late. Allow operators to explicitly revisit older books.
    closed_recent = []
    closed_read_error = None
    try:
        cutoff = backfill_from or datetime.now(timezone.utc) - timedelta(days=7)
        if cutoff.tzinfo:
            cutoff = cutoff.astimezone(timezone.utc)
        session = db.get_session()
        try:
            rows = session.query(Trade).filter(
                Trade.user_id == user_id, Trade.status == 'CLOSED', Trade.is_paper == True,  # noqa: E712
                Trade.exit_time >= cutoff.replace(tzinfo=None)).all()
            session.expunge_all()
        finally:
            db.Session.remove()
        closed_recent = [t for t in rows
                         if getattr(t, 'exit_time', None) is not None]
    except Exception as e:
        closed_read_error = f'closed-trade funding lookup failed: {type(e).__name__}'
        log(closed_read_error)
        closed_recent = []
    candidates = {}
    for t in open_trades + closed_recent:
        candidates.setdefault(getattr(t, 'strategy', None), []).append(t)

    marks = {}
    for scope in scopes:
        trades = candidates.get(scope, [])
        charged, skipped, errors, stale = 0, 0, [], False
        if closed_read_error:
            errors.append(closed_read_error)
        total, events_seen = 0.0, 0
        pairs_seen = set()
        for t in trades:
            pair = t.pair
            pairs_seen.add(pair)
            def _ms(dt):
                # DB datetimes come back naive but UTC-valued; .timestamp()
                # would read them as SERVER-LOCAL time and shift every
                # settlement by the zone offset.
                if dt is None:
                    return None
                return int((dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp() * 1000)

            entry_ms = _ms(t.entry_time)
            since = entry_ms - 1 if entry_ms is not None else None
            if since is None:
                continue
            events, err = fetch_settlements(ex, pair, since, now_ms)
            if err:
                errors.append(f'{pair}: {err}')
                continue
            events_seen += len(events)
            exit_ms = _ms(t.exit_time)
            for ms, rate in events:
                if entry_ms is None or not (entry_ms < ms):
                    continue
                if exit_ms is not None and ms >= exit_ms:
                    skipped += 1
                    continue
                if db.has_paper_funding(user_id, t.id, ms):
                    continue
                key = (pair, ms)
                if key not in marks:
                    try:
                        marks[key] = venue_mark_at(ex, pair, ms)
                    except Exception:
                        marks[key] = None
                mark = marks[key]
                if mark is None:
                    errors.append(f'{pair}: missing causal venue mark at {ms}')
                    continue
                notional = float(t.amount) * mark
                signed = (-rate * notional if (t.side or '').upper() == 'LONG'
                          else rate * notional)
                row, applied = db.record_paper_funding({
                    'user_id': user_id, 'trade_id': t.id, 'strategy': scope,
                    'pair': pair, 'side': t.side, 'settlement_ms': ms,
                    'rate': rate, 'notional': notional, 'amount': signed,
                    'mark_source': 'venue_mark_close',
                    'settlement_id': f'{t.id}:{ms}'})
                if row is None:
                    errors.append(f'{pair}: funding event {ms} could not be recorded')
                if applied:
                    charged += 1
                    total += signed
            # Coverage: a position open across a full settlement interval with
            # nothing recorded means the exchange data did not cover it.
            if entry_ms is not None and exit_ms is None:
                open_secs = (now_ms - max(entry_ms, since or entry_ms)) / 1000.0
                if open_secs > FUNDING_SUSPECT_AFTER_S and not events:
                    stale = True
        funding_total = db.paper_funding_total(user_id, scope)
        if funding_total is None:
            errors.append('funding balance unavailable')
        summary[scope] = {'charged': charged, 'skipped_closed': skipped,
                          'events': events_seen,
                          'errors': errors[:3],
                          'coverage_suspect': bool(stale or errors),
                          'funding_total': round(funding_total, 6) if funding_total is not None else None,
                          'valid': not (stale or errors)}
    return summary


def execution_rules(ex, pairs):
    """Per-pair venue constraints (step, min amount/cost, contract size).

    Read from public market metadata only. `None` for a pair means "rules
    unknown", and the entry is refused rather than paper-filled at a size the
    venue would reject.
    """
    rules = {}
    for pair in pairs:
        try:
            symbol = ex.get_exchange_symbol(pair)
        except Exception:
            symbol = pair
        r = None
        for candidate in (symbol, pair):
            r = market_rules_from_ccxt(ex.exchange, candidate)
            if r:
                break
        rules[pair] = r
    return rules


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
    ap.add_argument('--max-cycles', type=int, default=0,
                    help='stop after N cycles (0 = run forever)')
    ap.add_argument('--state', default=DEFAULT_STATE,
                    help='state directory (DB, status, log)')
    ap.add_argument('--db-url', default=None,
                    help='use this database instead of STATE/forward.db (staging shares the dashboard DB)')
    args = ap.parse_args()
    global STATE
    STATE = args.state
    os.makedirs(STATE, exist_ok=True)
    global CONFIG
    CONFIG = yaml.safe_load(open(os.path.join(ROOT, 'config.yaml')))
    pairs = DEFAULT_PAIRS[:args.pairs]
    db = DBHandler(args.db_url or f"sqlite:///{os.path.join(STATE, 'forward.db')}")
    cfg = dict(CONFIG)
    cfg['exchange'] = 'binance'
    cfg['market_type'] = 'futures'
    cfg['dry_run'] = True
    ex = ExchangeHandler(cfg, allow_env_fallback=False)
    # Venue constraints do not change within a run: resolve them once.
    EXECUTION_RULES = execution_rules(ex, pairs)
    unknown = [p for p, r in EXECUTION_RULES.items() if not r]
    if unknown:
        log(f'no venue rules for {unknown} - those pairs will not be opened')
    risk_cfg = CONFIG.get('risk') or {}
    paper_cfg = CONFIG.get('paper') or {}
    common = dict(
        min_notional=float(risk_cfg.get('min_trade_value', 5.0)),
        max_margin_usage_percent=float(risk_cfg.get('max_margin_utilization_pct', 80.0)),
        max_margin_per_trade_pct=float(risk_cfg.get('max_margin_per_trade_pct', 30.0)),
        honest_fills=bool(paper_cfg.get('honest_fills', True)),
        fill_through_atr=float(paper_cfg.get('fill_through_atr', 0.05)),
        liq_stop_buffer=float(risk_cfg.get('liq_stop_buffer', 0.2)),
        maintenance_margin_rate=float(risk_cfg.get('maintenance_margin_rate', 0.005)))
    # Independent, versioned profiles. Same market data, separate paper books
    # and separate strategy scopes: attribution cannot leak between them.
    profiles = [
        ('supply_demand', SupplyDemand(CONFIG), 'production', 'supply_demand'),
        ('adaptive_baseline_v1', AdaptiveStrategy(CONFIG),
         'adaptive_baseline_v1', 'adaptive_baseline_v1'),
        ('adaptive_conservative_v1', AdaptiveStrategy(CONFIG),
         'adaptive_conservative_v1', 'adaptive_conservative_v1'),
    ]
    models = {}
    books = {}
    for name, model, profile_name, scope in profiles:
        profile = get_profile(profile_name, CONFIG)
        models[name] = (model, profile, scope)
        # One brake pair per book, on that book's OWN limits and curve.
        books[name] = PaperRiskBook(profile, scope, 1,
                                    getattr(model, 'paper_start_equity', 100.0))
    log(f'start paper forward: {len(pairs)} pairs, 1h, profiles='
        f'{[(n, p["risk_percent"], p["max_open"]) for n, (_m, p, _s) in models.items()]}')
    start = time.time()
    cycles = 0
    while True:
        cycles += 1
        t0 = time.time()
        market = market_for(ex, pairs)
        # Leverage is the same figure the live margin check uses.
        margin_leverage = margin_leverage_for(ex)
        rules = EXECUTION_RULES
        # Funding FIRST, before any close or entry decision: a settlement that
        # happened since the last cycle belongs to positions that were open at
        # that instant, and the brakes must see the money before they judge
        # today's loss or drawdown.
        try:
            funding_summary = apply_paper_funding(db, ex, market, list(models))
        except Exception as e:
            log(f'funding pass failed {type(e).__name__}: {str(e)[:140]}')
            funding_summary = {n: {'valid': False, 'errors': [str(e)[:120]],
                                   'charged': 0, 'funding_total': None}
                               for n in models}
        cycle = {}
        for name, (model, profile, scope) in models.items():
            try:
                closed = sd_mod.manage_paper(
                    model, 1, db, market, None, timeframe_s=3600,
                    strategy_name=scope,
                    breakeven_at_r=(float(risk_cfg.get('breakeven_at_r', 0) or 0)
                                    if scope == 'supply_demand' else 0.0),
                    fill_through_atr=common['fill_through_atr'])
                equity = db.paper_momentum_equity(
                    1, model.paper_start_equity, strategy=scope)
                blocked, why = (books[name].entry_blocked(db, equity)
                                if equity > 0 else (True, ['account_busted']))
                if blocked:
                    log(f'{name}: entries held - {", ".join(why)}')
                    opened = {'opened': []}
                else:
                    opened = sd_mod.run_paper(
                        model, 1, db, market, equity, notifier=None,
                        timeframe_s=3600, closed=closed,
                        max_open=int(profile['max_open']),
                        max_total_stop_risk_pct=float(profile['max_total_stop_risk_pct']),
                        max_same_side_positions=profile['same_side'],
                        strategy_name=scope,
                        risk_percent=float(profile['risk_percent']),
                        margin_leverage=margin_leverage,
                        market_rules=rules,
                        **common)
                stage_counts = (model.stage_counts(1)
                                if hasattr(model, 'stage_counts') else {})
                if stage_counts:
                    import json as _json
                    db.set_meta(f'adaptive_stages:1:{scope}',
                                _json.dumps(stage_counts, sort_keys=True))
                cycle[name] = {'opened': opened.get('opened', []),
                               'closed': closed, 'error': None,
                               'entry_blocked': blocked, 'blocked_reasons': why,
                               'stage_counts': stage_counts}
            except Exception as e:
                cycle[name] = {'opened': [], 'closed': [],
                               'error': f'{type(e).__name__}: {str(e)[:160]}'}
                log(f'{name} cycle failed {cycle[name]["error"]}')
        now_utc = datetime.now(timezone.utc)
        profile_status = {}
        all_open = db.get_open_trades(user_id=1, include_paper=True)
        for name, (model, profile, scope) in models.items():
            try:
                pending = len([t for t in db.get_pending_trades(
                    user_id=1, strategy=scope) if getattr(t, 'is_paper', False)])
            except Exception:
                pending = None
            profile_status[name] = {
                'risk_profile': name if name != 'supply_demand' else 'production',
                'risk_percent': profile['risk_percent'],
                'max_open': profile['max_open'],
                'max_total_stop_risk_pct': profile['max_total_stop_risk_pct'],
                'max_drawdown_percent': profile['max_drawdown_percent'],
                'daily_loss_limit_percent': profile['daily_loss_limit_percent'],
                'leverage': margin_leverage,
                'venue_rules': sum(1 for r in rules.values() if r),
                'start_equity': getattr(model, 'paper_start_equity', None),
                'equity': round(db.paper_momentum_equity(
                    1, model.paper_start_equity, strategy=scope), 2),
                'open': sum(1 for t in all_open
                            if getattr(t, 'strategy', None) == scope
                            and getattr(t, 'is_paper', False)),
                'pending': pending,
                'risk_state': dict(books[name].state),
                'funding': funding_summary.get(name, {}),
                **cycle[name],
            }
        sd_status = profile_status['supply_demand']
        ad_status = profile_status['adaptive_baseline_v1']
        status = {'updated': now_utc.isoformat(timespec='seconds'),
                  'heartbeat_at': now_utc.isoformat(timespec='seconds'),
                  'elapsed_seconds': round(time.time() - start, 1), 'cycles': cycles,
                  'pairs': pairs, 'open': len(all_open),
                  'equity': sd_status['equity'], 'opened': sd_status['opened'],
                  'closed': sd_status['closed'],
                  'adaptive_equity': ad_status['equity'],
                  'adaptive_opened': ad_status['opened'],
                  'adaptive_closed': ad_status['closed'],
                  'profiles': profile_status,
                  'scan_seconds': round(time.time() - t0, 2)}
        try:
            db.set_meta('last_heartbeat', now_utc.isoformat(timespec='seconds'))
            db.set_meta('last_cycle', now_utc.isoformat(timespec='seconds'))
            db.set_meta('entry_risk:1', json.dumps({
                'published_at': now_utc.isoformat(timespec='seconds'),
                'kill_switch': False,
                'daily_loss_limit_reached': False,
                'losing_streak_reached': False,
                'peak_drawdown_limit_reached': False,
                'max_open_trades': 3,
                'risk_per_trade_percent': 2.0,
            }))
        except Exception:
            pass
        json.dump(status, open(os.path.join(STATE, 'status.json'), 'w'),
                  indent=2, default=str)
        log(f"cycle {cycles}: open={status['open']} " + ' '.join(
            f"{n}({v['risk_percent']}%/{v['max_open']}) eq={v['equity']} "
            f"pend={v['pending']} opened={len(v['opened'])} "
            f"closed={len(v['closed'])}"
            + (f" HELD:{','.join(v['blocked_reasons'])}" if v.get('entry_blocked') else '')
            for n, v in profile_status.items()))
        if args.max_cycles and cycles >= args.max_cycles:
            log(f'stopping after {cycles} cycles (--max-cycles)')
            return 0
        time.sleep(max(5, args.seconds))

if __name__ == '__main__':
    main()
