# VIZHI EDGE — V22 Master Improvement Plan

**Status:** PROPOSED — evidence-backed plan only. **No item below is
implemented.** Implementation of any item requires explicit owner approval
(item-by-item where noted). The V1–V21 investigation is complete
(`V22_ROOT_CAUSE_INVESTIGATION_REPORT.md`).

**Date:** 2026-12-21 (UTC) · **Branch:** `research/v22-root-cause` ·
**Worktree:** `/home/ubuntu/edge-v22`
**Governing constraints unchanged:** no production deployment; no live or
real-money orders; no active strategy/risk/`config.yaml`/paper-state change
without owner approval; no paid API/model/credit; existing paper books and
monitoring continue unchanged; server-verified `free_unlimited` models only.

## 0. Executive summary

The investigation ruled out the usual engineering causes of forward
underperformance:

- **Exact live-vs-frozen parity** on all 34 closed C2 trades and 3 VOL trades
  (indicators, signal bar/side, ATR stop distance, funding gate, exit reason
  and exit bar); all 11 filtered funding-headwind events per C2 book recompute
  exactly (`FORWARD_PARITY_V22.md`).
- **No execution artifact:** 48 forward trades replayed on 1m data, 0 errors,
  28/28 mainnet C2/VOL stop losses touched stop first, 0 gap-through, 0
  ambiguous bars, 9 time exits never touched stop/target, median entry delay
  128.5 s and median entry vs 1m open 0.006 R (`FORWARD_TRADE_REPLAY_V22.md`).
- **No data/funding defect in mainnet evidence:** Binance USD-M complete for
  all 19 pairs (146,408 1m + 9,739 4h bars, 0 missing/duplicates/OHLC
  violations); 37 trades funding max abs diff 4.7e-05 USD, 0 >1e-4
  (`DATA_QUALITY_AUDIT_V22.md`).

The forward losses are explained by **a broad crypto rally against all-short
signals** (BTC +8.93 %, ETH +17.61 % over 2026-12-06→21; all 37 closed C2/VOL
trades SHORT) acting on a **modest, regime-dependent, multiple-tested
historical edge**, observed on **tiny samples** (3–18 closed trades per book
versus a 100-closed-trade qualification floor). No strategy is qualified and no
statistical decay is proven (`ROOT_CAUSE_EVIDENCE_MATRIX_V22.md`).

Three confirmed issues exist, all **staging/monitoring-only**:

1. **CD-01 (open):** staging paper trades use Binance Futures **testnet**
   market data (`use_testnet: true`, no `demo_api_url`); 11/11 staging
   adaptive exits match testnet replay, 10/11 match mainnet; AVAX trade #2
   flips TP→SL. Staging P&L is operations evidence only.
2. **CD-02 (fixed on branch, not deployed):** monitor `age_s=0.0` false alert;
   fix `217609c` verified with tests, awaiting owner approval to deploy.
3. **CD-03 (open):** staging DB has no live mark feed; unrealised P&L is
   `null`, XAU marks unavailable.

The plan therefore **stops new strategy development**, fixes evidence
integrity and governance first, keeps the four mainnet paper books running
untouched until qualification, and sets explicit pre-registered triggers for
any future research. Every implementation item has an owner-approval gate.

## 1. Evidence base

