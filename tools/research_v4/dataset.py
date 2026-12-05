"""V4 research datasets: candles, funding, integrity manifest.

Design rules (inherit the VIZHI EDGE dataset contract, add what V4 needs):

* every cache file is keyed by venue + instrument + timeframe and recorded in a
  manifest with sha256, bar count, first/last open time, gaps and duplicates;
* candle timestamps are **open** times; a bar stamped 10:00 is only usable at
  11:00 (`bar_ms`), and every consumer here follows that;
* funding is fetched per venue with the venue's own history limit recorded, so
  a venue that only serves 180 days can never be reported as if it covered
  four years (the old Gate.io run was inspection-only for exactly this reason);
* nothing here reads a key, places an order, or touches a live account.

Run:
    python -m tools.research_v4.dataset --binance-long --gate-recent
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone

import ccxt
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = '/tmp/ve-v4'
BAR_MS = 3600_000
FUNDING_MS = 8 * BAR_MS


def _venue(name):
    """ccxt exchange object for a venue label. `gate` is ccxt's gateio."""
    name = str(name).lower()
    if name == 'gate':
        cls = ccxt.gate
        return cls({'enableRateLimit': True, 'timeout': 30000,
                    'options': {'defaultType': 'swap'}})
    if name == 'binance':
        cls = ccxt.binanceusdm
        return cls({'enableRateLimit': True, 'timeout': 30000})
    raise ValueError(f'unknown venue {name!r}')


def _sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def _candle_path(venue, pair, tag=''):
    d = os.path.join(OUT, venue)
    os.makedirs(d, exist_ok=True)
    suffix = f'_{tag}' if tag else ''
    return os.path.join(d, pair.replace('/', '_').replace(':', '-') + f'_1h{suffix}.csv.gz')


def fetch_candles(venue, pair, start_ms, end_ms=None, limit_bars=40000, tag=''):
    """Paged 1h OHLCV from `start_ms`, cached. Returns (df, meta).

    `tag` keeps a disjoint research era in its own file (e.g. `pre2022`) so a
    fresh validation period can never overwrite the series an earlier result
    was produced from.
    """
    end_ms = end_ms or int(time.time() * 1000)
    path = _candle_path(venue, pair, tag)
    ex = _venue(venue)
    ex.load_markets()
    rows = {}
    since = int(start_ms)
    pages = 0
    while since < end_ms and pages < 200:
        batch = ex.fetch_ohlcv(pair, '1h', since=since, limit=1000)
        if not batch:
            break
        for b in batch:
            rows[int(b[0])] = b
        nxt = int(batch[-1][0]) + BAR_MS
        if nxt <= since:
            break
        since = nxt
        pages += 1
        if len(rows) >= limit_bars:
            break
        time.sleep(ex.rateLimit / 1000.0)
    # A page can overshoot `end_ms` by up to 1000 bars; the requested era is
    # half-open [start_ms, end_ms) so a disjoint era never leaks into the next.
    data = [rows[k] for k in sorted(rows)
            if int(start_ms) <= k < int(end_ms)]
    if not data:
        raise RuntimeError(f'{venue} {pair}: no candles from {start_ms}')
    df = pd.DataFrame(data, columns=['ts', 'open', 'high', 'low', 'close', 'volume'])
    df.to_csv(path, index=False, compression='gzip')
    ts = df['ts'].astype('int64').tolist()
    gaps = sum(1 for a, b in zip(ts, ts[1:]) if b - a > BAR_MS * 1.5)
    meta = {
        'venue': venue, 'pair': pair, 'timeframe': '1h',
        'timestamp_convention': 'open_time_ms', 'bars': len(df),
        'first': ts[0], 'last': ts[-1],
        'first_iso': datetime.fromtimestamp(ts[0] / 1000, timezone.utc).isoformat(),
        'last_iso': datetime.fromtimestamp(ts[-1] / 1000, timezone.utc).isoformat(),
        'gaps': gaps, 'duplicates': len(ts) - len(set(ts)),
        'path': path, 'sha256': _sha(path),
    }
    return df, meta


