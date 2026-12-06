# VIZHI EDGE — External Technology Research

Status date: 2026-12-06 · branch `research/external-tech` · production, staging
services, frozen strategies and running paper books untouched.

Method: every candidate below was checked against **actual source** (cloned or
PyPI metadata), then against the VIZHI implementation it would replace or
extend. A candidate is only "ADOPTED" if it brought a measured benefit on our
own data. Verdicts are `ADOPTED`, `POC_ONLY`, `DEFERRED` or `REJECTED`; the
measurements are in `INTEGRATION_BENCHMARKS.md`, the raw evidence JSON in
`research/external_tech/evidence/`.

## 1. Register

| Candidate | Category | Licence | Last release | Inspected | Verdict |
|---|---|---|---|---|---|
| `arch` 9.0.0 (bashtage/arch) | bootstrap / Monte Carlo | NCSA (permissive) | 2026-11-11 | `arch/bootstrap/base.py`, `optimal_block_length` | **PORTED, not added** |
| Politis & White (2004) + Patton et al. (2009) | block-length estimator | paper / algorithm | — | published algorithm | **ADOPTED** (re-implemented, 70 lines numpy) |
| Politis & Romano (1994) stationary bootstrap | resampling | paper / algorithm | — | algorithm | **ADOPTED** (`tools/mc_robustness.py`) |
| `quantstats` 0.0.86 | Monte Carlo / metrics | Apache-2.0 | 2026-09-27 | `quantstats/_montecarlo.py` | **REJECTED** — i.i.d. permutation only, breaks clustering; no path-level risk-fraction model |
| `empyrical` 0.5.5 | metrics | Apache-2.0 | 2020-10-13 | repo git log | **REJECTED** — unmaintained since 2020; our metrics are 30 lines and audited |
| `vectorbt` 1.2.2 | vectorised backtesting | Apache-2.0 **+ Commons Clause** | 2026-11-28 | `LICENSE.md` | **REJECTED** — Commons Clause forbids commercial use; also pulls numba |
| `backtesting` (backtesting.py) 0.6.6 | backtesting | **AGPL-3.0** | 2026-07-22 | PyPI metadata | **REJECTED** — AGPL incompatible with a closed hosted service |
| `nautilus_trader` 1.231.0 | event-driven engine | **LGPL-3.0** | 2026-08-02 | PyPI metadata | **REJECTED** — LGPL + very large runtime; our engine is exchange-specific and audited |
| `ta` 0.11.0 (current) | indicators | MIT | 2023-11-02 | installed source | **KEEP** — stale but pinned and working; 13 ms per 250-bar pass is not a bottleneck |
| `pandas-ta` 0.4.71b0 | indicators | none declared (beta) | 2025-09-14 | PyPI metadata | **REJECTED** — beta, no licence classifier, no measured need |
| `polars` 2.2.0 | dataframes | MIT | 2026-11-24 | PyPI metadata | **DEFERRED** — replay is CPU-bound in Python zone logic, not dataframe I/O |
| `numba` 0.68.1 | JIT | BSD-2 | 2026-10-27 | PyPI metadata | **REJECTED** — 60 MB+ build dependency; targeted numpy change already gave most of the win |
| `hmmlearn` 0.3.3 | regime detection | BSD-3 | 2024-10-31 | PyPI metadata | **DEFERRED** — a new signal needs a pre-registered hypothesis and out-of-sample evidence; not done here |
| CCXT MCP servers (`crypto-market-data-mcp`, `mcp-ccxt`, `mcp-server-ccxt`) | MCP / AI tooling | MIT / Apache-2.0 | 2025–2026 | README + tool lists | **REJECTED as runtime** — 0–7 stars, order-capable tools and credential handling; ccxt is already called directly and deterministically |
| Figma MCP (`.mcp.json`) | MCP | vendor | — | local config | **KEEP** — design only, no market data, no credentials |
| Composite DB indexes (own work, not a package) | DB performance | — | — | MariaDB 10.11 `EXPLAIN` | **DEFERRED (threshold)** — 2.6–5.6× per-user queries at 200k rows, no measurable gain at current 857-row staging scale |
| Binance UM daily `metrics` archive (5-min OI, long/short, taker flow) | crypto data | public exchange data | daily files | format + 2 500 files inspected | **USED** (measurement only; features rejected) |
| Binance UM daily `bookDepth` archive (3-second ±5 % depth) | crypto data | public exchange data | daily files | format + 620 files inspected | **USED** (measurement only; feature rejected) |
| Alternative.me Fear & Greed index | sentiment data | public API, free | daily since 2018 | 3 227 days | **USED** (measurement only; rejected) |
| Bailey & López de Prado (2014) PSR / DSR / MinTRL | selection-bias statistics | published method | — | formulas implemented in `tools/trial_statistics.py` | **ADOPTED** (tooling) |
| Purged / embargoed cross-validation (López de Prado 2018) | backtest correctness | published method | — | concept reviewed against our fold design | **NOT NEEDED** for IC studies (non-overlapping targets); **USED** in the meta-label split (train exits before split, test entries after) |
| Portfolio-level stationary bootstrap (own implementation) | drawdown risk | — | — | `tools/portfolio_bootstrap.py` | **ADOPTED** — required for any overlapping-book drawdown claim |
| Wald SPRT / Page CUSUM edge-decay monitoring | signal quality / ops | published method | — | `tools/edge_monitor.py` | **ADOPTED (tooling)** — found a false DEGRADED in the shipped rule |
| Meta-labeling (López de Prado 2018) | signal quality | published method | — | `tools/meta_label.py` | **REJECTED** on corrected V4 books (no OOS improvement) |

