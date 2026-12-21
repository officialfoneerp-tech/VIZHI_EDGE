# V22 Data-Quality Gate

Generated: 2026-12-21T06:20:29.709055+00:00

- **Verdict:** PASS
- Manifest: `research/external_tech/evidence/v22/data/dataset_manifest.json`
- Pairs: 19; files checked: 104; missing: 0; hash mismatches: 0
- Rows: 223263; missing bars: 0; duplicates: 0; misaligned: 0; OHLC violations: 0; NaN rows: 0; non-positive prices: 0
- Funding events: 3979; misaligned: 0; non-finite: 0
- Warnings (optional/partial venue coverage): 25
- Problems: 0

## Problems

- none

## Warnings (first 40)

- ADA/USDT:USDT/gate_1m: 153 zero-volume bar(s)
- ADA/USDT:USDT/gate_4h: 1 zero-volume bar(s)
- BAS/USDT:USDT/binance_1m: 137 zero-volume bar(s)
- BNB/USDT:USDT/gate_1m: 13 zero-volume bar(s)
- BNB/USDT:USDT/gate_4h: 1 zero-volume bar(s)
- BTC/USDT:USDT/gate_1m: 6 zero-volume bar(s)
- BTC/USDT:USDT/gate_4h: 1 zero-volume bar(s)
- DOGE/USDT:USDT/gate_1m: 6 zero-volume bar(s)
- DOGE/USDT:USDT/gate_4h: 1 zero-volume bar(s)
- ETH/USDT:USDT/gate_1m: 6 zero-volume bar(s)
- ETH/USDT:USDT/gate_4h: 1 zero-volume bar(s)
- JUP/USDT:USDT/gate_1m: 1223 zero-volume bar(s)
- KAS/USDT:USDT/binance_1m: 2 zero-volume bar(s)
- KAS/USDT:USDT/gate_1m: 722 zero-volume bar(s)
- LTC/USDT:USDT/gate_1m: 12 zero-volume bar(s)
- LTC/USDT:USDT/gate_4h: 1 zero-volume bar(s)
- LUNA2/USDT:USDT/binance_1m: 98 zero-volume bar(s)
- NIGHT/USDT:USDT/gate_1m: 1025 zero-volume bar(s)
- SOL/USDT:USDT/gate_1m: 6 zero-volume bar(s)
- SOL/USDT:USDT/gate_4h: 1 zero-volume bar(s)
- SWARMS/USDT:USDT/binance_1m: 1 zero-volume bar(s)
- SWARMS/USDT:USDT/gate_1m: 989 zero-volume bar(s)
- TUT/USDT:USDT/binance_1m: 69 zero-volume bar(s)
- XRP/USDT:USDT/gate_1m: 6 zero-volume bar(s)
- XRP/USDT:USDT/gate_4h: 1 zero-volume bar(s)

Fail-closed: primary Binance USD-M datasets must have 0 missing/duplicate/misaligned/OHLC/hash errors. Gate gaps are recorded as warnings and never back-filled from Binance.