| Source | What it establishes |
|---|---|
| `V22_ROOT_CAUSE_INVESTIGATION_REPORT.md` | Consolidated investigation findings and limitations. |
| `research/external_tech/evidence/v22/ROOT_CAUSE_EVIDENCE_MATRIX_V22.md/.json` | 23-row matrix: 3 confirmed defects, 5 confirmed clean, 4 statistical uncertainty, 3 market behaviour, 8 unverified hypotheses. |
| `.../FORWARD_PARITY_V22.md/.json` | 100 % live-vs-frozen parity on C2/VOL trades and filtered funding events. |
| `.../FORWARD_TRADE_REPLAY_V22.md/.json` | 48-trade 1m replay; execution/stop behaviour. |
| `.../DATA_QUALITY_AUDIT_V22.md/.json` | Binance completeness; Gate limits; cross-venue deviations; funding reconciliation. |
| `.../STAGING_TESTNET_AUDIT_V22.md/.json` | Testnet feed finding and AVAX TP→SL proof. |
| `.../AUDIT_REGISTER_V22.md/.json` | 103 recorded rows → 13 deduplicated families; 309 source file hashes; binding rejections. |
| `.../EXTERNAL_RESEARCH_V22.md` | R1–R25 external literature/official docs (DSR/PBO/multiple testing, crypto regimes/carry/momentum, execution/data quality, fee/funding formulas, stops/risk/OSS engines). |
| `.../data/dataset_manifest.json`, `.../data/trade_inventory.json` | Verified dataset hashes/coverage and all forward trades. |
| `.../forward_paper_snapshot.json`; `research/external_tech/evidence/v19/forward_status.json/.md` | Read-only paper status (2026-12-21 05:49Z). |
| `V18_STRATEGY_MASTER_REPORT.md`, `V20_CONSOLIDATED_REPORT.md`, `V21_CONSOLIDATED_REPORT.md` | Historical baselines, unseen validation, prior rejections and corrections. |

## 2. Non-negotiable rules for all future work

1. **No new strategy versions, experiments or architecture changes** until
   the owner approves this plan and separately approves each new experiment.
2. **One authoritative trial ledger.** Every hypothesis is registered before
   running with ID, rationale, data window, costs/funding, exact trials,
   gates and decision rule. No post-hoc overlays, threshold tuning or rescue
   of rejected trials. V21-T1..T4 and all binding rejections remain closed.
3. **Pre-registration and out-of-sample discipline.** Fixed dev → holdout →
   unseen panels; never evaluate holdout/unseen to rescue a failed dev gate;
   no look-ahead; non-overlapping targets for inference; causal joins proven by
   a synthetic contemporaneous-signal test; report every rejection with
   measured effect.
4. **Real costs and funding.** 0.07 %/side baseline plus settled funding;
   doubled/tripled fee stress; fail-closed funding coverage; no zero-funding
   silent fallback.
5. **Risk claims use portfolio tools.** Portfolio bootstrap for overlapping
   books (`tools/portfolio_bootstrap.py`), MTM cross-check
   (`tools/portfolio_mtm.py`), sequential degradation tests with stated
   false-alarm rate (`tools/edge_monitor.py`); regime MC is diagnostic only.
6. **Venue-native validation.** Never assume a symbol exists on a venue;
   check `supports_symbol`/markets first; learn `BadSymbol` once; never fall
   back silently across venues.
7. **Safety.** Production and real-money trading disabled; paper/demo only;
   no exchange-credential/order-placing capability added to research tooling;
   no paid API/model/credit.

## 3. Root-cause conclusions that drive the plan

| Category | Conclusion | Planning consequence |
|---|---|---|
| Confirmed defects | CD-01 staging testnet feed; CD-02 monitor false alert; CD-03 staging missing mark feed. | Fix evidence integrity/monitoring first; do not change strategies. |
| Confirmed clean | Parity, execution model, Binance data/funding, runtime health, prior defects. | Stop looking for an engine bug; preserve frozen rules and add drift checks. |
| Statistical uncertainty | n=37 vs 100 floor; 103 trials/13 families; small forward losses; costs secondary. | No promotion/decay claim; continue collecting prospective trades; trial accounting/DSR before any candidate. |
| Market behaviour | Broad rally vs all-short; historical edge short/regime-concentrated. | No allocation increase or correlated short books; test regime robustness only out of sample. |
| Unverified hypotheses | Decay, overfit, testnet impact on other staging strategies, live execution, cross-venue, diversification, trial undercount, 4h intrabar ordering. | Convert only into pre-registered, owner-approved studies with explicit triggers; no rule changes. |

