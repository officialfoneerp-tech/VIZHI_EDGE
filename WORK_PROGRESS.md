# VIZHI EDGE — Work Progress

## V14 — financial integrity and stability correction (2026-12-09)

Branch `release/v14-financial-integrity` from the verified V13 release
`1d07370`. Work tree `/home/ubuntu/edge-v14`; the deployed checkout
`/home/ubuntu/edge` stayed detached at `1d07370` with a clean tree.

| # | Done | Evidence | State |
|---|---|---|---|
| V14-1 | H1 root cause reproduced on a DB copy (all four perps classified "spot") | `V14_FUNDING_INTEGRITY.md` §1 | **FIXED** |
| V14-2 | Instrument type from venue metadata; unknown fails closed | `core/instrument_metadata.py`, `tests/test_funding_integrity_v14.py` | **FIXED** |
| V14-3 | Paper funding settlement engine (open/closed, delayed, duplicate, negative, restart, isolation) | `core/paper_funding.py` | **FIXED** |
| V14-4 | Engine books funding every cycle; 15 settlements / +0.08200753 USDT proven on a book copy | `main.py::settle_paper_funding_books` | **FIXED** |
| V14-5 | H2: per-venue discovery with TTL cache, backoff, rate limit, fail-closed, interval change points | `core/funding_provider.py`, `core/funding_schedule.py` | **FIXED** |
| V14-6 | Binance and Gate validated independently (7/7 symbols, isolation true) | `evidence/funding_v14/venue_validation.json` | **PASS** |
| V14-7 | M1 systemd monitor + self-check timer + heartbeat + gap accounting + bounded rotation | `deploy/vizhi-stability-monitor*` | **READY (not enabled)** |
| V14-8 | M2 service guard refuses C2 and anything outside the staging allow-list | `ops/service_guard.py` | **FIXED** |
| V14-9 | M3 realised vs MTM equity, fees, funding, unrealised published; per-strategy stake | `core/funding_summary.py`, dashboard | **FIXED** |
| V14-10 | M4 per-venue instrument availability + honest description, strategy unchanged | `core/gold_oil.py` | **FIXED** |
| V14-11 | M5 durable funding-evidence ledger + observability in monitor/API/report | `funding_coverage` table | **FIXED** |
| V14-12 | L1–L5 resolved or formally justified | `V14_FUNDING_INTEGRITY.md` §4 | **CLOSED** |
| V14-13 | Root-cause variants V1–V10 found and corrected | `V14_FUNDING_INTEGRITY.md` §5 | **CLOSED** |
| V14-14 | Seven-day collector restart-safe, gap-aware, slot-addressed, boundary-recording | `tools/paper_report_collector.py` | **READY (not deployed)** |
| V14-15 | Acceptance criteria pre-registered before results | `research/REPORTS7D_ACCEPTANCE_CRITERIA.md` | **DONE** |
| V14-16 | Migration / backup / restore / rollback rehearsal on copies | `evidence/funding_v14/migration_restore.json` | **PASS** |
| V14-17 | Cost: warm settlement p95 66–91 ms, RSS +0.1 MB over 200 cycles | `evidence/funding_v14/perf_bench.json` | **PASS** |
| V14-18 | Mobile (390 px) and desktop (1440 px) dashboard checked in a real browser | `evidence/funding_v14/screens/` | **PASS** |

### V14 RC2 — independent ChatGPT audit (A01–A12), same session

| # | Work | Evidence | State |
|---|---|---|---|
| A01 | Settlement/reconciliation scoped by `(venue, pair, venue_account)`; cross-venue rows refused on write, flagged on read | `core/paper_funding.py`, `database/db_handler.py`, `tests/test_chatgpt_audit_v14.py` | **FIXED** |
| A02 | Verifier splits `funding_migration` (schema) from `funding_financial` (money); errors/missing/unexpected never pass | `tools/staging_verify.py` | **FIXED** |
| A03 | Dynamic venue evidence takes precedence over static schedules (reconciler, preflight, `funding_reconcile`) | same + `tools/deploy_preflight.py`, `tools/funding_reconcile.py` | **FIXED** |
| A04 | Ledger conservation checked against two independent readings; coverage gaps fail the book | `core/funding_summary.py` | **FIXED** |
| A05 | Funding I/O moved to `core/funding_worker.py`; monotonic budget; circuit breaker; enqueue p95 0.014 ms | `core/funding_worker.py`, `evidence/funding_v14/audit_a05_latency.json` | **FIXED** |
| A06 | Executable runbook + `tools/v14_deploy_check.py` (units render, venv, backup, restore, rollback, lifecycle) | `V14_DEPLOYMENT_RUNBOOK.md`, `deploy/*` | **FIXED** |
| A07 | Metadata cache age-bounded, market list re-read, unknown kind fails closed | `core/instrument_metadata.py` | **FIXED** |
| A08 | Omission/truncation reported (`omitted`, `deferred`, `truncated`) and fails coverage | `core/paper_funding.py`, `core/funding_schedule.py` | **FIXED** |
| A09 | `venue_mark` vs `venue_close` distinguished with counts and `mark_exact` | `core/paper_funding.py` | **FIXED** |
| A10 | Empty/expired evidence fails closed; monitor `funding_evidence` (status + age) wired to the real service | `tools/staging_verify.py` | **FIXED** |
| A11 | `equity_mtm` (raw mark) separated from `equity_bracket` (simulation) in summary, API and JS | `core/funding_summary.py`, `dashboard/app.py`, `dashboard/static/js/dashboard.js` | **FIXED** |
| A12 | Books enumerated from the data (`trades ∪ paper_funding ∪ funding_coverage`), closed-only/inactive included | `core/funding_summary.py`, `main.py`, `tools/daily_paper_report.py` | **FIXED** |
| — | Full suite after remediation | 1585 passed / 0 failed / 0 skipped / 31 subtests | **PASS** |
| — | Deploy-shape rehearsal on a `/tmp` copy (release checkout) | `v14_deploy_check` ok; `deploy_preflight` ok; `staging_verify` splits schema vs money correctly | **PASS** |
| — | Remediation record (reproduction → fix → evidence → variants) | `CHATGPT_AUDIT_REMEDIATION.md` | **DONE** |

**Discipline this round:** live staging DB opened read-only (`mode=ro`) and
copied only; no service started/stopped/restarted; C2 and the seven-day
collector untouched; no strategy/risk/qualification change; no deployment, no
live trading.

**Not done, deliberately:** no deployment (not authorized), no service restart,
no C2 restart, no live trading, no strategy-parameter change, no change to the
live staging database beyond the disclosed empty `funding_coverage` table.

### V14.2 — second independent audit (B01–B05), same branch

| # | Work | Evidence | State |
|---|---|---|---|
| B01 | Deferred/failed funding books schedule their own retry; no re-enqueue required | `core/funding_worker.py`, `tests/test_chatgpt_audit_v142.py` | **FIXED** |
| B02 | Per-book (and per-failing-venue) breakers, round-robin queue; one venue's outage cannot skip another book | `core/funding_worker.py`, `core/paper_funding.py` (`failing_venues`) | **FIXED** |
| B03 | Marks scoped by trade id / `(venue, pair)`; cross-venue marks refused and reported; dashboard reports `unpriced` and publishes `null` instead of a partial sum; daily report fetches per-venue public marks | `core/funding_summary.py`, `dashboard/app.py`, `main.py`, `tools/daily_paper_report.py` | **FIXED** |
| B04 | Coverage classified per `(venue, pair)` obligation as present/missing/stale/unreadable/not_applicable; empty, partial, old or unreadable evidence fails the book and the verifier | `core/funding_summary.py`, `database/db_handler.py`, `dashboard/app.py`, `tools/staging_verify.py` | **FIXED** |
| B05 | Settlement budget always measured on `time.monotonic`; wall-clock steps cannot shorten or suspend it | `core/funding_worker.py` | **FIXED** |
| — | V14.2 reproductions (written to fail on `5ae5f58`) | `tests/test_chatgpt_audit_v142.py` — 26 passed | **PASS** |
| — | Full suite after V14.2 | 1611 passed / 0 failed / 0 skipped / 31 subtests (282.65 s) | **PASS** |
| — | Raw evidence | `research/external_tech/evidence/funding_v14/audit_v142_b01_b05.json` | **DONE** |
| — | Remediation record (B01–B05) | `CHATGPT_AUDIT_REMEDIATION.md` §13 | **DONE** |

**V14.2 discipline:** no service started/stopped/restarted; no C2 or collector
change; no staging database opened or modified (tests used SQLite temp files and
the disposable MariaDB instances on `127.0.0.1:43367/43368`); no strategy,
risk or qualification change; no deployment and no live trading.

### V15 — final engineering completion and release acceptance

| # | Work | Evidence | State |
|---|---|---|---|
| F01–F15 | Funding worker concurrency/fairness/cursor, enforced venue breakers, runtime-independent obligation sweep, evidence reload/cache/budget, exact-vs-estimated marks, shared event IDs, unknown venue, malformed closed, unreadable coverage | `core/funding_worker.py`, `core/paper_funding.py`, `core/funding_schedule.py`, `core/funding_summary.py`, `database/db_handler.py` | **FIXED** |
| S01–S22 | Trading-loop registry rebind, marked-equity drawdown, account-wide risk budget, paper signed-call removal, fabricated stop exit, SQLite curve, duplicate close/promote, read-only preflight, monitor evidence, full-book drawdown, fee display, lapsed-plan stop, admin payment protection, TLS, key permissions, service guard, `/health`, pytest config, lockout, email verification, settings read | code + `tests/test_final_security_v15.py` | **FIXED** |
| — | New V15 regressions | `test_final_engineering_v15.py` 19, `test_final_security_v15.py` 14 | **PASS** |
| — | Full suite on tested code commit | **1647 passed / 0 failed / 0 skipped / 31 subtests (397.18 s)** | **PASS** |
| — | Read-only staging inspection | engine/web/C2 active, DB integrity ok, 0 open staging trades, collector running, monitor inactive | **DONE** |
| — | Deployment rehearsal on copies | preflight ok, deploy-check ok, backup/restore/rollback ok, coverage unresolved `[]` | **PASS** |
| — | Final acceptance record | `FINAL_ENGINEERING_ACCEPTANCE.md` | **DONE** |
| — | Raw V15 evidence | `research/external_tech/evidence/funding_v14/audit_v15_final.json` | **DONE** |

**V15 deployment:** staging only, `dbea66e` deployed 2026-12-09T21:56:42Z; runtime acceptance PASS; backup `20261209T215610Z`; persistent monitor started 2026-12-09T21:57:24Z. C2 and the collector were not restarted. The 24-hour window is running; no final 24-hour report exists yet. Production was untouched.

---

# VIZHI EDGE — Work Progress (external technology research)

Branch: `research/external-tech` (from `recovery/production-v2`).
Session: 2026-12-06. Scope: external discovery, source inspection, isolated
POCs, benchmarks, evidence. **No strategy, staging service or production change.**

## Done this session

| # | Work | Evidence | State |
|---|---|---|---|
| 1 | Baseline measurements: replay profile, indicator cost, RSS, DB scale | `INTEGRATION_BENCHMARKS.md` §B2, B4, B5 | done |
| 2 | External register: 15 candidates inspected (source/licence/maintenance) | `EXTERNAL_TECHNOLOGY_RESEARCH.md` §1 | done |
| 3 | Monte Carlo POC: Politis-White auto block length, stationary/moving bootstrap, path-level drawdown | `research/external_tech/poc_mc.py`, `verify_mc.py` | done |
| 4 | Verified bit-identical to `arch.bootstrap` 9.0.0 (`max_abs_diff = 0.0`) | `evidence/mc_verify.json` | done |
| 5 | Coverage study (φ = 0…0.9, 200 reps): i.i.d. 0.27–0.91 vs auto-block 0.69–0.90 | `evidence/mc_coverage_by_phi.json` | done |
| 6 | Promoted the MC engine to `tools/mc_robustness.py` + 7 unit tests | `tests/test_mc_robustness.py` — 7 passed | **ADOPTED** |
| 7 | numpy `zones_for` POC: 1.33× faster, same 40 trades, R differs at 1e-16 | `evidence/zones_e2e.json`, `poc_zones.py` | **REJECTED** |
| 8 | Composite-index benchmark on disposable MariaDB (200k trades / 500k signals): 2.54× admin aggregate, rows examined 199k → 4–14 | `evidence/db_bench.json`, `bench_db.py` | **DEFERRED** (staging has 857 rows) |
| 9 | Indicator library / MCP / websocket candidates evaluated | `EXTERNAL_TECHNOLOGY_RESEARCH.md` §4–§7 | REJECTED (no measurable gain) |
| 10 | Funding/execution correctness review (sign, window, duplicate handling, fail-closed split) | §5 of the research doc | no defect found |
| 11 | Policy added to `AGENTS.md` | §"External technology discovery" | done |

## Decisions

* **ADOPTED** — `tools/mc_robustness.py`: zero new dependencies, 287× faster
  than the fixed-block baseline, adds path-level drawdown/ruin probabilities and
  automatic block-length selection. Baseline tool untouched.
* **REJECTED** — numpy `zones_for`: 33 % tooling speed-up does not justify a
  frozen-strategy file edit with non-bit-identical R.
* **REJECTED** — `vectorbt` (Commons Clause), `backtesting.py` (AGPL),
  `nautilus_trader` (LGPL-3.0 + size), `quantstats`/`empyrical` (i.i.d. MC /
  unmaintained), `pandas-ta`/`ta-lib`/`polars`/`numba` (no measured need),
  exchange MCP servers (determinism + credential + order-capable risk).
* **DEFERRED** — DB composites (apply above ~50 000 trades), `hmmlearn`
  regime detection (needs a pre-registered hypothesis and out-of-sample test).

## Not touched

* `core/supply_demand.py`, `core/supply_demand_v2.py`,
  `core/supply_demand_unified.py`, `core/adaptive_strategy.py`,
  `core/paper_risk.py`, `config.yaml`, strategy registry and qualification
  thresholds.
* Staging service (`vizhi_edge_staging`), paper-forward runners, systemd units,
  production, databases (the benchmark used a throwaway `vizhi_bench` schema).
* No real-money order. No live promotion. No strategy trial row added — no
  strategy hypothesis was tested, only tooling.
* `requirements.txt` unchanged; `arch` exists only in a throwaway venv under
  `/tmp`.

## Second session (2026-12-06, continued)