## 1a. Second session: crypto-specific methods (2026-12-06)

Full design, thresholds and results: `CRYPTO_FEATURE_RESEARCH.md`.

| Question | Method | Result | Verdict |
|---|---|---|---|
| Does taker-flow imbalance predict the next hour? | pooled rank IC, non-overlapping, block-bootstrap CI, BH-FDR | IC +0.0222 (CI +0.0147…+0.0297), 17/20 pairs positive — but under the 0.05 floor | **REJECTED** (economically trivial) |
| Does open-interest change predict? | same | IC +0.0001 | **REJECTED** |
| Does funding-rate percentile predict 24 h? | same | IC +0.0071, halves flip sign | **REJECTED** |
| Does top-trader vs retail divergence predict 4 h? | same | IC +0.0095, CI spans zero | **REJECTED** |
| Does order-book depth imbalance predict 1 h? | Binance `bookDepth` hourly ±5 % imbalance | 30-day exploratory pass (IC 0.057) failed the 125-day window (0.028); Q5−Q1 = 2.7 bps vs 14 bps cost | **REJECTED** |
| Do regime / RVOL / funding filters improve our trades? | conditioning with block-bootstrap CIs + FDR | 0 of 35 buckets survive | **NOT PROPOSED** |

Why this matters: the statistical machinery found a *real* effect (taker
imbalance) and still rejected it on the pre-registered effect-size floor, and
found a *passing* 30-day depth result that failed out-of-window. That is the
discipline the project needs; neither result was escalated to a strategy.

Data-cost measurements (for anyone repeating this): metrics ≈ 12 KB per
pair-day (20 pairs × 125 days ≈ 30 MB, ~2 500 files); bookDepth ≈ 520 KB zipped
per pair-day (5 pairs × 125 days ≈ 65 MB, 620 files). Both are public and
keyless; no package was added — `urllib` + numpy/pandas only.

## 1b. Sentiment and selection-bias results (2026-12-06)

* **Fear & Greed** (`tools/sentiment_features.py`, H-F6): next-day IC +0.027
  (CI −0.010…+0.062), 7-day IC +0.043 (CI −0.049…+0.130), while the same index
  correlates **0.41** with the *past* 7-day return. Rejected: it describes
  price, it does not forecast it. Full numbers in `CRYPTO_FEATURE_RESEARCH.md`.
* **PSR / DSR / MinTRL** (`tools/trial_statistics.py`): corrected for the 25
  ledger trials, Adaptive's deflated Sharpe probability is **0.036** even
  though its naive PSR is 1.000. Added as a required close-out statistic: every
  future trial reports PSR and DSR beside expectancy, so a searched edge cannot
  be presented as a clean one. Implementation validated by Monte-Carlo
  calibration (PSR uniform under the null; 800 replications).

## 1c. Third session: V4 application (2026-12-06)