## 4. Workstreams and prioritized actions

### P0 — Immediate governance and evidence integrity (owner decision needed)

| ID | Action | Owner approval? | Acceptance criterion | Why now |
|---|---|---|---|---|
| P0-1 | **Keep all four mainnet paper books and monitoring running unchanged**; no config/risk/strategy/state edits. | No (status quo) | All 8 services + report timer active; books healthy; no unapproved change. | Preserve prospective evidence and isolation. |
| P0-2 | **Freeze new strategy/version development** until owner approves this plan and a specific pre-registered experiment. | No (freeze) | No new strategy/trial run; ledger shows zero unapproved trials. | 103 trials already; more search raises DSR hurdle and overfit risk (R1–R6). |
| P0-3 | **Resolve staging evidence status (CD-01).** Recommended: formally label staging as **testnet operations/smoke-test only**, exclude its P&L from strategy evidence, and add a visible label in status/docs/DB reporting. Alternative (separate approval): move staging to mainnet public market data or a documented demo endpoint validated against mainnet. | **Yes** for any config/service change or feed migration. Label/doc change only can be approved as documentation. | Staging results never enter strategy qualification; any future strategy-evidence run uses mainnet or validated demo data. | AVAX #2 TP→SL proves testnet prices can create non-executable outcomes; 3 TP/8 SL staging record is not mainnet evidence. |
| P0-4 | **Deploy monitor false-alert fix (CD-02)** per `V20_MONITOR_FIX_STAGING_PROPOSAL.md` (branch `fix/v20-monitor-heartbeat-zero` @ `217609c`). | **Yes** | Targeted suite 57 passed, 2 warnings; deploy + verify per proposal; expect one-sample `monitor_restart` on restart; rollback documented. | Prevents repeat false FAILs; monitoring-only, no trading impact. |
| P0-5 | **Fix staging mark observability (CD-03).** Recommended: add read-only mark coverage or explicitly mark unrealised P&L as unavailable in all reports (never fabricate). | **Yes** for code/service change. | Open positions show a real mark or explicit `unavailable` reason; no null treated as zero risk. | XAU users 2/3 open since Dec 10; current unrealised P&L is null. |
| P0-6 | **Publish one authoritative experiment/trial register** (`docs/recovery/STRATEGY_TRIAL_LEDGER.md` as canonical, with generated V22 audit register snapshot) and require pre-registration for every new trial. | **Yes** for process adoption | Every experiment has ID, pre-registration commit, data manifest, gates, result and decision; no untracked runs. | UH-07: effective multiple-testing N is unknown; governance risk. |
| P0-7 | **Audit all staging strategy books** (adaptive done; supply_demand/gold_oil pending) against testnet vs mainnet and document that staging is ops-only. | **Yes** for any code/feed change; read-only audit itself is safe. | Each closed staging trade classified testnet/mainnet match; report published. | UH-03: only adaptive has been audited; gold XAU open has no mark. |
| P0-8 | **Forward monitoring cadence:** refresh read-only snapshot (`v19_forward_monitor.py`), 1m replay and funding reconciliation on a fixed schedule; keep 100-closed-trade floor and pre-registered sequential monitor. | No for read-only monitoring. | Fresh evidence files committed; no book crosses a gate without review; no promotion before 100 closed trades. | SU-01/SU-03: current samples are not qualification evidence. |

### P1 — Evidence, data and methodology infrastructure (owner approval before code changes)