| # | Work | Evidence | State |
|---|---|---|---|
| 12 | Independent MC engine audit: 5 defects (block floor, NaN drawdown, ruin semantics, duplicate matrices, label) found and fixed | `research/external_tech/MC_ENGINE_AUDIT.md` | **ADOPTED** fixes |
| 13 | MC audit regressions added | `tests/test_mc_robustness.py` — 12 passed | done |
| 14 | Crypto data availability measured: OI REST = 21 days only; metrics archive = 5-min OI/long-short/taker history; bookDepth archive = 3-second ±5 % depth | research doc §1a | done |
| 15 | Pre-registered H-F1…H-F4 (taker imbalance, OI change, funding percentile, positioning divergence) before computing | `CRYPTO_FEATURE_RESEARCH.md` | done |
| 16 | Feature engine with causal joins, block-bootstrap CIs, BH-FDR, half-split stability | `tools/crypto_features.py`, evidence JSON | done |
| 17 | H-F1…H-F4 results: only taker imbalance is real (IC 0.022) and it is below the fixed 0.05 floor; OI/funding/positioning are noise | `evidence/crypto_features.json` | **REJECTED** |
| 18 | Pre-registered H-F5 depth imbalance; 30-day pass (IC 0.057) then 125-day failure (IC 0.028, 2.7 bps vs 14 bps cost) | `evidence/depth_hf5.json`, `depth_hf5_full.json` | **REJECTED** |
| 19 | Trade conditioning by regime / RVOL / funding / prior return across 3 strategies; 0 of 35 buckets survive FDR | `evidence/cond_*.json` | **NOT PROPOSED** |
| 20 | No-look-ahead and statistics unit tests | `tests/test_crypto_features.py` — 7 passed | done |
| 21 | Research workflow now includes the MC engine, feature study and conditioning tools | `.agents/skills/vizhi-research/SKILL.md` | done |

### Second-session decisions

* **ADOPTED** — MC engine hardening (documented in the audit); no change to the
  estimator on non-degenerate data.
* **REJECTED** — taker imbalance (statistically real, economically trivial),
  OI change, funding percentile, top-trader/retail divergence, book-depth
  imbalance (failed out-of-window and cost), regime/RVOL/funding filters
  (no FDR survivor). No strategy was registered or promoted.
* **NOT TOUCHED** — frozen strategies, config, registry, paper services,
  staging, production, databases. No real-money order.

## Third session (2026-12-06, continued)

| # | Work | Evidence | State |
|---|---|---|---|
| 22 | Pre-registered and tested H-F6 crypto Fear & Greed sentiment | `evidence/sentiment_hf6.json` | **REJECTED** |
| 23 | Backward-looking diagnostic: F&G vs past 7-day return IC 0.41 vs forward IC 0.03–0.04 | same | done |
| 24 | PSR / DSR / MinTRL implementation (Bailey & López de Prado 2014), no scipy | `tools/trial_statistics.py` | **ADOPTED** (tooling) |
| 25 | DSR calibration and monotonicity validated by Monte Carlo | `tests/test_trial_statistics.py` — 7 passed | done |
| 26 | Deflated Sharpe applied to the real streams: adaptive DSR 0.036 at 25 trials | `evidence/trial_statistics.json` | recorded |
| 27 | Risk-of-ruin surface at 0.5–5 % risk for adaptive and S&D | `INTEGRATION_BENCHMARKS.md` §B7 | done |
| 28 | Skill now requires PSR/DSR beside expectancy at close-out | `.agents/skills/vizhi-research/SKILL.md` | done |

| 29 | Data-alignment validation: taker imbalance same-bar IC 0.401 vs forward IC 0.020 (20 pairs) | `evidence/feature_alignment.json` | done |
| 30 | Duplicate-tool check: `regime_research.py` superseded by `trade_conditioning.py`; RVOL definition sensitivity recorded | research doc | done |

### Third-session decisions

* **REJECTED** — Fear & Greed sentiment (describes past price; no forward edge).
* **ADOPTED (tooling)** — PSR/DSR/MinTRL as a mandatory close-out statistic.
  Finding: Adaptive's naive PSR is 1.000 but its deflated Sharpe is 0.036 given
  25 tested hypotheses. Paper-only status unchanged and reinforced.
* **NOT TOUCHED** — strategies, config, registry, paper services, staging,
  production, databases. No real-money order.

## Fourth session (2026-12-06): corrected V4 application

| # | Work | Evidence | State |
|---|---|---|---|
| 31 | Applied the MC/statistical tools to corrected V4 books: Adaptive (next-open), H8 base, C2 dev/unseen, Gold/Oil | `V4_PORTFOLIO_ROBUSTNESS.md` §1 | done |
| 32 | Built portfolio-level stationary bootstrap (calendar buckets, concurrency + cross-asset correlation preserved) | `tools/portfolio_bootstrap.py`, `evidence/portfolio_*.json` | **ADOPTED** |
| 33 | Quantified the trade-level understatement of drawdown: +3–15 pp `P(DD>=10 %)`, up to 2.7× for Gold/Oil | report §4 | done |
| 34 | Risk surface per book; highest risk with `P(DD>=10 %)<=5 %`: Adaptive 0.10 %, H8 0.05 %, C2 0.10 %, Gold/Oil 0.25 % | report §3 | done |
| 35 | Combination study: Adaptive+H8 daily-R correlation 0.091, C2+H8 0.209; no measured drawdown improvement at fixed per-book risk | report §5 | done |
| 36 | New edge-decay monitor (SPRT + CUSUM with simulated error rates) and benchmark vs the shipped degradation rule | `tools/edge_monitor.py`, `evidence/edge_monitor_*.json` | **ADOPTED (tooling)** |
| 37 | New meta-labeling POC (purged-time logistic on pre-trade features) | `tools/meta_label.py`, `evidence/meta_label_*.json` | **REJECTED** |
| 38 | Fixed a research-engine defect: `stress_validation.py` crashed on <10-trade and empty streams | `tests/test_v4_research_tools.py` — 11 passed | fixed |
| 39 | New tools wired into the research workflow and rules | `.agents/skills/vizhi-research/SKILL.md`, `AGENTS.md` | done |

### Fourth-session decisions

* **ADOPTED** — portfolio bootstrap for every overlapping-book drawdown claim;
  edge monitor as a read-only paper-forward aid.
* **REJECTED** — meta-label filtering on H8 and C2 (no out-of-sample gain; the
  C2 filtered subset lost −0.334 R/trade against +0.0915 R unfiltered).
* **KEY NUMBERS** — H8 at 0.1 % risk: 31 % chance of a 10 % drawdown; C2
  unseen at 0.25 %: 50.5 % (trade-level said 35.1 %); Gold/Oil at 0.5 %:
  13.2 % (trade-level said 4.9 %).
* **NOT TOUCHED** — frozen strategies, config, registry, paper services
  (`vizhi-c2-paper`, `vizhi-staging-engine`, `vizhi-staging-web` all active),
  staging/production databases, the V4 research worktree. No real-money order.

## Fifth session (2026-12-06 evening): reliability, MTM and regime risk

| # | Work | Evidence | State |
|---|---|---|---|
| 40 | Deep audit of all research engines; 8 confirmed defects fixed (D1–D9 in `RESEARCH_DEFECT_LEDGER.md`) | defect ledger + 19 tests | done |
| 41 | New mark-to-market portfolio engine: lifecycles, concurrency, margin, fees, funding grid, gaps, liquidation | `tools/portfolio_mtm.py`, `evidence/mtm_*.json` | **ADOPTED** |
| 42 | Gold/Oil validity correction: 21 non-executable spot shorts + 26 incomplete-funding trades removed (114→67) | `test_gold_oil_drops_spot_shorts...` | previous numbers **withdrawn** |
| 43 | Regime-aware Monte Carlo (2-state HMM, validated to 0.943 state accuracy) — in-sample calibration gain fails out of sample on H8 | `tools/regime_mc.py`, `evidence/regime_*.json` | **NOT ADOPTED (diagnostic only)** |
| 44 | Edge monitor: matched false-alarm calibration, detection probability, Bayesian monitor; baseline by exit | `evidence/edge_monitor_*.json` | **ADOPTED (tooling)** |
| 45 | Meta-label re-test after the imputation-leak fix | `evidence/meta_label_*.json` | **REJECTED** |
| 46 | 15.6× MTM speed-up with identical outputs (39 s → 2.5 s) | `INTEGRATION_BENCHMARKS.md` §B10 | done |
| 47 | Read-only health verification; one live staging defect recorded (CL/USDT on binance, 1 173 errors) | `evidence/system_health_v5.json` | recorded, not fixed |
| 48 | Anti-overfitting review, full suite 1 454 passed / 8 skipped, independent audit | `FINAL_INDEPENDENT_AUDIT.md` | done |

### Fifth-session decisions

* **ADOPTED** — `portfolio_mtm` as the execution-aware risk engine;
  matched-FA monitoring.
* **REJECTED / NOT ADOPTED** — meta-label filters (again); regime MC as a risk
  estimate (OOS percentile 0.94 vs 0.80 on H8 — in-sample gain does not
  replicate); dependency additions (`hmmlearn`, `statsmodels`,
  portfolio-optimiser stacks).
* **WITHDRAWN** — previous Gold/Oil risk numbers (114-trade book contained
  non-executable spot shorts and incomplete funding).
* **KEY NUMBERS** — H8 MTM DD 6.8 % at 0.10 % risk and 16.2 % at 0.25 %
  (bootstrap DD95 15.7 % / 35.1 %); 31 % of H8 exits worse than −1 R;
  regime model cuts H8 DD95 by ~⅓ in-sample but fails the OOS check
  (percentile 0.94 vs 0.80), so it is diagnostic only; corrected Gold/Oil
  P(DD≥10 %) at 0.5 % = 0.003.
* **NOT TOUCHED** — frozen strategies, config, registry, risk limits, paper
  and staging services (all active), databases. No order.

## Sixth session (2026-12-07): V6 defect closure and launch readiness

| # | Work | Evidence | State |
|---|---|---|---|
| 49 | Venue symbol validation in gold/oil: unsupported markets are skipped before the fetch, learned once; no cross-venue routing | `core/gold_oil.py`; 2 tests; 1 173 historical CL failures → 0 | **FIXED** |
| 50 | H8 reconciliation −0.0355100677 decomposed with an independent ledger oracle (identity 2e−15; basis −0.007735 + order −0.027775) | `tools/mtm_oracle.py`, `evidence/mtm_oracle_h8.json` | explained, PASS |
| 51 | Candle validation: bounded staleness, gap/duplicate counts, missing-pair reporting, settlement bar for late exits | 4 new MTM tests | **FIXED** |
| 52 | C2 unseen historical coverage: pre-2022 caches merged; MTM 908 trades, DD 5.7 % / 13.8 % at 0.1 % / 0.25 % | `evidence/mtm_c2_unseen.json` | **DONE** |
| 53 | Binance Demo funding verified read-only: record +0.01017418 matches the log exactly, 0 positions/orders | `evidence/demo_funding_verify.json` | **PASS** |
| 54 | C2 paper and staging books inspected; C2 cash delta = Σ funding exactly; 1 closed paper trade fee-consistent | `evidence/customer_runtime_v6.json` | verified |
| 55 | Customer heartbeat/isolation/risk/start-stop verified; no per-user heartbeat (design gap) | same evidence file | recorded |
| 56 | Full suite incl. dashboard: 1 461 passed / 8 skipped; all 8 skips executed against disposable MariaDB and pass | `FINAL_LAUNCH_READINESS.md` §2 | **CLOSED** |
| 57 | Security/financial/deployment audit and launch-readiness report | `FINAL_LAUNCH_READINESS.md` | done |

### Sixth-session decisions

* **READY** for paper/research launch; **NOT READY** for live money (paper-only,
  no keys, PAPER_ONLY strategies, owner decision on CL venue).
* The H8 replay gap is a **convention** (entry-time equity sizing vs exit-order
  product), not a bug; the ledger and sizing identities are exact.
* No service was restarted; D11 takes effect on the next owner-initiated restart.

## Next steps (proposed, not started)

0. Owner decision needed: remove `CL/USDT` from the staging gold/oil universe
   (binance lists no CL market); 1 173 failed fetches since 09:21 UTC.
1. When `trades` > 50 000, apply the measured composites through a
   dry-run-first migration modelled on `database/migrate_signal_candle_index.py`.
2. ~~Add `tools/mc_robustness.py` to the research close-out commands~~ — done;
   the skill now requires P(DD ≥ limit) beside expectancy for every trial.
3. If a vectorised zone scan is ever funded, start from
   `research/external_tech/poc_zones.py` and require full behavioural
   re-qualification (it changes R at the 1e-16 level).
4. Any funding/OI signal idea goes through `STRATEGY_TRIAL_LEDGER.md` first;
   the data is already free through `ccxt`, so no new dependency is needed.


### V15 24-hour observation (completed 2026-12-10T21:57:24+00:00)

- Verdict: **FAIL**
- Samples: 98 collected / 97 expected slots matched; failed 17; missing 0; service PID change
- Report: `V15_24H_FINAL_REPORT.md`
- Raw evidence: `research/external_tech/evidence/funding_v14/v15_monitor_24h.jsonl`

### V16 targeted stability correction (2026-12-11)

Branch `fix/v16-stability-correction`, created from `945580c`. Five phases,
each with tests; **not deployed**, no service restarted, no live DB write.

| Phase | Correction | Evidence |
|---|---|---|
| 1 | Verified zero-settlement windows (`no_settlement`) proved from the venue's declared cadence; every unproven case still `unresolved`; listing timestamps and boundary completeness; per-row provenance | `V16_ROOT_CAUSE_ANALYSIS.md` RC-1, `tools/v16_verify_corrections.py` |
| 2 | 06:27Z interruption root-caused to the glibc `2.39-0ubuntu8.12 → .13` postinst restarting all units; reboot/OOM/deploy ruled out; C2 and ledger continuity proven | same, RC-2 |
| 3 | Report job: safe JSON, all rotations + day files, duplicate-slot preservation, window vs cumulative performance, bounded push + remote SHA/file verification, `--self-test` | `V16_CORRECTION_REPORT.md` §3 |
| 4 | Runtime caches untracked; checkout/rollback survive dirty caches; foreign changes refused; rollback verifies SHA and financial counts; recovery drills | `V16_CORRECTION_REPORT.md` §4 |
| 5 | Monitor identity/state across restarts; restart detection from `InvocationID`/`boot_id`; per-sample financial/collector facts; never-rotated day files; named failure causes | `V16_CORRECTION_REPORT.md` §5 |

- New tests: `tests/test_v16_funding_evidence.py`,
  `test_v16_monitor_identity.py`, `test_v16_report_automation.py`,
  `test_v16_deploy_safety.py`, plus a MariaDB additive-migration test.
- `V15_24H_FINAL_REPORT.md` remains the historical `FAIL` record; V16 does not
  rewrite that verdict.
- Next action: owner-approved staging deployment (migration is additive), then
  a fresh 24-hour window. No deployment was performed here.

### V16.1 independent audit remediation (2026-12-11)

Audited base `b40e628`. Four release blockers reproduced first, then corrected;
**not deployed**, no service restarted, no live DB write, no strategy/risk
change.

| Blocker | Reproduced | Correction | Tests |
|---|---|---|---|
| Funding completeness | 6 failing tests | `_grid_check` + independent `complete` flag; off-boundary/missing/cadence-change detection; coverage-write return checked; exposure-bounded evidence window; `evidence_complete` column; schedule freshness is not settlement freshness | 6 + 23 |
| Rollback safety | 5 failing tests | no start on unverified checkout; writer quiesce required; exact SHA verified before start; financial fingerprint (not counts) compared | 5 + 8 |
| Release-specific reporting | hardcoded V15 dates/PIDs/outputs | `tools/release_report.py` (generic) + `tools/release_baseline.py` (verified baseline) + unique per-release/window output + no overwrite; V15 shim preserves the historical FAIL; V16.1 timer/config prepared but **not enabled** | 16 + 11 |
| Git push reliability | HEAD read once, rc ignored, filename-only verification | `tools/release_git.py`: every rc checked, HEAD recalculated after rebase, conflicts aborted, bounded timeouts, remote SHA + blob content verified | 6 |

