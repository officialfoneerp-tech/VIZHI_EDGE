#!/usr/bin/env python3
"""V14 cost measurement: funding settlement inside the 60 s engine cycle.

Measures, on a COPY of a real book:
  * wall time of one settlement pass with a warm evidence cache (the steady
    state: the engine calls this once per account per cycle);
  * wall time with a cold cache (first cycle after a restart);
  * resident-memory growth over many cycles (a leak would show);
  * growth of the persisted evidence file and of the in-memory cache.

    .venv/bin/python tools/v14_perf_bench.py --snapshot <db> --out <json>
"""
import argparse
import json
import os
import resource
import shutil
import sqlite3
import sys
import tempfile
import time
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.paper_funding import settle_book  # noqa: E402
from core.funding_schedule import FundingScheduleService  # noqa: E402
from database.db_handler import DBHandler  # noqa: E402


class OfflineProvider:
    """Deterministic venue double: settlements every 4h, no network."""

    endpoint = 'offline://bench'
    venue = 'binance-usdm'

    def __init__(self):
        self.calls = 0

    def settlements(self, symbol, since_ms, until_ms):
        from core.funding_provider import Settlement
        self.calls += 1
        rows = []
        step = 4 * 3600 * 1000
        t = (int(since_ms) // step) * step + step
        while t <= int(until_ms):
            rows.append(Settlement(t, 0.0001, 1.0))
            t += step
        return rows

    def mark_close(self, symbol, ms):
        return None


def rss_mb():
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--snapshot', required=True)
    ap.add_argument('--cycles', type=int, default=200)
    ap.add_argument('--out', default=os.path.join(
        ROOT, 'research/external_tech/evidence/funding_v14', 'perf_bench.json'))
    args = ap.parse_args()
    work = tempfile.mkdtemp(prefix='v14-perf-')
    db_path = os.path.join(work, 'bench.db')
    src = sqlite3.connect(f'file:{args.snapshot}?mode=ro', uri=True)
    dst = sqlite3.connect(db_path)
    src.backup(dst)
    dst.close()
    src.close()
    db = DBHandler(f'sqlite:///{db_path}')

    def lookup(exchange, pair):
        return {'kind': 'swap', 'settle': 'USDT', 'symbol': pair, 'id': pair}

    provider = OfflineProvider()
    cache_path = os.path.join(work, 'schedules.json')
    cold = FundingScheduleService(provider_factory=lambda v: provider,
                                  cache_path=cache_path)
    t0 = time.perf_counter()
    first = settle_book(db, 1, 'adaptive', service=cold,
                        instrument_lookup=lookup)
    cold_s = time.perf_counter() - t0

    warm = FundingScheduleService(provider_factory=lambda v: provider,
                                  cache_path=cache_path)
    settle_book(db, 1, 'adaptive', service=warm, instrument_lookup=lookup)
    times = []
    rss_start = rss_mb()
    for _ in range(args.cycles):
        t = time.perf_counter()
        settle_book(db, 1, 'adaptive', service=warm,
                    instrument_lookup=lookup)
        times.append((time.perf_counter() - t) * 1000.0)
    rss_end = rss_mb()
    times.sort()
    evidence_size = os.path.getsize(cache_path) if os.path.exists(cache_path) else 0
    out = {
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'book': 'user 1 / adaptive (copy)', 'cycles': args.cycles,
        'cold_pass_s': round(cold_s, 4),
        'cold_booked': first['booked'],
        'warm_pass_ms': {
            'mean': round(sum(times) / len(times), 3),
            'p50': round(times[len(times) // 2], 3),
            'p95': round(times[int(len(times) * 0.95) - 1], 3),
            'max': round(times[-1], 3)},
        'cycle_budget_s': 60,
        'headroom_pct': round(100 * (1 - (sum(times) / len(times)) / 1000.0 / 60), 6),
        'rss_mb': {'start': rss_start, 'end': rss_end,
                   'growth': round(rss_end - rss_start, 1)},
        'evidence_file_bytes': evidence_size,
        'cache_entries': len(warm._cache),
        'provider_calls': provider.calls,
    }
    out['ok'] = (out['warm_pass_ms']['p95'] < 250
                 and out['rss_mb']['growth'] < 50)
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, 'w', encoding='utf-8') as fh:
        json.dump(out, fh, indent=2)
    print(json.dumps(out, indent=1))
    return 0 if out['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