| ID | Action | Acceptance criterion |
|---|---|---|
| P1-1 | **Data pipeline standard:** Binance USD-M primary evidence feed; venue-native symbol validation; fail-closed funding coverage; manifest with row counts/SHA-256; raw caches outside git; no silent cross-venue fallback. | Every dataset has a manifest; 0 missing/duplicate/OHLC violations for primary feed; unsupported Gate symbols/windows recorded, not back-filled. |
| P1-2 | **Data-quality checks as a reusable gate:** gaps, duplicates, alignment, zero-volume flags, cross-venue close deviations, funding reconciliation vs recorded paper ledger. | Gate runs before any replay/research and fails closed on missing required data; reports exact tolerances. |
| P1-3 | **1m execution validation for intrabar-sensitive tests:** keep 1m replay for forward trades; for historical studies state both stop-first and target-first bounds or use 1m data where available; document 1m availability limits. | No 4h-only path-ordering claim presented as exact; replay reports ambiguous bars and gap-through explicitly. |
| P1-4 | **Pre-registration template:** hypothesis, mechanism, fixed trials, data window, costs/funding, gates, thresholds, multiple-testing correction (BH-FDR where applicable), DSR/trial count, kill criteria, rollback. | Template committed; every new study uses it before results; holdout/unseen untouched until dev gate passes. |
| P1-5 | **Statistical standard:** report n, win %, expectancy R, PF, total R, max DD, streak, monthly distribution, long/short split, cost stress (1×/2×/3×), fold/regime stability, non-overlapping targets, out-of-window replication, DSR/PBO diagnostics where meaningful. | Reports include all fields; no promotion from one window or one metric; negative results recorded with measured effect. |
| P1-6 | **Portfolio/risk study standard:** total risk held constant, portfolio bootstrap (calendar buckets), MTM cross-check, realised daily-P&L correlation, `P(DD >= limit)` at proposed risk fraction, sequential test with false-alarm rate. | No drawdown/diversification claim without these; regime MC not used to lower risk. |
| P1-7 | **Observability/drift checks:** parity drift check for frozen books (signal/ATR/funding/exit), funding-unresolved alert, data-gap alert, execution-replay summary, staging feed label, staging mark status. | Any drift or data gap raises a non-silent flag; no change to strategy logic. |
| P1-8 | **Version/evidence hygiene:** commit manifests and evidence JSON; keep raw caches in `/tmp`; keep historical FAILs as history (no relabeling); record exact commands, test counts and limitations in handoffs. | Every research cycle has reproducible command block and evidence paths; tests green. |

### P2 — Deferred research questions (explicit triggers; no action now)

| ID | Question | Trigger to start (owner approval required) | Pre-registered design constraints |
|---|---|---|---|
| P2-1 | Forward qualification of existing four books | A book reaches 100 closed trades, or the pre-registered sequential monitor fires; owner requests review. | Use only prospective mainnet paper evidence; no merging with replay; apply frozen qualification gates. |
| P2-2 | Is the C2/VOL edge structurally decaying? | Sufficient forward sample / sequential test power; owner approval. | Sequential test (SPRT/CUSUM) with stated false-alarm rate; do not infer decay from point estimates or n<100. |
| P2-3 | Can a long-side or regime-conditioned mechanism work? | New pre-registered hypothesis with a fresh unseen window and new data/mechanism; owner approval. | No tuning on 2024–2026 short history; separate long/short metrics; cost/funding stress; unseen replication; DSR/trial accounting. |
| P2-4 | Portfolio allocation / diversification (Adaptive, Gold/Oil, VOL, C2) | Existing books have adequate samples and stable evidence; owner approval. | Matched total risk; portfolio bootstrap/MTM; correlation of realised daily P&L; prior T3/T4 rejections remain binding unless new out-of-sample evidence. |
| P2-5 | Cross-venue robustness / Gate thin-alt microstructure | Complete Gate coverage for chosen window or new data source; owner approval. | Venue-native validation; zero-volume/deviation diagnostics; no fallback; costs per venue. |
| P2-6 | Execution/live-readiness (demo fills, latency, slippage, funding) | A book qualifies on paper and owner approves a demo-only study. | No real-money orders; measure fills/slippage/latency on demo; cost stress; explicit go/no-go gate. |
| P2-7 | Structural/mechanism research (momentum, carry, S&D, etc.) | Only as a new pre-registered hypothesis with new data/mechanism, not a re-run of rejected families. | Respect binding rejections (SD, M1–M3, H4–H7, V18 mechanisms, V21-T1..T4, etc.); record every trial; no post-hoc overlays. |