- New/changed evidence: `research/external_tech/evidence/v16_1/`
  (`reproduction_before_fix.log`, `reproduction_static.txt`,
  `deployment_rehearsal.json`, gated-suite log, hashes in
  `V16_1_FINAL_ACCEPTANCE.md`).
- Deployment and rollback rehearsed end to end on disposable copies and
  worktrees (`ok: true`); no running service was touched.
- Next action: owner-approved staging deployment, baseline capture, then a
  real 24-hour window. The prepared timer stays disabled until then.

### V16.2 final pre-deployment correction (2026-12-11)

Audited base `f426d95`; code/test commit `bf77e83`. Closes the remaining
false-PASS paths in the release acceptance. Not deployed; no service restart,
live DB write or strategy change.

| Gap | Closure |
|---|---|
| Collector continuity | readable log, ≥ window/interval scheduled runs, no `rc!=0`, no gap > 1.5 intervals; PID alone is insufficient |
| Financial fingerprint | required numeric fields, error field, internal consistency, DB integrity; missing evidence fails |
| Service/boot/C2/account/marks | missing identity, unreadable boot id, missing/inconsistent C2 (and baseline C2 record), monitoring gaps, unasserted account isolation, non-exact mark quality and unasserted checks all fail; window must have ended |
| Prepared timer | verified against the running `dbea66e` deployment with a migrated disposable DB copy: first completed window `20261210T0905Z-24h`, 97/97 samples, 4/4 collector runs, **PASS** |

- Negative suite: 34 tests, 26 failing on the audited tree
  (`research/external_tech/evidence/v16_2/reproduction_before_fix.log`).
- Full suite, all gates: **1766 passed, 0 skipped, 0 failed**.
- Rehearsal end-to-end on copies: `ok: true`.
- Next action: owner-approved deployment (captures the baseline and applies
  the additive migration), then the prepared timer may be enabled for the
  first real 24-hour window.

### V16.2 controlled staging deployment (2026-12-11)

- Deployed `1eac8ddda287021e432957a3aacf87abd5ac3b1a` to staging at
  09:44:11–09:44:47Z; additive migration applied; runtime acceptance green
  (exact marks, funding reconciled, isolation/position recovery ok).
- Backup verified: `edge-staging/backups/20261211T094411Z/` (integrity ok).
- New isolated 24-hour window started 2026-12-11T09:45:22Z in
  `edge-staging/evidence/v16-2/stability`; first two samples ok, 900 s cadence.
- Baseline and report config installed; timer `vizhi-v16-1-report.timer`
  active, next `2026-12-12 09:50:06Z`; evidence branch `ops/release-evidence`.
- C2 (`1600928`) and collector (`719666`) uninterrupted. V15 evidence and its
  FAIL verdict preserved.

### First 24-hour report (2026-12-12)

- Window complete: 97/97 samples, 0 missing, duration 24 h, no restarts.
- Verdict **FAIL**: 6 `funding_financial` samples at 4-hour boundaries, each
  sampled ~14–30 s before the settlement was booked; next sample green, final
  verification green. Not hidden or re-scored.
- Report pushed to `ops/release-evidence` after fixing the service PATH for
  the `gh` credential helper: report `4965725`, summary `0ccdb69`.

### V16.3 targeted stability closure (2026-12-12)

Isolated worktree `edge-v16-3`, branch `fix/v16.3-stability-closure`, from the
V16.2 release docs head. **Not deployed**; no service restart, live DB write or
monitoring reset.

| Area | Correction |
|---|---|
| Settlement sync | explicit 120 s deadline: just-passed boundaries are `pending` (age/remaining), overdue/missing still fail; bounded retries (5 s, 150 s shared) preserve the initial observation and retry trail; exhausted budget fails closed; one snapshot per audit; wrong-venue rows cannot satisfy an obligation |
| Report reliability | actual service environment verified: `ls-remote` rc0, authenticated no-op push rc0, self-test rc0; V16.2 FAIL report hash unchanged |
| Storage | measured +9.1 GB (72.5→81.2%): 7.13 GiB in-window writes (IDB 2.92, .gradle 1.19, .codex 0.57, /tmp 1.66, /var 0.29) + 2.08 GiB deleted-open; VIZHI-owned growth <0.2 GB; retention plan only, nothing deleted |
| Monitoring accuracy | union-quality record interpreted correctly; per-book pending/settlement timing/retry evidence added; six boundary failures reproduced and corrected in isolated tests |

- Tests: 20 new; full suite with all gates **1785 passed, 0 skipped, 0 failed**;
  gated subset 96 passed.
- Next action: owner review and, if accepted, deployment of V16.3 (not done).


### V16.3 deployment, monitoring and strategy evidence (2026-12-12)

- Settlement deadline/retry verified on the real V16.2 window copy: six
  boundaries pending at +16 s, booking at ~0.65 s in the retry drill, overdue
  fails (`evidence/v16_3/settlement_deadline_verification.json`).
- Deployed `937f4b9` to staging at 13:54:10–13:54:27Z; backup
  `backups/20261212T135410Z` verified; runtime acceptance green; C2 `1600928`
  and collector `719666` untouched.
- New V16.3 monitoring window started 2026-12-12T13:54:53Z in
  `edge-staging/evidence/v16-3/stability`; first sample failed on a deferred
  funding coverage row (recovered 13:56:46Z), second sample green. Window not
  reset.
- Baseline `v16.3` and report config installed; evidence branch
  `ops/release-evidence` @ `43c2e01`; timer next 2026-12-13 14:06:32Z.
- Strategy evidence snapshot: adaptive 6 closed (50 %), +4.389099153;
  gold/oil XAU open; C2 5 closed (80 %), +9.9911, 4 open; 14 signals
  all-time, 6 rejected `SAME_SIDE_CAP (2)`; 0 signals in the last 24 h.
  See `STRATEGY_EVIDENCE_V16_3.md`.

### V16.4 master stabilization and final qualification (2026-12-13)

Audited from code `7723ee7` / deployed `937f4b9` / evidence `caacc897`. The
V16.3 report failed for three systemic reasons, not five bugs: the collector
was not service-managed (died at the 2026-12-12 18:34 reboot), the funding
worker's fixed 5 s budget deferred scopes at startup and 02:00 (each retry hit
the same 5 s budget and re-deferred, so the scope was still deferred across the
monitor's 900 s sample), and external host maintenance restarted every unit.

| Correction | Evidence |
|---|---|
| Collector checkpoint + supervisor + systemd unit; restored after reboot with a 90,688 s gap recorded (3 in the state file as written; the corrected count is 4 — see V16.5 below), no fabrication | `collector_state_after_recovery.json`, `v16_5_recovery_gap_correction.json` |
| Boot verification unit (services, collector freshness, DB, heartbeat, coverage, timer); installed and PASS | `boot_verify.json` |
| Funding worker 15 s normal / 30 s warm-up / 60 s deferred retry + `ready` | `reliability_tests.log` |
| Report commits verified `delivery.json` after push | reliability test |
| Retention plan (dry-run, protected data) | `retention_plan.json` |
| Report timer re-armed daily 14:05Z (next 2026-12-14) | systemd |

- Full suite with every environment gate: **1800 passed, 3 data-dependent
  skips, 0 failed, 31 subtests**.
- The 3 skips are real-bar no-lookahead cases with no setups; disclosed.
- V16.4 is **not deployed**; recovery bridge installed from
  `edge-staging/recovery/`. C2 untouched; collector restored.

### V16.5 independent-audit remediation and strategy qualification (2026-12-13)

Base `8dfdbbb` (V16.4). An independent auditor (Free Pi, `deepseek-v4-flash`,
isolated worktree, no source edits allowed) reviewed V16.4 and rejected it on
claims the code did not support. Two rounds ran; the repair trail with every
finding, verdict and test is `AUDIT_REPAIR_HISTORY.md`, and the auditor's own
reports are appended to `INDEPENDENT_MASTER_AUDIT.md`.

| Round | Verdict | What it found |
|---|---|---|
| 1 | REJECT | 2 HIGH (5 s budget actually ran in the engine; false "300 s > 900 s" mechanism), 8 MEDIUM, 4 LOW |
| 2 | REJECT | 9 of 12 fixed; installer wrote a dead interpreter, two missed-slot definitions disagreed, `WORK_PROGRESS` not updated, `status.ready` overstated, red full-suite log unexplained, timer bound skipped |
| 3 | (this commit) | every remaining condition closed with a test that fails on the previous commit |

**What changed in V16.5**

- `main.py` builds the funding worker with `DEFAULT_BUDGET_S` (15 s) and passes
  `config` at both engine call sites, so the override is reachable.
- `tools/collector_checkpoint.py`: one canonical `missed_slot_count()` with a
  60 s jitter tolerance, shared by the supervisor and the collector's own
  `missed_slots()` ledger; an all-failed log is no longer `ok`.
- `tools/boot_verify.py`: the 26 h funding-coverage model, timezone-safe
  heartbeat parsing, a bounded default collector age, and a report-timer
  next-elapse bound (36 h).
- `tools/release_report.py`: the delivery record and the summary are committed
  together, so a verified push leaves a clean tree.
- `deploy/vizhi-{collector,boot-verify}.service`: placeholders + finite start
  limits; `deploy/install.sh` renders through `tools/v14_deploy_check.py
  --render-dir` (single renderer) and refuses a missing `ExecStart` binary.
  Paper units install only with `VIZHI_PAPER_UNITS=1`.
- `tools/strategy_qualification.py`, `tools/strategy_report.py`,
  `tools/c2_replay.py`, `tools/freepi_audit.py`: reproducible strategy replays
  and the auditor runner.

**Tests**

```
PYTHONPATH=.:tests .venv/bin/python -m pytest tests -q -rs
=> 1802 passed, 19 skipped, 0 failed, 31 subtests passed in 519.56s
```

- The 19 skips are 16 environment gates (MariaDB ×12, UI toolchain ×3,
  canonical-sync ×1) plus the same 3 data-dependent no-lookahead cases V16.4
  reported. V16.4's "1800 passed / 3 skipped" ran with those gates enabled, so
  the two counts are not directly comparable; see
  `research/external_tech/evidence/audit/README.md`.
- A first run in a **fresh** worktree showed 7 failed because
  `data/funding_schedules.json` (untracked runtime cache) was absent. The same
  tests fail at `8dfdbbb` without it and pass with it restored (94 passed);
  both logs are committed beside the explanation.
- New regression file: `tests/test_v16_5_audit_remediation.py` (26 tests). 15
  of its first 18 failed at `8dfdbbb`; the other 3 are boundary/compat guards.

**Strategy qualification** (detail in `STRATEGY_PERFORMANCE_FINAL_REPORT.md`):
30/90/365-day replays on Binance candles with real fees and funding, causal
causality check, out-of-sample split, stationary-bootstrap Monte Carlo, plus a
C2 replay of the frozen research code and a gold/oil replay at the shipped
TP 6 %. No strategy is qualified for capital; nothing was promoted and
`config.yaml` is unchanged.

**Audit status:** rounds 1 and 2 ran and are preserved; round 3 (the
re-audit of the six closed conditions plus the strategy claims) is blocked by
the Free Pi free-tier daily ceiling — `remaining_credits_today: 0`, refill
2026-12-14T00:00Z. No credits were purchased and other projects' sessions were
not touched. A retry is scheduled for 00:05Z; the independent verdict remains
round 2's REJECT until it produces a report.

**Handoff:** branch `fix/v16.5-audit-remediation` pushed to
`officialfoneerp-tech/VIZHI_EDGE`. The substantive commits are `04ee882`
(round-1 repair), `a5e2120` (round-2 closure) and `9a6e523` (strategy
evidence); later commits are documentation only, so the branch head is whatever
`git ls-remote origin fix/v16.5-audit-remediation` reports — 60 files and 46,639
insertions versus `8dfdbbb`, and `git diff HEAD origin/<branch>` is empty after
each push. The scheduled post-refill audit may add one follow-up commit with
the auditor's round-3 section.

**Still not done:** V16.5 is not deployed; the two paper units are installed
from the V16.4 templates, not re-rendered; the L2 timer bound is implemented in
code but the running boot-verify unit will only use it after deployment.

### V16.6 — round-3 closure, gated regression, endurance and recovery (2026-12-14)

Independent round 3 (after the Free Pi quota refill) returned **ACCEPT with six
follow-ups** (R3-1…R3-6); the full text is
`research/external_tech/evidence/audit/round3/INDEPENDENT_MASTER_AUDIT_round3.md`.
It recomputed every strategy table from the committed trade lists — pooled,
OOS, bootstrap, regime, C2 and gold — and found them exact, with no look-ahead,
no cost error and no quietly exempted losing strategy.

| Follow-up | What was done | Evidence |
|---|---|---|
| R3-1 / R3-6 | self-describing gated-suite log (tested SHA + gates + command, `-rs`), committed to git | `evidence/audit/v16_6_full_suite_gated.log` |
| R3-2 | "both halves" → "in sample and out of sample" | `STRATEGY_PERFORMANCE_FINAL_REPORT.md` §4 |
| R3-3 | V15 test pins `config=config` as well as `db=db` | `tests/test_final_security_v15.py` |
| R3-4 | gold `validation_ok:false` explained in the JSON and report; doubled-cost numbers recorded | `gold_oil_lab_tp6.json`, report §8/§9 |
| R3-5 | gold per-trade rows committed (175 trades) | `gold_oil_trades_tp6.json` |
| no-lookahead skips | committed real-market fixture; the three skips now run | `tests/fixtures/README.md`, 5 passed |
| 16 environment gates | disposable MariaDB schemas on the asserted ports; playwright + tailwind installed | `tools/test_env_mariadb.sh`, `package.json` |

**Independent round 4** audited the closure at `be0b2fc` and returned
**ACCEPT**, with one non-blocking item (its worktree lacked `node_modules`, so
the 3 UI/canonical tests skipped there; the committed log runs them). It
re-ran 154 focused tests, 5 no-lookahead tests, 69 MariaDB-gated tests and the
E1-E5 harness with zero skips and failures.

**Full gated regression** (every gate on, no skips), after the post-round-4
hardening:

```
bash tools/run_gated_suite.sh
tested_sha: 7acb5e048290c0a03e342fbb4edd441fc52af21a
=> 1829 passed, 0 skipped, 0 failed, 31 subtests passed (6:04)
```

The header of the committed log records the tested SHA, every gate and the
command; credentials are redacted. The 16 previously-skipped MariaDB/UI tests
ran and passed; the 3 no-lookahead tests ran on the committed fixture.

**Endurance and recovery** (`tools/v16_6_endurance_recovery.py`, local copies
and disposable schemas only):

