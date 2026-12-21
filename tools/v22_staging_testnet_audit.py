#!/usr/bin/env python3
"""V22 audit of staging adaptive paper trades: Binance Futures testnet vs mainnet.

Staging runs with `use_testnet: true` and no `demo_api_url`, so CCXT's
`set_sandbox_mode(True)` routes market data to Binance Futures testnet.  This
script replays each closed staging trade against cached testnet 1m candles and
against the already-downloaded mainnet 1m candles, and records the first touch
of stop/target, fill-bar extremes and the testnet-vs-mainnet divergence.

Read-only: opens staging.db with `mode=ro`; caches raw testnet data under
/tmp/ve-v22/testnet (never committed).
"""
from __future__ import annotations
import json, sqlite3, urllib.parse, urllib.request
from datetime import datetime, timezone
from pathlib import Path
import pandas as pd

ROOT = Path('/home/ubuntu/edge-v22')
EVID = ROOT / 'research/external_tech/evidence/v22'
CACHE = Path('/tmp/ve-v22')
TCACHE = CACHE / 'testnet'
TCACHE.mkdir(parents=True, exist_ok=True)
STAGING_DB = '/home/ubuntu/edge-staging/data/staging.db'
TESTNET = 'https://testnet.binancefuture.com/fapi/v1/klines'
TF1 = 60_000


def ms(s):
    if isinstance(s, (int, float)):
        return int(s)
    dt = datetime.fromisoformat(str(s).replace(' ', 'T'))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


def iso(t):
    return datetime.fromtimestamp(t / 1000, timezone.utc).isoformat()


def fetch_klines(symbol, interval, start_ms, end_ms):
    rows = []
    cur = start_ms
    while cur <= end_ms:
        q = urllib.parse.urlencode({
            'symbol': symbol, 'interval': interval,
            'startTime': cur, 'endTime': end_ms, 'limit': 1500,
        })
        req = urllib.request.Request(f'{TESTNET}?{q}', headers={'User-Agent': 'vizhi-v22-audit'})
        batch = json.loads(urllib.request.urlopen(req, timeout=30).read())
        if not batch:
            break
        rows.extend(batch)
        nxt = int(batch[-1][0]) + 60_000 * (1 if interval == '1m' else 240)
        if nxt <= cur or len(batch) < 1500:
            break
        cur = nxt
    return rows


def load_testnet(pair, start_ms, end_ms):
    sym = pair.split('/')[0].upper() + 'USDT'
    p = TCACHE / f'{sym}_1m_{start_ms}_{end_ms}.csv'
    if p.exists():
        return pd.read_csv(p)
    rows = fetch_klines(sym, '1m', start_ms, end_ms)
    df = pd.DataFrame(rows, columns=[
        'ts', 'open', 'high', 'low', 'close', 'volume', 'close_ts',
        'quote_volume', 'trades', 'taker_buy_base', 'taker_buy_quote', 'ignore'])
    for c in ('open', 'high', 'low', 'close', 'volume'):
        df[c] = pd.to_numeric(df[c], errors='coerce')
    df['ts'] = pd.to_numeric(df['ts']).astype('int64')
    df = df[['ts', 'open', 'high', 'low', 'close', 'volume']].drop_duplicates('ts').sort_values('ts')
    df.to_csv(p, index=False)
    return df


def load_mainnet(pair):
    sym = pair.split('/')[0].upper() + 'USDT'
    p = CACHE / f'binance_{sym}_1m.csv'
    if not p.exists():
        return None
    return pd.read_csv(p)


