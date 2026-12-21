# V22 Observability and Drift Check (P1-7)

Generated: 2026-12-21T06:31:00.450351+00:00

- **Verdict:** PASS
- Critical: 0; warnings: 0
- Staging label: `staging_ops_testnet_only`; staging mark status: `unavailable`

## Frozen books

| Book | Health | Equity | Closed | Parity covered | Replay covered | Drift |
|---|---|---:|---:|---:|---:|---:|
| c2_original | ok | 996.2974 | 18 | 18/18 | 18/18 | 0 |
| c2_ft | ok | 959.2511 | 8 | 8/8 | 8/8 | 0 |
| c2_short | ok | 959.2575 | 8 | 8/8 | 8/8 | 0 |
| vol_funding | ok | 984.5757 | 3 | 3/3 | 3/3 | 0 |

## Execution replay summary

- Trades replayed: 48
- Replay errors: 0
- Ambiguous 1m bars: 0
- Gap-through-stop: 0

## Data coverage

| Pair | Last 1m | Last 4h | Last exit | Gaps |
|---|---|---|---|---|
| ADA/USDT:USDT | 1797552000000 | 1797552000000 | 1797508800000 | none |
| BNB/USDT:USDT | 1797696000000 | 1797696000000 | 1797652800000 | none |
| BTC/USDT:USDT | 1797696000000 | 1797696000000 | 1797652800000 | none |
| DOGE/USDT:USDT | 1797667200000 | 1797667200000 | 1797624000000 | none |
| ETH/USDT:USDT | 1797667200000 | 1797667200000 | 1797624000000 | none |
| LTC/USDT:USDT | 1797710400000 | 1797710400000 | 1797667200000 | none |
| SOL/USDT:USDT | 1797696000000 | 1797696000000 | 1797652800000 | none |
| XRP/USDT:USDT | 1797696000000 | 1797696000000 | 1797652800000 | none |

## Critical

- none

## Warnings

- none

## Services

- vizhi-staging-engine: active
- vizhi-staging-web: active
- vizhi-c2-paper: active
- vizhi-c2-ft-paper: active
- vizhi-c2-short-paper: active
- vizhi-vol-fund-paper: active
- vizhi-stability-monitor: active
- vizhi-collector: active
- vizhi-v16-1-report.timer: active

Read-only: no strategy, risk, config, paper state or service was modified. New closed trades without refreshed evidence are flagged, never silently accepted.