| Check | Result |
|---|---|
| E1 real collector, two consecutive runs on a copied staging DB | PASS — 2/2 rc=0, no fabricated runs |
| E2 supervisor restart semantics | PASS — failing child → rc 1 recorded; SIGTERM stop; `restarts` increments; gap recorded |
| E3 DB recovery | PASS — corrupt, locked (rollback-journal) and unreadable files fail closed (lock 10.0 s < 15 s); restore passes |
| E4 funding deferral retry | PASS — deferred book retried inside the configured interval and settled; queue drains |
| E5 repeated paper cycles | PASS — 8 accounts × 3 rounds, 0 errors, p95 182 ms, RSS +0.4 MB |
| E5 soak (separate run) | PASS — 40 accounts × 10 rounds = 400 cycles, 0 errors, p50 66 ms, p95 131 ms, RSS +0.4 MB (`v16_6_soak.json`) |

Staging deployment drill: **PASS=20 FAIL=0**, including start/health on two
releases, rollback and roll-forward, headers, auth refusal, monitoring probes,
bandit and dependency consistency. The only prior failure was `pip-audit`;
four orjson advisories have **no patched release** (OSV: 3.13.0 is the last
affected), orjson is a hard ccxt dependency, so the drill lists them as explicit
documented exceptions with a review trigger, and `requirements.txt` pins the
release with the fewest open advisories (`orjson>=3.13,<4`).

Load probe: 20 accounts × 12 pairs, 0 scan errors, 0 write errors, p95 340 ms
(`evidence/audit/load_test_v16_6.json`).

**Post-round-4 hardening (not yet audited):** the gated harness now resolves an
interpreter that can import the suite; E1 verifies the checkpoint it describes;
gold year rows are computed from the 365-day slice. Round 5 is scheduled for
the 2026-12-15T00:00Z refill. The Free Pi daily allowance is exhausted again
(`remaining_credits_today: 0`), no credits were purchased.

**Not done:** V16.6 is not deployed; the deployed checkout remains `937f4b9`
with orjson 3.11.9 until a deployment upgrades it; live trading remains off.

### V16.7 — auditor integration corrected, round-5 findings closed (2026-12-14)

Free Pi changed its offer: the server catalog (`GET /client-version`) now labels
three models **`free_unlimited`** (limited-time, no credits consumed):
`glm-5.3-flash`, `deepseek-v4.1-flash`, `particle`. The old integration
hard-coded `deepseek/deepseek-v4-flash` — not a catalog id — and minted a new
session id per process, so four audit attempts filled the account's four
concurrent-session slots and the fifth failed with `concurrent_session` even
though the models were free.

| Correction | Detail |
|---|---|
| Catalog-driven selection | `tools/freepi_provider.mjs` fetches `/client-version` and registers **only** `free_unlimited` models, preferred order GLM 5.3 Flash → DeepSeek V4.1 Flash → Particle-1; it throws instead of falling back to a credit or premium model |
| Zero credits is not a block | free-unlimited models keep working on spare capacity; the runner honours `Retry-After` and `hourly_ceiling`/`queue_wait`/`concurrent*`, then tries the next free-unlimited model |
| One stable session | `~/.free-pi/agent/vizhi-audit-session` (0600) shared by provider and runner; no `/session/reset`, no purchases |
| Evidence | every run records the catalog, `model_used` and each attempt in `<round>.meta.json`; the model is now cited in the reports |
| Privacy | the audit meta no longer stores the agent transcript tail (repository content); only the server's message and the log path |

Verified before use (`tools/freepi_audit.py --verify`, 2026-12-14T12:31Z):
all three free-unlimited models answered a 16-token request with the account's
daily credit balance at **zero**. Round 5 then ran on **GLM 5.3 Flash**
(`glm-5.3-flash`, `free_unlimited`) and returned **ACCEPT** with one remaining
condition (F1), plus two non-blocking notes (F2, F3).

Round-5 findings, all closed at `6ff7fd8`:

- **F1** — `test_coverage_age_uses_the_funding_model` seeded rows from a fixed
  date while `db_state` compares against the real clock, so it became red at
  2026-12-14T11:00Z and the committed 1829 log stopped reproducing. The rows are
  now relative to real now; the test passes at any date.
- **F2** — the gated harness resolves and bounds the interpreter probe before
  starting disposable MariaDB, and stops the schemas/forwarders on exit.
- **F3** — the audit runner probes the model for the server's `Retry-After`
  when a pi attempt produces nothing, and the meta stores only the server
  message.

**Gated regression after the fixes** (every gate on), including the two
non-blocking round-6 notes:

```
tested_sha: b01bbfd02f1223a9acc127396bfeef1e16929ce3
=> 1843 passed, 0 skipped, 0 failed, 31 subtests
```

The new `tests/test_freepi_audit_policy.py` (14 tests) pins the model policy:
free-unlimited filtering, preferred order, no paid fallback, retry bounds, the
stable session id and the privacy of the run meta.

**Audit chain closed:** round 5 ACCEPT-with-condition (F1), round 6 ACCEPT
(F1-F3 verified), round 7 REJECT on evidence hygiene only (log/register not yet
committed), round 8 **ACCEPT, no remaining condition** at `df46607`. Rounds 5-8
ran on **GLM 5.3 Flash** (`glm-5.3-flash`, `free_unlimited`) with the daily
credit balance at zero, through the corrected catalog-driven integration.

### V17 — strategy research and qualification (2026-12-14)

Engineering baseline preserved and deployed to staging: `cbf4dee` deployed at
2026-12-14T16:22Z after rehearsal, preflight, backup and automatic-rollback
arming; runtime acceptance green (`research/external_tech/evidence/deployment_v167.json`,
`staging_verify_v167.json`); two open gold positions, 67 funding rows, C2's five
open positions and the collector were preserved; production and live trading
remain off.

Research (separate worktree `research/strategy-v5`, branch of `cbf4dee`):

| Step | Result |
|---|---|
| Staging deployment | VERIFIED — cbf4dee, services active, C2 untouched |
| Baseline regeneration | 30/90/180/365 d regenerated after fixing a funding-coverage defect (V17-M01); 730 d pending/completed where noted |
| Market-intelligence features (11 families) | only C2 funding carry survived BH-FDR; the rest rejected; a look-ahead in the first feature resampler was fixed before results were read (V17-F01) |
| Supply & Demand diagnosis | 70 % stop-out rate vs 38.4 % break-even; no feature rescues it; **REJECTED and retired** |
| Adaptive variants | strict pair trend: no effect (already enforced); BTC structure: +0.829 R vs +0.737, not material; funding tailwind: implementation bug found (wrong pair label) and re-run |
| C2 variants | baseline reproduced the frozen simulator 850/850; **funding tailwind +0.334 R/PF 1.61** (365 d) vs +0.126; short-only refinement +0.415 R; trailing exit rejected |
| Golden Oil | PAXG spot shorts (34) excluded as non-executable; venue funding charged; all instruments positive but n=20–27 → INSUFFICIENT_EVIDENCE |
| Portfolio | Adaptive vs C2 daily R correlation 0.066; low overlap |
| Monthly | tables in `MONTHLY_PERFORMANCE_REPORT.md`; Adaptive concentration disclosed |

Deliverables: `STRATEGY_MASTER_FINAL_REPORT.md`, `STRATEGY_COMPARISON_REPORT.md`,
`STRATEGY_EXPERIMENT_LEDGER.md`, `MONTHLY_PERFORMANCE_REPORT.md`,
`PAPER_TRADING_QUALIFICATION_PLAN.md`, `INDEPENDENT_STRATEGY_AUDIT.md`,
`STRATEGY_AUDIT_REPAIR_HISTORY.md`.

No strategy promoted; no `config.yaml`, risk limit or running service changed.


**V17 audit closure (2026-12-14):** independent Free Pi audit (GLM 5.3 Flash,
`free_unlimited`) ran three rounds — round 1 ACCEPT WITH CONDITIONS (8
conditions, all closed), round 2 ACCEPT (two LOW residual doc items), round 3
ACCEPT with no remaining conditions at `3bdb186`. The register is
`INDEPENDENT_STRATEGY_AUDIT.md` and the repair trail
`STRATEGY_AUDIT_REPAIR_HISTORY.md`. Final staging deployment remains `cbf4dee`
verified, paper-only; the 730-day crypto window is pending and disclosed.

### V18 — forward qualification and new mechanisms (2026-12-15)

Base `c8aad40` (V17). Branch `research/strategy-v6`; paper-engine code in
`edge-research-v4` branch `research/strategy-v4` at `00b36f0`.

**Forward paper books (running).** C2 Funding Tailwind and C2 Short-only
Funding Tailwind started at 2026-12-15T03:47Z as separate systemd services
with isolated directories, after (a) exact trade-for-trade parity with the V17
replay (850/850, 321/321, 290/290), (b) 91 paper tests, (c) independent Free Pi
implementation audit **ACCEPT**, and (d) the auditor's pre-start runtime-safety
checklist (sandbox `--once`, 600 state, lock, no writes outside temp, original
C2 unchanged). Original C2, staging Adaptive and gold books untouched; staging
remains `cbf4dee`.

**Research completed.**

| Study | Result |
|---|---|
| 730-day crypto baselines | completed on 10 pairs, 4 strategies, complete funding (2,190 settlements/pair): S&D −0.179/−0.202/−0.139 R (REJECTED confirmed; 10/12 folds negative); Adaptive +0.094 R, PF 1.12, P(E≤0) 39.8 %, folds −0.533/−0.460/+0.256/+1.047 (all trades included; committed reproducible tool) → **downgraded to INSUFFICIENT_EVIDENCE** |
| Adaptive concentration | June 2026 = 75.8 % of 365 d R (3 gap shorts = 70.5 % of June); live-like portfolio constraints cut June to 57 %; pre-registered monthly profit lock **NOT SUPPORTED** once realised R is booked on exit (no-lock share 57.3 %; +5 R 51.6 % but OOS −2.77 R; +10 R 56.5 %; +15 R 58.5 %). An initial run had a look-ahead defect (credited R at entry); fixed and rerun — no lock enabled |
| C2 negative quarter | family-wide whipsaw (baseline Q3 −0.169, tailwind −0.401, short −0.341); short-only beats baseline in 7/7 regime cuts (bear/bull/range × high/mid/low vol × side) |
| New mechanisms (4 h, 20 pairs, 730 d) | momentum breakout REJECTED (+0.010 R, holdout −0.062); trend retest REJECTED (−0.027 R, holdout +0.091); **volatility expansion +0.197 R/PF 1.36, 20/20 pairs & 4/4 folds positive, holdout +0.048, doubled-cost +0.156 (3× +0.115), Gate 180 d cross-check +0.134/PF 1.24 → candidate (weakening)**; RSI2 mean reversion REJECTED (−0.073 R); funding divergence INSUFFICIENT (n=31, +0.060 R full but holdout −0.546 n=3). Funding timestamp bug fixed, then full-730d funding coverage correction (V18-CORR2) and all rerun |
| V18-CONT-1 | **Volatility Expansion 4H + settled funding tailwind filter** (carry ≥ +5 bp at entry; pre-registered, no sweep): n=328, +0.479 R, PF 2.07, dev +0.496, holdout +0.412 (67), 20/20 pairs, 4/4 folds, doubled cost +0.440, MC P(E≤0)=0.0 %, DD95 19.3 % → **PROMISING_RESEARCH_CANDIDATE** (post-hoc overlay, no forward book) |
| OI–price divergence (Gate 180 d pilot) | pre-registered flow-reversal REJECTED (−0.054 R, PF 0.91); OI-build control +0.160 R but flat recent 90 d (+0.017) → unconfirmed lead, INSUFFICIENT; funding bug fixed |
| Portfolio (365 d MTM, 0.5 %, 5 slots) | Adaptive+C2-short +62.8 % DD 6.6 %; Adaptive+C2-tailwind +60.2 % DD 7.8 %; Vol Expansion (fixed exits) +22.4 % DD 11.7 % alone, correlations 0.11–0.29, adding it lowers return/raises DD; Gold (funding-adjusted executable stream) +18.7 % DD 4.4 % |
| Audits | implementation audit round 1: ACCEPT (GLM 5.3 Flash, free_unlimited); V18 research audit round 1: **ACCEPT WITH CONDITIONS** (GLM 5.3 Flash, one-completion evidence-dossier review after Free Pi hourly-ceiling interruptions of tool-assisted attempts; conditions: pre-start standalone artifact next cycle, line-level funding-fix confirmation, VOL dd_p95 risk flag, 100-trade floor). Orchestrator closure notes append parity/tests/scope/line checks in INDEPENDENT_STRATEGY_AUDIT.md |

Deliverables: `V18_STRATEGY_MASTER_REPORT.md`,
`FORWARD_PAPER_TRADING_STATUS.md`, `STRATEGY_COMPARISON_REPORT.md`,
`STRATEGY_EXPERIMENT_LEDGER.md`, `INDEPENDENT_STRATEGY_AUDIT.md`,
`WORK_PROGRESS.md`, `FINAL_OWNER_HANDOFF.md`.

No strategy promoted, no risk limit or `config.yaml` changed, no paid credits,
no production deployment or real-money trading.

### V18 continuation — policy integration, monitoring baseline correction, research continuation (2026-12-15)

Base `research/strategy-v6` (`aa2af12`), deployed staging `cbf4dee`.

- **Free Pi policy fix integrated:** cherry-picked `14beed6` as `02a1864`.
  Strict three-model `free_unlimited` allowlist, no paid/premium/extra
  free_unlimited fallback, account-level blocks stop with `retry_after` and no
  retry loop, `freepi_credit_check.py`; `17` policy tests pass. Evidence and
  report from the policy audit are at
  `research/external_tech/evidence/freepi_model_audit/` and
  `FREEPI_MODEL_USAGE_AUDIT.md`.
- **V18-CORR2 complete-funding correction:** 10/20 Binance funding caches were
  only 365 d and silently omitted funding on 324 early trades. Fetched full
  730-day public funding (2,196 events/pair, 20/20 pairs), added a fail-closed
  coverage gate to `tools/v18_mechanisms.py`, reran mechanisms, robustness,
  portfolio and overlay; all verdicts unchanged and prior numbers withdrawn.
- **V18-CONT-1 new candidate:** VOL_EXPANSION_4H + settled funding tailwind
  (carry >= 5 bp, pre-registered, fixed threshold) → n=328, +0.479 R, PF 2.07,
  dev +0.496, holdout +0.412 (67), 20/20 pairs, 4/4 folds, doubled cost +0.440,
  MC P(E≤0)=0.0%, DD95 19.3%. **PROMISING_RESEARCH_CANDIDATE** (post-hoc
  overlay, no forward book, no live change).
- **V16.7 monitoring baseline corrected:** new baseline/evidence/window
  `v16-7` for deployed `cbf4dee`; report config/service/timer switched to
  `v16_7_report.json`, monitor and self-check drop-ins added additively;
  historical V16.2/V16.3 files unchanged (30-file byte witness). Details in
  `V16_7_MONITORING_BASELINE_CORRECTION.md`; ops evidence commit `a59599f`.
- **Paper books monitored:** all seven services active; C2 original cycles
  2655/equity 1045.6977/4 open/6 closed; FT 171 cycles and short-only 170
  cycles both 0 open/0 closed at 1000; staging Adaptive 6 closed +4.3891 and
  two gold positions preserved. No risk/config/strategy change.
