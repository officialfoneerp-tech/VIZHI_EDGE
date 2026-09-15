"""Compare what the live bot actually did against what the backtest predicted.

Reads the mean-reversion trades the bot has taken since the strategy switch,
computes the same metrics the backtest reports, and replays the identical entry
rules over the same window and pairs so the two are measured like for like.

Usage:
    ./venv/bin/python compare_live.py                    # all accounts, since the v4.0 switch
    ./venv/bin/python compare_live.py 2026-08-20         # from a date
    ./venv/bin/python compare_live.py 2026-08-20 1       # only user 1 (the admin account)
    ./venv/bin/python compare_live.py --user 1           # user 1, since the v4.0 switch

Scope to a single user when more than one account is trading: mixing two
accounts hides the thing you are trying to measure, because they run different
risk settings and start at different times.
"""
import os
import sys
import time
from datetime import datetime, timezone

import ccxt
import pandas as pd
import yaml
from dotenv import load_dotenv

load_dotenv()

from core.indicators import Indicators
from database.db_handler import DBHandler

# Mean reversion went live on this date; earlier trades used the retired
# crossover strategy and would poison the comparison.
V4_SWITCH = '2026-08-13'

FEE = 0.0005
SL_M = 1.5


# ── live side ───────────────────────────────────────────────────────
def live_stats(db, since, user_id=None):
    session = db.get_session()
    try:
        from sqlalchemy import text
        scope = 'AND user_id = :uid' if user_id else ''
        params = {'since': since}
        if user_id:
            params['uid'] = user_id
        rows = session.execute(text(f"""
            SELECT pair, side, entry_price, exit_price, amount, entry_atr,
                   pnl, exit_reason, entry_time, exit_time
            FROM trades
            WHERE status='CLOSED' AND pnl IS NOT NULL
              AND entry_time >= :since {scope}
            ORDER BY entry_time
        """), params).fetchall()
    finally:
        db.Session.remove()

    trades = []
    for r in rows:
        pair, side, entry, exit_p, amount, atr, pnl = r[0], r[1], r[2], r[3], r[4], r[5], float(r[6])
        risk = (atr or 0) * SL_M * (amount or 0)
        trades.append({
            'pair': pair, 'side': side, 'pnl': pnl,
            'r': (pnl / risk) if risk > 0 else None,
            'reason': r[7],
            'minutes': ((r[9] - r[8]).total_seconds() / 60) if r[8] and r[9] else None,
            'notional': (entry or 0) * (amount or 0),
        })
    return trades


def summarise(trades, label):
    n = len(trades)
    if not n:
        return {'label': label, 'n': 0}
    wins = [t for t in trades if t['pnl'] > 0]
    rs = [t['r'] for t in trades if t.get('r') is not None]
    mins = [t['minutes'] for t in trades if t.get('minutes')]
    return {
        'label': label, 'n': n,
        'win_rate': len(wins) / n * 100,
        'avg_r': (sum(rs) / len(rs)) if rs else None,
        'net_r': sum(rs) if rs else None,
        'net_usd': sum(t['pnl'] for t in trades),
        'avg_min': (sum(mins) / len(mins)) if mins else None,
    }


