# V22 P0/P1 Independent Audit

Generated: 2026-12-21T14:43:35.098367+00:00

- **Verdict:** PASS
- Checks: 46 total; 0 failed
- Base commit: `a9acef2`

## Checks by area

| Area | Check | Result | Detail |
|---|---|---|---|
| safety | frozen unchanged: core/supply_demand.py | PASS | matches base |
| safety | frozen unchanged: core/supply_demand_short.py | PASS | not in base worktree |
| safety | frozen unchanged: core/supply_demand_v2.py | PASS | matches base |
| safety | frozen unchanged: core/adaptive_strategy.py | PASS | matches base |
| safety | frozen unchanged: config.yaml | PASS | matches base |
| safety | historical V16.7 evidence unchanged | PASS | 0 |
| safety | no paper state/database/runtime cache changed | PASS | [] |
| safety | no untracked runtime cache/db staged candidates | PASS | [] |
| safety | all changed/new paths within approved V22 scope | PASS | [] |
| evidence | data_quality_gate.pairs | PASS | 19 vs 19 |
| evidence | data_quality_gate.files_checked | PASS | 104 vs 104 |
| evidence | data_quality_gate.rows_checked | PASS | 223263 vs 223263 |
| evidence | data_quality_gate.missing_bars | PASS | 0 vs 0 |
| evidence | data_quality_gate.duplicates | PASS | 0 vs 0 |
| evidence | data_quality_gate.misaligned | PASS | 0 vs 0 |
| evidence | data_quality_gate.ohlc_violations | PASS | 0 vs 0 |
| evidence | data_quality_gate.nan_rows | PASS | 0 vs 0 |
| evidence | data_quality_gate.nonpositive_prices | PASS | 0 vs 0 |
| evidence | data_quality_gate.hash_mismatches | PASS | 0 vs 0 |
| evidence | data_quality_gate.funding_events | PASS | 3979 vs 3979 |
| evidence | data_quality_gate.funding_misaligned | PASS | 0 vs 0 |
| evidence | data_quality_gate.funding_nonfinite | PASS | 0 vs 0 |
| evidence | data_quality_gate ok and 25 warnings | PASS | ok=True warnings=25 |
| evidence | staging books=5, closed=11, classified=11, open=2 | PASS | {"books": 5, "closed_trades_total": 11, "closed_trades_classified": 11, "closed_trades_unclassified": 0, "open_positions_total": 2} |
| evidence | forward_refresh ok/0 failed/37 closed/0 open/funding 0 | PASS | ok=True failed=0 |
| evidence | forward refresh parity/replay 37/37 | PASS |  |
| evidence | snapshot closed=37, 0 positions, all health ok | PASS |  |
| evidence | observability pass: 0 critical/warnings, 37/37 coverage | PASS |  |
| evidence | execution replay 48, 0 errors/ambiguous/gap-through | PASS | {"trades_replayed": 48, "errors": 0, "ambiguous_1m_bars": 0, "gap_through_stop": 0, "mainnet_books_replayed": 37} |
| evidence | staging label ops/testnet-only and mark unavailable | PASS |  |
| evidence | all services active | PASS | {"vizhi-staging-engine": "active", "vizhi-staging-web": "active", "vizhi-c2-paper": "active", "vizhi-c2-ft-paper": "active", "vizhi-c2-short-paper": "active", " |
| evidence | descriptive market study n=37 (causal bar alignment); high-vol 22/22 losses; low-vol 15 +2.5669 R; BTC rose 29/37 holds | PASS | {"btc_high_vol": {"n": 22, "win_pct": 0.0, "expectancy_r": -1.0269, "total_r": -22.5912, "profit_factor": 0.0}, "btc_low_vol": {"n": 15, "win_pct": 60.0, "expec |
| governance | trial register check ok: template, 103 entries, 13 families, binding IDs present | PASS | [] |
| governance | all 24 binding rejection IDs preserved | PASS | [] |
| governance | historical V16.7 FAIL still recorded | PASS |  |
| deployment | monitor recovery sample ok, restart_detected false | PASS | {"ts": "2026-12-21T06:25:54.805988+00:00", "ok": true, "samples": 532, "interval_s": 900, "critical": [], "gap_s": 895.1, "missed_samples": 0, "pid": 1944684, " |
| deployment | deployed staging HEAD is 217609c | PASS | 217609c89213b613a447c8b2ef3288ca46e57294 |
| deployment | monitor service active | PASS |  |
| deployment | vizhi-staging-engine PID unchanged (1861414) and active | PASS | 1861414 |
| deployment | vizhi-staging-web PID unchanged (1861331) and active | PASS | 1861331 |
| deployment | vizhi-c2-paper PID unchanged (1861292) and active | PASS | 1861292 |
| deployment | vizhi-c2-ft-paper PID unchanged (1861268) and active | PASS | 1861268 |
| deployment | vizhi-c2-short-paper PID unchanged (1861277) and active | PASS | 1861277 |
| deployment | vizhi-vol-fund-paper PID unchanged (1861273) and active | PASS | 1861273 |
| deployment | vizhi-collector PID unchanged (1861415) and active | PASS | 1861415 |
| deployment | current monitor heartbeat ok and restart_detected false | PASS | {"ts": "2026-12-21T14:40:55.621391+00:00", "ok": true, "samples": 565, "pid": 1944684, "restart_detected": false, "critical": []} |

## Notes

- This is a separate read-only verification pass over the implementation evidence, git diff, governance checker and live service state; it does not modify code, state or services.
- Minor non-blocking code observation: data_quality_gate validate_ohlcv nan_rows sums timestamp-NaN rows and OHLC-NaN rows, so a row with both would be counted twice; on the audited 223,263 rows both counts are 0, so reported totals are unaffected.
