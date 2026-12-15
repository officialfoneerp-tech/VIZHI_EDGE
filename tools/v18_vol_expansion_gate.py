#!/usr/bin/env python3
"""V18 independent-venue cross-check of VOL_EXPANSION_4H on Gate USDT perps.

Same pre-registered rule as `tools/v18_mechanisms.py` (ATR(14)/close crossing
above its 70th percentile of the prior 100 bars, bar closes in its direction,
aligned with EMA200; stop 1.5 ATR, target 3R, 20-bar cap). Data: Gate 4h
candles resampled from the cached Gate 1h feed and Gate settled funding (Gate
publishes ~180 days of funding history, so the window is limited to that and
reported as 180d).
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path('/home/ubuntu/edge-v18')
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
import v18_mechanisms as vm           # noqa: E402
from v18_oi_divergence import gate_candles, gate_funding  # noqa: E402


def main():
    from strategy_replay import DEFAULT_PAIRS
    pairs = DEFAULT_PAIRS[:8]
    rows = []
    details = {}
    for p in pairs:
        try:
            d = gate_candles(p)
            # gate_candles already resampled + added atr/sma5; add the rest via
            # prepare on the resampled frame? prepare expects 1h and resamples,
            # so read the raw Gate 1h cache and call vm.prepare.
            tag = p.replace('/', '_').replace(':', '-')
            raw = pd.read_csv(f'/tmp/ve-replay/{tag}_1h_8760.csv')
            d = vm.prepare(raw)
            since = int(d['ts'].iloc[0])
            fund = gate_funding(p, since)
            fund = {'rows': fund, 'ts': np.array([t for t, _ in fund], dtype='int64'),
                    'z': np.full(len(fund), np.nan)}
            tr = vm.replay(d, fund, p, 'vol', vm.signals_vol_expansion)
            # Gate funding history starts ~180 days back; a trade before that
            # would be charged zero funding. Drop it (disclosed), never keep it.
            first_fund = int(fund['ts'][0]) if len(fund['ts']) else None
            if first_fund is None:
                continue
            tr = [t for t in tr if t['entry_ms'] >= first_fund]
            rows.extend(tr)
            details[p] = len(tr)
        except Exception as exc:                          # noqa: BLE001
            print('skip', p, type(exc).__name__, str(exc)[:100], flush=True)
    rows.sort(key=lambda r: r['entry_ms'])
    df = pd.DataFrame(rows)
    now = pd.Timestamp(datetime.now(timezone.utc))
    ent = pd.to_datetime(df['entry_dt'], utc=True)
    out = {'tool': 'tools/v18_vol_expansion_gate.py', 'venue': 'gate',
           'generated_utc': now.isoformat(), 'pairs': details,
           'all': vm.stats(rows),
           '180d': vm.stats(df[ent >= now - pd.Timedelta(days=180)].to_dict('records')),
           '90d': vm.stats(df[ent >= now - pd.Timedelta(days=90)].to_dict('records')),
           '30d': vm.stats(df[ent >= now - pd.Timedelta(days=30)].to_dict('records')),
           'by_pair': {p: vm.stats(g.to_dict('records')) for p, g in df.groupby('pair')},
           'trades': rows}
    Path('research/external_tech/evidence/v18/vol_expansion_gate.json').write_text(
        json.dumps(out, indent=2, default=str) + '\n')
    print('gate cross-check', out['all'], '180d', out['180d'])
    return 0


if __name__ == '__main__':
    sys.exit(main())
