"""Why is Adaptive (Pro) not trading? Read-only.

    venv/bin/python tools/adaptive_check.py

1. Every account set to Adaptive: paper/real, bot running or not, health,
   connected exchange, and whether the engine counts it as Pro right now
   (core.strategy_access - Adaptive opens nothing for an account that is
   not) and, on real money, whether real money for Adaptive is switched on.
2. Adaptive trades of the last 14 days, per account.
3. From the engine log (and its last two rotated copies): every setup the
   market filter turned away, grouped by reason, and the newest lines.
4. The market filter as it reads now, per exchange those accounts trade on:
   the leader's (BTC/USDT) 4h ADX against the minimum, and its 7-day
   direction - computed the way AdaptiveStrategy.prepare_market does.

Public market data only; emails masked; nothing changed.
Exit 0: report printed. 2: cannot run.
"""
import collections
import datetime
import gzip
import os
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

NOT_TAKEN = re.compile(r'^(\S+ \S+) \[INFO\] \[user (\d+)\]\[ADAPTIVE\] (\S+) (LONG|SHORT) setup not taken: (.*)$')


def mask(email):
    name, _, dom = (email or '').partition('@')
    return f'{name[:3]}…@{dom}' if dom else (email or '-')


def filter_log(log):
    """(Counter of reasons with numbers blanked, {uid: count}, newest lines)."""
    from tools.pair_check import log_files
    reasons, per_user, newest = collections.Counter(), collections.Counter(), []
    for f in log_files(log):
        with (gzip.open(f, 'rb') if f.suffix == '.gz' else open(f, 'rb')) as fh:
            for raw in fh:
                if b'[ADAPTIVE]' not in raw:
                    continue
                line = raw.decode('utf-8', 'replace').rstrip('\r\n')
                m = NOT_TAKEN.match(line)
                if m:
                    reasons[re.sub(r'\d+(\.\d+)?', '#', m.group(5))] += 1
                    per_user[int(m.group(2))] += 1
                newest.append(line)
                newest = newest[-8:]
    return reasons, per_user, newest


def last_actions(db, uid):
    """(when the account last switched to Adaptive, when its bot was last
    started) from the audit log, as text; None where there is no record."""
    from sqlalchemy import text
    out = []
    with db.engine.connect() as c:
        for where in ("action = 'set_strategy' AND detail LIKE '%adaptive%'", "action = 'bot_start'"):
            row = c.execute(text(f"SELECT created_at FROM audit_log WHERE user_id = :u AND {where} "
                                 "ORDER BY id DESC LIMIT 1"), {'u': uid}).fetchone()
            out.append(str(row[0])[:16] if row and row[0] else None)
    return out


def leader_reading(ex, cfg):
    """(adx, direction, min_adx) for the market filter's leader on this
    exchange, the way prepare_market reads it: ADX(period) of the closed 4h
    frame, direction = last 1h close against the one `direction_bars` ago."""
    import ta
    mf = ((cfg.get('adaptive') or {}).get('market_filter') or {})
    leader = str(mf.get('leader', 'BTC/USDT'))
    period, bars = int(mf.get('adx_period', 14)), int(mf.get('direction_lookback_bars', 168))
    htf = ex.fetch_ohlcv(leader, cfg.get('htf_timeframe', '4h'), limit=200)
    df = ex.fetch_ohlcv(leader, cfg.get('timeframe', '1h'), limit=250)
    if htf is None or df is None or len(df) <= bars:
        return None, None, float(mf.get('min_leader_adx', 35.0))
    adx = float(ta.trend.ADXIndicator(htf['high'].astype(float), htf['low'].astype(float),
                                      htf['close'].astype(float), window=period).adx().iloc[-1])
    now, then = float(df['close'].iloc[-1]), float(df['close'].iloc[-1 - bars])
    direction = 'LONG' if now > then else 'SHORT' if now < then else None
    return adx, direction, float(mf.get('min_leader_adx', 35.0))