## 5. Experiment and trial accounting rules

1. **Canonical ledger:** `docs/recovery/STRATEGY_TRIAL_LEDGER.md`; the V22
   audit register (`research/external_tech/evidence/v22/AUDIT_REGISTER_V22.md/.json`)
   is the current deduplicated snapshot: **103 recorded rows, 13 families,
   309 hashed source files**.
2. **New trial entry fields:** ID, date, owner approval, hypothesis,
   mechanism, pre-registration commit, data manifest/hash, window, costs,
   funding, exact trials, gates, results, decision, limitations.
3. **No duplicate search:** rejected families stay rejected unless a genuinely
   new dataset/mechanism is pre-registered and approved.
4. **Multiple-testing accounting:** each cycle reports the number of new
   trials and cumulative family count; DSR/PBO-style diagnostics are required
   before calling a candidate promising after many trials (R1–R6).
5. **Binding rejections preserved:** V21-T1/T2/T3/T4; V19-CORR1 post-hoc
   overlay not promoted; V19 improvement trials; V20-C2-E4; DERISK; CORR-0.8;
   XASSET; momentum M1–M3/H4/H5; funding carry H6/H7; S&D variants; V18
   mechanism rejections.
6. **Historical FAILs preserved:** V16.7 `20261219T1019Z-24h` remains FAIL
   (known monitor false alert), not relabelled.

## 6. Owner approval gates

| Gate | Decision requested | Recommendation | If approved | If declined / deferred |
|---|---|---|---|---|
| D-V22-01 | Adopt this V22 master plan as the governing roadmap. | **Approve** | Freeze new strategy work; run P0 monitoring/governance items; P1 process docs. | Investigation evidence remains committed; no implementation proceeds; paper books continue unchanged. |
| D-V22-02 | Deploy monitor fix `217609c` to staging per `V20_MONITOR_FIX_STAGING_PROPOSAL.md`. | **Approve** (monitoring-only; tested) | Follow proposal deploy/verify/rollback; expect one-sample `monitor_restart`. | Monitor continues with known `age_s=0.0` false-alert risk; V16.7 windows may show spurious FAIL. |
| D-V22-03 | Staging testnet policy: (A) declare staging ops/testnet-only and exclude from strategy evidence; or (B) migrate staging to mainnet public data / validated demo feed. | **A now**, B only if owner wants staging as strategy evidence | A: docs/labels updated, no config/service change. B: separate implementation approval with validation against mainnet. | Staging P&L remains ambiguous; keep excluding it from strategy evidence. |
| D-V22-04 | Staging mark feed / unrealised P&L handling (CD-03). | **Approve** read-only mark coverage or explicit unavailable labeling. | Open positions get real mark or explicit reason; no null-as-zero. | Reports must continue to show `unrealised_pnl: null` with reason. |
| D-V22-05 | Any future new research trial or strategy hypothesis. | **Not now** — freeze until P0 complete and pre-registration approved. | Requires pre-registration template, trial ledger entry, fixed gates and owner approval. | No trial run. |
| D-V22-06 | Any change to strategy logic, risk limits, `config.yaml`, paper state or deployment. | **Not proposed** in V22. | Separate explicit owner approval required; preserve frozen strategies. | No change. |
| D-V22-07 | Live/real-money trading. | **Prohibited** | Not requested; separate explicit approval and qualification required. | Production and real-money remain disabled. |

## 7. Verification and success criteria

