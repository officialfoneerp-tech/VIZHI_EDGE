#!/usr/bin/env python3
"""V22 read-only public market data download + manifest for forward-trade replay.

Free, keyless Binance USD-M and Gate USDT-futures endpoints. Raw files live in
/tmp/ve-v22 (not committed); this tool writes a verified manifest + quality
audit under research/external_tech/evidence/v22/data/.
"""
from __future__ import annotations
import hashlib, json, sqlite3, time, urllib.parse, urllib.request
from datetime import datetime, timezone
from pathlib import Path
import pandas as pd

ROOT = Path('/home/ubuntu/edge-v22')
OUT = Path('/tmp/ve-v22')
EVID = ROOT / 'research/external_tech/evidence/v22/data'
EVID.mkdir(parents=True, exist_ok=True)
SNAP = ROOT / 'research/external_tech/evidence/v22/forward_paper_snapshot.json'
STAGING_DB = '/home/ubuntu/edge-staging/data/staging.db'
UA = {'User-Agent': 'vizhi-edge-v22-research/1.0'}
BINANCE = 'https://fapi.binance.com'
GATE = 'https://api.gateio.ws/api/v4'
TF_MS = {'1m': 60_000, '5m': 300_000, '15m': 900_000, '1h': 3_600_000, '4h': 14_400_000}


def get_json(url, tries=4):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode())
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(0.6 * (i + 1))
    raise RuntimeError(f'{url}: {last}')


def b_symbol(pair):
    return pair.split('/')[0].upper() + 'USDT'


def g_contract(pair):
    return pair.split('/')[0].upper() + '_USDT'


def binance_klines(symbol, interval, start_ms, end_ms):
    out = {}
    since = int(start_ms)
    while since < end_ms:
        url = (f'{BINANCE}/fapi/v1/klines?symbol={urllib.parse.quote(symbol)}'
               f'&interval={interval}&startTime={since}&endTime={int(end_ms)}&limit=1500')
        rows = get_json(url)
        if not rows:
            break
        for r in rows:
            out[int(r[0])] = r
        nxt = int(rows[-1][0]) + TF_MS[interval]
        if nxt <= since:
            break
        since = nxt
        if len(rows) < 1500:
            break
        time.sleep(0.08)
    return out


