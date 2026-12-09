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

## Seventh session (2026-12-07): final V7 closure

| # | Work | Evidence | State |
|---|---|---|---|
| 58 | Shared venue validation across every strategy path (scan, leader, held positions); unsupported vs temporary split; no fallback | `core/market_validation.py`, 5 tests | **FIXED** |
| 59 | Per-customer heartbeat/status + independent start/stop verification | `core/user_status.py`, `tools/user_status_probe.py`, 3 tests | **FIXED** (restart to activate) |
| 60 | Funding provenance (venue/account/event id) + reconciliation tooling | models/db_handler, `tools/funding_reconcile.py`, 5 tests | **FIXED** |
| 61 | MTM close availability: no look-ahead, elapsed-time staleness, missing-price refusal | `price_matrix` + test; 5 books re-run | **FIXED** |
| 62 | C2 paper audit: state recovery, P&L/funding/fees, risk, health consistency | `tools/c2_paper_audit.py`, `evidence/c2_paper_audit_v7.json` | **PASS** |
| 63 | Clean staging release candidate (production fixes only) | `release/v7-staging-candidate` @ `62e4389`, `RELEASE_V7.md` | **READY** |
| 64 | Regression, security, isolation and rollback drills | 1 476 passed; release 56; isolation 12; rollback 36 | **PASS** |
| 65 | Final acceptance report | `FINAL_V7_ACCEPTANCE.md` | done |

### Seventh-session decisions

* Release candidate contains only the venue guard, per-customer status,
  funding provenance and their tests; every research engine stays on the
  research branch.
* MTM marks are now lagged by one bar (no look-ahead); the small numeric
  changes are recorded, not hidden.
* No restart: the running engine still shows pre-V7 behaviour, which is the
  documented rollout state.

## Eighth session (2026-12-07): final staging acceptance

| # | Work | Evidence | State |
|---|---|---|---|
| 66 | Market validation keyed by venue/account/instrument; indeterminate lookup never blacklists | 8 tests | **FIXED** |
| 67 | Evaluated-market counting (actual strategy reads) + dashboard customer status | `core/eval_counter.py`, API test | **FIXED** |
| 68 | Missing-settlement detection, provenance/sign checks, delayed/restart/conflict tests | 8 funding tests | **FIXED** |
| 69 | Three previously skipped UI/build tests executed in isolated env | `ui_tooling_v8.json` | **PASS** |
| 70 | Migration/backup/restore/rollback on disposable MariaDB | `db_migration_backup_restore_v8.json` | **PASS** |
| 71 | Deployment procedure + rollback criteria | `STAGING_DEPLOYMENT_V8.md` | **READY** |
| 72 | Full regression (research and release branches) | 1484/8 and 1433/8 | **PASS** |

### Eighth-session decisions

* Release candidate updated (`181295c`) with the V8 fixes; research tools stay
  excluded from it.
* Deployment is **prepared, not executed**; owner approval is required for the
  single staging-engine restart.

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

## V9 — release-blocker round 2 (targeted, no deployment)

Fixed on top of release `181295c` (tests first, proven failing on that commit):

1. `core/eval_counter.py` — counts a symbol only when its market data is read;
   500 downloaded / 20 evaluated reports exactly 20. Membership, iteration and
   construction mark nothing.
2. `database/db_handler.py::paper_funding_reconciliation` — per-pair observed
   settlement intervals with change detection, caller overrides and venue
   defaults; spot instruments excluded; grid-aligned `since_ms`; missing,
   delayed and unexpected settlements reported.
3. Funding integrity — trades referenced by rows are loaded across **all** users
   (foreign references and orphans detected), plus pair/strategy provenance,
   conflicting event ids, venue/account and signed-amount checks. Any violation
   makes `ok` false. Concurrent duplicate write applies exactly once.
4. `STAGING_DEPLOYMENT_V8.md` — exact commit `e8cae4a`, captured running-commit
   rollback, consistent DB+state backups with verification, both engine and
   dashboard restarts, authenticated health checks, executable rollback;
   `vizhi-c2-paper` explicitly untouched.

Tests: `tests/test_eval_counter_v8.py` (3), `tests/test_funding_ledger.py`
(17). Baseline `181295c`: 7 of the new tests failed (4 funding, 3 counter);
all pass after the fix. Full suites run on the release tree; results recorded
in `FINAL_V7_ACCEPTANCE.md`.

Nothing was deployed, restarted or traded. Services stayed active.

## V10 — remaining release blockers closed (no deployment)

1. **Funding schedules are authoritative.** `core/funding_schedule.py`,
   `data/funding_schedules.json`, `tools/funding_schedule_probe.py`. Evidence
   is captured from the venue's public funding-rate history with provenance.
   The ledger can never establish or change an interval; a missing settlement
   stays missing; off-grid rows are unexpected; pairs without evidence are
   `coverage: unresolved` and cannot pass.
2. **Deployment runbook + preflight.** `tools/deploy_preflight.py` performs a
   quiesce check (writers via /proc), WAL checkpoint, SQLite backup API,
   integrity/quick/FK verification, per-table counts, migration on a copy,
   restore comparison, rollback-target capture and runbook assertions.
   `STAGING_DEPLOYMENT_V8.md` now exports `STAMP`/`BK`, stops **both** staging
   writers before backup/restore, verifies WAL safety and state preservation,
   and rehearses restore; C2 stays running.

Evidence: baseline `6823df0` → 16 funding tests failed + preflight module
absent; fixed: 45 targeted pass, release 1 457/8, research 1 508/8; real
staging-copy preflight `ok: true`. Deploy commit
`318ea4d2f3c984b4983581ae8ceaeaf192b9acc7`. No service was stopped or
restarted; no order placed.