Applied the validated tools to the corrected V4 books. Full report:
`V4_PORTFOLIO_ROBUSTNESS.md`; benchmarks: `INTEGRATION_BENCHMARKS.md` §B9.

* **Portfolio bootstrap** (new): resamples calendar buckets, not trades, so
  simultaneous exits and cross-asset correlation are preserved. It raises the
  `P(DD>=10 %)` estimate by 3–15 percentage points over the trade-level path;
  for Gold/Oil at 0.5 % risk the probability is 2.7× the trade-level value.
  Adopted as a requirement for every drawdown claim.
* **Edge-decay monitor** (new): SPRT + CUSUM with explicit error rates. On the
  C2 development→unseen split the shipped point-estimate rule produced a false
  DEGRADED after 50 trades on a stream that returned +0.1455 R; the SPRT
  correctly reported INTACT. Adopted as a read-only paper-forward aid.
* **Meta-labeling** (new): purged-time logistic filter on pre-trade features.
  Rejected — the 0.5 threshold selects nothing on H8 and loses −0.43 R per
  trade on C2.
* **Research defect fixed**: `stress_validation.py` crashed on streams with
  fewer than 10 trades and on empty streams; now reports the skip and exits 0.

## 2. Why the Monte Carlo engine was adopted

Today `tools/stress_validation.py` resamples trade R with a **fixed block of
5** and reports five quantiles. Source inspection of the alternatives and of
the statistics gave four defects and one gap:

1. **Fixed block is not estimated from the data.** On synthetic AR(1) streams
   with a known mean, the 90 % CI covers at 0.83 (φ=0.5), 0.72 (φ=0.8) and
   0.58 (φ=0.9) instead of 0.90. The automatic block length gives 0.84, 0.79
   and 0.70. The advantage grows exactly where our trade streams are most
   dependent (clustered exits in the same regime).
2. **i.i.d. resampling is worse and is what `quantstats` does**: coverage 0.39
   at φ=0.8 and 0.27 at φ=0.9. Its `run_montecarlo` shuffles returns outright.
3. **No compounding.** Neither implementation converts R multiples into an
   equity path at a chosen risk fraction, so neither can answer "what is
   P(peak drawdown ≥ 15 %) at 2 % risk per trade?" — the question the drawdown
   brake actually cares about.
4. **No velocity.** The existing bootstrap rebuilds the metric dict in Python
   per round (1.72 s per 1 000 rounds on 68 trades). The numpy engine does
   5 000 rounds in 0.02 s.

What was **not** adopted: the `arch` package itself. Its estimator is 70 lines
of numpy inside a 4 261-line package that also pulls `scipy`. We re-implemented
the published estimator and verified it is **bit-identical** (`max_abs_diff =
0.0`) to `arch.bootstrap.optimal_block_length` 9.0.0 on all three VIZHI trade
streams and on i.i.d./AR(1)/short synthetic series. VIZHI gains the method, not
the dependency.

## 3. Why the numpy `zones_for` fast path was rejected

`cProfile` of one 3 000-bar replay: **36.4 s of 47.5 s is inside
`core/supply_demand.py:zones_for`** (2.64 M pandas scalar accesses, 24.1 s in
two `.combine()` calls per window). A numpy rewrite is 1.33× faster end-to-end
and produces the same 40 trades with identical side/entry/exit/reason, but zone
boundaries drift by 1–2 ULP and therefore `r` differs at the 1e-16 level.

Verdict: **not integrated.** A 33 % research-tool speed-up does not justify
editing a frozen strategy file for numerically non-identical output. The real
fix would be a vectorised zone scan (structural rewrite), which needs a full
re-qualification of the strategy — out of scope and not requested. The POC is
kept in `research/external_tech/poc_zones.py` with its parity harness as the
baseline for that future work.

## 4. Why the DB indexes are deferred, not applied

At 200 000 trades / 500 000 signals the candidate composites give 2.6× (closed
trades per user), 5.6× (open trades per user), 2.4× (signal dedup) and 3.2×
(admin aggregate with a covering index). But the live staging schema holds
**857 trades and 25 signal events**; at that size the queries are ~0.4 ms and
the indexes only add write cost. The measured threshold is in
`INTEGRATION_BENCHMARKS.md` §3; the migration will be added when a database
crosses ~50 000 trades, using the existing
`database/migrate_signal_candle_index.py` dry-run/apply pattern.