def gate_klines(contract, interval, start_ms, end_ms, max_points=1800):
    out = {}
    step = TF_MS[interval] // 1000
    now_s = int(time.time())
    # Gate caps historical 1m at ~10,000 recent points; clamp and let caller
    # report the clamped window rather than silently pretending full coverage.
    floor_s = now_s - 9900 * 60 if interval == '1m' else 0
    since = max(int(start_ms) // 1000, floor_s)
    until = int(end_ms) // 1000
    if since >= until:
        return out
    span = max_points * step
    while since < until:
        chunk_to = min(until, since + span)
        url = (f'{GATE}/futures/usdt/candlesticks?contract={urllib.parse.quote(contract)}'
               f'&interval={interval}&from={since}&to={chunk_to}')
        rows = get_json(url)
        if not rows:
            break
        for r in rows:
            out[int(r['t']) * 1000] = [int(r['t']) * 1000, float(r['o']), float(r['h']),
                                        float(r['l']), float(r['c']), float(r['v'])]
        nxt = chunk_to
        if nxt <= since:
            break
        since = nxt
        time.sleep(0.12)
    return out


def binance_funding(symbol, start_ms, end_ms):
    out = {}
    since = int(start_ms)
    while since < end_ms:
        url = (f'{BINANCE}/fapi/v1/fundingRate?symbol={urllib.parse.quote(symbol)}'
               f'&startTime={since}&endTime={int(end_ms)}&limit=1000')
        rows = get_json(url)
        if not rows:
            break
        for r in rows:
            out[int(r['fundingTime'])] = float(r['fundingRate'])
        nxt = int(rows[-1]['fundingTime']) + 1
        if nxt <= since:
            break
        since = nxt
        if len(rows) < 1000:
            break
        time.sleep(0.08)
    return out


def gate_funding(contract, start_ms, end_ms):
    out = {}
    since = int(start_ms) // 1000
    until = int(end_ms) // 1000
    while since < until:
        url = (f'{GATE}/futures/usdt/funding_rate?contract={urllib.parse.quote(contract)}'
               f'&from={since}&to={until}&limit=1000')
        rows = get_json(url)
        if not rows:
            break
        for r in rows:
            out[int(r['t']) * 1000] = float(r['r'])
        nxt = max(int(r['t']) for r in rows) + 1
        if nxt <= since:
            break
        since = nxt
        if len(rows) < 1000:
            break
        time.sleep(0.12)
    return out


def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def save_csv(rows, path):
    recs = []
    for k in sorted(rows):
        r = rows[k]
        recs.append([int(r[0]), float(r[1]), float(r[2]), float(r[3]),
                     float(r[4]), float(r[5])])
    df = pd.DataFrame(recs, columns=['ts', 'open', 'high', 'low', 'close', 'volume'])
    df.to_csv(path, index=False)
    return df


def quality(df, interval):
    step = TF_MS[interval]
    ts = df['ts'].astype('int64').tolist()
    ohlc_bad = int(((df.high < df[['open', 'close']].max(axis=1)) |
                    (df.low > df[['open', 'close']].min(axis=1)) |
                    (df[['open', 'high', 'low', 'close']] <= 0).any(axis=1)).sum())
    zero_vol = int((df.volume <= 0).sum())
    dup = len(ts) - len(set(ts))
    misaligned = sum(1 for t in ts if t % step != 0)
    gaps = 0
    if ts:
        expected = int((ts[-1] - ts[0]) // step) + 1
        gaps = expected - len(set(ts))
    return {
        'bars': len(df), 'first_ms': ts[0] if ts else None, 'last_ms': ts[-1] if ts else None,
        'first_iso': datetime.fromtimestamp(ts[0] / 1000, timezone.utc).isoformat() if ts else None,
        'last_iso': datetime.fromtimestamp(ts[-1] / 1000, timezone.utc).isoformat() if ts else None,
        'missing_bars': int(gaps), 'duplicates': dup, 'misaligned': misaligned,
        'ohlc_violations': ohlc_bad, 'zero_volume_bars': zero_vol,
        'min_close': float(df.close.min()) if len(df) else None,
        'max_close': float(df.close.max()) if len(df) else None,
    }


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    snap = json.load(open(SNAP))
    trades = []
    for book, obj in snap.items():
        for t in obj['closed']:
            trades.append({'book': book, 'pair': t['pair'], 'side': t['side'],
                           'entry_ms': int(t['entry_ms']), 'exit_ms': int(t['exit_ms']),
                           'entry': t['entry'], 'exit': t['exit'], 'reason': t['reason'],
                           'r': t['r'], 'id': t['id']})
    con = sqlite3.connect(f'file:{STAGING_DB}?mode=ro', uri=True)
    con.row_factory = sqlite3.Row
    for r in con.execute("select id,pair,side,exchange,entry_time,exit_time,entry_price,exit_price,exit_reason,pnl,stop_loss,take_profit,strategy from trades where is_paper=1"):
        d = dict(r)
        if not d['exit_time']:
            continue
        em = int(datetime.fromisoformat(d['entry_time']).replace(tzinfo=timezone.utc).timestamp() * 1000)
        xm = int(datetime.fromisoformat(d['exit_time']).replace(tzinfo=timezone.utc).timestamp() * 1000)
        trades.append({'book': 'staging_' + d['strategy'], 'pair': d['pair'].replace('/USDT', '/USDT:USDT')
                       if ':' not in d['pair'] else d['pair'], 'side': d['side'],
                       'entry_ms': em, 'exit_ms': xm, 'entry': d['entry_price'],
                       'exit': d['exit_price'], 'reason': d['exit_reason'], 'r': None,
                       'id': str(d['id']), 'staging_exchange': d['exchange'],
                       'staging_pair': d['pair'], 'stop': d['stop_loss'], 'target': d['take_profit']})
    con.close()
    # unique symbols and time windows per pair; wide 4h context for indicators
    pairs = sorted({t['pair'] for t in trades})
    pair_windows = {}
    for p in pairs:
        rows = [t for t in trades if t['pair'] == p]
        lo = min(t['entry_ms'] for t in rows) - 12 * 3600_000
        hi = max(t['exit_ms'] for t in rows) + 12 * 3600_000
        # 4h warmup: at least 220 bars before first signal
        pair_windows[p] = {'lo': lo, 'hi': hi, 'warm4h': lo - 480 * TF_MS['4h']}

    manifest = {'generated_utc': datetime.now(timezone.utc).isoformat(),
                'sources': {
                    'binance_klines': f'{BINANCE}/fapi/v1/klines',
                    'binance_funding': f'{BINANCE}/fapi/v1/fundingRate',
                    'gate_candles': f'{GATE}/futures/usdt/candlesticks',
                    'gate_funding': f'{GATE}/futures/usdt/funding_rate'},
                'raw_cache': str(OUT), 'pairs': {}, 'errors': {}}
    for p in pairs:
        w = pair_windows[p]
        rec = {'binance_symbol': b_symbol(p), 'gate_contract': g_contract(p),
               'window': w, 'files': {}}
        # 1m around trades (Binance)
        try:
            b1 = binance_klines(b_symbol(p), '1m', w['lo'], w['hi'])
            f = OUT / f"binance_{b_symbol(p)}_1m.csv"
            df = save_csv(b1, f)
            rec['files']['binance_1m'] = {'path': str(f), 'sha256': sha(f), **quality(df, '1m')}
        except Exception as e:  # noqa: BLE001
            manifest['errors'][f'binance_1m:{p}'] = str(e)
        try:
            b4 = binance_klines(b_symbol(p), '4h', w['warm4h'], w['hi'])
            f = OUT / f"binance_{b_symbol(p)}_4h.csv"
            df = save_csv(b4, f)
            rec['files']['binance_4h'] = {'path': str(f), 'sha256': sha(f), **quality(df, '4h')}
        except Exception as e:  # noqa: BLE001
            manifest['errors'][f'binance_4h:{p}'] = str(e)
        try:
            bf = binance_funding(b_symbol(p), w['lo'] - 30 * 86400_000, w['hi'])
            f = OUT / f"binance_{b_symbol(p)}_funding.json"
            json.dump({str(k): v for k, v in sorted(bf.items())}, open(f, 'w'), indent=1)
            rec['files']['binance_funding'] = {'path': str(f), 'sha256': sha(f), 'events': len(bf),
                                                'first_ms': min(bf) if bf else None,
                                                'last_ms': max(bf) if bf else None}
        except Exception as e:  # noqa: BLE001
            manifest['errors'][f'binance_funding:{p}'] = str(e)
        # Gate cross-venue 1m and funding (best effort; some alt symbols absent)
        try:
            g1 = gate_klines(g_contract(p), '1m', w['lo'], w['hi'])
            if g1:
                f = OUT / f"gate_{g_contract(p)}_1m.csv"
                df = save_csv(g1, f)
                rec['files']['gate_1m'] = {'path': str(f), 'sha256': sha(f),
                                           'clamped_to_recent_gate_cap': True,
                                           **quality(df, '1m')}
            else:
                manifest['errors'][f'gate_1m:{p}'] = 'empty or older than Gate 10k-point cap'
        except Exception as e:  # noqa: BLE001
            manifest['errors'][f'gate_1m:{p}'] = str(e)
        try:
            g4 = gate_klines(g_contract(p), '4h', w['warm4h'], w['hi'])
            if g4:
                f = OUT / f"gate_{g_contract(p)}_4h.csv"
                df = save_csv(g4, f)
                rec['files']['gate_4h'] = {'path': str(f), 'sha256': sha(f), **quality(df, '4h')}
            else:
                manifest['errors'][f'gate_4h:{p}'] = 'empty'
        except Exception as e:  # noqa: BLE001
            manifest['errors'][f'gate_4h:{p}'] = str(e)
        try:
            gf = gate_funding(g_contract(p), w['lo'] - 10 * 86400_000, w['hi'])
            if gf:
                f = OUT / f"gate_{g_contract(p)}_funding.json"
                json.dump({str(k): v for k, v in sorted(gf.items())}, open(f, 'w'), indent=1)
                rec['files']['gate_funding'] = {'path': str(f), 'sha256': sha(f), 'events': len(gf),
                                                 'first_ms': min(gf), 'last_ms': max(gf)}
            else:
                manifest['errors'][f'gate_funding:{p}'] = 'empty'
        except Exception as e:  # noqa: BLE001
            manifest['errors'][f'gate_funding:{p}'] = str(e)
        manifest['pairs'][p] = rec
        print(p, 'binance_1m', rec['files'].get('binance_1m', {}).get('bars'),
              'binance_4h', rec['files'].get('binance_4h', {}).get('bars'),
              'gate_1m', rec['files'].get('gate_1m', {}).get('bars'), flush=True)
    (EVID / 'dataset_manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    (EVID / 'trade_inventory.json').write_text(json.dumps(trades, indent=2) + '\n')
    print('written manifest', len(manifest['pairs']), 'pairs', len(manifest['errors']), 'errors')


if __name__ == '__main__':
    main()
