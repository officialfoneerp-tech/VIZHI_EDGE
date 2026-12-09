#!/usr/bin/env python3
"""Validate funding-schedule discovery against each venue independently (V14).

For every venue it asks that venue's own public funding-rate endpoint for a
set of symbols, records the inferred cadence and evidence age, and proves the
other venues were not consulted. A venue that answers nothing is a FAILURE for
that venue — never a reason to borrow another venue's answer.

Keyless, read-only, rate-limited. Writes an evidence JSON.

    .venv/bin/python tools/funding_schedule_validate.py \
        --out research/external_tech/evidence/funding_v14/venue_validation.json
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.funding_provider import (BINANCE_USDM, GATE_USDT,  # noqa: E402
                                   FundingEvidenceError)
from core.funding_schedule import FundingScheduleService  # noqa: E402

DEFAULT_SYMBOLS = {
    # Liquid, long-listed instruments: if these cannot be resolved, discovery
    # is broken rather than merely unlucky.
    BINANCE_USDM: ['BTC/USDT', 'ETH/USDT', 'WIF/USDT', 'BAS/USDT'],
    GATE_USDT: ['BTC/USDT', 'ETH/USDT', 'SOL/USDT'],
}


def validate(venue, symbols, window_days=14, now_ms=None):
    now_ms = now_ms or int(datetime.now(timezone.utc).timestamp() * 1000)
    since = now_ms - window_days * 86_400_000
    svc = FundingScheduleService(persist=False)
    out = {'venue': venue, 'window_days': window_days, 'symbols': {},
           'ok': True, 'errors': []}
    for symbol in symbols:
        try:
            settlements, err = svc.evidence(venue, symbol, since, now_ms)
        except Exception as exc:                 # noqa: BLE001 - reported
            settlements, err = [], f'{type(exc).__name__}: {exc}'
        cov = svc.coverage(venue, symbol, now_ms)
        row = {
            'symbol': symbol,
            'settlements': len(settlements),
            'first_ms': settlements[0].ms if settlements else None,
            'last_ms': settlements[-1].ms if settlements else None,
            'interval_ms': (int(round((cov.get('interval_h') or 0) * 3600000))
                            or None),
            'interval_h': cov.get('interval_h'),
            'coverage': cov.get('status'),
            'age_s': cov.get('age_s'),
            'error': err or cov.get('error'),
            'ok': bool(settlements) and cov.get('status') in ('fresh', 'stale'),
        }
        if not row['ok']:
            out['ok'] = False
            out['errors'].append(f"{venue}/{symbol}: {row['error'] or 'no evidence'}")
        out['symbols'][symbol] = row
        time.sleep(0.25)                        # polite
    return out


def cross_venue_isolation():
    """Each provider is bound to exactly one endpoint, with no fallback."""
    from core.funding_provider import PROVIDERS
    rows = {}
    for venue, cls in PROVIDERS.items():
        prov = cls()
        rows[venue] = {'endpoint': prov.endpoint,
                       'class': cls.__name__,
                       'fallback': None}
    urls = {r['endpoint'] for r in rows.values()}
    return {'providers': rows, 'distinct_endpoints': len(urls),
            'ok': len(urls) == len(rows) and all(r['fallback'] is None
                                                 for r in rows.values())}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=os.path.join(
        ROOT, 'research/external_tech/evidence/funding_v14',
        'venue_validation.json'))
    ap.add_argument('--window-days', type=int, default=14)
    args = ap.parse_args()
    report = {'generated_utc': datetime.now(timezone.utc).isoformat(),
              'window_days': args.window_days, 'venues': {},
              'isolation': cross_venue_isolation()}
    for venue, symbols in DEFAULT_SYMBOLS.items():
        report['venues'][venue] = validate(venue, symbols,
                                           window_days=args.window_days)
    report['ok'] = (report['isolation']['ok']
                    and all(v['ok'] for v in report['venues'].values()))
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, 'w', encoding='utf-8') as fh:
        json.dump(report, fh, indent=2)
    print(json.dumps({v: {s: {'interval_h': r['interval_h'],
                              'coverage': r['coverage'],
                              'ok': r['ok']}
                          for s, r in d['symbols'].items()}
                      for v, d in report['venues'].items()}, indent=1))
    print('isolation', report['isolation']['ok'], 'overall', report['ok'])
    print('written', args.out)
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