def replay_window(df, side, entry, stop, target, fill_start_ms, exit_ms):
    """First touch of entry/stop/target on 1m bars from fill bar open to exit bar close.

    Fill requires the bar to trade at the limit entry price (short: high>=entry;
    long: low<=entry).  After the first fill bar, stop is checked before target
    (conservative) within a bar.  Returns fill time, first touch and extremes.
    """
    s = 1 if side == 'LONG' else -1
    w = df[(df.ts >= fill_start_ms) & (df.ts <= exit_ms)].reset_index(drop=True)
    judged_ts = (exit_ms // 3_600_000) * 3_600_000 - 3_600_000
    out = {
        'bars_1m': int(len(w)),
        'fill_time': None,
        'fill_bar_high': None, 'fill_bar_low': None,
        'fill_bar_stop_touched': False, 'fill_bar_target_touched': False,
        'first_touch': None, 'first_touch_time': None,
        'stop_touched': False, 'target_touched': False,
        'min_low_to_exit': None, 'max_high_to_exit': None,
        'exit_bar_high': None, 'exit_bar_low': None,
        'exit_bar_close': None,
        'judged_bar_open': iso(judged_ts),
    }
    if not len(w):
        return out
    # judged bar = last closed 1h bar before the exit cycle ran (staging exits
    # ~1 minute after the hour, so the bar is [floor(hour)-1h, floor(hour))).
    eb = df[(df.ts >= judged_ts) & (df.ts < judged_ts + 3_600_000)]
    if len(eb):
        out['exit_bar_high'] = float(eb.high.max())
        out['exit_bar_low'] = float(eb.low.min())
        out['exit_bar_close'] = float(eb.sort_values('ts').iloc[-1].close)
    out['min_low_to_exit'] = float(w.low.min())
    out['max_high_to_exit'] = float(w.high.max())
    filled = False
    for _, b in w.iterrows():
        o, h, l = float(b.open), float(b.high), float(b.low)
        if not filled:
            if (s == -1 and h >= entry) or (s == 1 and l <= entry):
                filled = True
                out['fill_time'] = iso(int(b.ts))
                fb_start = (int(b.ts) // 3_600_000) * 3_600_000
                fb = df[(df.ts >= fb_start) & (df.ts < fb_start + 3_600_000)]
                if len(fb):
                    out['fill_bar_high'] = float(fb.high.max())
                    out['fill_bar_low'] = float(fb.low.min())
            else:
                continue
        s_touch = (h >= stop) if s == -1 else (l <= stop)
        t_touch = (l <= target) if s == -1 else (h >= target)
        if s_touch:
            out['stop_touched'] = True
        if t_touch:
            out['target_touched'] = True
        if int(b.ts) < (fill_start_ms // 3_600_000) * 3_600_000 + 3_600_000:
            out['fill_bar_stop_touched'] = out['fill_bar_stop_touched'] or s_touch
            out['fill_bar_target_touched'] = out['fill_bar_target_touched'] or t_touch
        if out['first_touch'] is None and (s_touch or t_touch):
            if s_touch and t_touch:
                out['first_touch'] = 'STOP'
            elif s_touch:
                out['first_touch'] = 'STOP'
            else:
                out['first_touch'] = 'TARGET'
            out['first_touch_time'] = iso(int(b.ts))
    return out


def main():
    con = sqlite3.connect(f'file:{STAGING_DB}?mode=ro', uri=True)
    con.row_factory = sqlite3.Row
    trades = [dict(r) for r in con.execute(
        "select id,pair,side,entry_price,exit_price,stop_loss,take_profit,entry_time,exit_time,"
        "exit_reason,pnl,fees,signal_metadata from trades "
        "where is_paper=1 and strategy='adaptive' and exit_time is not null order by id")]
    con.close()
    rows = []
    for t in trades:
        sm = json.loads(t.pop('signal_metadata') or '{}')
        fill_bar_open = ms(sm.get('source_candle_time') or t['entry_time'])
        fill_start = (fill_bar_open // 3_600_000) * 3_600_000
        exit_ms = ms(t['exit_time'])
        side = t['side']
        entry, stop, target = float(t['entry_price']), float(t['stop_loss']), float(t['take_profit'])
        pair = t['pair'].replace('/USDT', '/USDT:USDT') if ':' not in t['pair'] else t['pair']
        try:
            tdf = load_testnet(pair, fill_start, exit_ms + 3_600_000)
            tres = replay_window(tdf, side, entry, stop, target, fill_start, exit_ms)
            terr = None
        except Exception as e:
            tres = None
            terr = f'{type(e).__name__}: {e}'
        mdf = load_mainnet(pair)
        mres = replay_window(mdf, side, entry, stop, target, fill_start, exit_ms) if mdf is not None else None
        expected = 'STOP' if t['exit_reason'] == 'Stop Loss' else ('TARGET' if t['exit_reason'] == 'Take Profit' else None)
        row = {
            'id': t['id'], 'pair': t['pair'], 'side': side,
            'entry_time': t['entry_time'], 'exit_time': t['exit_time'],
            'fill_bar_open': iso(fill_start),
            'entry_price': entry, 'stop_loss': stop, 'take_profit': target,
            'recorded_exit_reason': t['exit_reason'], 'expected_touch': expected,
            'recorded_exit_price': float(t['exit_price']),
            'pnl': float(t['pnl']), 'fees': float(t['fees']),
            'signal_metadata': sm,
            'testnet': tres, 'testnet_error': terr,
            'testnet_matches_recorded': bool(tres and tres['first_touch'] == expected),
            'mainnet': mres,
            'mainnet_matches_recorded': bool(mres and mres['first_touch'] == expected),
        }
        rows.append(row)

    # Summary: which trades only match on testnet, and key divergences
    summary = {
        'trade_count': len(rows),
        'testnet_matches': sum(r['testnet_matches_recorded'] for r in rows),
        'mainnet_matches': sum(r['mainnet_matches_recorded'] for r in rows),
        'testnet_only_matches': [r['id'] for r in rows if r['testnet_matches_recorded'] and not r['mainnet_matches_recorded']],
        'both_match': [r['id'] for r in rows if r['testnet_matches_recorded'] and r['mainnet_matches_recorded']],
        'neither_match': [r['id'] for r in rows if not r['testnet_matches_recorded'] and not r['mainnet_matches_recorded']],
        'staging_exit_reasons': {
            'Take Profit': sum(r['recorded_exit_reason'] == 'Take Profit' for r in rows),
            'Stop Loss': sum(r['recorded_exit_reason'] == 'Stop Loss' for r in rows),
        },
        'staging_net_pnl': round(sum(r['pnl'] for r in rows), 4),
        'staging_fees': round(sum(r['fees'] for r in rows), 4),
    }
    # Divergence stats for each trade's exit bar
    div = []
    for r in rows:
        tn, mn = r['testnet'] or {}, r['mainnet'] or {}
        if tn.get('exit_bar_low') is not None and mn.get('exit_bar_low') is not None:
            div.append({
                'id': r['id'], 'pair': r['pair'],
                'exit_bar_testnet_high': tn.get('exit_bar_high'),
                'exit_bar_mainnet_high': mn.get('exit_bar_high'),
                'exit_bar_testnet_low': tn.get('exit_bar_low'),
                'exit_bar_mainnet_low': mn.get('exit_bar_low'),
                'testnet_high_minus_mainnet_high': round(tn['exit_bar_high'] - mn['exit_bar_high'], 8),
                'testnet_low_minus_mainnet_low': round(tn['exit_bar_low'] - mn['exit_bar_low'], 8),
            })
    out = {
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'source': {
            'staging_db': STAGING_DB,
            'testnet_endpoint': TESTNET,
            'mainnet_cache': str(CACHE),
            'note': 'staging config use_testnet=true without demo_api_url -> CCXT sandbox/testnet market data',
        },
        'summary': summary,
        'exit_bar_divergences': div,
        'trades': rows,
    }
    (EVID / 'staging_testnet_audit.json').write_text(json.dumps(out, indent=2, default=str))

    lines = [
        '# V22 Staging Adaptive Testnet vs Mainnet Audit', '',
        f"Generated: {out['generated_utc']}", '',
        '## Finding', '',
        'Staging `/home/ubuntu/edge-staging/config.yaml` sets `use_testnet: true` and does not set',
        '`demo_api_url`, so `ExchangeHandler` calls CCXT `set_sandbox_mode(True)`. The engine logs',
        '`Enabled binance Sandbox / Testnet mode.` Market data for staging adaptive paper trades',
        'therefore comes from **Binance Futures testnet**, not mainnet. Testnet prices can diverge',
        'sharply from mainnet on thin alt pairs, producing wicks/targets that never existed on mainnet.',
        '',
        '## Summary', '',
        f"- Closed staging adaptive trades audited: {summary['trade_count']}",
        f"- Recorded exit reason matched by testnet 1m replay: {summary['testnet_matches']}/{summary['trade_count']}",
        f"- Recorded exit reason matched by mainnet 1m replay: {summary['mainnet_matches']}/{summary['trade_count']}",
        f"- Testnet-only matches: {summary['testnet_only_matches']}",
        f"- Both match: {summary['both_match']}",
        f"- Neither match: {summary['neither_match']}",
        f"- Staging exits: {summary['staging_exit_reasons']}; net P&L {summary['staging_net_pnl']} USD, fees {summary['staging_fees']} USD",
        '',
        '## Per-trade replay', '',
        '| id | pair | side | entry time (UTC) | fill bar | recorded exit | expected touch | testnet first | mainnet first | testnet match | mainnet match |',
        '|---:|---|---|---|---|---|---|---|---|---|---|',
    ]
    for r in rows:
        tn = r['testnet'] or {}
        mn = r['mainnet'] or {}
        lines.append(
            f"| {r['id']} | {r['pair']} | {r['side']} | {r['entry_time']} | {r['fill_bar_open']} | "
            f"{r['recorded_exit_reason']} | {r['expected_touch']} | {tn.get('first_touch')} | "
            f"{mn.get('first_touch')} | {r['testnet_matches_recorded']} | {r['mainnet_matches_recorded']} |")
    lines += ['', '## Exit-bar testnet vs mainnet extremes', '',
              '| id | pair | testnet high | mainnet high | testnet low | mainnet low |',
              '|---:|---|---:|---:|---:|---:|']
    for d in div:
        lines.append(
            f"| {d['id']} | {d['pair']} | {d['exit_bar_testnet_high']} | {d['exit_bar_mainnet_high']} | "
            f"{d['exit_bar_testnet_low']} | {d['exit_bar_mainnet_low']} |")
    lines += ['', '## Key case: AVAX staging trade #2', '',
              '- Recorded: SHORT @ 5.613, TP 5.323907, exit 2026-12-07 17:01:07 UTC, +$2.5245 (+2.55R).',
              '- Testnet 15:00 UTC fill-bar high = 5.7170 (< stop 5.72419); testnet 16:00 UTC judged-bar low =',
              '  5.1000 (1m wick at 16:28 UTC), so TP 5.323907 prints on testnet and staging books +2.55R.',
              '- Mainnet Binance Futures 15:00 UTC fill-bar high = 5.7280 >= stop 5.72419, so on mainnet the',
              '  trade is stopped out on its fill bar (-1R), not a take profit. Mainnet 16:00 UTC judged-bar',
              '  low = 5.6040 (spot 5.6100) never reaches TP. The trade flips from TP on testnet to SL on mainnet.',
              '- The testnet-only flash wick is 1m-visible only on testnet and is not a mainnet executable price.',
              '',
              '## Implications', '',
              '- Staging paper P&L is an operations/smoke-test signal only; it is **not** strategy evidence',
              '  and must not be compared with mainnet C2/VOL paper books or used for promotion.',
              '- Any future staging run intended as strategy evidence must use mainnet public market data',
              '  (or a documented demo endpoint whose market data is validated against mainnet), not the',
              '  Binance testnet sandbox price feed.',
              '- The same finding applies to all staging strategies (adaptive, supply_demand, gold_oil):',
              '  entry/exit prices come from the sandbox feed while `dry_run: true` only disables orders.',
              ]
    (EVID / 'STAGING_TESTNET_AUDIT_V22.md').write_text('\n'.join(lines) + '\n')
    print(json.dumps(summary, indent=2))
    for r in rows:
        tn = r['testnet'] or {}
        mn = r['mainnet'] or {}
        print(r['id'], r['pair'], r['recorded_exit_reason'], 'testnet', tn.get('first_touch'), 'mainnet', mn.get('first_touch'),
              'testnet_match', r['testnet_matches_recorded'], 'mainnet_match', r['mainnet_matches_recorded'],
              'exitbar lows', tn.get('exit_bar_low'), mn.get('exit_bar_low'))


if __name__ == '__main__':
    main()