- **Post-reset credit verification:** after 2026-12-16T00:00Z refill
  (`remaining_credits_today=4000`, `allowance_credits=4000`,
  `remaining_usd_today=0.4`, `spent_usd_today=0`), one tiny request per
  allowlisted model returned HTTP 200 with immediate credit-field delta 0
  (`post_reset_credit_check.json`, request_count 3, 149 prompt/44 completion
  tokens). **Corrected after real workload:** the subsequent independent audit
  made 78 additional requests on `glm-5.3-flash` and `/me/stats` at 00:12Z
  showed `remaining_credits_today` 4000→2228 (−1772),
  `remaining_usd_today` 0.4→0.222773, `spent_usd_today` 0→0.177227697,
  request_count_today 3→81, prompt tokens 149→4,487,785, completion tokens
  44→29,303; purchased `credit_usd`/premium/bonus stayed 0. So
  `free_unlimited` consumes the **free daily allowance** while positive (and
  keeps serving after it reaches zero on spare capacity), but consumes zero
  purchased/premium credits. The earlier "zero credit consumption" wording is
  withdrawn; raw evidence `raw/post_reset_after_execution_audit.json`.
- **V18 independent execution audit — completed ACCEPT:** one attempt on
  `glm-5.3-flash` (`free_unlimited`), rc 0, 583.5 s, 24,633-byte report
  `V18_EXECUTION_AUDIT.md`, no block/no retry; all four areas PASS with 1
  MEDIUM + 4 LOW findings. Medium C-2 (no per-file hashes in witness) mitigated
  with `research/external_tech/evidence/v16_7_historical_witness_sha256.json`
  (30/30 unchanged). Evidence under
  `research/external_tech/evidence/v18/execution_audit_r1/`. No source changes
  from audit; policy tests 17 passed; `core/`/`config.yaml` diff empty.
- **Still pending:** first green V16.7 daily report window completes
  2026-12-16T17:57Z (timer ~18:07Z); no strategy qualified/forward book started.

### V19 — new strategy paper book, unseen validation, Playwright CLI QA (2026-12-16)

Base `4c24416`; branch `research/strategy-v7`; paper branch `research/vol-funding-v1` @ `13fe839`; UI fix branch `fix/v19-playwright-qa` @ `bd5e705` (cherry-picked `bf5aa25`).

- **New strategy paper book:** implemented Volatility Expansion 4H + Funding Tailwind isolated engine (`edge-vol-funding`, docs/tests/parity; no keys/orders/DB); parity **357/357** with V19-CORR1 gate-first stream, 20/20 funding coverage, max errors 5e-9; tests **36** new / **127** total paper suite; independent implementation audit `impl_r2` **ACCEPT conditional** (`deepseek-v4.1-flash`), fixes commit `13fe839` (M1 entry-bar completion, M2 open-funding ledger, M4 reconcile funding_r, docs H1/M3/L4), closure audit `closure_r1` **ACCEPT**; pre-start state dir mode700 + sandbox `--once` + startup verified. Service `vizhi-vol-fund-paper` started **2026-12-16T06:18:41Z** (PID 3747083; cycles 2; equity 1000; health ok; existing seven services PID/InvocationID/timestamps unchanged).
- **Research:** V18-CONT-1 overlay was post-hoc; V19-CORR1 causal gate-first **n=357, +0.4483 R, PF 1.978**, dev +0.462, holdout +0.395, folds 4/4, doubled +0.4096, MC P(E≤0)=0%, DD95 21.0%, 14/24 months positive (58.3%), 19/20 pairs positive (ATOM neg), LONG −0.0899 / SHORT +0.4941. Unseen 2019→2024-12-14 8-pair validation **PASS**: **n=436, +0.1408 R, PF 1.254**, 4/5 years positive, all trend/vol buckets positive, beats unfiltered baseline (+0.0635); caveats 2021 negative, 41% active-month positive. Three fixed IMP trials all **REJECTED out-of-sample**. Portfolio at unchanged 0.5%/max5: adding vol_funding lowers combined return/raises DD (all existing +53.59/DD10.72 → +42.69/DD12.77); no allocation/risk increase. C2 no-trade diagnosis: no bug (2 raw ADA signals; first carry 0.3869 bp vs 0.5 bp threshold → filtered by 0.1131 bp; second accepted 04:00Z in both FT/short books).
- **Playwright CLI QA:** official `@playwright/cli` 0.1.26 (Apache-2.0) verified + Chrome-for-Testing 160.0.8195.19 installed; reusable skill `.agents/skills/playwright-cli-qa/SKILL.md`; isolated disposable QA env `tools/v19_qa_env.py`; final `tools/v19_playwright_qa.py` run **48 page records, 0 problems, 0 overflow, 0 bad HTTP APIs**, 45 screenshots + short trace in `research/external_tech/evidence/v19/playwright_qa/`. Fixed 3 confirmed defects + 4 regression tests (`bf5aa25`/`bd5e705`): paper equity "Since start" return mismatch, admin "Mark email verified" wrong endpoint, billing Request Live duplicate 400-then-retry.
- **Free Pi actual consumption:** 2026-12-16 snapshot remaining **769/4000** credits ($0.076925), spent $0.323075426, request_count 184, `credit_usd=0`, premium/bonus 0; strict allowlist only; one GLM upstream error attempt stopped without retry; audits on `deepseek-v4.1-flash`.
- **Monitoring:** `tools/v19_forward_monitor.py`; final snapshot in `research/external_tech/evidence/v19/forward_status.json`; watcher `/tmp/opencode/v19_watch.jsonl` every 30m. C2 original equity 1042.3407 (5 open/6 closed); FT 1000.1234 (1 open/0 closed); short 1000 (1 open/0 closed); vol 1000 (0 open/0 closed, 2 cycles); staging Adaptive 6 closed +4.3891, two gold positions; all services active.
- **V16.7 monitoring window:** baseline/window established 2026-12-15T17:57Z; first report timer next 2026-12-16 18:09Z; verification pending until after window completion (to be appended).

### V19 — post-watch monitoring, V16.7 report verdict and fix (2026-12-17)

- **Forward snapshot 2026-12-17T10:20Z** (`research/external_tech/evidence/v19/forward_status.json/.md`, refreshed via `tools/v19_forward_monitor.py`): `c2_original` 3140 cycles, equity 1035.7966, realised +29.2955, unrealised +6.4068, 5 open/8 closed, PF 6.759, 13 accepted/69 rejected (69 `max_open`); `c2_funding_tailwind` 656 cycles, 995.2469, 3 open/0 closed, unrealised -4.7789, 3 accepted/8 rejected (all filtered by funding headwind); `c2_short_only` 655 cycles, 994.9703, 3 open/0 closed, unrealised -5.0555, 3 accepted/8 rejected; **`vol_funding_tailwind` 336 cycles (health 337), 997.1695, 2 accepted/2 rejected, 1 open/1 closed** — closed BTC short stopped 2026-12-17T04:00Z after 3 bars −1.031 R (−5.1563; funding +0.0068), open LTC short +2.3278 unrealised, health ok, max DD 0.453%, funding_unresolved 0. Both vol rejections were genuine funding-headwind filters (ETH carry 4.13e-5, DOGE 8.4e-6 < 5e-5). Staging paper: Adaptive 11 closed −0.9903 (3 wins; 11 accepted/31 rejected SAME_SIDE_CAP), two Gold shorts open, heartbeat 10:19Z.
- **Host maintenance restart 2026-12-17T06:49:13–25Z:** `unattended-upgrades` upgraded `libpython3.12t64` (3.12.3-1ubuntu0.18→0.19) and `needrestart` restarted all eight Python services (7 VIZHI + vol-fund). No reboot (`boot_id` `a416e46c…` unchanged); state persisted and cycle counters continued (C2 3097→3138+, vol 294→336); monitor logged one `service_restart` alert and resumed; no trades lost. Occurred after the V16.7 2026-12-15T17:57Z window.
- **V16.7 first completed 24h report `20261215T1757Z-24h` = FAIL** (pushed `835c677` on `ops/release-evidence`). Single failure: `baseline C2 continuity missing`. Window runtime itself was green: 97/97 samples matched, 0 missing/failed/gaps/restarts, identity unchanged, host reboot false, `verify.ok=true critical=[]`, financial fingerprint consistent (only expected growing rows), C2 1045.6977→1070.6499 (+24.9522, maxDD 0.906%, 288 snapshots, 5 open), staging books 0 closed/2+1+1 open. **Root cause:** `baseline.json` captured via `tools/release_baseline.py` CLI which defaulted `c2={}`; the report fail-closed check was correct. FAIL kept as history, not re-labelled.
- **Report-tooling fix `3737743`** (`/home/ubuntu/edge-report-v16-1`, branch `ops/release-evidence`, pushed): `snapshot_c2()` validates cycles/positive equity/positions; `capture(c2_state=...)` raises `BaselineError` and writes no file on unreadable/incomplete state; CLI requires `--c2-state`; `staging_deploy` uses the same validated reader; 10 new regression tests (`TestBaselineC2Capture`) + repaired stale test to read active `v16_7_report.json`. `tests/test_v16_2_missing_evidence.py` **44 passed**. Evidence `research/external_tech/evidence/v19/v16_7_report_status.json`.
- **Recaptured window:** fixed CLI baseline `baseline-20261217.json` at monitor sample **2026-12-17T10:19:28.099497Z** (C2 3139/1035.7966/5 positions, current service/collector identities, deployed commit `cbf4dee` verified); `deploy/v16_7_report.json` baseline repointed in `3737743`; historical failed baseline/reports untouched. Today's 18:09Z timer fails closed (`first observation window has not completed yet`, exit 2, no evidence); **first valid 24h report due 2026-12-18T18:09Z** — pending, not verified.

### V20 — V16.7 PASS windows, C2 drawdown diagnosis, unseen C2 validation, monitor false-alert fix (2026-12-20)

Base `research/strategy-v7` @ `4f03193`; worktree `/home/ubuntu/edge-v19`; deployed staging unchanged `cbf4dee`; monitor fix branch `fix/v20-monitor-heartbeat-zero` @ `217609c` (separate worktree `/home/ubuntu/edge-v20-monitor-fix`, not deployed).

- **V16.7 24h windows verified PASS** on `ops/release-evidence` (`/home/ubuntu/edge-report-v16-1`): `20261217T1019Z-24h` (commit `8591454`) and `20261218T1019Z-24h` (commit `bfbe9e1`; remote verified `bfbe9e15c59407eb9be9d537218b651b7cab4e0a`). Both 97/97 samples, 0 missing/failed/gaps/restarts/duplicates, service identity unchanged, host reboot false, verify ok, integrity ok, fingerprint only expected growing funding rows. C2 in-window: first 1035.7966→1021.2522 (−14.5444, maxDD 2.187%, 4 open at close); second 1021.2522→996.2974 (−24.9548, maxDD 2.505%, 0 open). Historical `20261215T1757Z-24h` remains FAIL history. Third window `20261219T1019Z-24h` due `2026-12-20 18:09:52Z` (timer active) — pending, not verified.
- **C2 drawdown investigation** (`tools/v20_c2_drawdown.py`, read-only; `research/external_tech/evidence/v20/c2_drawdown_investigation.json/.md`): live C2 peak 1070.6499 at `2026-12-16T16:01:51Z` → trough 996.2974 at `2026-12-19T04:03:42Z`, drawdown **$74.3525 / 6.945%** over 2.501 days, not recovered. Since peak 12 closed trades, all SHORT: 8 Stop Loss + 4 Time, realised **−$19.9841 / −3.7882 R**; balance of the move is mark-to-market giveback of unrealised gains at the peak. Trailing 8 entries by entry order since 2026-12-15 all stopped; max consecutive losing closed trades **4** (9 wins/9 losses overall, 50%). Historical 730d baseline max DD −46.45 R, max losing streak 26, 17 runs ≥9; unseen pre-2024 baseline max DD −39.45 R, max losing streak 29, 32 runs ≥9. No engine/filter defect, no gap-through anomaly, no rule/filter/risk change made or proposed.
- **V20 pre-registered unseen C2 validation** (`V20_PREREGISTRATION.md` fixed before unseen read; `tools/v20_c2_unseen.py`; `c2_unseen_validation.json`): adapter reproduced committed 730d baseline 850/850 with 0 mismatches; unseen data pre-2024-12-14, 8 pairs, 0 overlapping bars, funding coverage 1.000. **V20-C2-E1 PASS** (frozen C2 baseline: n=1833, win 36.7%, +0.0724 R, PF 1.118, maxDD −39.59 R, 5/6 year buckets positive). **V20-C2-E2 PASS** (funding tailwind ≥0.5 bp: n=657, +0.1137 R, PF 1.192, maxDD −22.91 R, 4/5 year buckets positive, beats unseen baseline). **V20-C2-E3 PASS** (short-only funding tailwind: n=589, +0.0736 R, PF 1.122, maxDD −32.89 R, 4/5 year buckets positive, beats unseen baseline). **V20-C2-E4 FAIL** (BTC-range exploratory: n=567, +0.0651 R, PF 1.106, fails `beats_unseen_baseline_expectancy` vs 0.0724). No rule/strategy/risk change; no new strategy promoted; E4 rejected.
- **Monitor one-sample false alert root cause + fix:** `ALERTS.log` at `2026-12-19T16:49:26Z` `critical=['customer_heartbeat']` with `age_s=0.0`; next sample ok, no restarts. Root cause `staging_verify.py` `(d['age_s'] or 1e9) <= 180` treated valid 0.0 as missing. Fixed in separate worktree `/home/ubuntu/edge-v20-monitor-fix` branch `fix/v20-monitor-heartbeat-zero` @ `217609c` (pushed; **not deployed**): `age_within()` helper for top-level and customer heartbeat; regression tests `tests/test_v20_monitor_heartbeat_zero.py` + `test_v16_3_settlement_sync.py` + `test_v16_2_missing_evidence.py` → **57 passed**.
- **VOL single degraded cycle:** `vizhi-vol-fund-paper` logged `degraded` at `2026-12-19T20:00:10Z` with `ATOM/USDT:USDT: invalid OHLCV`; next cycle `20:05:11Z` ok, same PID/no restart, state persisted, cycles advanced 1248→1250, 0 open/3 closed, `funding_unresolved=0`, `state.errors` retains the single message. Transient upstream malformed OHLCV; no code/service change.
- **Forward snapshot 2026-12-20T14:34Z** (`research/external_tech/evidence/v19/forward_status.json/.md`): all 8 services active; monitor heartbeat 14:34:27Z ok, 468 samples, 0 critical/missed, no restart. `c2_original` 4053 cycles/996.2974/18 closed/PF 0.922; `c2_ft` 1569/959.2511/8 closed; `c2_short` 1568/959.2575/8 closed; `vol_funding` 1250/984.5757/3 closed; all health ok, 0 open, no unresolved funding. Staging Adaptive 11 closed −0.9903; Gold user2/3 one XAU short each, cumulative equity 100.0110 (funding +0.0110), unrealised null (no mark feed).
- **Tests:** `tests/test_v20_research.py` + V19 QA/policy targeted suite **25 passed**. New V20 tests: 4. No Free Pi calls/credits used in V20; `core/`, frozen strategies, risk limits, `config.yaml`, deployed engine, paper state unchanged.
- **Consolidated report:** `V20_CONSOLIDATED_REPORT.md`. **Pending:** third V16.7 window report `20261219T1019Z-24h` due 2026-12-20 18:09:52Z; monitor fix not deployed; no strategy qualified (100-trade floor unmet for every crypto book).