## 5. Execution and funding accuracy (no external dependency needed)

Source review of `tools/strategy_replay.py:funding_cost_r` and
`core/execution_settlement.py:funding_events/require_funding`:

* the sign convention agrees in both paths (long pays a positive rate, short
  receives it; `PaperFunding` stores signed amounts, replay `funding_r` adds a
  cost for longs);
* the settlement window in the replay (`entry_ms < ts <= exit_ms`) matches the
  documented fill-at-close convention and is applied after the entry bar's
  availability, never before;
* duplicate/conflicting settlement rows raise instead of silently summing;
* missing funding history returns `0.0` in the replay but `IncompleteSettlement`
  in the live settlement path, which is the correct split (a research run can
  report `validation_ok=False`; live must fail closed).

No defect found, no change proposed. `ta`'s ATR is not reused for funding, entry
or sizing, so indicator-library drift cannot touch settlement.

## 6. API / CPU / RAM efficiency

Measured, not assumed (details in `INTEGRATION_BENCHMARKS.md` §5):

* `add_all_indicators` 13 ms per 250-bar cycle per pair; 20 pairs = 260 ms per
  1 h cycle. **Not a bottleneck**, so no new indicator library.
* Replay of 3 pairs × 3 000 bars: 62 s wall, 134 MB peak RSS. Memory is flat
  (no per-bar frame growth); the cost is the zone scan, addressed in §3.
* Market data is already cached (`fetch_ohlcv_cached`, 55 s TTL) and paused on
  HTTP 429. Fetching 250 bars per pair per cycle is ~20 requests per hour —
  nowhere near the exchange limits, so a websocket rewrite would add a failure
  mode for no measured saving. **Rejected.**

## 7. AI skills, MCP servers and plugins

* Runtime use of an exchange MCP is rejected: the engine must be deterministic,
  and an MCP tool that can place orders contradicts the demo/paper-only safety
  model. The existing `.mcp.json` (Figma) is design-only.
* An offline, read-only analyst MCP (public funding/OI endpoints) is *possible*
  but unproven; it would be a convenience for humans, not a strategy input, and
  the same data is already available through the pinned `ccxt` client.
* No third-party agent skill or plugin is added to the trading path. Skills
  under `.agents/skills/` remain the only workflow layer.

## 8. Security and supply chain

* No new runtime package was added. `requirements.txt` is unchanged.
* The only new code is stdlib + numpy (already a direct dependency) and kept
  inside `tools/` and `research/`.
* `arch` was installed in a **throwaway** virtualenv (`/tmp/venv-ext`) only to
  verify the parity claim; it is not importable from the VIZHI virtualenv.
* Licence review is recorded above; Commons Clause and AGPL candidates were
  rejected on licence grounds before any benchmark.

## 9. Reproduce

```bash
# Monte Carlo: parity vs arch, coverage, speed
/tmp/venv-ext/bin/python research/external_tech/verify_mc.py --coverage-reps 300

# engine on the real funded trade stream
.venv/bin/python tools/mc_robustness.py --strategy adaptive --runs 5000

# zones fast-path parity (windows) and end-to-end trade equality
.venv/bin/python research/external_tech/poc_zones.py --verify --bench
.venv/bin/python research/external_tech/bench_zones_e2e.py --pairs 4

# DB index benchmark (disposable database only)
VIZHI_BENCH_URL='mysql+pymysql://bench:...@127.0.0.1/vizhi_bench' \
  .venv/bin/python research/external_tech/bench_db.py

# unit tests for the adopted engine
PYTHONPATH=.:tests .venv/bin/python -m pytest tests/test_mc_robustness.py -q
```

## 10. Not touched

* `core/supply_demand*.py`, `core/adaptive_strategy.py`, `core/paper_risk.py`,
  config, strategy registry and qualification thresholds: unchanged.
* Staging service, paper-forward runners, systemd units, database schema.
* No real-money order was placed; no strategy was promoted or re-registered.
* `STRATEGY_TRIAL_LEDGER.md` is untouched because no strategy hypothesis was
  tested in this work — only tooling and measurement infrastructure.
