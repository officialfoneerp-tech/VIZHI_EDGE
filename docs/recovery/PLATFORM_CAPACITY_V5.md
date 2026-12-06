# PLATFORM CAPACITY — V5 MEASUREMENT

Date: 2026-12-06 · 2 vCPU, 11.9 GB RAM, local MariaDB 10.11 staging
Tool: `tools/load_test.py` · real paper engine and DB writes · synthetic accounts only
Artifacts: `docs/recovery/load_test_v5_{10,25,50,100,250}.json`

## 1. Method
- Every account runs the real `manage_paper` + `run_paper` path over the same
  cached 20-pair market (260 1h bars per pair) against MariaDB staging.
- 20 worker threads; one measured DB write probe per account after the cycle.
- No exchange keys, no orders, no production database.
- Latency is per-account cycle time; the wall time is the whole cohort.

## 2. Results

| Accounts | Scan wall | Mean cycle | p50 | p95 | Max | Write wall | Write p95 | Errors |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 10 | 1.18 s | 902 ms | 1,056 ms | 1,150 ms | 1,150 ms | 0.20 s | 177 ms | 0 |
| 25 | 2.87 s | 1,887 ms | 1,825 ms | 2,511 ms | 2,516 ms | 0.40 s | 333 ms | 0 |
| 50 | 5.89 s | 2,144 ms | 2,321 ms | 2,806 ms | 2,956 ms | 0.65 s | 563 ms | 0 |
| 100 | 10.82 s | 2,014 ms | 1,991 ms | 2,769 ms | 3,341 ms | 1.19 s | 1,057 ms | 0 |
| 250 | 33.26 s | 2,615 ms | 2,594 ms | 3,311 ms | 3,888 ms | 2.47 s | 532 ms | 0 |

## 3. Interpretation
- Throughput stays essentially linear through 250 accounts at 20 workers:
  a 250-account cohort completes in **33.3 s**, with **0 scan/write errors**.
- p95 per-account cycle rises from 1.15 s at 10 accounts to 3.31 s at 250.
  That is saturating memory/CPU on this 2-vCPU host, not a failure.
- DB write p95 peaks at ~1.06 s at 100 accounts; still under the 60 s cycle.
- Disk has 37 GB free; the run leaves only rows in the disposable staging DB.
- This measures **paper** cycles over preloaded candles. It does not measure
  exchange API rate-limit ceilings or authenticated order latency.

## 4. Capacity statement
Measured, not projected: **250 synthetic paper accounts / one process / 2 vCPU
complete a 20-pair cycle in 33 s with no errors.** The architectural ceiling is
not established above 250; more accounts need a second process/host or worker
sharding. Live capacity remains unverified without authenticated keys.