### V21 — pre-registered breadth regime and portfolio exposure trials (2026-12-20)

Base `research/strategy-v7` @ `ad982f4`; pre-registration `7eb85f4`; worktree `/home/ubuntu/edge-v19`; deployed staging unchanged `cbf4dee`; monitor fix branch `fix/v20-monitor-heartbeat-zero` @ `217609c89213b613a447c8b2ef3288ca46e57294` (not deployed).

- **Pre-registration locked before replay:** `research/external_tech/evidence/v21/V21_PREREGISTRATION.md` + `unseen_extra_manifest.json` + `tools/v21_fetch_unseen.py` committed `7eb85f4`. Four fixed trials only: T1 C2-BREADTH, T2 VOL-FUND-BREADTH, T3 PORTFOLIO-CORR (`correlation_limit=0.8`, window 30), T4 PORTFOLIO-SAMESIDE (`same_side=1`); staged dev → holdout → unseen; no tuning, no gate relaxation.
- **Data/parity:** 20-pair 730d and 20-pair pre-2024 unseen (8 core + 12 newly fetched pairs: AVAX/LINK/DOT/BCH/TRX/NEAR/APT/ARB/OP/SUI/INJ/ATOM) both audited 20/20 funding `grid_missing=0`, `tail_missing=0`, coverage 1.0, overlap bars 0. Adapter parity before candidate results (0 mismatches each): C2 730d baseline 850/850; C2 frame builder 8/8; VOL 730d 357/357; unseen C2 baseline 1833/1833; unseen C2 FT 657/657; unseen VOL core 436/436.
- **V21-T1 C2-BREADTH = REJECTED_AT_DEV:** dev cand n=1141, win 33.2 %, +0.0086 R, PF 1.013, tot +9.80 R, maxDD −88.64 R, streak 41, 8/18 positive months, doubled/tripled fee exp −0.0197/−0.0481; baseline n=1381, win 34.1 %, +0.0225 R, PF 1.034, tot +31.10 R, maxDD −112.49 R, streak 31, 10/18 positive months. Gate: n PASS, maxDD PASS; expectancy FAIL, PF FAIL. Holdout/unseen not evaluated.
- **V21-T2 VOL-FUND-BREADTH = REJECTED_AT_DEV:** dev cand n=218, win 49.1 %, +0.4023 R, PF 1.846, tot +87.71 R, maxDD −16.83 R, streak 10, 10/18 positive months, doubled/tripled fee exp +0.3654/+0.3285; baseline n=284, win 51.8 %, +0.4620 R, PF 2.021, tot +131.21 R, maxDD −15.75 R, streak 7, 11/18 positive months. Gate: n PASS; expectancy/PF/maxDD FAIL. Holdout/unseen not evaluated.
- **V21-T3 PORTFOLIO-CORR = REJECTED_AT_DEV:** combined c2_ft+vol_funding dev baseline 433 closed, +38.077 %, DD 17.374 %, return/DD 2.1916; candidate 322 closed, +21.337 %, DD 16.830 %, return/DD 1.2678, exp +0.1282 R PF 1.217, 10/18 active months positive, worst/best −4.22 %/+9.02 %. Gate: validation_ok PASS, DD reduction 0.544 pp PASS; return retention FAIL (needs ≥34.27 %), return/DD FAIL. Rejections `correlated=432`, `same_side=116`, `same_pair=26`. Holdout/unseen not evaluated.
- **V21-T4 PORTFOLIO-SAMESIDE = REJECTED_AT_DEV:** candidate 202 closed, +12.956 %, DD 12.534 %, return/DD 1.0337, exp +0.1261 R PF 1.214, 10/18 active months positive, worst/best −3.75 %/+6.03 %. Gate: validation_ok PASS, DD reduction 4.840 pp PASS; return retention FAIL, return/DD FAIL. Rejections `same_side=695`. Holdout/unseen not evaluated.
- **Reference comparison/correlations** (`tools/v21_reference.py`, `reference_comparison.json`): existing books full/365d stats, monthly/cost-stress, V19 portfolio cases and 365d daily-R correlations committed. Selected: c2_ft vs c2_short 0.963; c2_ft vs vol_funding 0.215; vol_funding vs adaptive 0.257; vol_funding vs gold 0.179; adaptive vs gold 0.175; c2_ft vs gold 0.013. Adding vol_funding at matched risk lowered return and raised drawdown in V19 cases; no allocation/risk change.
- **V16.7 third window:** `20261219T1019Z-24h` reported **FAIL** (`ec1983b` pushed on `ops/release-evidence`) solely from the known one-sample `customer_heartbeat` alert (`2026-12-19T16:49:26Z`, `age_s=0.0`); historical FAIL kept. `20261217T1019Z-24h` and `20261218T1019Z-24h` remain PASS.
- **Monitor fix verification:** `/home/ubuntu/edge-v20-monitor-fix` targeted suite re-run 2026-12-20 → **57 passed, 2 warnings**; staging deployment proposal `V20_MONITOR_FIX_STAGING_PROPOSAL.md` prepared for owner approval (**not deployed**).
- **Forward snapshot 2026-12-20T19:43Z** (`research/external_tech/evidence/v19/forward_status.json/.md`): all 8 services + report timer active; monitor heartbeat 19:34:27Z ok, 488 samples, 0 critical/missed, no restart; `c2_original` 4115 cycles/996.2974/18 closed/PF 0.922/50 % wins; `c2_funding_tailwind` 1631/959.2511/8 closed/PF 0.0; `c2_short_only` 1630/959.2575/8 closed/PF 0.0; `vol_funding_tailwind` 1312/984.5757/3 closed/PF 0.0; all health ok, 0 open, funding_unresolved 0. Staging Adaptive 11 closed −0.9903; Gold user2/3 one XAU short each; heartbeat 19:43:08Z; unrealised null (no mark feed).
- **Tests:** `tests/test_v21_breadth.py` (7 new tests: causal breadth join, gate thresholds/fail-closed, settlement completeness, grid audit, entry gates/verdicts, portfolio gate thresholds, causal correlation/insufficient overlap) + `tests/test_v20_research.py` → **11 passed**. Monitor-fix targeted **57 passed**.
- **Consolidated report:** `V21_CONSOLIDATED_REPORT.md`. **Pending:** owner decision on monitor-fix staging deployment; no strategy qualified (100-trade floor unmet for every crypto book); no production/live/real-money/config/risk/strategy/paper-state change; no paid credits.

### V22 — V1–V21 root-cause investigation, evidence audit and master plan (2026-12-21)

Base `a82c162`; branch `research/v22-root-cause`; worktree `/home/ubuntu/edge-v22`; deployed staging unchanged `cbf4dee`; monitor fix branch `fix/v20-monitor-heartbeat-zero` @ `217609c` (not deployed). Investigation only — **no new strategy, experiment, architecture, config, risk, paper-state or service change**.

- **Audit register:** `tools/v22_audit_register.py` parsed 103 experiment/trial rows into 13 deduplicated families and hashed 309 committed source files (`research/external_tech/evidence/v22/AUDIT_REGISTER_V22.md/.json`); all binding rejections preserved.
- **External research:** `research/external_tech/evidence/v22/EXTERNAL_RESEARCH_V22.md` (R1–R25) covering backtest overfitting/DSR/PBO/multiple testing, crypto momentum/carry/regimes, microstructure/execution/data quality, Binance/Gate fee/funding formulas, stops/risk/OSS engines; URLs, methods, data, findings and limitations recorded.
- **Fresh data:** `tools/v22_download_market_data.py` downloaded Binance USD-M 1m/4h/settled funding and Gate 1m/4h/funding for 19 forward-traded pairs; manifests/hashes and trade inventory committed under `.../v22/data/`. Binance complete (146,408 1m + 9,739 4h bars, 0 missing/duplicates/OHLC violations); Gate partial (12 pairs 1m/17 pairs 4h, 4,167 1m + 8 4h zero-volume, 10 manifest errors documented, no silent fallback). Funding reconciliation 37 trades max abs diff 4.7e-05 USD, 0 >1e-4 (`DATA_QUALITY_AUDIT_V22.md`).
- **1m replay:** 48 closed forward trades replayed, 0 errors; mainnet C2/VOL 28/28 stop losses touched stop first, 0 gap-through, 0 ambiguous 1m bars; 9 time exits never touched stop/target; median entry delay 128.5 s, median entry vs 1m open 0.006 R, median MFE 0.6797 R / MAE −1.1966 R (`FORWARD_TRADE_REPLAY_V22.md`).
- **Exact parity:** c2_original 18/18, c2_ft 8/8, c2_short 8/8, vol_funding 3/3 indicator/signal/ATR/funding/exit match vs frozen functions; filtered funding-headwind events 11/11 recompute and reject (`FORWARD_PARITY_V22.md`). No engine/parity defect.
- **Staging testnet finding (CD-01):** `/home/ubuntu/edge-staging/config.yaml` `use_testnet: true` without `demo_api_url` → CCXT sandbox/testnet market data. All 11 closed staging adaptive trades match testnet 1m replay 11/11, mainnet 10/11; AVAX #2 flips TP (+2.55 R testnet) → SL (−1 R mainnet). Staging net −$0.9903, fees $0.5046; staging is operations/smoke-test evidence only (`STAGING_TESTNET_AUDIT_V22.md`).
- **Root-cause matrix:** 23 rows (`ROOT_CAUSE_EVIDENCE_MATRIX_V22.md/.json`): 3 confirmed defects (CD-01 staging testnet, CD-02 monitor false-alert fix not deployed, CD-03 staging no mark feed), 5 confirmed clean, 4 statistical uncertainty, 3 market behaviour, 8 unverified hypotheses. Bottom line: forward losses are explained by a broad crypto rally against all-short signals plus small-sample variation on a modest, regime-dependent, multiple-tested edge; no book qualified (37 closed mainnet trades vs 100 floor).
- **Forward snapshot refreshed read-only 2026-12-21 05:49Z** (`research/external_tech/evidence/v19/forward_status.json/.md`): all 8 services + report timer active; all four JSON books health ok, 0 open, funding_unresolved 0; c2_original 4236 cycles/996.2974/18 closed (9 SL/9 Time, all SHORT, sumR −0.5185); c2_ft 1752/959.2511/8 (8 SL, sumR −8.2069); c2_short 1751/959.2575/8 (8 SL, sumR −8.2068); vol_funding 1433/984.5757/3 (3 SL, sumR −3.0921); staging Adaptive 11 closed −0.9903, Gold users 2/3 XAU open, heartbeat fresh, unrealised null.
- **Deliverables:** `V22_ROOT_CAUSE_INVESTIGATION_REPORT.md`, `V22_MASTER_IMPROVEMENT_PLAN.md` (proposed, no implementation; owner gates D-V22-01..07), `ROOT_CAUSE_EVIDENCE_MATRIX_V22.md`, plus tools `tools/v22_*.py`. **Pending:** owner decisions on plan adoption, monitor-fix deployment, staging testnet policy and staging mark handling; no production/live/real-money/config/risk/strategy/paper-state change; no paid credits.



### V22 — P0/P1 governance, evidence integrity and infrastructure implementation (2026-12-21)

Branch `research/v22-p0-p1` (worktree `/home/ubuntu/edge-v22`), base `a9acef2`. Owner decisions D-V22-01..04 executed; no strategy, risk, `config.yaml`, paper-state, production or live change.

- **P0-4 monitor fix deployed:** `/home/ubuntu/edge` detached at `217609c89213b613a447c8b2ef3288ca46e57294`; only `vizhi-stability-monitor` restarted (PID 1861416→1944684, NRestarts 0, started 06:10:53Z); all trading service PIDs unchanged. `staging_verify.py --since 2026-12-21T06:00:00Z` → `ok:true`, critical `[]`, heartbeat ok; expected one-sample `monitor_restart` at 06:10:58Z (gap 386.4 s, missed_samples 0, service_restarts `[]`); recovery verified in `research/external_tech/evidence/v22/P0_4_MONITOR_FIX_DEPLOYMENT.md`. Historical V16.7 FAILs preserved.
- **P0-3/P0-5 evidence integrity:** staging reports now carry `evidence_class: staging_ops_testnet_only`, `strategy_evidence:false`, policy text; `core/funding_summary.py` emits per-position `mark_price/mark_source/mark_status/unavailable_reason` and top-level `unavailable_reasons/mark_status`; `daily_paper_report.py`/`paper_report_collector.py` keep explicit unavailable valuations out of `complete` and show open-position marks or explicit reasons; never fabricated/zero. Tests: `tests/test_v22_p0_evidence_integrity.py`.
- **P0-7 all-books staging audit:** `tools/v22_staging_books_audit.py` → `staging_all_books_audit.json/.md`: 5 books, 11 closed (11 classified testnet/mainnet), 2 open XAU shorts; `supply_demand` 0 trades/signals/funding, `gold_oil` 2 open no stored mark; all staging books labelled ops/testnet-only.
- **P0-2/P0-6 trial governance:** freeze documented; canonical `docs/recovery/STRATEGY_TRIAL_LEDGER.md`; new `docs/recovery/EXPERIMENT_PREREGISTRATION_TEMPLATE.md`; `tools/v22_trial_register_check.py` verifies template sections, canonical/freeze declarations, 103 entries/13 families, 24 binding rejection IDs present (`ok:true`).
- **P0-8 forward refresh:** `tools/v22_forward_refresh.py` (read-only snapshot + v19 monitor + optional replay/parity/funding/staging audits + `--download` fresh public data); `forward_refresh_status.json/.md` shows 37/37 closed trades parity+replay covered, all health ok, 0 open, funding_unresolved 0. Observability/drift: `tools/v22_observability_check.py` → `observability_check.json/.md` `ok:true`, 0 critical/warnings, staging label and mark status explicit, all services active.
- **P1 infrastructure:** `tools/data_quality_gate.py` (OHLCV/NaN/duplicates/alignment/missing/OHLC/zero-volume flags, manifest SHA-256, funding jitter-aware validation, cross-venue deviations, funding reconciliation) → `data_quality_gate.json/.md` PASS: 19 pairs, 104 files, 223,263 rows, 0 missing/duplicate/misaligned/OHLC/hash errors, 3,979 funding events, 25 warnings (zero-volume/Gate partial, no fallback); `tools/statistical_validation.py` (summary fields, 1×/2×/3× cost stress, PSR/DSR, BH-FDR, CSCV PBO); ported internal `portfolio_bootstrap.py`, `portfolio_mtm.py`, `edge_monitor.py`, `regime_mc.py` (existing `mc_robustness.py`); `tests/test_v22_p1_infrastructure.py`.
- **Descriptive market conditions / external research:** `tools/v22_market_condition_study.py` → `market_condition_study.json/.md` (n=37 descriptive only; corrected 2026-12-21 T0/P23 for causal bar alignment and hold window; P23 causal ATR buckets supersede; original preserved under evidence/p23; no rule/experiment); `EXTERNAL_RESEARCH_V22.md` extended R26–R32 (2025–2026 DSR/overfitting, dynamic Binance funding intervals, crypto momentum regime/tail papers).
- **Verification:** full `/home/ubuntu/edge/.venv/bin/python -m pytest -q` with local gitignored runtime caches: **1859 passed, 16 skipped, 193 warnings, 31 subtests passed in 298.06s**; new V22 tests 14 passed; targeted related suite 102 passed; `v22_forward_refresh.py --replay` 5 commands rc=0 (37/37 parity+replay); `v22_observability_check.py` ok; `v22_p0_p1_audit.py` separate read-only audit **46/46 PASS** (`INDEPENDENT_AUDIT_V22_P0P1.md`).
- **Safety:** no production/live/real-money orders; no strategy/risk/config/paper-state change; no paid model/credit.

