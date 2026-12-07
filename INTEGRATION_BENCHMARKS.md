# VIZHI EDGE — Integration Benchmarks

Every number below was produced on this host (Python 3.12.3, numpy 1.26.4,
pandas 2.2.2, MariaDB 10.11.14, aarch64) from the committed scripts under
`research/external_tech/`. Raw JSON is in `research/external_tech/evidence/`.
Baseline = the code on `recovery/production-v2` at the start of this work.

A candidate is adopted only if it (a) beats the baseline on our own data,
(b) keeps results bit-identical where rules depend on it, and (c) adds no
runtime dependency unless the gain is large. Two of the three POCs were
rejected on exactly those grounds.

---

## B1. Monte Carlo / bootstrap — ADOPTED

`tools/stress_validation.py` (baseline) vs `tools/mc_robustness.py` (new).

### B1.1 Estimator parity (correctness gate)

The new estimator is a numpy re-implementation of Politis & White (2004) with
the Patton et al. (2009) correction. It must reproduce `arch` 9.0.0 exactly.

| Series | n | ours stationary | arch stationary | ours circular | arch circular | max abs diff |
|---|---|---|---|---|---|---|
| supply_demand | 177 | 4.8278 | 4.8278 | 5.5265 | 5.5265 | 0.0 |
| supply_demand_v2 | 59 | 0.4288 | 0.4288 | 0.4909 | 0.4909 | 0.0 |
| adaptive | 68 | 3.5404 | 3.5404 | 4.0527 | 4.0527 | 0.0 |
| i.i.d. synthetic | 200 | 1.4135 | 1.4135 | 1.6180 | 1.6180 | 0.0 |
| AR(1) φ=0.6 synthetic | 300 | 13.0822 | 13.0822 | 14.9753 | 14.9753 | 0.0 |
| short synthetic | 12 | 2.2810 | 2.2810 | 2.6110 | 2.6110 | 0.0 |

`PASS`, `max_abs_diff = 0.0` — the method is adopted, the `arch`/`scipy`
dependency is not.

### B1.2 Confidence-interval coverage (statistical benefit)

Nominal 90 % CI for the mean of an AR(1) stream (n = 200, 200 replications,
400 bootstrap rounds each). Coverage closer to 0.90 is better; width shows the
honest cost.

| φ (dependence) | i.i.d. | fixed block 5 (today) | auto block (new) | moving block (new) | median auto block |
|---|---|---|---|---|---|
| 0.0 | 0.905 | 0.885 | **0.895** | 0.885 | 1.18 |
| 0.3 | 0.740 | 0.820 | **0.830** | 0.820 | 4.02 |
| 0.5 | 0.680 | 0.840 | 0.835 | 0.835 | 5.97 |
| 0.8 | 0.395 | 0.755 | **0.830** | 0.815 | 11.45 |
| 0.9 | 0.270 | 0.580 | 0.690 | **0.710** | 16.13 |

Two findings: (1) i.i.d. resampling — what `quantstats` does — is badly
anti-conservative and must never be used for trade streams; (2) the fixed block
of 5 is adequate at low dependence but loses 7–13 percentage points of coverage
as dependence rises (0.885 → 0.580), exactly the regime-clustered part of our
books. The auto-block estimator recovers 3–8 points of that loss and clearly
beats fixed-5 at φ ≥ 0.8. It still under-covers at φ = 0.9 (0.69 vs nominal
0.90) — a known small-sample limit of block bootstrap, not something the change
hides.

### B1.3 Speed and capability

| Task | Baseline | New | Factor |
|---|---|---|---|
| 1 000 resamples, 68 trades | 1.72 s | 0.006 s | ~287× |
| 5 000 paths, 200 trades | (not supported) | 0.058 s | 86 000 paths/s |
| Path-level equity at a risk fraction | no | yes | new capability |
| P(peak drawdown ≥ limit) | no | yes | new capability |
| Block length | hard-coded 5 | estimated per series | method gain |

Real book (`adaptive`, 68 funded trades, R after doubled costs):

| Scheme | 5 % exp q | median exp | P(exp ≤ 0) |
|---|---|---|---|
| fixed block 5 | +0.4635 | +0.9740 | 0.000 |
| auto stationary | +0.5396 | +0.9658 | 0.0002 |
| i.i.d. (reference) | +0.6062 | +0.9600 | 0.000 |

