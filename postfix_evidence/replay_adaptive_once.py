"""Run one frozen Adaptive diagnostic from hash-verified candles and recorded rates."""
import hashlib
import json
import os
from pathlib import Path

import pandas as pd
import yaml

import adaptive_root_cause as root
from core.risk_profiles import portfolio_kwargs
from portfolio_sim import simulate
from strategy_replay import DEFAULT_PAIRS

REPO = Path(__file__).resolve().parents[1]


def main():
    committed = json.loads((REPO / 'docs/recovery/extended_dataset_manifest.json').read_text())
    market_root = Path(os.environ.get('AUDIT_CANDLE_CACHE', '/tmp/ve-extended'))
    funding_root = Path(os.environ.get('AUDIT_FUNDING_CACHE', '/tmp/ve-replay'))
    manifest_path = market_root / 'manifest.json'
    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes)
    committed_hashes = {(r['exchange'],r['pair']):r.get('sha256') for r in committed['datasets']}
    universe = DEFAULT_PAIRS[:8]
    inputs = {}
    candles, funding = {}, {}
    for row in manifest['datasets']:
        if row['exchange'] != 'binance' or row['pair'] not in universe:
            continue
        pair = row['pair']
        candle_path = market_root / 'binance' / Path(row['path']).name
        funding_path = funding_root / f"funding_binance_{pair.replace('/', '_').replace(':', '-')}.csv"
        candle_digest = hashlib.sha256(candle_path.read_bytes()).hexdigest()
        if candle_digest != row['sha256']:
            raise ValueError(f'candle provenance mismatch: {pair}: {candle_digest}')
        candles[pair] = pd.read_csv(candle_path).tail(3000).reset_index(drop=True)
        fr = pd.read_csv(funding_path)
        funding[pair] = [(int(x.ts), float(x.rate)) for x in fr.itertuples()]
        inputs[pair] = {'ohlcv_sha256': candle_digest,
                        'funding_sha256': hashlib.sha256(funding_path.read_bytes()).hexdigest(),
                        'ohlcv_bars': len(candles[pair]),
                        'ohlcv_first_ms': int(candles[pair].ts.iloc[0]),
                        'ohlcv_last_ms': int(candles[pair].ts.iloc[-1]),
                        'matches_committed_candle_hash': candle_digest == committed_hashes.get(('binance',pair))}
    assert set(candles) == set(universe)
    root._raws = lambda exchange, bars, pairs: {p:candles[p] for p in universe}
    root.load_funding = lambda p, lo, hi, **kw: [(t,r) for t,r in funding[p] if lo<=t<=hi]
    _, marked, tr, errors, audits = root._funded_trades('binance', 3000, 8, .0007)
    cfg = yaml.safe_load((REPO/'config.yaml').read_text())
    book = simulate(tr, candles=marked, require_complete_data=True, **portfolio_kwargs('production', cfg))
    saved = json.loads((REPO/'docs/recovery/adaptive_root_binance_8x3000.json').read_text())
    result = {'scope':'one cached-snapshot diagnostic, verified to cache manifest; historical comparisons are descriptive',
              'source':'1b82159887a1a7a3eed91b4c6aac45dcd6b9220c',
              'cache_manifest_sha256':hashlib.sha256(manifest_bytes).hexdigest(),
              'inputs':inputs, 'funding_errors':errors, 'funding_audits':audits,
              'corrected_raw':root.metrics(tr),
              'previous_raw':saved['raw'],
              'corrected_production':{k:book[k] for k in ('return_pct','max_drawdown_pct','closed','validation_ok')},
              'previous_production':{k:saved['scenarios']['production_live_defaults'][k]
                                     for k in ('return_pct','max_drawdown_pct','closed','validation_ok')}}
    print(json.dumps(result, indent=2, default=str))
    return 2 if errors or not book['validation_ok'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