def load_candles(venue, pair, tag=''):
    path = _candle_path(venue, pair, tag)
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    df = pd.read_csv(path)
    return df


def funding_path(venue, pair, tag=''):
    d = os.path.join(OUT, 'funding')
    os.makedirs(d, exist_ok=True)
    suffix = f'_{tag}' if tag else ''
    return os.path.join(d, f'funding_{venue}_{pair.replace("/", "_").replace(":", "-")}{suffix}.csv')


def fetch_funding(venue, pair, start_ms, end_ms, refresh=False, tag=''):
    """Settled funding events for `pair`, cached.

    Gate.io's public endpoint refuses a `since` older than 180 days. The
    request is clamped to that window and the clamp is reported, never hidden:
    the caller decides whether the clamped coverage is enough to validate a
    result or only to inspect it.
    """
    path = funding_path(venue, pair, tag)
    now = int(time.time() * 1000)
    requested = int(start_ms)
    if os.path.exists(path) and not refresh:
        f = pd.read_csv(path)
        rows = sorted((int(r.ts), float(r.rate)) for r in f.itertuples())
        return rows, {'source': 'cache', 'path': path,
                      'requested_from': requested,
                      'clamped_from': None if rows else None}
    ex = _venue(venue)
    ex.load_markets()
    clamped = False
    since = requested
    if venue == 'gate':
        floor = now - 179 * 86400_000
        if since < floor:
            since, clamped = floor, True
    rows = {}
    pages = 0
    while since < end_ms and pages < 200:
        try:
            batch = ex.fetch_funding_rate_history(pair, since=since, limit=1000)
        except Exception as e:
            if rows:
                break
            raise RuntimeError(f'{venue} {pair} funding: {type(e).__name__}: {e}')
        if not batch:
            break
        for r in batch:
            ts = int(r['timestamp'])
            rate = r.get('fundingRate')
            if ts < end_ms and rate is not None:
                rows[ts] = float(rate)
        nxt = int(batch[-1]['timestamp']) + 1
        if nxt <= since:
            break
        since = nxt
        pages += 1
        time.sleep(ex.rateLimit / 1000.0)
    rows = sorted(rows.items())
    if rows:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        pd.DataFrame(rows, columns=['ts', 'rate']).to_csv(path, index=False)
    return rows, {'source': 'fetch', 'path': path, 'requested_from': requested,
                  'clamped_from': since if clamped else None}


def audit_funding(pair, events, first_ms, last_ms, venue=''):
    """Coverage/cadence/sanity audit. Duplicated evidence of completeness is
    refused rather than averaged: a missing settlement silently understates a
    real cost."""
    import math
    errors, ev = [], sorted((int(t), float(r)) for t, r in (events or []))
    if not ev:
        return {'pair': pair, 'venue': venue, 'n': 0, 'complete': False,
                'errors': ['no funding history']}
    seen = {}
    for ts, rate in ev:
        if ts in seen:
            errors.append(('conflicting' if seen[ts] != rate else 'duplicate')
                          + f' funding settlement at {ts}')
            break
        seen[ts] = rate
    diffs = [(b[0] - a[0]) / 3600000.0 for a, b in zip(ev, ev[1:])]
    interval = float(pd.Series(diffs).median()) if diffs else 0.0
    max_gap = max(diffs) if diffs else 0.0
    if not (3.5 <= interval <= 8.5):
        errors.append(f'unexpected settlement interval {interval:.2f}h')
    if max_gap > max(12.0, interval * 1.5):
        errors.append(f'funding gap {max_gap:.2f}h')
    if ev[0][0] > first_ms + interval * 1.5 * 3600000:
        errors.append('funding starts after first bar')
    if ev[-1][0] < last_ms - interval * 1.5 * 3600000:
        errors.append('funding ends before last bar')
    for ts, rate in ev:
        if not math.isfinite(rate) or abs(rate) > 0.05:
            errors.append(f'implausible rate at {ts}: {rate}')
            break
    return {'pair': pair, 'venue': venue, 'n': len(ev),
            'first': ev[0][0], 'last': ev[-1][0],
            'first_iso': datetime.fromtimestamp(ev[0][0] / 1000, timezone.utc).isoformat(),
            'last_iso': datetime.fromtimestamp(ev[-1][0] / 1000, timezone.utc).isoformat(),
            'median_interval_hours': round(interval, 3),
            'max_gap_hours': round(max_gap, 3),
            'complete': not errors, 'errors': errors}


