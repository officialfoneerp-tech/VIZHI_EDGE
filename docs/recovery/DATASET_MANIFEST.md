# DATASET MANIFEST

Cached, reusable local data. Raw multi-gigabyte frames are not committed; only
derived trade JSON, manifests and hashes are in the repository.

| Source | Venue | Instrument | Type | Timeframe | Bars | Timestamp convention | Cache |
|---|---|---|---|---|---:|---|---|
| Gate.io public futures | gateio | BTC/ETH/SOL/XRP/DOGE/ADA/BNB/LTC `:USDT` | USDT perpetual | 1h | 3,000 / 5,000 / 9,000 | Candle timestamp = **open**; usable at open+1h | `/tmp/ve-replay/` |
| Gate.io public funding | gateio | same 8 perps | funding settlements | 8h events | as available | settlement time | `/tmp/ve-replay/funding_*.csv` |
| Binance public futures | binance | 20 liquid USDT perps | USDT perpetual | 1h | 12,005 × 20 (2025-07-22 → 2026-12-04) | Candle timestamp = open; usable at open+1h | `/tmp/ve-extended/binance/` + `docs/recovery/extended_dataset_manifest.json` |
| Gate.io extended | gateio | same 20 | USDT perpetual | 1h | 9,005 × 20 (2025-11-24 → 2026-12-04) | Candle timestamp = open; usable at open+1h | `/tmp/ve-extended/gate/` + `docs/recovery/extended_dataset_manifest.json` |
| Gold/oil public | gateio/binance | XAU, CL, PAXG perps | perpetual | 4h | 19–80 trades | Candle timestamp = open | `*_gold_oil*.txt` |
| Momentum research | gateio + binance | 8 perps each | USDT perpetual | 1h | 3,000 Gate / 12,000 Binance | Candle timestamp = open; entry next bar open | `/tmp/ve/momentum_*.json` |

## Integrity record
- `documented_causality`: replay decisions use bars through the signal bar only;
  mark-to-market uses `open_time + bar_seconds`.
- `coverage`: a pair with no candles from first entry to last exit, or a gap
  > 1.5 bars, makes `validation_ok=False`; the portfolio CLI exits 2.
- `dataset_hash`: the portfolio result JSON records source path, bars, costs and
  `generated`; full raw frames are not committed.
- Listing/delisting and funding coverage limits are explicit: Gate funding
  history beyond 180 days is not available through the public endpoint used.
- No tokenized gold proxy is used to validate an oil contract or vice versa.
- Extended datasets have 0 gaps and 0 duplicates. Binance funding is complete
  over 12,000 bars. Gate.io only serves the last 180 days of funding, so the
  9,000-bar Gate run is marked `validation_ok=False` and is inspection-only;
  the 3,000-bar Gate run has complete funding.
- Extended manifest SHA-256: `344d5593b35e910854a36781147a350b1071eabb3ba8a26ee496dad1157c2161`.
  The manifest is survivorship-biased (current liquid list), which is recorded
  as a research limitation, not hidden.


## Artifact hashes (sha256)
```
12123d5841fe665cac91f74f5a53e7d5cef375e6e47459ad7de8af2839877f09  backtest_crypto_20pairs_funding.json
8a7937ffee2c6f11ab2201ab892f34fcf93cf5072e17fe1302b6d7974375c9a9  backtest_crypto_8pairs_5000_funding.json
16bfd4e72dce81033fe634027bfcfa5ec71e32ffacafcd6e5ff8903e9ef9cbad  backtest_8x9000_all.json
3c76811a3f5d41959cd18649e1955bb4a16370e6524143499547039aec9366ba  docs/recovery/momentum_8x5000.json (superseded)
e3032e7c305957f343982729e8109d5eaa79724a83a4542e30848a083ad265fa  /tmp/ve/momentum_gate_8x3000.json
e28c8ff7f6aae4b81d42e8b3da1389f59c83721a605ac1d4ebfbbc20ae0eac7c  /tmp/ve/momentum_binance_8x12000.json
344d5593b35e910854a36781147a350b1071eabb3ba8a26ee496dad1157c2161  docs/recovery/extended_dataset_manifest.json
```