The lower tail moves by 0.08 R purely from the resampling scheme — reporting a
single hard-coded block was hiding that sensitivity.

Drawdown at a risk fraction (adaptive, 5 000 paths, block = 3.55):

| Risk per trade | DD p95 | P(DD ≥ 15 %) | P(terminal ≤ start) |
|---|---|---|---|
| 1 % | 0.107 | 0.002 | 0.000 |
| 2 % | 0.203 | 0.239 | 0.000 |
| 3 % | 0.291 | 0.852 | 0.000 |

This is the first tool in the repo that can state the drawdown-risk consequence
of the configured risk-per-trade, and it is consistent with the existing 15 %
peak-drawdown brake.

**Verdict: ADOPTED.** `tools/mc_robustness.py`, tests in
`tests/test_mc_robustness.py` (7 passed). The baseline
`tools/stress_validation.py` is unchanged and still valid for quick checks.

---

## B2. `zones_for` numpy fast path — REJECTED

### B2.1 Profile of the baseline replay (BTC, 3 000 bars)

47.5 s total, of which:

| Function | tottime | cumulative | share |
|---|---|---|---|
| `zones_for` | 2.40 s | **36.36 s** | 76.5 % |
| pandas `Series.__getitem__` (2.65 M calls) | 5.47 s | 19.01 s | — |
| pandas `Series.combine` (two per window) | 2.27 s | 24.13 s | 50.8 % |

The cost is rebuilding True Range with two `.combine()` calls per window plus
per-bar pandas scalar access, not the strategy maths.

### B2.2 Replacement parity

72 random 250-bar windows across 12 pairs and both strategy configs
(`supply_demand`, `supply_demand_v2` scoring path): identical zone counts,
types, `born`/`pivot` indices, breaks and touch counts. Zone boundaries and
`atr20` differ by 1–2 ULP (1e-16 relative) because pandas `ewm` accumulates in
a different order.

End-to-end replay of 4 pairs × 3 000 bars:

| | baseline | numpy POC |
|---|---|---|
| wall time | 130.3 s | 98.0 s (**1.33×**) |
| trades | 40 | 40 |
| side / entry / exit / reason | — | identical |
| `r` | — | differs at 1e-16 |

**Verdict: REJECTED.** A 33 % research-tool gain does not justify editing a
frozen strategy file for non-bit-identical R values. The measured cost profile
is recorded so a future vectorised zone scan (structural, needs full
re-qualification) can be scoped from it. POC kept at
`research/external_tech/poc_zones.py` with `bench_zones_e2e.py`.

---

## B3. Database composite indexes — DEFERRED (threshold-triggered)

Isolated MariaDB database built from `database/models.py`: **5 000 users,
200 000 trades, 500 000 signal events, 100 000 funding rows**. Only the
disposable `vizhi_bench` schema was touched.

Rows examined (deterministic, from `EXPLAIN`) and wall time (median of 7):

| Query (real engine shape) | Before | After | Rows before → after | Wall before → after |
|---|---|---|---|---|
| closed paper trades, one user+strategy | `ix_trades_user_id` | `(user_id, strategy, is_paper, status)` | 41 → 4 | 0.61 → 1.56 ms* |
| open trades, one user | `ix_trades_user_id` | `(user_id, status, is_paper)` | 41 → 5 | 0.52 → 0.46 ms* |
| admin closed aggregate (all users) | **full scan** | covering `(status, is_paper, user_id, pnl)` | 198 766 → 99 502 (index-only) | **457.7 → 180.4 ms (2.54×)** |
| daily-loss window, one user | `ix_trades_user_id` | `(user_id, entry_time)` | 41 → 1 | 0.82 → 0.43 ms |
| funding by trade | already indexed | unchanged | 1 → 1 | 0.33 → 0.32 ms |
| signal dedup lookup | `ix_signal_events_user_id` | `(user_id, symbol, strategy, source_candle_time)` | 105 → 14 | 1.22 → 0.58 ms |

\* Sub-millisecond timings at this scale are dominated by round-trip noise
(±0.5 ms between runs); the access-path change (41 rows → 4–5) is the real
result. An earlier independent run measured 1.47 → 0.57 ms and 2.52 → 0.45 ms
for the same two queries; the aggregate gain is stable across runs.

