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
f028d8fe9fcae9a8972589f56b05f212952d8571dcc00fabcba4f20ef8fea227  docs/recovery/adaptive_binance_8x12000.json
c1278b7887496d43d9642c63927d8222bc81c434bbbc006dbb7dfa65f885769a  docs/recovery/adaptive_gate_8x3000.json
9a4ed4c5c027419a11ba11f74f20c986c6a2f637ed5c4b22cfca589e640089f9  docs/recovery/gold_oil_independent.json
f899345af17e3614b66bbe03ea9f7028356b484cb25d08d173c19eb7a66f7086  docs/recovery/ADAPTIVE_ROOT_CAUSE.md
872c44c2c4f10bc909dfeb823267f5bd9ac6697c0bc3a4d14b28de2942c49d38  docs/recovery/EXIT_RESEARCH.md
7399172b0ce0a18c022d159465a85bc8f5de15f23e5d599bb2037e5af1a68a32  docs/recovery/ADAPTIVE_EXTENDED_VALIDATION.md
30832e8da51f658044ca6a348755bbc7202e41ec4994e506721281f5138f1358  docs/recovery/GOLD_OIL_RESEARCH.md
366e70c8a56ebfb05ead699c991a9730d61f8e72c7abf8a5d1f128bea307b3e1  docs/recovery/SD_UNIFIED_FAILURE_ANALYSIS.md
f8c1fe916289df937bf34dc44e82b75d941620385d9c3c6d664ae66f21241b50  docs/recovery/HOLDOUT_REPORT.md
0bdb42eb5f4f3842673b3133be30a92f28428b1cabdd44d15290c4e75a7dfcad  docs/recovery/FORWARD_TEST_REPORT.md
79ad0c547fea47d86dc4f21ef0d2061265fef71291329f092e97f6fc395e54a9  docs/recovery/RESEARCH_EVIDENCE.md
```
