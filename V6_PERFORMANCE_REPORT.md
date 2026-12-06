# V6 PERFORMANCE AND RELIABILITY REPORT

Date: 2026-12-06 · 2 vCPU, 11.9 GB RAM, MariaDB 10.11 staging
Workload: real paper engine, 20 cached pairs, 20 workers, synthetic accounts
Artifacts: `docs/recovery/load_test_v6_100.json`, `load_test_v6_250.json`

## 1. Measured results (current code)
| Accounts | Wall | Mean cycle | p50 | p95 | Max | Write wall | Write p95 | Errors |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 100 | 11.93 s | 2,276 ms | 2,261 ms | 3,075 ms | 3,472 ms | 1.28 s | 1,099 ms | 0 |
| 250 | 28.18 s | 2,208 ms | 2,199 ms | 2,824 ms | 3,450 ms | 3.00 s | 594 ms | 0 |

- 250-account cohort completes in **28.2 s**; p95 per-account cycle **2.82 s**.
- **0 scan errors and 0 write errors** at both sizes.
- Compared with V5, the 250-account wall improved (33.26 s → 28.18 s) while the
  same real engine path ran. No correctness setting was relaxed.
- Memory after the run: ~2.8 GB used of 11.9 GB; disk 37 GB free (64 % used).
- These are paper cycles over preloaded candles: no exchange API latency,
  authenticated order latency or live rate-limit ceiling is included.

## 2. Reliability observations
- Database shared rate-limit counters add one indexed UPSERT per login/reset,
  not per trading cycle, so they do not affect the measured trading loop.
- The load harness seeds disposable accounts; no production or customer data.
- A 250-account ceiling is a measured lower bound, not a production capacity
  claim. More accounts need worker/shard evaluation and authenticated load.

## 3. Bottlenecks / next measurement
- The 2-vCPU host is CPU-bound during concurrent indicator/strategy work.
- Exchange API rate limits and multi-exchange collection were not measured.
- Long-duration soak/leak testing remains to be run against the deploy host.

## 4. Verdict
**Paper concurrency at 100/250 accounts: PASS (measured, 0 errors).**
**Live production capacity: NOT PROVEN.**
