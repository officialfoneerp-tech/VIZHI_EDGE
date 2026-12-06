# External technology research — working folder

This folder holds the reproducible evidence for `EXTERNAL_TECHNOLOGY_RESEARCH.md`
and `INTEGRATION_BENCHMARKS.md`. Nothing here is imported by the engine.

| File | Purpose |
|---|---|
| `poc_mc.py` | shim for the benchmarked Monte Carlo engine (now `tools/mc_robustness.py`) |
| `verify_mc.py` | parity vs `arch.bootstrap`, CI-coverage study, speed |
| `poc_zones.py` | numpy `zones_for` fast path + window parity + micro-benchmark |
| `bench_zones_e2e.py` | full replay: shipped vs fast path, trade-level equality and wall time |
| `bench_db.py` | disposable MariaDB benchmark for composite indexes |
| `evidence/` | raw JSON produced by the runs above |
| `../../tools/portfolio_bootstrap.py` (V4/V5) | calendar-bucket portfolio bootstrap, risk surface per book |
| `../../tools/portfolio_mtm.py` (V5) | mark-to-market replay: lifecycles, concurrency, margin, funding, gaps, liquidation |
| `../../tools/regime_mc.py` (V5) | 2-state Gaussian HMM (Baum-Welch/Viterbi) + regime-persistent resampling |
| `../../tools/edge_monitor.py` (V4/V5) | SPRT, CUSUM, Bayesian decay monitor with matched false-alarm calibration |
| `../../tools/meta_label.py` (V4/V5) | purged-time meta-labelling POC (rejected twice) |

## Rules

* These scripts may read `/tmp/ve-replay` caches and a **disposable** database
  named `vizhi_bench`. They must never point at staging or production.
* `arch` must only be installed in a throwaway venv (parity check); it is not a
  VIZHI dependency and must not appear in `requirements.txt`.
* Any script that touches a database takes its URL from `VIZHI_BENCH_URL`; no
  default connection string is embedded.

## Reproduce

```bash
/tmp/venv-ext/bin/python research/external_tech/verify_mc.py --coverage-reps 300
.venv/bin/python tools/mc_robustness.py --strategy adaptive --runs 5000
.venv/bin/python research/external_tech/poc_zones.py --verify --bench
.venv/bin/python research/external_tech/bench_zones_e2e.py --pairs 4
VIZHI_BENCH_URL='mysql+pymysql://bench:...@127.0.0.1/vizhi_bench' \
  .venv/bin/python research/external_tech/bench_db.py
```