**Current scale:** staging holds **857 trades / 25 signal events**; all these
queries already return in < 1 ms and extra indexes only add write cost.
**Verdict: DEFERRED.** Apply when `trades` > ~50 000 (the aggregate query is
the canary: full scan > ~100 ms). The migration must follow the existing
`database/migrate_signal_candle_index.py` dry-run-first pattern. Evidence:
`research/external_tech/evidence/db_bench.json`.

---

## B4. Indicator library replacement — REJECTED (no need)

| Measurement | Value |
|---|---|
| `add_all_indicators`, 250 bars (one live cycle per pair) | 13.05 ms |
| `add_all_indicators`, 3 000 bars (replay warm-up, once per pair) | 60.10 ms |
| 20 pairs × 250 bars per 1 h cycle | ≈ 0.26 s of a 3 600 s cycle |

`ta` 0.11.0 (last release 2023-11-02) is stale, but replacing it (pandas-ta,
polars, numba, ta-lib) buys nothing measurable at a 0.007 % duty cycle and adds
licence/build surface. **Verdict: KEEP `ta`, pinned.** Revisit only if the
engine moves to sub-minute scanning.

---

## B5. Research pipeline cost summary (baseline to compare future work)

3 pairs × 3 000 bars, funding disabled:

| Metric | Value |
|---|---|
| wall time | 61.9 s |
| peak RSS | 134 MB |
| CPU | user 46.8 s / sys 0.3 s |
| 20 pairs × 3 000 bars (extrapolated) | ≈ 7 min |

Memory is flat and small; the cost is CPU inside the zone scan (§B2). No RAM
action is justified.

---

## Summary

| POC | Measured benefit | Cost | Verdict |
|---|---|---|---|
| MC engine (auto block + path DD) | 287× faster; coverage +0.075 at φ=0.8; new drawdown/ruin metrics | 0 new dependencies | **ADOPTED** |
| numpy `zones_for` | 1.33× replay speed | 1–2 ULP drift in R; frozen-file edit | **REJECTED** |
| composite DB indexes | 2.5× admin aggregate at 200k rows | write cost; no gain at 857 rows | **DEFERRED** |
| indicator library swap | none measurable | new dependency/licence | **REJECTED** |
| MCP / AI plugin runtime | none measurable | credentials + non-determinism | **REJECTED** |

---

## B6. Crypto feature study and conditioning tools (second session)

New tools, no new dependencies (`numpy`, `pandas`, stdlib `urllib` only):

| Tool | Purpose | Measured cost (20 pairs / 125 days) |
|---|---|---|
| `tools/crypto_features.py` | 5-min metrics → hourly features, pooled IC + bootstrap + FDR | 71 s, 94 MB RSS (features cached); download 2 500 files ≈ 30 MB |
| `tools/depth_features.py` | `bookDepth` → hourly ±5 % imbalance, IC + quintile spread | 73 s, 100 MB RSS (data cached); download 620 files ≈ 65 MB |
| `tools/trade_conditioning.py` | regime/RVOL/funding buckets on real trades, CIs + FDR | 69 s, 85 MB RSS (2 000 bootstrap rounds × 4 dimensions) |

Method checks that protect the conclusions:

* **No look-ahead**: `tests/test_crypto_features.py::test_build_frame_is_causal`
  builds a synthetic market where the feature is contemporaneous with the bar's
  return and asserts the pipeline's IC against the *future* return stays below
  0.10. A leak would push it far higher.
* **Non-overlapping inference**: multi-bar horizons are sampled every H bars, so
  overlapping windows cannot inflate significance.
* **Multiplicity**: BH-FDR at q < 0.10 across hypotheses/buckets, computed from
  bootstrap standard errors; a nominal CI is not treated as a result.
* **Effect-size floor**: |IC| ≥ 0.05 was fixed before the run. This is what
  rejected taker imbalance (IC 0.022, CI excludes 0) — the harness deliberately
  refuses "statistically significant but untradeable".
* **Out-of-window check**: the H-F5 30-day pass was rerun on the full 125 days
  and dropped to IC 0.028 with a 2.7 bps quintile spread against a 14 bps round
  trip. Recorded as a rejection.

### MC engine audit deltas (same session)

| Defect | Before | After |
|---|---|---|
| degenerate block length | 0.008 (arch: 0.008 / NaN) | clamped to ≥ 1.0, documented divergence |
| drawdown at zero equity | `NaN` | 1.0 (full loss) |
| `prob_terminal_le_0` at `risk_frac=0` | 1.0 (false ruin) | `prob_ruin` 0.0, `prob_terminal_below_start` 0.0 |
| 20 000 × 3 000 paths peak RSS | ~480 MB (unbounded) | 117 MB (2 M-element chunks) |
| invalid input | silently accepted | `ValueError` |