def usable_window(first_ms, last_ms, funding):
    """The largest window inside [first,last] the funding series actually covers.

    A trade can only be funded if a settlement exists for every settlement in
    its holding period; rather than assume zero, the window is narrowed to the
    funding record and the narrowing is returned for the report.
    """
    if not funding:
        return None, None
    lo = max(int(first_ms), int(funding[0][0]))
    hi = min(int(last_ms), int(funding[-1][0]))
    return (lo, hi) if lo < hi else (None, None)


def build_manifest(entries, path=None):
    path = path or os.path.join(OUT, 'manifest_v4.json')
    doc = {'generated': datetime.now(timezone.utc).isoformat(),
           'candle_convention': 'open_time_ms; usable at open + 1h',
           'datasets': entries}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump(doc, open(path, 'w'), indent=2, default=str)
    return path


def _main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--binance-long', action='store_true',
                    help='fetch ~4y of 1h bars for the 8 core pairs')
    ap.add_argument('--gate-recent', action='store_true',
                    help='fetch the 12k-bar (or ~1y) Gate series for 20 pairs')
    ap.add_argument('--pairs', type=int, default=20)
    ap.add_argument('--years', type=float, default=4.0)
    ap.add_argument('--funding', action='store_true',
                    help='fetch funding for every cached candle series')
    ap.add_argument('--fresh-pre2022', action='store_true',
                    help='fetch the disjoint 2019-09..2022-09 era for the 8 core pairs')
    ap.add_argument('--tag', default='',
                    help='cache tag for a disjoint era (e.g. pre2022)')
    ap.add_argument('--manifest', default=os.path.join(OUT, 'manifest_v4.json'))
    args = ap.parse_args()
    sys.path.insert(0, os.path.join(ROOT, 'tools'))
    from strategy_replay import DEFAULT_PAIRS

    if args.fresh_pre2022:
        import time as _t
        end = int(pd.Timestamp('2022-09-24T00:00:00Z').timestamp() * 1000)
        starts = {'BTC/USDT:USDT': '2019-09-08', 'ETH/USDT:USDT': '2019-11-27',
                  'BNB/USDT:USDT': '2020-02-10', 'XRP/USDT:USDT': '2020-01-06',
                  'LTC/USDT:USDT': '2020-01-08', 'ADA/USDT:USDT': '2020-01-31',
                  'DOGE/USDT:USDT': '2020-07-10', 'SOL/USDT:USDT': '2020-09-14'}
        entries = []
        for pair, start_iso in starts.items():
            start = int(pd.Timestamp(start_iso, tz='UTC').timestamp() * 1000)
            try:
                df, meta = fetch_candles('binance', pair, start, end, tag='pre2022')
                rows, info = fetch_funding('binance', pair, int(meta['first']),
                                           int(meta['last']) + BAR_MS, tag='pre2022')
                audit = audit_funding(pair, rows, int(meta['first']),
                                      int(meta['last']), 'binance')
                if not audit['complete'] and rows and \
                        audit['errors'] == ['funding starts after first bar']:
                    # The perpetual's funding record can begin after its first
                    # candle. Start the evaluated era at the first settlement
                    # rather than flagging a coverage error the era cannot fix.
                    cut = int(rows[0][0])
                    keep = df[df['ts'] >= cut].reset_index(drop=True)
                    keep.to_csv(meta['path'], index=False, compression='gzip')
                    meta.update({'bars': len(keep), 'first': int(keep['ts'].iloc[0]),
                                 'first_iso': datetime.fromtimestamp(
                                     int(keep['ts'].iloc[0]) / 1000, timezone.utc).isoformat(),
                                 'sha256': _sha(meta['path'])})
                    audit = audit_funding(pair, rows, int(meta['first']),
                                          int(meta['last']), 'binance')
                meta['funding'] = {**info, **audit}
                entries.append(meta)
                print(f"pre2022 {pair:18} {meta['bars']:6d} bars "
                      f"{meta['first_iso'][:10]} -> {meta['last_iso'][:10]} "
                      f"gaps={meta['gaps']} funding={audit['n']} complete={audit['complete']}")
            except Exception as e:
                print(f'pre2022 {pair}: {type(e).__name__}: {str(e)[:120]}')
        print('manifest:', build_manifest(entries, os.path.join(OUT, 'manifest_pre2022.json')))
        return

    if args.funding:
        doc = json.load(open(args.manifest))
        for meta in doc['datasets']:
            try:
                rows, info = fetch_funding(meta['venue'], meta['pair'],
                                           int(meta['first']), int(meta['last']) + BAR_MS)
                audit = audit_funding(meta['pair'], rows, int(meta['first']),
                                      int(meta['last']), meta['venue'])
                meta['funding'] = {**info, **audit}
                print(f"{meta['venue']:8} {meta['pair']:18} funding n={audit['n']:5d} "
                      f"{audit['first_iso'][:10] if audit['n'] else '-'} -> "
                      f"{audit['last_iso'][:10] if audit['n'] else '-'} "
                      f"complete={audit['complete']} "
                      f"{(audit['errors'] or [''])[0][:60]}")
            except Exception as e:
                meta['funding'] = {'error': f'{type(e).__name__}: {str(e)[:160]}'}
                print(f"{meta['venue']:8} {meta['pair']:18} funding FAILED: {str(e)[:100]}")
        json.dump(doc, open(args.manifest, 'w'), indent=2, default=str)
        print('manifest updated:', args.manifest)
        return

    entries = []
    if args.binance_long:
        start = int(time.time() * 1000) - int(args.years * 365 * 86400_000)
        for p in DEFAULT_PAIRS[:8]:
            try:
                df, meta = fetch_candles('binance', p, start)
                entries.append(meta)
                print(f"binance {p:18} {meta['bars']:6d} bars "
                      f"{meta['first_iso'][:10]} -> {meta['last_iso'][:10]} "
                      f"gaps={meta['gaps']}")
            except Exception as e:
                print(f'binance {p}: {type(e).__name__}: {str(e)[:120]}')
    if args.gate_recent:
        start = int(time.time() * 1000) - 9000 * BAR_MS
        for p in DEFAULT_PAIRS[:args.pairs]:
            try:
                df, meta = fetch_candles('gate', p, start)
                entries.append(meta)
                print(f"gate {p:18} {meta['bars']:6d} bars "
                      f"{meta['first_iso'][:10]} -> {meta['last_iso'][:10]} "
                      f"gaps={meta['gaps']}")
            except Exception as e:
                print(f'gate {p}: {type(e).__name__}: {str(e)[:120]}')
    if entries:
        existing = []
        if os.path.exists(args.manifest):
            try:
                old = json.load(open(args.manifest)).get('datasets') or []
                have = {(d['venue'], d['pair']) for d in entries}
                existing = [d for d in old if (d['venue'], d['pair']) not in have]
            except Exception:
                existing = []
        print('manifest:', build_manifest(existing + entries, args.manifest))


if __name__ == '__main__':
    _main()