### P2-3 — Regime, short-bias and trade-quality investigation (2026-12-21)

Branch `research/p2-3-regime-investigation` (worktree `/home/ubuntu/edge-v22`, base `266ffd9`). Owner approved P2-3 investigation only after accepting V22 P0/P1 evidence; **no strategy/risk/config/paper-state/service/production/live change; corrections NOT implemented**.

- **Pre-registration:** `research/external_tech/evidence/p23/P23_PREREGISTRATION.md` committed at `2665185` before analysis; addenda 01–05 (`f583490`, `851159e`, `8f4489e`, `ccf0c9c`, `797f20d`) fixed per-pair boundary gap, dynamic funding intervals, primary test family, parity interpretation and current TP6 Gold/Oil stream. Template/governance preserved; no binding rejection reopened.
- **Verified data panel (max history):** `tools/p23_build_panel.py` → `data_manifest.json` PASS: 20 Binance USD-M pairs, 1,063,442 1h bars from 2019-09-08 through 2026-12-14 (per-pair listing start), 133,082 funding events, 20/20 boundary fetches validated keyless, 0 missing/duplicate/misaligned/OHLC/NaN/non-positive errors, 4 zero-volume flagged, funding 20/20 complete (SOL 2h/4h/8h dynamic intervals counted). Raw cache `/tmp/ve-p23` not committed.
- **Parity/causality:** exact C2 baseline 850/850, funding_tailwind 321/321, funding_short_only 290/290, shipped simulator 850/850, VOL 357/357 (0 diffs >1e-8); unified full-history C2 differences documented (addendum 04). Causal closed-bar context verified across all per-trade streams; V22 `market_condition_study` lookahead/hold-window defect found and fixed (P23-CD1; original preserved under P23, script/evidence regenerated).
- **Streams:** C2 baseline 5,902 / funding 2,392 / funding-short 2,012; VOL funding 1,324 / unfiltered 3,352; Adaptive committed 318; Gold/Oil actual 81 + estimated-funding 13 + PAXG 47; legacy S&D 329/143/144; forward mainnet 37; staging ops-only excluded (11 testnet Adaptive + 2 open XAU shorts). Per-trade MFE/MAE/giveback/capture/entry/exit/context CSVs under `evidence/p23/trades/`.
- **Findings:** short bias mechanical (C2 raw 57.8% SHORT; funding gate 88.1% SHORT; VOL gate 92.8% SHORT; Adaptive committed balanced 161/157; forward 37/37 SHORT in 2026 bear context; exact parity clean). 5/16 primary causal regime permutation tests BH-significant at q=0.10 (C2 funding btc_trend/btc_reversal; VOL btc_trend/btc_vol; Adaptive btc_vol); 8/32 exploratory secondary contrasts; C2 baseline/Adaptive overall CIs include 0, C2/VOL thin at 3× costs. Giveback widespread (33.3%/15.7% C2 baseline reach ≥0.5R/≥1R then close ≤0; forward 43.2%/13.5%; 28/37 forward stops, 0 TP, 0 gap-through). Forward 37: −0.541R, PF 0.303, maxDD 27.73R, CI −1.027..0.030; causal low-vol 27 −1.027R vs high 8 +0.729R.
- **Research/report:** `EXTERNAL_RESEARCH_P23.md` R33–R71 (academic/institutional/industry/practitioner + actual OSS source/licence/commit inspection: freqtrade, skfolio, hmmlearn, statsmodels, arch, quantstats/empyrical/pyfolio, vectorbt, backtesting.py, qlib, nautilus_trader); `COMPARISON_MATRIX_P23.md`; `CONFIRMED_WEAKNESSES_VS_UNCERTAINTY.md`; `P23_CORRECTION_PLAN.md` (T0–T7 recommendations only, NOT IMPLEMENTED); `P23_FINAL_REPORT.md`.
- **Tests/verification:** `tests/test_p23_investigation.py` **8 passed** (manifest, causality, metrics, parity, stream invariants/staging exclusion, fixed statistics families, publication docs); targeted combined P23+V22 **22 passed**; full `/home/ubuntu/edge/.venv/bin/python -m pytest -q`: **1867 passed, 16 skipped, 193 warnings, 31 subtests passed in 372.28s**, exit 0.
- **Safety:** paper monitoring continues; P2-1/P2-2/P2-4..P2-7 deferred; stop at owner approval before strategy changes; no production/live/real-money order; no paid credits.

### V23 — T0 evidence corrections and continuous autonomous mode (2026-12-21)

Branch `research/v23-autonomous` (base `research/p2-3-regime-investigation` @ `769ec42`); owner accepted P2-3 evidence, approved T0 corrections and autonomous T1–T4 investigation; **no live strategy/risk/config/paper-state/service change**.

- **T0/V22 correction:** `tools/v22_market_condition_study.py` fixed to use closed 4h bars (`ts+4h<=entry_ms`) and hold bars (`entry_ms<=ts<exit_ms`); V22 `market_condition_study.json/.md` regenerated (BTC rose 29/37 holds; pair rose 27/10; high-vol 22/0% win vs low-vol 15/60%); original non-causal artifact preserved under `evidence/p23/`; V22 report/P2-3 row/defect ledger (`P23-CD1` FIXED)/P23 docs updated; regression tests `tests/test_v22_market_condition_causal.py`; V22 audit rerun 46/46 PASS.
- **FreePI native CLI verified (no API):** `/usr/bin/free-pi-cli` v0.6.41; signed in; native `/model` shows Free Unlimited: DeepSeek V4.1 Flash 1214 (primary), GLM 5.3 Flash (reviewer), Particle-1 (not used); native `/usage` 4,000/4,000 free credits, 0 credit remaining, 1,000 bonus remaining; controlled native CLI probes returned `PI_NATIVE_OK` for both allowed models with zero change in credit/bonus/free-credit balances; evidence `research/external_tech/evidence/autonomous/freepi_native_verification.json/.md`. No FreePI API/key/custom endpoint/OpenCode API used.
- **Native runner:** `tools/freepi_native.py` (tmux native CLI + bubblewrap hidden-home/tmp sandbox, isolated runtime HOME with native auth + CLI credential guard, public venv/frozen code read-only, credit guard, Free Unlimited label check, provider-limit pause) and `tools/vizhi_autonomous_runner.py` (persistent state `/home/ubuntu/vizhi-autonomous/state.json`, pre-registration→review→commit→fresh data→implementation→independent review→auto-reject/owner-gate, paper monitoring, checkpoints/GitHub pushes, alerts, recovery, monitoring mode). Fresh data spec `research/external_tech/evidence/v24/FRESH_DATA_SPEC.json` (4 disjoint 8-pair unused Binance USD-M groups; cutoff 2026-12-15; 7 bps/side + settled funding; fail-closed). Tests `tests/test_v23_autonomous.py` **6 passed**.
- **Mode documented:** `docs/recovery/AUTONOMOUS_RESEARCH_MODE.md`; runner service `vizhi-autonomous-research.service` (user systemd, Restart=always); paper services kept active; next checkpoint/report in progress files.

### V24-T1 pre-registration & fresh unseen data (2026-12-21 16:00 UTC)

- **Queue active:** T1 first autonomous task; T2–T4 queued. Primary DeepSeek V4.1 Flash 1214, reviewer GLM 5.3 Flash; only Free Unlimited native CLI models; credit/bonus unchanged across checks (4,000/4,000 free credits, 0 credit, 1,000 bonus).
- **T1 pre-registration committed before data:** `V24-T1 C2/VOL causal regime/side guard` pre-registered at `871954f` on `research/v24-t1`; exact commit+sha256 recorded in `PREREGISTRATION_COMMIT.json` (`e27070b`) before any fetch. GLM 5.3 Flash independent review: `VERDICT: PASS`, no required changes (cycle 2 after revision; cycle 1 `PASS` with 5 required items all resolved: BTC 4h context-only scope, owner authorization/commit mechanism, E4 distinction, deterministic seeds, mandatory MTM). Pre-reg sha256 `138cc1c8f0d050c5f72ade6dc342ef185abec4e8827ccc07b5d6ee699257d4f7`.
- **Runner defects found and fixed with regression tests:** (1) `copy_back_changes` call missing `allowed_prefixes` for review; (2) `_parse_verdict` missed markdown `## VERDICT: PASS` causing erroneous T1 auto-reject; auto-reject withdrawn/corrected at `34948ff`/`AUTO_REJECT_CORRECTION.md`, ledger/state corrected, parser fixed; (3) no retry after results seen (honest REJECT/INSUFFICIENT auto-rejects, no tuning); (4) Binance `fundingRate?startTime=0` ignored by venue (returned only 481 latest rows) fixed to paginate from listing timestamp, verified NEO 7,479 funding rows 2020-02-17..2026-12-15 with 0 missing 8h grid.
- **Fresh unseen T1 data valid:** manifest `DATA_MANIFEST_T1.json` sha256 `ac2c25a5d787c34c059f021d51a940f6697f46bf95bd3b433597dd42b0a6babd` on `research/v24-t1` (`7ef100f`); 8/8 pairs (NEO, DASH, ZRX, BAT, ONT, QTUM, KAVA, SUSHI), 467,313 1h bars, 116,830 4h bars, 63,076 funding rows; context-only BTC/USDT:USDT 4h 15,926 bars; zero gaps/duplicates/misaligned/nonfinite; cutoff 2026-12-15 00:00Z; 7 bps/side + settled funding. Raw cache `/home/ubuntu/vizhi-autonomous/public-data/T1` not committed.
- **Next:** T1 implementation on fresh data only (`/tmp/data/fresh` ro) → GLM independent reproduction/review → auto-reject or owner-pending candidate; T2–T4 follow. No strategy/config/risk/paper-state/service change; paper services active and monitored read-only.

### V24-T1 fixed experiment result — honest REJECT (2026-12-21 16:27 UTC)

- **T1 run:** implementation commit `17528e8` on `research/v24-t1`; result `research/external_tech/evidence/v24/T1/result.json` + `T1_RESULT.md` + `REPRODUCE.md`; tests `tests/test_v24_t1.py` 10 passed; pre-registration sha `138cc1c8…`, fresh manifest sha `ac2c25a5…`. Fixed run elapsed ~183s; 8/8 data quality, causality IC 0.018/0.023, truncation parity true, baseline trade-for-trade parity true (24/24 pair/stream checks).
- **Outcome:** **REJECT** (auto-rejected honestly, no retry/tuning; decision commit `3ba761e`, evidence `17528e8`, ledger recorded).
  - C2 arm: n 1195 vs baseline 1391; cand exp −0.0062R/PF 0.990/maxDD 102.98R vs base −0.0050R/PF 0.992/95.12R; fails net expectancy, PF, drawdown, year buckets (4/7=57%), halves (half2 −0.028R), cost stress, MTM, multiplicity.
  - VOL arm: n 742 vs baseline 900; cand exp +0.0838R/PF 1.155/maxDD 32.59R vs base +0.0406R/PF 1.073/maxDD 47.98R; 2x/3x positive & beats baseline; passes return/risk/stability/halves/cost/MTM/bootstrap gates, but **fails pre-registered multiple_testing** (BH2 adj p 0.3188, DSR 0.0151) → cannot be called a candidate, no rescue/re-tune.
- **Next:** T2 (C2/VOL funding-gate selection rework) pre-registration started in autonomous runner; T3/T4 queued. Paper services still active/monitored; no strategy/config/risk/paper-state/service change. Credit guard unchanged.

### V24-T2 pre-registration & credit-guard correction (2026-12-21 17:22 UTC)

- **T2 mechanism:** pair-centred funding gate COFG — admit gate-first only if current settled rate minus pair's trailing 90-settlement median pays the signal side (SHORT dev>0 / LONG dev<0; fail-closed <90 warmup); frozen C2/VOL signals/stops/targets/hold caps unchanged; one fixed confirmatory trial, no sweep; fresh T2 pairs (AXS, CHZ, ENJ, 1INCH, ANKR, ICP, APE, WOO).
- **Independent review:** first GLM review REJECTed with two real required gate fixes (drawdown sign direction; strict PF > baseline); primary revised; third review run (after two runner tooling interruptions) returned **VERDICT: PASS no required changes**. Pre-registration committed at `073b178` on `research/v24-t2`; commit+sha256 recorded at `2a5d3aa` / `PREREGISTRATION_COMMIT.json` (sha `7e731420…68b65`) **before** any T2 data fetch.
- **Tooling corrections:** (a) runner cache-file false auto-reject during T2 review (reviewer Python imports created `__pycache__/*.pyc`; change detector now ignores bytecode caches; auto-reject withdrawn/documented at `0c9fd62`/`AUTO_REJECT_CORRECTION.md`, ledger corrected; T2 later resumed/reviewed/committed). (b) false `paused_credit_violation` during T2 review due incomplete usage-screen capture; native `/usage` rechecked twice per allowed model: free 4,000/4,000, credit 0, bonus 1,000, deltas all 0 (`evidence/autonomous/CREDIT_RECHECK_20261221.json`); usage capture now requires all four fields parsed; no credit/bonus consumed; AI research resumed. (c) native CLI runaway-loop pause/update modal handling added.
- **Next:** T2 fresh data fetch → implementation → independent review → auto-reject/owner gate; T3/T4 queued. No strategy/config/risk/paper-state/service change; paper books monitored read-only; credits unchanged.

### V24-T2 fixed experiment result — honest REJECT (2026-12-21 17:52 UTC)

- **T2 run:** pre-registration `073b178` (sha `7e731420…68b65`), fresh manifest `09f91087…a0c4c4e` (8/8 T2 pairs, 382,838 1h bars, 50,939 funding rows, BTC context ok). Implementation/evidence commit `fb8e297` on `research/v24-t2`; tests 12 passed; data_quality/parity/truncation/causality pass (16/16 parity, 32/32 truncation, 6/6 causality). **Verdict: REJECT** (auto-rejected honestly, no retry/tuning).
- **Mechanism prediction confirmed:** pair-centred funding gate (COFG) reduced accepted SHORT share in both arms and pooled 88.98%→68.18% (−20.80 pp; C2 87.61→65.06%, VOL 91.18→75.38%). But profitability/robustness gates failed: C2 cand exp 0.0765R/PF 1.1249 vs base 0.1324/1.2251; VOL cand 0.1682/PF 1.3104 vs base 0.1657/1.3144; pooled cand 0.1042/PF 1.1763/maxDD −35.30R vs base 0.1451/1.2570/maxDD −52.84R; year 4/7 positive (57.1%), halves fail, regime range −0.089R vs base, LONG −0.0569R n=351, pooled CI low −0.0049, BH adj p 0.7807, DSR 0.3857, PBO 0.7429.
- **Tools fixed:** runner `validate_result` now accepts structured gate records (`passed`) and `command` alias; T2 decision summary corrected in `DECISION_CORRECTION.md`/ledger (verdict unchanged; machine list of all gates was schema-parse artifact); implementation commit stored on reject. Paper monitoring/credits unchanged; no strategy/config/risk/paper-state/service change.

