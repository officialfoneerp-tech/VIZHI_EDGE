"""Why Adaptive trades so little: count setups and the leader gate.

Walks the same 250-bar frame the engine uses, but asks the strategy's own
`_setup()` and `market_allows()` at every bar. Nothing is invented; this is
the shipped filter, counted rather than guessed.

    .venv/bin/python tools/adaptive_frequency.py --pairs 4 --bars 3000
"""
import argparse
import collections
import json
import os
import sys

import pandas as pd
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from core.adaptive_strategy import AdaptiveStrategy, _Frame  # noqa: E402
from core.indicators import Indicators                     # noqa: E402
from strategy_replay import DEFAULT_PAIRS, htf_frame, load_cached, prepare  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pairs', type=int, default=4)
    ap.add_argument('--bars', type=int, default=3000)
    ap.add_argument('--json', default='/tmp/ve/adaptive_frequency.json')
    args = ap.parse_args()
    cfg = yaml.safe_load(open(os.path.join(ROOT, 'config.yaml')))
    ad = AdaptiveStrategy(cfg)
    pairs = DEFAULT_PAIRS[:args.pairs]
    leader = prepare(load_cached('BTC/USDT:USDT', '1h', args.bars, refresh=False), cfg)
    out = {}
    for pair in pairs:
        raw = load_cached(pair, '1h', args.bars, refresh=False)
        df = prepare(raw, cfg)
        htf = htf_frame(raw, cfg.get('htf_timeframe', '4h'))
        htf['timestamp'] = pd.to_datetime(htf['dt'], utc=True)
        htf = Indicators.add_all_indicators(htf, cfg['strategy'])
        hts = pd.to_datetime(htf['timestamp'], utc=True).astype('int64')
        step = int(pd.Timedelta(hours=4).total_seconds() * 1e9)
        c = collections.Counter()
        modes = collections.Counter()
        adx = []
        for i in range(250, len(df)):
            bar = df.iloc[i]
            fr = _Frame(df.iloc[max(0, i - 249):i + 1].reset_index(drop=True),
                        htf[hts + step <= int((bar['timestamp'] + pd.Timedelta(hours=1)).value)].reset_index(drop=True),
                        ad.pivot_left, ad.pivot_right, ad.trend_ema)
            # Mirror the live prepare_market on this account's own frame.
            ldf = leader.iloc[max(0, i - 299):i + 1].reset_index(drop=True)
            ldf = ldf.rename(columns={'timestamp': 'timestamp'})
            lh = htf_frame(leader.iloc[max(0, i - 299):i + 1].reset_index(drop=True),
                           cfg.get('htf_timeframe', '4h'))
            lh['timestamp'] = pd.to_datetime(lh['dt'], utc=True)
            lhs = pd.to_datetime(lh['timestamp'], utc=True).astype('int64')
            lcut = bar['timestamp'] + pd.Timedelta(hours=1)
            lhw = lh[lhs + step <= int(lcut.value)].tail(300).reset_index(drop=True)
            lhw = Indicators.add_all_indicators(lhw, cfg['strategy'])
            ad.prepare_market(1, {'BTC/USDT': {'df': ldf, 'htf': lhw}})
            st = ad._market_state.get(1) or {}
            if st.get('adx') is not None:
                adx.append(float(st['adx']))
            sig = ad._setup(fr, len(fr.c) - 1)
            c['bars'] += 1
            if not sig:
                c['no_setup'] += 1
                continue
            c['setup'] += 1
            modes[sig.get('adaptive_mode')] += 1
            if sig.get('stopped_on_entry_bar'):
                c['stopped_on_entry_bar'] += 1
            ok, why = ad.market_allows(1, sig.get('side'))
            if ok:
                c['allowed'] += 1
            elif why and 'too weak' in why:
                c['blocked_adx'] += 1
            elif why and 'against' in why:
                c['blocked_direction'] += 1
            else:
                c['blocked_other'] += 1
        out[pair] = {'counts': dict(c), 'modes': dict(modes),
                     'adx_p50': round(pd.Series(adx).median(), 2) if adx else None,
                     'adx_p95': round(pd.Series(adx).quantile(0.95), 2) if adx else None,
                     'adx_at_or_above_35_pct': round(100 * sum(x >= 35 for x in adx) / len(adx), 2) if adx else None}
        print(pair, out[pair])
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    json.dump(out, open(args.json, 'w'), indent=2)
    return 0


if __name__ == '__main__':
    sys.exit(main())