Parity with `arch` remains 0.0 on every non-degenerate stream; the
`supply_demand_v2` stream (n = 59, arch 0.4288) is the single intentional
deviation. Tests: **12 passed** in `tests/test_mc_robustness.py`, **7 passed**
in `tests/test_crypto_features.py`.

---

## B7. Risk-of-ruin surface from the audited engine (same funded streams)

5 000 stationary-bootstrap paths, block length estimated per stream
(adaptive 3.54, supply_demand 4.83), compounding at the stated risk fraction:

| Stream | Risk/trade | DD p50 | DD p95 | P(DD ≥ 15 %) | P(ruin) |
|---|---|---|---|---|---|
| adaptive | 0.5 % | 0.030 | 0.051 | 0.000 | 0.0000 |
| adaptive | 1 % | 0.059 | 0.099 | 0.001 | 0.0000 |
| adaptive | 2 % | 0.116 | 0.190 | 0.179 | 0.0000 |
| adaptive | 3 % | 0.170 | 0.274 | 0.698 | 0.0000 |
| adaptive | 5 % | 0.274 | 0.419 | 0.999 | 0.0000 |
| supply_demand | 0.5 % | 0.220 | 0.341 | 0.840 | 0.0000 |
| supply_demand | 2 % | 0.643 | 0.819 | 1.000 | 0.0000 |

Two conclusions: (1) at the shipped 2 % risk the Adaptive book has a ~18 %
chance of a 15 % peak drawdown even with its +1.04 R expectancy — the drawdown
brake is doing real work; (2) the rejected S&D book breaches 15 % drawdown with
84 % probability even at 0.5 % risk, which independently supports its rejection.
No ruin occurs in these samples because no sampled trade loses more than the
risk unit; the tail is bounded by the stop, which is the point of the engine.

## B8. New tool cost summary (second session)

| Tool | Runtime | Peak RSS | Notes |
|---|---|---|---|
| `tools/trial_statistics.py --batch` | < 0.3 s | 55 MB | stdlib maths only |
| `tools/sentiment_features.py` | 2.7 s | 60 MB | 3 227 days; network only on first run |
| `tools/crypto_features.py --pairs 20 --skip-download` | 71 s | 94 MB | 2 000 bootstrap rounds × 4 hypotheses |
| `tools/trade_conditioning.py --strategy adaptive` | 69 s | 85 MB | 4 dimensions × 2 000 difference bootstraps |
| `tools/depth_features.py --pairs 5 --skip-download` | 73 s | 100 MB | 620 files, quintile bootstrap |

All are research tools: no service imports them, no dependency was added and
nothing runs on a timer.

---

## B9. V4 portfolio bootstrap, edge monitor and meta-label (third session)

Datasets: corrected V4 evidence (Adaptive next-open, H8 base, C2 dev/unseen,
Gold/Oil). Full report: `V4_PORTFOLIO_ROBUSTNESS.md`.

### B9.1 Portfolio vs trade-level resampling (correctness of drawdown claims)

| Book | Risk | P(DD≥10 %) portfolio | P(DD≥10 %) trade-level | Understatement |
|---|---:|---:|---:|---:|
| C2 unseen | 0.25 % | 0.505 | 0.351 | +15.4 pp (+44 %) |
| C2 dev | 0.25 % | 0.700 | 0.643 | +5.7 pp |
| H8 | 0.10 % | 0.313 | 0.242 | +7.1 pp |
| Gold & Oil | 0.50 % | 0.132 | 0.049 | +8.3 pp (2.7×) |
| Adaptive | 0.25 % | 0.499 | 0.441 | +5.8 pp |

Correlation of the original paths is preserved by bucket resampling; the
trade-level path is kept for comparison only. **Any drawdown claim for an
overlapping book must use `tools/portfolio_bootstrap.py`.**

### B9.2 Edge monitor benchmark

| Book | SPRT outcome | CUSUM outcome | Shipped rule outcome |
|---|---|---|---|
| H8 (dev→OOS) | no alert (stable +0.0858 R) | false alarm at 487 | no alert |
| C2 (dev→unseen) | INTACT at 341 | no alert | **false DEGRADED at 50** |