# ── backtest side ───────────────────────────────────────────────────
def fetch(ex, pair, tf, since_ms):
    ms = ex.parse_timeframe(tf) * 1000
    out, cursor = [], since_ms
    while True:
        batch = ex.fetch_ohlcv(pair, tf, since=cursor, limit=1500)
        if not batch:
            break
        out += batch
        nxt = batch[-1][0] + ms
        if nxt <= cursor or nxt > ex.milliseconds():
            break
        cursor = nxt
        time.sleep(ex.rateLimit / 1000)
    df = pd.DataFrame(out, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
    df = df.drop_duplicates('timestamp').reset_index(drop=True)
    df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
    return df


def simulate(df, i, side, atr, ema_long):
    """Same bracket the live bot uses: stop 1.5 ATR, target at the mean."""
    entry = df['close'].iloc[i]
    risk = atr * SL_M
    tp_dist = min(max(abs(ema_long - entry), 1.2 * atr), 3.0 * atr)
    sl = entry - risk if side == 'LONG' else entry + risk
    tp = entry + tp_dist if side == 'LONG' else entry - tp_dist
    for j in range(i + 1, min(i + 1 + 24 * 14, len(df))):
        hi, lo = df['high'].iloc[j], df['low'].iloc[j]
        if side == 'LONG':
            if lo <= sl: exit_p = sl; break
            if hi >= tp: exit_p = tp; break
        else:
            if hi >= sl: exit_p = sl; break
            if lo <= tp: exit_p = tp; break
    else:
        exit_p = df['close'].iloc[min(i + 24 * 14, len(df) - 1)]
        j = min(i + 24 * 14, len(df) - 1)
    gross = (exit_p - entry) if side == 'LONG' else (entry - exit_p)
    fees = (entry + exit_p) * FEE
    hours = j - i
    return (gross - fees) / risk, hours


def backtest(pairs, tf, since_ms, scfg):
    ex = ccxt.binance({'enableRateLimit': True, 'options': {'defaultType': 'future'}})
    tf_ms = ex.parse_timeframe(tf) * 1000
    # Indicators need ~210 bars of history BEFORE the comparison window, or
    # every candle in a short window sits inside the warm-up and no signal can
    # ever fire. Fetch the run-up, then only count signals at/after `since`.
    warmup_ms = 260 * tf_ms
    fetch_from = since_ms - warmup_ms
    since_ts = pd.Timestamp(since_ms, unit='ms')

    trades = []
    for pair in pairs:
        try:
            df = fetch(ex, pair, tf, fetch_from)
            if len(df) < 210:
                print(f'  {pair:16s} only {len(df)} bars — not enough history')
                continue
            df = Indicators.add_all_indicators(df, scfg)
            cooldown_until = -1
            for i in range(210, len(df) - 1):
                if i <= cooldown_until:
                    continue
                if df['timestamp'].iloc[i] < since_ts:
                    continue   # warm-up run-up, not part of the comparison
                c, p = df.iloc[i], df.iloc[i - 1]
                if pd.isna(c.get('adx')) or pd.isna(c.get('atr')):
                    continue
                if c['adx'] > 30:
                    continue
                if (c['atr'] * SL_M) < (c['close'] * 2 * FEE * 5):
                    continue
                side = None
                if p['rsi'] < 28 and c['rsi'] > p['rsi'] and c['close'] > c['open']:
                    side = 'LONG'
                elif p['rsi'] > 72 and c['rsi'] < p['rsi'] and c['close'] < c['open']:
                    side = 'SHORT'
                if not side:
                    continue
                r, held = simulate(df, i, side, c['atr'], float(c['ema_long']))
                trades.append({'pair': pair, 'side': side, 'pnl': r, 'r': r,
                               'minutes': held * 60, 'reason': None})
                cooldown_until = i + held + (3 if r < 0 else 0)
        except Exception as e:
            print(f'  {pair:16s} skip: {e}', flush=True)
    return trades


def row(s):
    if not s['n']:
        return f"  {s['label']:<22} no trades yet"
    avg_r = f"{s['avg_r']:+.3f}" if s['avg_r'] is not None else '   -  '
    net_r = f"{s['net_r']:+.1f}" if s['net_r'] is not None else '  -  '
    avg_m = f"{s['avg_min']:.0f}m" if s['avg_min'] else '  -'
    return (f"  {s['label']:<22} {s['n']:>4}  {s['win_rate']:>5.1f}%  "
            f"{avg_r:>8}  {net_r:>7}  {avg_m:>6}")


def main():
    args = [a for a in sys.argv[1:]]
    user_id = None
    if '--user' in args:
        i = args.index('--user')
        user_id = int(args[i + 1])
        del args[i:i + 2]
    since_str = args[0] if args else V4_SWITCH
    if len(args) > 1:
        user_id = int(args[1])

    since = datetime.fromisoformat(since_str).replace(tzinfo=timezone.utc)
    cfg = yaml.safe_load(open('config.yaml'))

    db = DBHandler(os.environ.get('DATABASE_URL', 'sqlite:///database/tradingbot.db'))
    live = live_stats(db, since.replace(tzinfo=None), user_id=user_id)

    who = f'user {user_id}' if user_id else 'all accounts'
    print(f'\n=== LIVE vs BACKTEST — mean reversion, {who}, since {since_str} ===\n')
    if not live:
        print('  No live mean-reversion trades yet. Re-run once the bot has traded.\n')
        return

    pairs = sorted({t['pair'] for t in live})
    print(f'  live trades on {len(pairs)} pair(s): {", ".join(pairs)}')
    print('  replaying the same rules over the same window...\n')

    bt = backtest(pairs, cfg['timeframe'], int(since.timestamp() * 1000), cfg['strategy'])

    print(f"\n  {'':<22} {'n':>4}  {'win%':>6}  {'avg R':>8}  {'net R':>7}  {'avg':>6}")
    print('  ' + '-' * 62)
    print(row(summarise(live, 'LIVE')))
    print(row(summarise(bt, 'BACKTEST (same window)')))

    ls, bs = summarise(live, 'l'), summarise(bt, 'b')
    print()
    if ls['n'] < 15:
        print(f"  Only {ls['n']} live trades — too few to judge. Aim for 20-30.")
    if ls.get('avg_r') is not None and bs.get('avg_r') is not None:
        gap = ls['avg_r'] - bs['avg_r']
        print(f"  Edge gap (live - backtest): {gap:+.3f} R per trade")
        if gap < -0.10:
            print('  Live is materially worse than the replay. Likely causes, in order:')
            print('    - slippage on market entries/exits')
            print('    - take-profit missed while the bot was between cycles')
            print('    - real fees above the 0.05%/leg assumed here')

    by_reason = {}
    for t in live:
        by_reason[t['reason'] or 'unknown'] = by_reason.get(t['reason'] or 'unknown', 0) + 1
    if by_reason:
        print('\n  live exits:', ', '.join(f'{k}={v}' for k, v in sorted(by_reason.items())))
    print()


if __name__ == '__main__':
    main()

