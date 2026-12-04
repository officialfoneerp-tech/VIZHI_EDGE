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
0bb37b0b157773d3acf18a28418fd0750623145ebc20f3d93fa618dccd42b8aa  docs/recovery/exit_research_summary.json
fb4f2101daaee94b4c9acd64c0f8c831bfa9b25f1fcd6f157130f1131aa5c191  docs/recovery/extended_dataset_manifest.json
56150a0bede143c4bd8965175d3f3e2d2c48c6c8caf53173a455103740902548  docs/recovery/adaptive_binance_8x12000.json
52fdfe1201e717f342a0afc29e209e2bdec75e3d46fb27f60c2ceea2c166ad88  docs/recovery/adaptive_gate_8x3000.json
f1ca4ea605a204a8aaa63f304e1d7800baf5642d507e6f264b8a4af496392d0e  docs/recovery/gold_oil_independent.json
782b7c169b1fe3aedead91dffa7759347df87889ceec9de00fbfd813bac47302  docs/recovery/ADAPTIVE_ROOT_CAUSE.md
fe4e30ebb81290f5f66a2237132e64d4bb097b12a0e5d150410a245d00bf54ef  docs/recovery/EXIT_RESEARCH.md
cdcde6e7eae08ced0554ab34b47c2ae83ee1bf3c7edfeda8c43c15200378a11d  docs/recovery/ADAPTIVE_EXTENDED_VALIDATION.md
30832e8da51f658044ca6a348755bbc7202e41ec4994e506721281f5138f1358  docs/recovery/GOLD_OIL_RESEARCH.md
366e70c8a56ebfb05ead699c991a9730d61f8e72c7abf8a5d1f128bea307b3e1  docs/recovery/SD_UNIFIED_FAILURE_ANALYSIS.md
4758c464e0022647f531f2f2c4b7ec43194cbf2bb7f2ab7e20caceb14a7f7635  docs/recovery/HOLDOUT_REPORT.md
7c7d977bfc29c843de4dafdd37120b1406d1ad7c3c3ca2ed8a4cebd9888153e8  docs/recovery/FORWARD_TEST_REPORT.md
dd8e346dec34bb5dafd2586605a78a2229dd88e73fc8f8dc49cb5de7c02251c4  docs/recovery/RESEARCH_EVIDENCE.md
```