## V11 — staging deployment completed (paper only)

Deployed `318ea4d2f3c984b4983581ae8ceaeaf192b9acc7` to staging after owner
approval. Both staging services were stopped for a quiesced, WAL-checkpointed
backup and restarted; C2 was never touched. First execute triggered the
automatic rollback because the verifier (not the product) had three defects;
rollback restored `567704a` and C2 stayed up. Second execute passed.

Evidence: `deployment_v11.json` (rollback), `deployment_v11b.json` (success),
`runtime_verify_v11.json`, `start_stop_v11.json`,
`deployment_runtime_v11.json`, `stability/monitor.jsonl`,
`reports/paper_report_2026-12-07.md`.

- Paper-only confirmed (0 live accounts, 0 stored keys).
- Market scan 1 000 checks / 0 unsupported / 0 skipped; evaluations
  adaptive 500/500, gold/oil 0/500 (no eligible instrument).
- Heartbeat 46 s; no tracebacks or BadSymbol after restart.
- Funding coverage: only active instrument is spot; ledger ok. Fees complete.
- Dashboard authenticated and consistent.
- Start/Stop verified on a dedicated paper test account (now stopped).
- Position recovery: no staging open positions existed; runtime start lines
  present; C2's 5 open positions untouched.
- 24 h monitor running; daily report generated.

No production deployment, no real-money order, no forced trade.

## 24h audit (read-only, 2026-12-08T05:53Z)

Collected 23.28 h of monitoring evidence (window not yet complete; 96 samples,
0 gaps). Overall verdict **PARTIAL**. Deliverables: `STABILITY_24H_REPORT.md`,
`STABILITY_24H_DEFECTS.md`, `evidence/trading_performance_24h.json`,
`evidence/stability/monitor_24h_raw.jsonl` and `monitor_24h_alerts.log`.
Key findings: CL/USDT BadSymbol loop (2 828 errors, guard bypassed by
`fetch_ohlcv` returning None); monitor blind to API errors and noisy on
unrecorded fees for OPEN trades; adaptive now +1.4926 realised with one open
WIF; C2 +7.2949 unrealised, 0 closed. No code, service or strategy change.

## v13 stability release deployed (2026-12-08T08:30Z)

Deployed `1d073705e89c7b401133c4ee1056832411530163` to staging only after
preflight, rehearsal and explicit approval. Monitoring fails closed on missing/
unreadable/stale log evidence; funding coverage uses venue instrument metadata;
authenticated Start/Stop verified through frozen→fresh engine heartbeats;
S&D account prepared but activation blocked until legal+plan exist.

WIF position, balances, trades and settings preserved (counts unchanged).
CL/USDT: two one-time learning lines, **0 since 08:32**. Runtime acceptance PASS.
Fresh 24h monitor `stability_v13/` (sample 3 PASS) and 7-day report collector
`reports7d/` running. Rollback target `318ea4d`; backup
`20261208T083034Z`.

## v13 24h stability audit (read-only, 2026-12-09T09:27Z–09:55Z)

Independent audit of the first complete 24 h after the V13 staging deployment
(`1d073705e89c7b401133c4ee1056832411530163`, 2026-12-08T08:30:45Z). Verdict
**PARTIAL**. Deliverable: `STABILITY_24H_V13_AUDIT.md`.

Measured: monitoring window 2026-12-08T08:31:27Z → 2026-12-09T08:33:36Z =
24.0358 h, **97/97 expected samples, 0 missing**, interval 900.5–908.3 s,
**40 ok / 57 red** (55 × `funding_coverage` over 13.52 h; 2 × startup error
window). Engine/dashboard/C2 up 97/97 samples, **NRestarts 0**, engine 1,500
cycles, 0 tracebacks, 2 `[ERROR]` (CL/USDT at 08:31:47/49 only), 2 warnings,
CL/USDT BadSymbol 2,828 → 2 (−99.93 %).

Performance: Adaptive 2 closed (+2.5245 / −1.0319), realised +1.4926, win 50 %,
PF 2.446, fees 0.080569, max realised DD 1.0319; 2 open (WIF, BAS) unrealised
+4.0266 → equity incl. MTM 1005.5192 vs 1001.4926 reported. Gold & Oil 14 XAU
evaluations, all “no breakout”, 0 trades; CL/USDT 0 evaluations. S&D inert
(0 evaluations). C2 5 open / 0 closed, equity 1005.4171, DD 0.6679 %, funding
−0.030396 reconciled exactly, 38 signals skipped by `max_open`.

New findings (not fixed): **H1 HIGH** funding reconciliation classifies staging
perp pairs as spot (`_is_spot_pair` = `':' not in pair`) → coverage “complete”,
missing 0, ledger empty; staged funding omission **+0.0810 USDT**. **H2 HIGH**
`data/funding_schedules.json` has no BASUSDT and no refresh → 55 red samples /
13.52 h; public `fundingRate` evidence exists. Also M1 (monitor is one-shot and
now inactive), M2 (undocumented C2 restart 2026-12-08T06:30:02Z), M3 (equity is
realised-only), M4 (CL/USDT leg dead), M5 (vacuous ledger), L1–L5.

7-day collector: 5/29 runs, 0 missed, next 2026-12-09T14:31Z, ends
2026-12-15T08:31Z (PID 719666 alive).

No code, service, strategy, database or account change; no restart; no deploy;
no real order. Documentation and Git push only.