Simulated: SPRT 0.1 % false alarms per 600 H0 trades, median 601 trades to
detect a true decay; CUSUM 20 % false alarms at its calibrated threshold. The
shipped rule has no error control and fired at 50 trades on a stream whose
expectancy was +0.1455 R.

### B9.3 Meta-labeling (rejected)

| Book | OOS expectancy | Filtered@0.5 | Verdict |
|---|---:|---|---|
| H8 | +0.1300 R | no trade reaches 0.5 | REJECTED |
| C2 | +0.0915 R | 27 trades, −0.3340 R, difference CI [−0.80, −0.04] | REJECTED |

### B9.4 Cost

| Tool | Runtime | Peak RSS |
|---|---:|---:|
| `portfolio_bootstrap` 5 000 paths, 4 h buckets | 27–30 s | 200 MB |
| `portfolio_bootstrap` 5 000 paths, 24 h buckets | 3 s | 166 MB |
| `edge_monitor` (calibration + 2 000-rep simulations) | 2–4 s | 90 MB |
| `meta_label` (IRLS + 50 permutations) | 1–2 s | 120 MB |

### B9.5 Defect fixed

`tools/stress_validation.py` crashed on streams with < 10 trades and on empty
streams (`bootstrap` returns `None`). It now reports `bootstrap_skipped` /
`skipped` and exits 0. Regression tests added (11 in
`tests/test_v4_research_tools.py`, all passing).

---

## B10. V5 execution-aware risk and regime Monte Carlo (fifth session)

Full report: `OVERNIGHT_RESEARCH_V5.md`; defects: `RESEARCH_DEFECT_LEDGER.md`.

### B10.1 Mark-to-market vs resampled risk (H8, 1 384 trades, 35 941 bars)

| Risk | MTM DD | Realised-only DD | Bootstrap DD95 | Historical pct | MTM/realised | Gap exits |
|---:|---:|---:|---:|---:|---:|---:|
| 0.10 % | 0.068 | 0.064 | 0.157 | 0.27 | 1.06 | 433 (31 %) |
| 0.25 % | 0.162 | 0.153 | 0.351 | 0.26 | 1.06 | 433 |

Adaptive 0.10 %: MTM 0.060, bootstrap DD95 0.077, pct 0.83.
C2 dev 0.25 %: MTM 0.097, bootstrap DD95 0.227, pct 0.27.
Gold/Oil (67 valid trades) 0.25 %: MTM 0.019, bootstrap DD95 0.035, pct 0.51.

### B10.2 Regime-aware MC vs stationary bootstrap (H8)

| Risk | Stationary DD95 | Regime DD95 | Ratio | Hist pct stationary | Hist pct regime |
|---:|---:|---:|---:|---:|---:|
| 0.10 % | 0.159 | 0.106 | 0.67 | 0.20 | 0.58 |
| 0.25 % | 0.355 | 0.249 | 0.70 | 0.19 | 0.57 |

In-sample calibration error |pct−0.5| falls 0.31 → 0.08 for H8, but the
out-of-sample check (fit on the first 70 % of days, score the unseen 30 %)
reverses it: OOS percentile **0.94 regime vs 0.80 stationary** for H8. The
regime model is therefore **not adopted** as a risk estimate; it remains a
diagnostic. HMM validation: state accuracy 0.943, |Δμ| ≤ 0.011
(`evidence/regime_hmm_validation.json`).

### B10.3 Cost

| Tool | Workload | Wall time | Peak RSS |
|---|---|---:|---:|
| `portfolio_mtm` | H8 1 384 trades × 35 941 bars (+ bootstrap) | **2.5 s** (was 39 s) | 96 MB |
| `regime_mc` | 1 500 days × 3 000 paths × 2 risks | 5.3 s | 120 MB |
| `portfolio_bootstrap` | 5 000 paths × 4 h × 5 risks | 27–30 s | 192 MB |

### B10.4 Gold/Oil validity correction

114 → 67 executable, fully funded trades (21 PAXG spot shorts, 26 incomplete
funding). Expectancy +0.5479 → **+0.6565 R**, PF 1.838 → **2.038**,
P(DD≥10 %) at 0.5 % risk 0.132 → **0.003**.

---

## B11. V6 launch-readiness benchmarks

### B11.1 Mark-to-market coverage and validation (V6 engine)

