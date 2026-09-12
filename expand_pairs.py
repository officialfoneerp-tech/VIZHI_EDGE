"""Build a liquidity-ranked crypto-only pair list, then BACKTEST the strategy
on the pairs we are not already trading before adding any of them.

Binance now lists tokenized equities, commodities and indices as perpetuals
(TSLA, XAU, SAMSUNG, even OPENAI). Those follow stock-market hours and gap at
the open — nothing like the crypto the strategy was validated on — so they are
excluded by `underlyingType`, not by guessing at ticker names.

Usage:
    ./venv/bin/python expand_pairs.py                 # survey + backtest new pairs
    ./venv/bin/python expand_pairs.py --min-vol 50    # volume floor in $M
    ./venv/bin/python expand_pairs.py --apply         # write the list into config.yaml
"""
import sys
import time

import ccxt
import pandas as pd
import yaml

from core.indicators import Indicators

FEE = 0.0005
SL_M = 1.5
DAYS = 45
TRADFI = {'EQUITY', 'HK_EQUITY', 'KR_EQUITY', 'CN_EQUITY',
          'COMMODITY', 'INDEX', 'PREMARKET'}


def crypto_universe(ex, min_vol_usd):
    markets = ex.load_markets()
    perps = []
    for m in markets.values():
        info = m.get('info', {})
        if not (m.get('swap') and m.get('linear') and m.get('quote') == 'USDT'):
            continue
        if not m.get('active') or info.get('status') != 'TRADING':
            continue
        if info.get('contractType') != 'PERPETUAL':
            continue
        if info.get('underlyingType') in TRADFI:
            continue
        perps.append(m)

    tickers = ex.fetch_tickers([m['symbol'] for m in perps])
    out = []
    for m in perps:
        t = tickers.get(m['symbol']) or {}
        vol = t.get('quoteVolume') or 0
        if vol >= min_vol_usd:
            # config uses the plain 'BTC/USDT' form, not 'BTC/USDT:USDT'
            out.append({'symbol': f"{m['base']}/{m['quote']}", 'vol': vol})
    out.sort(key=lambda r: -r['vol'])
    return out


def fetch(ex, pair, tf, days):
    ms = ex.parse_timeframe(tf) * 1000
    since = ex.milliseconds() - days * 86400_000
    rows = []
    while True:
        batch = ex.fetch_ohlcv(pair, tf, since=since, limit=1500)
        if not batch:
            break
        rows += batch
        nxt = batch[-1][0] + ms
        if nxt <= since or nxt > ex.milliseconds():
            break
        since = nxt
        time.sleep(ex.rateLimit / 1000)
    df = pd.DataFrame(rows, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
    return df.drop_duplicates('timestamp').reset_index(drop=True)


def replay(df, scfg):
    """Same entry rules and bracket the live bot uses."""
    df = Indicators.add_all_indicators(df, scfg)
    trades, cooldown = [], -1
    for i in range(210, len(df) - 1):
        if i <= cooldown:
            continue
        c, p = df.iloc[i], df.iloc[i - 1]
        if pd.isna(c.get('adx')) or pd.isna(c.get('atr')) or pd.isna(c.get('rsi')):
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

        entry, atr = c['close'], c['atr']
        risk = atr * SL_M
        tp_dist = min(max(abs(c['ema_long'] - entry), 1.2 * atr), 3.0 * atr)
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
            j = min(i + 24 * 14, len(df) - 1)
            exit_p = df['close'].iloc[j]
        gross = (exit_p - entry) if side == 'LONG' else (entry - exit_p)
        r = (gross - (entry + exit_p) * FEE) / risk
        trades.append(r)
        cooldown = j + (3 if r < 0 else 0)
    return trades


def main():
    args = sys.argv[1:]
    min_vol = 50.0
    if '--min-vol' in args:
        min_vol = float(args[args.index('--min-vol') + 1])
    apply_it = '--apply' in args

    cfg = yaml.safe_load(open('config.yaml'))
    scfg, tf = cfg['strategy'], cfg['timeframe']
    current = set(cfg['trading_pairs'])

    ex = ccxt.binance({'enableRateLimit': True, 'options': {'defaultType': 'future'}})
    universe = crypto_universe(ex, min_vol * 1e6)
    new = [r for r in universe if r['symbol'] not in current]

    print(f'crypto perps with 24h volume >= ${min_vol:.0f}M : {len(universe)}')
    print(f'  already trading : {len(universe) - len(new)}')
    print(f'  candidates      : {len(new)}\n')

    if not new:
        print('nothing new to test.')
        return

    print(f'--- backtesting the {len(new)} candidates, {DAYS}d of {tf} candles ---')
    print('(out-of-sample: the strategy was never tuned on these)\n')

    all_r, per_pair = [], []
    for r in new:
        pair = r['symbol']
        try:
            df = fetch(ex, pair, tf, DAYS)
            if len(df) < 260:
                continue
            rs = replay(df, scfg)
            if rs:
                per_pair.append((pair, len(rs), sum(rs), r['vol']))
                all_r += rs
            print(f'  {pair:18} {len(rs):>3} trades  net {sum(rs):+6.2f}R', flush=True)
        except Exception as e:
            print(f'  {pair:18} skip: {str(e)[:50]}', flush=True)

    n = len(all_r)
    if not n:
        print('\nno signals on the candidates — nothing to add.')
        return
    wins = sum(1 for r in all_r if r > 0)
    print(f'\n=== CANDIDATE PAIRS, {DAYS}d, fee-net ===')
    print(f'  trades   : {n}')
    print(f'  win rate : {wins / n * 100:.1f}%')
    print(f'  avg R    : {sum(all_r) / n:+.3f}')
    print(f'  net R    : {sum(all_r):+.1f}')
    print(f'  per day  : {n / DAYS:.1f} extra trades')

    good = [p for p in per_pair if p[2] > 0]
    print(f'\n  pairs profitable in the test: {len(good)}/{len(per_pair)}')

    if sum(all_r) <= 0:
        print('\n  VERDICT: negative out-of-sample. Do NOT add these pairs.')
        return
    print('\n  VERDICT: positive out-of-sample.')

    if apply_it:
        merged = sorted(current | {r['symbol'] for r in new})
        cfg['trading_pairs'] = merged
        with open('config.yaml', 'w') as f:
            yaml.safe_dump(cfg, f, sort_keys=False, default_flow_style=False)
        print(f'\n  config.yaml updated: {len(merged)} pairs')
    else:
        print('  re-run with --apply to write these into config.yaml')


if __name__ == '__main__':
    main()