### V24-T3 pre-registration & fresh data (2026-12-21 18:30 UTC)

- **T3 mechanism:** single fixed exit amendment for frozen C2 `trend_pullback` — resting limit scale-out of 50% at +1.0R, remaining 50% keeps frozen 1.5-ATR stop (never moved), 3R target, 30-bar cap; no trail/breakeven/grid; identical entries/costs/funding; paired-difference inference. Fresh T3 pairs: 1000SHIB, MASK, FLOW, GMT, ROSE, API3, AR, PEOPLE.
- **Review:** GLM initial review REJECT with two required fixes (single exact DSR gate >0.50 consistent with harness convention; broken §5→§4.4 cross-ref); primary revised; second review PASS no required changes. Pre-registered `84cb921` on `research/v24-t3` (commit record `PREREGISTRATION_COMMIT.json` before fetch); fresh manifest `884aa03b…fcaf` validated 8/8 pairs + BTC context on 2026-12-21T18:29Z. Implementation running; T4 queued. No strategy/config/risk/paper-state/service change.

## CREDIT GUARD PAUSE — 2026-12-21 19:05 UTC (AI research paused; paper monitoring continues)

- **Trigger:** during T3 implementation the native CLI status showed `3,885 free credits, 1,000 Premium credits` (previously 4,000). Controlled native `/usage` recheck (no prompts/probes, both allowed models) confirmed `free_left_today: 3885 / 4000`, `credit_remaining: 0`, `bonus_remaining: 1000`; i.e. **115 free credits consumed**, credit/bonus unchanged. Today tokens 63,477,608 prompt / 608,037 completion.
- **Action taken:** AI research paused (`status: paused_credit_violation`) per owner instruction to verify zero credit consumption before continuing AI research; T3 DeepSeek implementation process/session was stopped immediately; runner service left in monitoring-only paused mode so local paper monitoring/checkpoints/alerts continue. **No further AI research calls made after detection.** T3 had been pre-registered (`84cb921`) and fresh data validated (`884aa03b…fcaf`); implementation sandbox preserved at `/home/ubuntu/vizhi-autonomous/sandboxes/T3/implementation-65800956` with partial files but **not committed, validated or independently reviewed**.
- **Evidence:** `research/external_tech/evidence/autonomous/CREDIT_DROP_INVESTIGATION_20261221.json`; prior zero-consumption recheck `CREDIT_RECHECK_20261221.json`; native verification `freepi_native_verification.json/.md`.
- **Status:** T1/T2 rejected honest failed gates (see above); T3 interrupted mid-implementation by credit guard; T4 queued/not started. Owner action required to restore/verify Free Unlimited with zero consumption before AI research resumes. Paper books/services remain active and monitored; no strategy/config/risk/paper-state/live change.

### Final status correction — 2026-12-21 19:09 UTC
- Restart-safety bug found: `init_runner()` overwrote `paused_credit_violation` back to `running`, briefly launching a new T3 implementation session during service restart; stopped immediately and fixed at `d7fce63` (preserve paused/candidate states; test added). Post-pause native `/usage` recheck (`CREDIT_RECHECK_AFTER_PAUSE.json`) confirms free credits unchanged at **3,885 / 4,000**, credit 0, bonus 1,000 for both models; no further credit drop. Only token counters advanced slightly (+23,576 prompt / +39 completion) from the brief accidental start.
- Runner user service active in monitoring-only paused state (cycle 22 checkpoint 19:07:46 UTC, no native tmux sessions, no AI prompts); paper services all active and books healthy; targeted tests 18 passed (runner 8, V22 causal 2, P23 8). No candidate ready; T3 partial sandbox preserved, not committed/validated; T4 not started. Owner verification of Free Unlimited/credit behavior is required before AI research resumes.

### V24-T3 credit-drop attribution, isolated verification & resume — 2026-12-22 18:45 UTC

- **Attribution (not the VIZHI runner):** the 2026-12-21T19:05:44Z drop `4,000 -> 3,885` free credits (-115; credit 0/bonus 1,000 unchanged) was caused by a single `web_search` server-tool call from another concurrently running `free-pi-cli` session on the shared `@InDevBase` account: SK Player session `/home/ubuntu/.free-pi/agent/sessions/--home-ubuntu-SK--/2026-12-21T18-53-59-408Z_...jsonl` at `18:59:41.823Z` (result `18:59:52.139Z`, tool `web_search`, `details={"ok":true,"cost_usd":"0.011550000"}`). At CLI 0.6.41 `CREDITS_PER_USD=1e4`, `$0.01155 = 115.5 credits` (client displays ceiling 116; observed server delta 115). CLI source states server tools (`web_search`, `docs_lookup`, etc.) spend the daily allowance first, then credits, **even on free models**; Free Unlimited covers model inference only.
- **T3 session checked:** `/home/ubuntu/vizhi-autonomous/runtime/T3/implementation/.../2026-12-21T18-34-20-101Z_...jsonl` — 59 `deepseek-v4.1-flash` calls (11,934,551 total tokens), only local `read/bash/write/edit` tools, **0** server tools; model inference consumed 0 credits. Global scan of host `.free-pi` session stores for the window found only the SK `web_search` billable tool call. The same SK session made another `web_search` at 2026-12-22T11:19:10Z (`cost_usd 0.01155`) after the UTC midnight reset, again leaving `3,885` (current day reading; not carried over from Dec 21).
- **Isolated native verification (2026-12-22T18:38–18:39Z):** `deepseek-v4.1-flash` and `glm-5.3-flash` both showed `Free Unlimited`, answered bounded `PI_NATIVE_OK` probes, and native `/usage` before/after was unchanged (`3,885/4,000` free, credit 0, bonus 1,000; deltas 0), no concurrent billable server tools during the probe window. Evidence: `research/external_tech/evidence/autonomous/freepi_native_verification_20261222.json`, `CREDIT_ATTRIBUTION_20261222.json/.md`.
- **Resume support:** runner `d7fce63`-style restart safety preserved; added `resume_sandbox` overlay (allowed research files only, locked pre-reg/manifest/review excluded), marker-required completion (`RESEARCH_DONE`) so existing `result.json` from the interrupted fixed run is not trusted prematurely, and latest-sandbox preservation on any new credit trip. Tests `tests/test_v23_autonomous.py` **10 passed**.
- **Next:** resume T3 implementation from preserved checkpoint `sandboxes/T3/implementation-65800956` (pre-reg `84cb921`, manifest `884aa03b...fcaf`) with credit guard unchanged; T4 queued. Preserved partial outputs are **not accepted or committed** until the resumed stage completes and is validated. Paper monitoring continues; no strategy/config/risk/paper-state/live change.

### V24-T3 resumed result — honest REJECT (2026-12-22 18:48 UTC)

- **Resume executed:** isolated sandbox `/home/ubuntu/vizhi-autonomous/sandboxes/T3/implementation-ceb9088b` seeded with 14 preserved allowed files from `implementation-65800956`; `RESEARCH_DONE` marker required; resumed session used 11 `deepseek-v4.1-flash` calls (575,872 tokens), local `read/bash` tools only (0 server tools), and reran tests/reproduction. Credit guard unchanged; before/after credits unchanged (`3,885/4,000` free, credit 0, bonus 1,000; post-resume recheck `CREDIT_RECHECK_AFTER_T3_RESUME_20261222.json`). No further credit/bonus changes during the stage.
- **Determinism/tests:** rerun result JSON equal ignoring timestamp/paths; trades identical; only `T3_RESULT.md` generated timestamp differs; `pytest -q tests/test_v24_t3.py` **13 passed** (56.25s; with `VIZHI_FRESH_DATA=/home/ubuntu/vizhi-autonomous/public-data/T3`). Pre-registration unchanged sha `3c0b1126...` and manifest unchanged sha `884aa03b...fcaf`; implementation evidence commit `59c7a18`, decision commit `24807c8`; ledger update `5128f49`.
- **Result:** **REJECT** (honest failed pre-registered gates, no tuning/retry): fresh unseen panel n=1,929/arm; candidate expectancy +0.0865R, PF 1.1881, maxDD −37.38R, total +166.91R vs baseline +0.1110R, PF 1.1844, maxDD −51.39R, total +214.11R. Passed 13 gates incl. data_quality/parity/causality/adequacy/net_expectancy/profit_factor/drawdown/year_stability/cost_stress/side_metrics/CI/MTM/independent_reproduction; **failed 5:** `vs_baseline_return`, `chronological_halves`, `regime_context`, `multiple_testing`, `portfolio_risk`. 50% scale-out preserved/improved drawdown but gave up expectancy vs baseline and failed robustness/multiplicity/risk limit gates.
- **Status:** T1, T2, T3 all honestly rejected; T4 queued/next under the same credit guard; no candidate/promotion; paper services/books remain active and monitored. Runner `tools/vizhi_autonomous_runner.py` resume/marker support and tests `tests/test_v23_autonomous.py` **10 passed**; combined targeted tests **20 passed**.


## 

V25 Research Reset — 2026-12-23 (all 3 hypotheses REJECTED; experiments stopped)

- **Process:** audited all historical failures (103 V22 rows / 13 families + V24 T1–T4 = 107; T4 reporting correction resolved, verdict REJECTED unchanged), independent academic/OSS research, max 3 new non-duplicate hypotheses selected, each pre-registered before data fetch: commit `d5909e0` + locked hash record `5c1367c`; GLM 5.3 Flash native CLI review required 2 correction cycles then **VERDICT PASS** (review 3); validation data fetched only after commit; single fixed evaluation; clean-room verifier `verification_v25.json` parity true; each of the 4 native CLI V25 stages verified unchanged (4000/4000 free, credit 0, bonus 1000; delta 0; no server tools); a final no-prompt recheck at 10:39Z read 3769/4000 because the concurrent SK session made 2 web_search calls at 10:36:41Z (2×115.5=231 credits, exact match 4000→3769); V25 native CLI consumption was 0 credits (see V25_FINAL_CREDIT_CHECK.json).
- **Validation data:** 12 new unseen Binance USD-M pairs (`STRK, ONDO, TAO, MEME, XLM, EGLD, ETHFI, LDO, PENDLE, JTO, CKB, NOT` vs USDT; zero pair-token matches in prior VIZHI worktrees/config), 391,256 1h bars, 71,051 funding rows, 0 missing/duplicate/OHLC/NaN/funding-boundary errors; window `2025-01-06..2026-12-22` (715 daily buckets), cutoff `2026-12-22T00:00Z`, 7bps/side + all settled funding, 2x/3x stress, 1x gross, seeds fixed. Manifest file SHA `fd183597…`, canonical self-hash `88b49a50…`; both recorded.
- **V25-H1-SESSION-MOMENTUM** (intraday first-hour→last-hour momentum): **REJECT**. n=8458 trades, total net -101.36%, PF 0.6337, Sharpe -5.332, maxDD 103.73%; 0/8 quarters positive; both sides negative; failed G2–G8; G1/G9/G10 pass.
- **V25-H2-XS-FUNDING-CARRY** (weekly cross-sectional long 3 lowest-funding / short 3 highest-funding equal-weight factor, 102 weeks): **REJECT**. Total net +143.09%, PF 2.260, Sharpe 2.164, maxDD 12.04%, 7/8 quarters positive, both legs positive, pair concentration 26.4% — passed G1–G6, G9, G10, but **failed G7 risk** (calendar-day stationary bootstrap P(DD>=15%)=0.4636 >0.10) and **G8 multiple testing** (DSR=0.0 at n_trials=110; BH q=0.0048 passes, PBO=0.00). Rejected, not tuned.
- **V25-H3-VOLSHOCK-REVERSAL** (1h 3σ + 2× median quote-volume shock, 4h contrarian hold): **REJECT**. n=2602 trades, total net -77.24%, PF 0.7115, Sharpe -2.372, maxDD 83.09%; same-event CONTINUATION benchmark positive (+16.53%, Sharpe 0.515); failed G2–G8; G1/G9/G10 pass.
- **Benchmarks:** NO_TRADE 0%; BUY_HOLD −108.08% (Sharpe −0.653, maxDD 131.8%); ALWAYS_LONG_SESSION −99.52% (Sharpe −3.716); STATIC_LS −20.46% (Sharpe −0.510); CONTINUATION +16.53% (Sharpe 0.515).
- **Decision:** no candidate qualified; honest failure report `research/external_tech/evidence/v25/V25_FAILURE_REPORT.md` and `RESULT_V25.json`; **stop new experiments**. Binding rejections extended: `V25-H1-SESSION-MOMENTUM`, `V25-H2-XS-FUNDING-CARRY`, `V25-H3-VOLSHOCK-REVERSAL`. No strategy/config/risk/paper-state/service/production change; paper monitoring continues unchanged; no production/live/real-money action. Evidence pushed on `research/v25-reset`; T4 correction on `research/v24-t4`; validator fix `e5e9815` on `research/v23-autonomous`.

## V25-H2 Independent Audit — 2026-12-23 (binding REJECT unchanged; stop for owner)

- **Scope/verdict:** independent raw-data audit of **V25-H2-XS-FUNDING-CARRY only**; verdict **INSUFFICIENT EVIDENCE — NOT A GENUINE VALIDATED SIGNAL**. Binding V25 verdict remains **REJECT** (G7/G8 failed); no retry, tuning, gate weakening, relabelling or promotion. Reported +143.09% is arithmetically reproducible under the locked linear fixed-base protocol.
- **Key independent findings:** P(maxDD>=15%) = 0.4636 (robust 0.3865–0.474 across stationary blocks 1–63 days; gate <=0.10); DSR = 7.61e-11 (reported 0.0) at n_trials=110; 92.55% of net PnL from unhedged price and 11.76% from funding; funding-schedule/ranking confound gives 76.6% schedule-aligned sleeves vs 50% random and 77.5% of gross PnL; top-5 weeks = 50.47% of net; $1M gross median trade 0.88% of trailing 24h volume (14.5% over 5%); 12-pair end-of-window volume/survivor selection; funding/timing completeness and causality pass; no leakage found.
- **Evidence/native review:** `research/external_tech/evidence/v25_h2_audit/` (`V25_H2_INDEPENDENT_AUDIT.md`, raw recheck JSON, weekly/daily/pair CSVs, review + stage evidence); tool `tools/v25_h2_audit.py`; tests `tests/test_v25_h2_audit.py` + existing `tests/test_v25_reset.py` = **12 passed**. GLM 5.3 Flash native review: **PASS_WITH_REQUIRED_CHANGES** (4 documentation-precision fixes incorporated); Free Unlimited, 25 calls, local tools only, **0 server tools**, credits unchanged 3,389→3,389 (0 consumed by this session).
- **Status:** audit stops for owner review; no strategy/config/risk/paper-state/service/monitoring change; no real-money orders/production; all binding rejections unchanged.