| Book | n | Bars | Risk | MTM DD | Bootstrap DD95 | Hist pct | MTM/realised |
|---|---:|---:|---:|---:|---:|---:|---:|
| H8 | 1 384 | 35 941 | 0.10 % | 0.068 | 0.157 | 0.27 | 1.06 |
| H8 | 1 384 | 35 941 | 0.25 % | 0.162 | 0.351 | 0.26 | 1.06 |
| Adaptive | 318 | 36 005 | 0.25 % | 0.145 | 0.183 | 0.83 | 1.03 |
| C2 dev | 833 | 18 969 | 0.25 % | 0.097 | 0.227 | 0.27 | 1.12 |
| **C2 unseen** | **908** | **22 685** | 0.10 % | **0.057** | 0.073 | 0.83 | 1.23 |
| **C2 unseen** | **908** | **22 685** | 0.25 % | **0.138** | 0.174 | 0.83 | 1.21 |
| Gold/Oil | 67 | 12 179 | 0.25 % | 0.019 | 0.035 | 0.51 | 1.40 |

C2 unseen now has a full 2020-2022 1 h cache (pre-2022 segments concatenated,
boundary bar de-duplicated). Its historical drawdown sits at the 83rd bootstrap
percentile, i.e. the bootstrap is slightly optimistic for that book — the
opposite direction to H8/C2 dev (26th–27th).

### B11.2 Reconciliation oracle (H8, 0.25 % risk)

| Check | Value |
|---|---:|
| Cash identity error (cash − 1 − Σ P&L) | **−2.0e−15** |
| Sizing rule error max (risk_amount − f × basis) | **0.0** |
| Replay error (MTM − fixed-fraction replay) | −0.035510 |
| … basis effect (equity vs cash at entry) | −0.007735 |
| … overlap/order effect (entry sizing vs exit-order product) | −0.027775 |
| Trades with unrealised P&L at entry | 1 172 / 1 384 |

The same order effect appears with `--sizing realised` (−0.027775), proving the
replay gap is a convention difference, not an accounting defect. Oracle:
`tools/mtm_oracle.py` → `evidence/mtm_oracle_h8.json` (PASS).

### B11.3 Venue symbol validation

| Metric | Before | After |
|---|---:|---:|
| Binance CL/USDT fetch failures (10 h) | 1 173 | 0 requests |
| Wasted OHLCV calls | ~2 / 60 s cycle | 0 |
| Markets skipped without changing venue | n/a | CL/USDT on Binance (logged once) |

### B11.4 Demo funding reconciliation

| Item | Value |
|---|---:|
| Demo positions / open orders | 0 / 0 |
| Signed funding records | 1 (BTCUSDT, +0.01017418 USDT, 2026-12-06 16:00 Z) |
| Engine funding log | amount 0.01017418, symbol BTC/USDT:USDT, same ts |
| Staging paper trades | 1, CLOSED; fees 0.031895 (≈0.1 % round-trip on ~$31.4) |
| Result | **PASS** (`evidence/demo_funding_verify.json`) |

### B11.5 Full suite

| Run | Result |
|---|---|
| `pytest tests/ -q` (all, incl. dashboard) | **1 461 passed, 8 skipped** |
| The 8 skipped, with disposable MariaDB | **all pass** (11 + 53 in the two files) |
| Bandit on changed files | no high/medium; only pre-existing B110 low |


---

## B12. V7 release-candidate verification

### B12.1 MTM with close-availability (no look-ahead)

| Book | Risk | MTM DD | Bootstrap DD95 | Hist pct |
|---|---:|---:|---:|---:|
| H8 | 0.25 % | 0.160 | 0.351 | 0.26 |
| C2 unseen | 0.10 % | 0.057 | 0.073 | 0.83 |
| C2 unseen | 0.25 % | 0.138 | 0.174 | 0.83 |
| Gold/Oil | 0.25 % | 0.018 | 0.035 | 0.51 |

Reconciliation oracle (H8, 0.25 %): identity error 2e−15, sizing error 0,
replay gap −0.036398 = basis −0.008623 + order −0.027775 (PASS).

### B12.2 Release-candidate checks

| Check | Result |
|---|---|
| Research branch full suite | 1 476 passed / 8 skipped |
| Release candidate targeted suite | 56 passed |
| Multi-user / book isolation | 12 passed |
| Rollback drill at `73bf9d3` | 36 passed, `import main` OK |
| Bandit on release-changed files | 0 high / 0 medium |