| Area | Metric / check | Target |
|---|---|---|
| Safety | No production deploy, live order, strategy/risk/config/paper-state change without approval. | 100 % compliance; auditable in git/logs. |
| Mainnet parity | Live vs frozen indicator/signal/ATR/funding/exit match on closed forward trades. | 100 %; any mismatch investigated before any strategy conclusion. |
| Execution replay | 1m replay errors, ambiguous bars, gap-through, stop-first classification. | 0 replay errors; ambiguous/gap cases explicitly reported. |
| Data quality | Binance missing/duplicates/OHLC violations; funding reconciliation mismatches >1e-4; manifest errors documented. | 0 missing/duplicates/OHLC violations; 0 funding mismatches >1e-4; no silent fallback. |
| Runtime health | Books `health ok`, `funding_unresolved=0`, services active, heartbeat fresh. | All books/services healthy; any alert explained. |
| Qualification | Closed trades per crypto book vs 100 floor; sequential monitor status. | No promotion before floor/gates; decisions recorded. |
| Trial governance | Every new experiment pre-registered; ledger completeness; no untracked trials. | 100 % of new trials registered; rejections recorded. |
| Staging evidence | Staging results labelled testnet/ops-only or mainnet-validated. | Staging P&L never mixed with mainnet strategy evidence. |

## 8. 30-day execution sequence (each step owner-gated)

1. **Day 0–2 (no approval needed):** keep books/monitoring running; refresh
   read-only snapshots; commit/push V22 evidence, matrix, report and plan.
2. **Day 0–2 (owner decisions):** D-V22-01 plan adoption, D-V22-02 monitor fix,
   D-V22-03 staging testnet policy, D-V22-04 staging mark handling.
3. **Day 2–7 (after approval):** deploy monitor fix if approved and verify
   V16.7 window; publish staging ops-only label/audit of all staging books;
   establish canonical trial-ledger process and pre-registration template.
4. **Day 7–30 (no strategy changes):** continue prospective paper collection;
   run periodic read-only parity/1m-replay/funding-reconciliation checks;
   report closed-trade counts and any pre-registered sequential-monitor
   signal. No new strategies or parameter changes.
5. **At 100 closed trades (or owner-directed review):** apply frozen
   qualification gates to each book; only then consider a new owner-approved
   pre-registered study.

## 9. Do-not-do list

- Do not create new strategy versions or random experiments.
- Do not tune thresholds, pairs, filters or overlays to the 2026-12 forward
  window or any historical window.
- Do not re-run rejected families (S&D, momentum M1–M3/H4/H5, carry H6/H7,
  V18 mechanism rejections, V21-T1..T4, V19 overlays/improvements,
  V20-C2-E4, DERISK, CORR-0.8, XASSET) without new data/mechanism and owner
  approval.
- Do not treat staging testnet P&L as strategy evidence or compare it with
  mainnet C2/VOL books.
- Do not increase risk/allocation or add correlated short-only books.
- Do not declare structural decay or edge from 37 trades.
- Do not enable production, live keys or real-money orders.
- Do not modify frozen strategies (`core/supply_demand*.py`,
  `core/adaptive_strategy.py`), risk limits, `config.yaml`, paper state or
  live/staging services without owner approval.
- Do not use paid APIs/models or purchase credits.
- Do not delete or relabel historical FAILs or rejected trials.

## 10. Limitations and open items

1. Forward samples are small (3–18 closed trades per book); this plan does not
   claim decay or edge.
2. Trial ledger may undercount exploratory runs; UH-07 remains open until a
   canonical ledger/process is adopted.
3. Gate data coverage is partial; Binance USD-M is primary.
4. Staging adaptive audit is complete; other staging strategies still need
   read-only testnet/mainnet audit (P0-7).
5. Historical 4h simulations cannot resolve intrabar ordering; 1m validation
   covers recent forward trades only.
6. No implementation of any recommendation has occurred. Owner approval is
   required before any code, config, service, risk or strategy change.

**Owner decisions requested now:** D-V22-01 (adopt plan), D-V22-02 (monitor
fix deployment), D-V22-03 (staging testnet policy), D-V22-04 (staging mark
handling). All other items are deferred and owner-gated.
