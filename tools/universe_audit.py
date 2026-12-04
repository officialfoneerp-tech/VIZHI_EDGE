"""Add point-in-time listing metadata to the extended dataset manifest.

The historical membership list is not published by the exchange API, so this
does not invent delisted instruments. It records what can be verified: every
instrument's onboarding timestamp, whether it existed before the first candle
used, and that delisted contracts are a remaining survivorship limitation.

    .venv/bin/python tools/universe_audit.py \
      --manifest docs/recovery/extended_dataset_manifest.json
"""
import argparse
import json
from datetime import datetime, timezone

import ccxt


def _onboard(market):
    info = market.get('info') or {}
    for key in ('onboardDate', 'onboard_date', 'created'):
        v = info.get(key) if key in info else market.get(key)
        if v not in (None, ''):
            try:
                return int(v)
            except Exception:
                pass
    return None


def enrich(manifest):
    by_ex = {}
    for d in manifest.get('datasets', []):
        ex_name = d.get('exchange')
        if ex_name not in by_ex:
            Ex = getattr(ccxt, ex_name)
            ex = Ex({'enableRateLimit': True, 'timeout': 30000,
                     'options': {'defaultType': 'future'}})
            ex.load_markets()
            by_ex[ex_name] = ex
        ex = by_ex[ex_name]
        m = ex.markets.get(d.get('pair')) or {}
        onboard = _onboard(m)
        d['onboard_ms'] = onboard
        d['listed_on'] = (datetime.fromtimestamp(onboard / 1000, timezone.utc).isoformat()
                          if onboard else None)
        d['active_now'] = bool(m.get('active', True))
        first = d.get('first')
        if onboard and first:
            d['listed_before_first_bar'] = bool(onboard <= int(first))
        else:
            d['listed_before_first_bar'] = None
        d['delisted_membership_known'] = False
    return manifest


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--manifest', default='docs/recovery/extended_dataset_manifest.json')
    args = ap.parse_args()
    manifest = json.load(open(args.manifest))
    enrich(manifest)
    manifest['universe'] = {
        'members_at_build': len({d['pair'] for d in manifest.get('datasets', [])}),
        'venues': sorted({d['exchange'] for d in manifest.get('datasets', [])}),
        'point_in_time_listing_dates_recorded': True,
        'delisted_instruments_included': False,
        'survivorship_bias': 'Current liquid contracts only; exchange APIs do not '
                             'publish a historical delisted-contract catalogue, so '
                             'delisted members cannot be added. Cross-section uses '
                             'only pairs that have a candle at that timestamp.',
        'generated': datetime.now(timezone.utc).isoformat(),
    }
    json.dump(manifest, open(args.manifest, 'w'), indent=2, default=str)
    print('written', args.manifest)
    for d in manifest['datasets']:
        print(d['exchange'], d['pair'], d.get('listed_on'),
              'listed_before_first=', d.get('listed_before_first_bar'))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