def main(argv=None, db=None, log_path=None, exchanges=None, config=None):
    from dotenv import load_dotenv
    load_dotenv(ROOT / '.env')
    if db is None:
        url = os.environ.get('DATABASE_URL')
        if not url:
            print('DATABASE_URL is not set in .env')
            return 2
        from database.db_handler import DBHandler
        db = DBHandler(url, read_only=True)
    if config is None:
        import yaml
        with open(ROOT / 'config.yaml') as f:
            config = yaml.safe_load(f)
    from sqlalchemy import text
    from core import exchange_credentials as xcred
    from core.strategy_access import pro_map, strategy_allowed
    with db.engine.connect() as c:
        rows = c.execute(text(
            "SELECT u.id, u.email, u.role, s.paper_mode, s.bot_enabled, s.health_status "
            "FROM users u JOIN user_settings s ON s.user_id = u.id WHERE s.strategy_mode = 'adaptive'")).fetchall()
    print('== Accounts set to Adaptive')
    if not rows:
        print('  none - no account runs Adaptive, so nothing can trade it')
    roster = []
    for uid, email, role, paper, running, health in rows:
        try:
            sub = bool(db.active_subscription(uid))
        except Exception:
            sub = False
        roster.append({'id': uid, 'role': role, 'sub_active': sub})
    pro = pro_map(db, roster)
    venues = set()
    for uid, email, role, paper, running, health in rows:
        cred = xcred.active_connection(db, uid)
        venue = (cred or {}).get('exchange')
        if venue:
            venues.add(venue)
        is_pro = pro.get(uid, False)
        print(f'  #{uid} {mask(email)} ({role}): {"paper" if paper else "REAL MONEY"}, '
              f'bot {"running" if running else "STOPPED"}, health {health or "READY"}, '
              f'exchange {venue or "none (paper uses platform data)"}, '
              f'Pro {"yes" if is_pro else "NO - Adaptive opens nothing"}'
              + ('' if strategy_allowed('adaptive', is_pro) else ' [blocked: not Pro]'))
        since_switch, since_start = last_actions(db, uid)
        print(f'      on Adaptive since {since_switch or "before the audit log"}, '
              f'bot last started {since_start or "-"} (UTC)')
    since = (datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
             - datetime.timedelta(days=14)).strftime('%Y-%m-%d %H:%M:%S')
    with db.engine.connect() as c:
        tr = c.execute(text("SELECT user_id, status, is_paper, COUNT(*) FROM trades WHERE strategy = 'adaptive' "
                            "AND (entry_time >= :s OR status IN ('OPEN', 'PENDING')) "
                            "GROUP BY user_id, status, is_paper"), {'s': since}).fetchall()
    print('== Adaptive trades, last 14 days')
    if not tr:
        print('  none')
    for uid, status, is_paper, n in tr:
        print(f'  #{uid}: {n} {status} ({"paper" if is_paper else "real"})')
    reasons, per_user, newest = filter_log(log_path or ROOT / 'logs/bot.log')
    print(f'== Setups the market filter turned away (engine log): {sum(reasons.values())}')
    for why, n in reasons.most_common(6):
        print(f'  {n:5d}x {why}')
    for uid, n in per_user.items():
        print(f'  account #{uid}: {n}')
    print('== Newest Adaptive lines in the engine log')
    for line in newest or ['  (none)']:
        print('  ' + line[:220])
    print('== Market filter now')
    if exchanges is None:
        exchanges = {}
        from core.exchange_handler import ExchangeHandler
        exchanges[str(config.get('exchange', 'binance'))] = ExchangeHandler(config)
        if 'gateio' in venues:
            from core.gateio_handler import GateioHandler
            exchanges['gateio'] = GateioHandler(config)
    for name, ex in exchanges.items():
        try:
            adx, direction, need = leader_reading(ex, config)
        except Exception as e:
            print(f'  {name}: could not read the leader ({type(e).__name__})')
            continue
        if adx is None:
            print(f'  {name}: leader candles unavailable - the filter takes nothing')
            continue
        state = 'OPEN' if adx >= need else 'CLOSED (trend too weak)'
        print(f'  {name}: BTC/USDT 4h ADX {adx:.1f} (needs {need:g}) -> {state}; '
              f'7-day direction {direction} -> only {direction} setups pass')
    return 0


if __name__ == '__main__':
    sys.exit(main())
