# DATASET MANIFEST

Cached, reusable local data. Raw multi-gigabyte frames are not committed; only
derived trade JSON, manifests and hashes are in the repository.

| Source | Venue | Instrument | Type | Timeframe | Bars | Timestamp convention | Cache |
|---|---|---|---|---|---:|---|---|
| Gate.io public futures | gateio | BTC/ETH/SOL/XRP/DOGE/ADA/BNB/LTC `:USDT` | USDT perpetual | 1h | 3,000 / 5,000 / 9,000 | Candle timestamp = **open**; usable at open+1h | `/tmp/ve-replay/` |
| Gate.io public funding | gateio | same 8 perps | funding settlements | 8h events | as available | settlement time | `/tmp/ve-replay/funding_*.csv` |
| Binance public futures | binance | 20 liquid USDT perps | USDT perpetual | 1h | 12,005 × 20 (2025-07-22 → 2026-12-04) | Candle timestamp = open; usable at open+1h | `/tmp/ve-extended/binance/` + `docs/recovery/extended_dataset_manifest.json` |
| Gate.io extended | gateio | same 20 | USDT perpetual | 1h | 9,005 × 20 (2025-11-24 → 2026-12-04) | Candle timestamp = open; usable at open+1h | `/tmp/ve-extended/gate/` + `docs/recovery/extended_dataset_manifest.json` |
| Gold/oil actual instruments | gateio/binance | Gate XAU/USDT:USDT, Gate CL/USDT:USDT, Binance XAU/USDT:USDT, Binance CL/USDT:USDT, Binance PAXG/USDT (supplement) | perpetual + spot supplement | 4h | 1,310–3,703 bars; 19–31 trades per instrument | Candle timestamp = open | `*_gold_oil*.txt`, `gold_oil_independent.json` |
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
- Extended manifest SHA-256: `fb4f2101daaee94b4c9acd64c0f8c831bfa9b25f1fcd6f157130f1131aa5c191`.
  It records onboarding dates and whether each instrument was listed before
  its first tested candle. Delisted contracts cannot be reconstructed from the
  public API, so that survivorship limitation remains explicit.
- Point-in-time cross-section: `_cross_section` uses only pairs that have a
  candle at the ranking timestamp (union of histories, not a fixed
  intersection).


## Artifact hashes (sha256)
```
12123d5841fe665cac91f74f5a53e7d5cef375e6e47459ad7de8af2839877f09  backtest_crypto_20pairs_funding.json
8a7937ffee2c6f11ab2201ab892f34fcf93cf5072e17fe1302b6d7974375c9a9  backtest_crypto_8pairs_5000_funding.json
16bfd4e72dce81033fe634027bfcfa5ec71e32ffacafcd6e5ff8903e9ef9cbad  backtest_8x9000_all.json
3c76811a3f5d41959cd18649e1955bb4a16370e6524143499547039aec9366ba  docs/recovery/momentum_8x5000.json (superseded)
111dda862f08c120f31467e61748cf33e8fd6b79deda13a2d2ae34d0898c6719  /tmp/ve/momentum_exit_gate_8x3000.json
6a422805dbb69863f38fb4b7e375c0772e746b6b48d398839bfb28f1a180c967  /tmp/ve/momentum_exit_binance_8x12000.json
7e88db56c8a5a3e167ab7aba7fb334b450202bb96a55e9495378c53930d1e3c5  docs/recovery/exit_research_summary.json
56150a0bede143c4bd8965175d3f3e2d2c48c6c8caf53173a455103740902548  docs/recovery/adaptive_binance_8x12000.json
52fdfe1201e717f342a0afc29e209e2bdec75e3d46fb27f60c2ceea2c166ad88  docs/recovery/adaptive_gate_8x3000.json
f1ca4ea605a204a8aaa63f304e1d7800baf5642d507e6f264b8a4af496392d0e  docs/recovery/gold_oil_independent.json
fb4f2101daaee94b4c9acd64c0f8c831bfa9b25f1fcd6f157130f1131aa5c191  docs/recovery/extended_dataset_manifest.json
```
