# FINAL OWNER HANDOFF — VIZHI EDGE

Date: 2026-12-05 · From: GLM 5.3 Flash independent auditor · Branch `recovery/production-v2`

## Where things stand

- **Code**: every confirmed defect from both independent audits that could be
  fixed has been fixed, on this branch, with regression tests pinning the
  original acceptance (Codex IDs preserved). 42/42 Codex findings addressed
  (39 fixed+verified, 3 partially fixed with the remainder stated openly);
  7/7 of this auditor's own findings fixed and verified.
- **Tests**: 1325 passed / 0 failed / 31 subtests with MariaDB staging and the
  disposable audit schema. The 40 imported Codex regression cases all pass.
- **Dependencies**: `pip check` clean; the resolved tree scans with 0 known
  vulnerabilities.
- **Evidence**: research claims corrected where the data did not support them
  (Gold/Oil doubled-cost gate, Adaptive leader leakage, load-test scope).
  Nothing is claimed beyond what the committed artifacts show.

## Documents to read, in order

1. `FINAL_VERIFICATION_REPORT.md` — what was verified, how, and what is not.
2. `docs/recovery/GLM_INDEPENDENT_AUDIT.md` — the audit itself.
3. `docs/recovery/GLM_DEFECT_REGISTER.md` — every finding, classified, with
   the test or measurement that pins it.
4. `docs/recovery/GOLD_OIL_EXTENDED_VALIDATION.md` (corrected claims),
   `docs/recovery/ADAPTIVE_STABILITY_RESEARCH.md` §4b (leakage caveat),
   `docs/recovery/LOAD_TEST_REPORT.md` (scope caveat).

## What only you can decide / provide

1. **Deployment** — the release verdict is HOLD. Deploying the paper stack to
   the public host remains your authorization call.
2. **Live trading** — stays off. The lifecycle registry holds no
   `APPROVED_FOR_LIVE` strategy, and no authenticated production/testnet keys
   have ever been exercised in any test on this branch.
3. **Infrastructure** — VPS/SSH access, authenticated testnet keys, and an
   external penetration test remain blocked and are prerequisites for any
   live-trading readiness claim.
4. **Adaptive re-run** — **COMPLETED 2026-12-05.** Root and unseen-pair
   walk-forward artifacts were regenerated through the corrected leader join;
   conclusions unchanged (PAPER_ONLY).

## Safety posture preserved

- Fail-closed everywhere: malformed financial inputs raise or refuse; an
  unmeasurable stop blocks entry; an unverifiable restore fails loudly.
- Paper and real books remain isolated; paper rows never own live symbols and
  never affect live risk calculations.
- The single native engine and memory store are unchanged; no second runtime
  was created; OpenCode remains migration/rollback only.
- All 13 production layers and their gates remain visible; `PARTIAL`,
  `DEFERRED`, `BLOCKED` and `PASS` reflect demonstrated evidence only.

## Forward paper runner

Running on the fixed code (funding accounting, dynamic stop-risk cap,
idempotent settlement included). Prior records preserved. Forward trades so
far: **0** — deliberately not manufactured; the record will fill at the
market's pace.


---

## Current state — 2026-12-12 (V16.3)

This handoff above is historical. The current verified state is:

- **Deployed:** staging `937f4b971440927fa1868052bd280884e4b3da7a` (V16.3),
  with verified backup and green runtime acceptance.
- **Monitoring:** new isolated window from 2026-12-12T13:54:53Z (97 samples,
  15 min); automatic report timer next 2026-12-13 14:06:32Z; evidence branch
  `ops/release-evidence`.
- **Paper trading:** adaptive +4.389099153 realised (6 closed, 50 %); C2
  +9.9911 realised (5 closed, 80 %), 4 open; gold/oil XAU open. No forced
  trades, no parameter changes.
- **Read in order:** `V16_3_POST_DEPLOYMENT_ACCEPTANCE.md`,
  `STRATEGY_EVIDENCE_V16_3.md`, `V16_3_FINAL_ACCEPTANCE.md`,
  `WORK_PROGRESS.md`.
- **Not done:** production deployment, live trading, strategy/risk changes.


---

## Current state — 2026-12-13 (V16.4 master stabilization)

The V16.3 staging deployment (`937f4b9`) remains live; the V16.3 24-hour
report is **FAIL** (`caacc897` on `ops/release-evidence`) and is preserved.

Systemic audit and corrections are in `MASTER_ENGINEERING_FINAL_REPORT.md`:

- the collector is now a systemd service (checkpointed supervisor) and was
  restored after the 2026-12-12 reboot; the 90,688 s gap / 3 missed intervals
  are recorded, never fabricated;
- boot verification (`vizhi-boot-verify.service`) proves services, DB,
  heartbeat, funding coverage, collector and report timer after a reboot;
- funding worker uses 15 s normal / 30 s warm-up budgets with a 60 s deferred
  retry, removing the startup and boundary deferrals;
- report delivery is recorded in a committed `delivery.json`;
- retention is a protected-data-aware dry-run plan; nothing deleted;
- report timer re-armed daily 14:05Z (next 2026-12-14).

V16.4 is **not deployed**; recovery units are installed from
`edge-staging/recovery/`. Production and live trading remain off. Read
`MASTER_ENGINEERING_FINAL_REPORT.md`, then `WORK_PROGRESS.md`.

---

## V16.5 — independent audit of V16.4, remediation, and strategy qualification

**Date:** 2026-12-13 late (cycle started from `8dfdbbb`).

The V16.4 claims were handed to an independent auditor (Free Pi, isolated
worktree, no source edits). Round 1 rejected V16.4; round 2 rejected the first
repair and named six conditions; those conditions are closed in `9a6e523` and
the final round is re-auditing them. The full trail is
`AUDIT_REPAIR_HISTORY.md`, the auditor's own text is
`INDEPENDENT_MASTER_AUDIT.md`, and the engineering record is
`MASTER_ENGINEERING_FINAL_REPORT.md` §0. **Read the last audit round before
treating any claim here as accepted** — this section does not pre-empt it.

What the audit actually changed:

- the engine was running a **5 s** funding budget while the report claimed
  15 s; `main.py` now uses the module default and passes `config` at both call
  sites, so the documented override works;
- **one** missed-slot definition is now shared by the checkpoint, the
  supervisor and the collector's own ledger, with a 60 s jitter tolerance, so
  the healthy 21,600.5 s cycles stop reading as misses and the 90,688 s gap
  reads 4 everywhere;
- `install.sh` renders units through the same renderer the preflight validates
  and refuses a missing interpreter — it previously wrote a `venv/bin/python`
  path that does not exist on this host;
- boot verification uses the 26 h funding-coverage model, survives naive or
  garbage heartbeats, and bounds the report timer's next elapse;
- the delivery record and summary are committed together, so a verified push
  leaves a clean tree.

**Strategy:** 30/90/365-day replays with real fees and funding, a C2 replay of
the frozen research code, a gold/oil replay at the shipped TP 6 %, an
out-of-sample split and a stationary-bootstrap Monte Carlo. Result: **no
strategy is qualified for capital**, nothing was promoted, `config.yaml` is
unchanged, and live trading remains off. Read
`STRATEGY_PERFORMANCE_FINAL_REPORT.md` before quoting any return number.

**Where the code is:** branch `fix/v16.5-audit-remediation` on
`officialfoneerp-tech/VIZHI_EDGE` (substantive commits `04ee882`, `a5e2120`,
`9a6e523`; the branch head is whatever `git ls-remote` reports — commits after
`9a6e523` are documentation only). Everything is paper/staging; the deployed
checkout is still `937f4b9` and all live units are active.

**Blocker you should know about:** the independent round-3 re-audit could not
run — Free Pi's free daily allowance hit zero (`remaining_credits_today: 0`,
refill 2026-12-14T00:00Z) and buying credits is not authorised. Rounds 1–2 are
complete; the six round-2 conditions are closed and locally tested; the
independent verdict still stands at **round 2 REJECT** until the scheduled
00:05Z retry produces a report. Nothing in this cycle claims otherwise.

**Owner decisions still required:** deploy V16.5 or stay on `937f4b9`; approve
storage cleanup (plan only, ~0.7 GB cache candidates plus ~4.3 GB other-project
review items); any future change to risk limits or live enablement.

---

## V16.6 — round-3 ACCEPT, gated regression, endurance and recovery (2026-12-14)

The independent auditor returned **ACCEPT with six follow-ups** in round 3
after the Free Pi quota refilled. It recomputed every strategy number from the
committed trade lists and found them exact; it found no look-ahead, no cost
error and no quietly exempted losing strategy. All six follow-ups are closed
(`AUDIT_REPAIR_HISTORY.md` round 3).

**What is now verified**

- Full regression with **every environment gate enabled** (MariaDB staging,
  defect and native schemas on the ports the tests assert; playwright +
  tailwind; committed no-lookahead fixture): **1829 passed, 0 skipped, 0 failed,
  31 subtests**, tested SHA in the log header — `evidence/audit/v16_6_full_suite_gated.log`.
- The three no-lookahead tests that skipped in every prior cycle now run on a
  committed real-market fixture; there are **no data-dependent skips left**.
- Integrated endurance/recovery: real collector double-run with no fabricated
  runs, supervisor crash/restart/SIGTERM semantics, corrupt/locked/unreadable
  database fail-closed then restore, funding deferral retry, 24 repeated paper
  cycles with 0 errors and +0.4 MB RSS — all PASS
  (`evidence/audit/v16_6_endurance_recovery.json`).
- Deployment drill **20/20 PASS** including rollback/roll-forward; the only
  prior failure (`pip-audit`) is four orjson advisories with **no patched
  release**, documented as an explicit exception with a review trigger and
  `orjson>=3.13,<4` pinned.

**Rounds 4–6: ACCEPT.** Round 4 accepted `be0b2fc`; round 5 accepted the
post-round-4 delta with one condition (a time-bomb test), and round 6 confirmed
the fix with **no remaining condition**. The auditors ran on **GLM 5.3 Flash**
(`glm-5.3-flash`, Free Unlimited) after the Free Pi integration was corrected to
select only server-classified `free_unlimited` models — the account's daily
credit balance was **zero**, which does not block these models. Round 7 rejected only on evidence hygiene (log not yet committed, register
missing round 6 — no code finding); after fixing that, **round 8 returned
ACCEPT with no remaining condition**. The gated suite at `b01bbfd` is
**1843 passed, 0 skipped, 0 failed, 31 subtests**, and its log is committed
with that SHA in the header. The audit chain is closed.

**Still true:** V16.6 is not deployed; the deployed checkout is `937f4b9` and
its venv still has the older orjson until a deployment upgrades it; live
trading stays off; no strategy or risk parameter changed.

**Owner decisions:** deployment of V16.6 (with the interpreter-rendered units
and the dependency upgrade), storage cleanup approval, and any future
risk/live-enablement change.

---

## V17 — strategy research and qualification (2026-12-14)

The engineering baseline is preserved and, for the first time, **deployed to
staging as the accepted V16.7 commit** (`cbf4dee`), with rehearsal, verified
backup, preflight and automatic rollback armed. Runtime acceptance is green;
the two open gold positions, 67 funding rows, C2's five open positions and the
collector were untouched; production and real-money trading remain off.

The cycle's research produced one genuinely new result and clarified the rest:

* **C2 + funding tailwind** (take C2 trades only when settled funding pays the
  position): 365 d +0.334 R vs +0.126 R baseline, PF 1.61, bootstrap
  P(E≤0) 1.8 %, holdout +0.715 R, all four folds and all eight pairs positive.
  A short-only refinement reaches +0.415 R with P(E≤0) 0.9 %; it is disclosed
  as post-hoc.
* **Adaptive Pro** remains positive (+0.737 R, PF 2.17) but **76 % of the year
  is one month**; the BTC-structure filter adds only +0.09 R. Candidate, not
  qualified.
* **Supply & Demand V1/V2/Unified** are **REJECTED and retired**: 70 %
  stop-outs against a 38.4 % break-even rate, negative in every window, half,
  regime and feature cut.
* **Golden Oil** is positive after removing 34 non-executable PAXG spot shorts
  and charging venue funding, but 20–27 trades per instrument-year is
  `INSUFFICIENT_EVIDENCE`.

Two methodology defects were found and fixed mid-cycle (funding-cache coverage;
a look-ahead in the feature resampler), and one variant bug (Adaptive funding
filter n=0) is recorded rather than hidden. The independent audit of all of
this is `INDEPENDENT_STRATEGY_AUDIT.md`.

**Independent audit: ACCEPT, no remaining conditions, at `3bdb186`** (round 1
ACCEPT WITH CONDITIONS on `b6e71a4` — eight conditions, all closed; round 2
ACCEPT; round 3 verified the last two documentation items). Auditor model:
GLM 5.3 Flash (`glm-5.3-flash`, `free_unlimited`), no credits purchased.

**Nothing was promoted, no risk limit changed, no strategy was wired into a
service.** The forward-test plan for the two candidates is
`PAPER_TRADING_QUALIFICATION_PLAN.md`.

---

## V18 — forward qualification and new mechanisms (2026-12-15)

The two V17 C2 candidates are now **in forward paper trading**: `vizhi-c2-ft-paper`
(C2 + funding tailwind) and `vizhi-c2-short-paper` (C2 short-only funding
tailwind), both started 2026-12-15T03:47Z, identical start equity (1,000) and
risk (0.5 %/trade, 5 slots) to the original C2 book, each isolated in its own
directory and systemd unit. Before start the implementation passed exact parity
with the historical replay (850/850, 321/321, 290/290 trades), 91 tests, an
independent Free Pi implementation audit (**ACCEPT**), and a runtime safety
checklist. The original C2 book, the staging Adaptive and gold books, the
collector and the staging deployment (`cbf4dee`) were not touched.

Research findings you should know:

* **Adaptive Pro is downgraded to INSUFFICIENT_EVIDENCE by the completed
  730-day baseline.** The 365-day +0.737 R was the last of four folds; over two
  years the frozen strategy earns +0.094 R (PF 1.12, bootstrap P(E≤0) 39.8 %,
  three of four folds negative, 6 of 22 months positive), and June 2026 alone
  is 76 % of the 365-day R. Its staging paper book is preserved unchanged; no
  rule or new book is proposed. A pre-registered monthly profit lock was
  tested and is **not supported**: once a trade's R is booked on exit (an
  earlier run credited it at entry, a look-ahead bug caught and fixed), +10 R
  moves June's share only 57.3 % → 56.5 % and +5 R cuts it to 51.6 % only by
  losing 2.77 R out of sample. No lock enabled.
* **C2 Funding Tailwind's negative quarter** (Jun–Sep 2026) was a whipsaw that
  hit the whole C2 family (baseline also negative). The funding filter beats
  the baseline in every regime cut for the short-only book (7/7).
* A new mechanism, **Volatility Expansion 4H**, survives costs, all 20 pairs,
  all folds and a second venue (+0.197 R, PF 1.36 over 730 days; holdout only
  +0.048; doubled cost +0.156, 3× cost +0.115) — a candidate with **no**
  forward book yet; it needs its own implementation audit before one is
  created.
* **Open-interest divergence** is limited to a 180-day Gate pilot: the
  pre-registered hypothesis was rejected (−0.054 R); the OI-build control
  (+0.160 R, recent 90 d +0.017) is an unconfirmed lead.
* **Correction found during audit follow-up:** the mechanism-family tools
  charged zero funding because of a millisecond/nanosecond timestamp bug
  (`pd.Timestamp(int_ms)` → 1970). Fixed and rerun: verdicts unchanged, but
  the portfolio Volatility Expansion rows changed (adds return/drawdown rather
  than diversifying). A later continuation audit also found 10/20 Binance
  funding caches were only 365 days and silently charged zero funding on 324
  early trades; full 730-day caches were fetched, a fail-closed coverage gate
  added, and all mechanism/robustness/portfolio/overlay results rerun. All
  numbers in this handoff are post-correction.
* **New continuation candidate (V18-CONT-1):** adding the settled funding
  tailwind filter (carry ≥ +5 bp at entry, pre-registered, fixed threshold) to
  Volatility Expansion 4H gives n=328, +0.479 R, PF 2.07, dev +0.496, holdout
  +0.412 (67 trades), 20/20 pairs, 4/4 folds, doubled cost +0.440 and MC
  P(E≤0)=0.0 % / DD95 19.3 %. It is a **PROMISING_RESEARCH_CANDIDATE** but a
  post-hoc overlay after seeing V18 results; no forward book and no live change.
* Momentum breakout, trend retest, RSI2 mean reversion and funding divergence
  were rejected or had too few trades; Supply & Demand stays retired.

Deliverables: `V18_STRATEGY_MASTER_REPORT.md`,
`FORWARD_PAPER_TRADING_STATUS.md`, `STRATEGY_COMPARISON_REPORT.md`,
`STRATEGY_EXPERIMENT_LEDGER.md`, `INDEPENDENT_STRATEGY_AUDIT.md`,
`WORK_PROGRESS.md` and this handoff. No promotion, no live trading, no risk
change.

### V18 audit and acceptance

**Independent audit:** Free Pi GLM 5.3 Flash (`free_unlimited`, `tools/freepi_audit.py` round `research_r1`) returned **ACCEPT (with conditions)** on `e44b02c`. The report is appended as the V18 round in `INDEPENDENT_STRATEGY_AUDIT.md`; evidence is in `research/external_tech/evidence/v18/research_audit_r1/`.

**Method disclosed:** repeated tool-assisted Free Pi attempts were cut mid-run by the provider's `hourly_ceiling` (Free Pi spare capacity currently grants only ~1–2 completions per hour), so the accepted round is a one-completion evidence-dossier review: the auditor executed no commands in that pass and marked execution checks UNVERIFIED. The orchestrator reproduced them during the cycle on the audited engine commit and checked scope at handoff (parity 850/321/290, 91 paper tests, empty `core/config.yaml` diff, staging `cbf4dee`, line-level check of all millisecond→timestamp conversions, all seven services active, 0 closed forward trades in the new books). The audit did **not** qualify or promote any strategy.

**Conditions carried to the next gate:** (a) retain a standalone pre-start sandbox artifact for the next forward cycle; (b) line-level funding-fix confirmation (performed in the orchestrator closure notes); (c) foreground the VOL bootstrap `dd_p95 ≈ 59 %` risk flag (stated in master §6 and the ledger); (d) no candidate is qualified until the 100-closed-trade forward floor is met.

**Earlier defects caught and fixed during the cycle:** the mechanism-family tools' millisecond/nanosecond timestamp bug that silently charged zero funding (fixed, all studies and portfolio rerun; verdicts unchanged); the Adaptive monthly-lock simulator's entry-time booking look-ahead (fixed to book R on exit; lock now NOT SUPPORTED); the 730-day fold computation that dropped the max-entry trade (fixed to include all trades); and the unfunded Golden Oil portfolio stream (replaced with `gold_executable_funded.json`, verified per instrument against `gold_qualification.json`).

### V18 continuation — policy integration, baseline correction, new candidate (2026-12-15)

- **Free Pi policy:** `14beed6` integrated as `02a1864` on
  `research/strategy-v6`; only the three allowlisted server-verified
  `free_unlimited` models can be selected; no auto paid fallback; account-level
  capacity blocks stop with `retry_after` and no retry loop. `17` policy tests
  pass.
- **Research:** complete 730-day funding coverage correction (V18-CORR2; 10/20
  caches had 365d only; fail-closed coverage gate added; all verdicts
  unchanged). New pre-registered overlay **V18-CONT-1** (Volatility Expansion
  4H + funding tailwind, carry >= 5 bp): n=328, +0.479 R, PF 2.07, dev +0.496,
  holdout +0.412 (67), 20/20 pairs, 4/4 folds, doubled cost +0.440, MC
  P(E≤0)=0.0%, DD95 19.3% → **PROMISING_RESEARCH_CANDIDATE** (post-hoc overlay;
  no forward book, no live change).
- **V16.7 monitoring baseline:** corrected without touching historical reports;
  new `v16-7` window/baseline (`cbf4dee`) and `v16_7_report.json` config;
  historical 30-file witness unchanged. Details:
  `V16_7_MONITORING_BASELINE_CORRECTION.md`.
- **Post-reset credit verification (corrected):** baseline after the
  2026-12-16T00:00Z refill was 4,000 credits / $0.40 remaining, $0 spent,
  `credit_usd=0`. Three tiny probes returned HTTP 200 with immediate zero
  delta, but a subsequent 10-minute independent audit (78 requests on
  `glm-5.3-flash`) showed `remaining_credits_today` 4000→2228 (**−1772
  credits**), `remaining_usd_today` 0.4→0.222773,
  `spent_usd_today`→0.177227697, `request_count_today` 3→81. Conclusion:
  `free_unlimited` **does consume the free daily allowance** while positive and
  serves on spare capacity after it reaches zero; purchased `credit_usd` and
  premium/bonus credits stayed 0. The earlier tiny-probe "zero consumption"
  claim is withdrawn and corrected in reports/evidence.
- **V18 independent execution audit completed — ACCEPT:** single attempt on
  `glm-5.3-flash` (`free_unlimited`), rc 0, 583.5 s, report
  `V18_EXECUTION_AUDIT.md` + `research/external_tech/evidence/v18/execution_audit_r1/`;
  all four areas PASS, 1 MEDIUM + 4 LOW findings, no CRITICAL/HIGH. MEDIUM C-2
  mitigated with per-file 30-file SHA-256 witness
  `research/external_tech/evidence/v16_7_historical_witness_sha256.json`.
  Audit made no source changes; policy tests 17 passed; `core/`/`config.yaml`
  unchanged.
- **Still pending:** first green V16.7 daily report completes 2026-12-16T17:57Z
  (timer ~18:07Z); no strategy qualified, no forward book started and no live
  change.

### V19 — autonomous strategy & product qualification (2026-12-16)

- **New paper book started:** Volatility Expansion 4H + Funding Tailwind running as isolated research-only `vizhi-vol-fund-paper` (state `/home/ubuntu/vol-fund-paper`, mode 700/state 600, PID 3747083) at commit `13fe839` on `research/vol-funding-v1`, after parity **357/357**, 127 paper tests, independent implementation audit **ACCEPT conditional** and independent closure **ACCEPT**. Existing 7 services/positions/risk untouched and PIDs unchanged; no live/real-money/production change. Service is 0 open/0 closed after 2 cycles; not qualified.
- **Research:** causal gate-first correction V19-CORR1 **n=357 +0.4483 R PF 1.978** (dev +0.462, holdout +0.395, folds 4/4, doubled cost +0.4096, DD95 21.0%, months 14/24 = 58.3%, 19/20 pairs positive, LONG negative −0.0899). Genuinely unseen 2019–2024 validation **PASS**: n=436 +0.1408 R PF 1.254, 4/5 years positive, all trend/vol buckets positive, beats unfiltered baseline; caveats smaller edge, 2021 negative, 41% active months. Improvement trials (carry 1bp, short-only, ATR 0.80) all **REJECTED out-of-sample**. Portfolio at same risk limits: adding vol_funding reduces return and raises DD; no allocation/risk increase. C2 variants' no accepted trades was a young book + one signal short 0.1131 bp; second signal accepted 04:00Z, no bug, no loosening.
- **Playwright CLI QA:** official Microsoft `@playwright/cli` 0.1.26 verified, Chrome-for-Testing installed; reusable skill `.agents/skills/playwright-cli-qa/SKILL.md`; isolated disposable QA env and final run **48 page records / 0 problems / 0 overflow / 0 bad API responses**, screenshots+short trace in `research/external_tech/evidence/v19/playwright_qa/`. Three confirmed defects fixed with regression tests in separate worktree (`bd5e705`, cherry-picked `bf5aa25`): paper equity return calculation, admin mark-email-verified endpoint, billing Request Live single clean request.
- **Credits:** strict Free Pi allowlist; actual daily allowance remaining **769/4000** ($0.076925) at 06:18Z, purchased `credit_usd=0`; no paid model/credit; one GLM overload attempt stopped without retry.
- **Consolidated report:** `V19_CONSOLIDATED_REPORT.md`; ledger `STRATEGY_EXPERIMENT_LEDGER.md` V19 rows; monitoring snapshot `research/external_tech/evidence/v19/forward_status.json`.
- **Pending:** verify first green V16.7 24h report after 18:07Z and append to report/progress; no live promotion or risk/config change.

### V19 — V16.7 window verdict and monitoring (2026-12-17)

- **V16.7 `20261215T1757Z-24h` report = FAIL**, single reason `baseline C2 continuity missing`. The runtime window was green (97/97 samples, 0 gaps/restarts, verify ok, integrity ok, C2 1045.6977→1070.6499, maxDD 0.906%); the defect was the baseline capture: the `release_baseline` CLI recorded `c2={}`. Report fail-closed behavior worked as designed; the FAIL is preserved, not re-labelled.
- **Fixed** in `/home/ubuntu/edge-report-v16-1` `3737743` (pushed `ops/release-evidence`): `--c2-state` required, snapshot validated, unreadable/incomplete C2 fails closed without writing, deploy path uses same reader, 10 regression tests; `test_v16_2_missing_evidence.py` 44 passed. New baseline `baseline-20261217.json` captured 2026-12-17T10:19:28Z and config repointed. **First valid V16.7 24h report due 2026-12-18T18:09Z** (today's 18:09Z run exits 2 incomplete, by design).
- **Monitoring 2026-12-17T10:20Z:** all 8 services active. `c2_original` 3140 cycles, equity 1035.80 (+29.30 realised, 5 open/8 closed, PF 6.76); `c2_ft` 3 open/0 closed (−4.78 open); `c2_short` 3 open/0 closed (−5.06 open); `vol_funding` 336 cycles, 2 accepted/2 rejected, 1 open/1 closed (BTC short stop −1.031 R/−$5.16), equity 997.17, health ok, max DD 0.45%. Staging Adaptive 11 closed −0.9903, two Gold shorts open. No strategy qualified; no real-money/production/config/risk change.
- **Host maintenance:** unattended-upgrades (libpython3.12) + needrestart restarted all eight services at 06:49:13–25Z; no reboot, state persisted, cycles continued, no trades lost.

### V20 — verified V16.7 windows, C2 drawdown diagnosis, unseen validation, monitor fix (2026-12-20)

- **V16.7 windows PASS:** `20261217T1019Z-24h` (`8591454`) and `20261218T1019Z-24h` (`bfbe9e1`) both PASS on `ops/release-evidence`; 97/97 samples, 0 missing/failed/gaps/restarts/duplicates, service identity unchanged, host reboot false, verify/integrity ok, fingerprint only expected funding-row growth. C2 window changes −14.5444 (maxDD 2.187%) and −24.9548 (maxDD 2.505%). Historical `20261215T1757Z-24h` remains FAIL history. Third window `20261219T1019Z-24h` due 2026-12-20 18:09:52Z — pending.
- **C2 drawdown investigation:** mark-to-market peak 1070.6499 → trough 996.2974, −$74.3525 / −6.945% over 2.50 days; 12 closed trades since peak (8 Stop Loss, 4 Time), all SHORT, realised −$19.9841 / −3.7882 R; balance is unrealised-gain giveback; max closed losing streak 4; trailing 8 entries stopped. Historical 730d baseline maxDD −46.45 R / streak 26; unseen baseline maxDD −39.45 R / streak 29. No defect; **no rule/filter/risk change**.
- **V20 unseen validation (pre-2024, 8 pairs, pre-registered):** adapter 850/850, 0 mismatches, 0 overlap. **E1 PASS** n=1833 +0.0724 R PF 1.118 maxDD −39.59 R; **E2 PASS** n=657 +0.1137 R PF 1.192 maxDD −22.91 R; **E3 PASS** n=589 +0.0736 R PF 1.122 maxDD −32.89 R; **E4 FAIL** n=567 +0.0651 R PF 1.106 (does not beat baseline +0.0724 R). No strategy promoted; E4 rejected; E2/E3 caveats negative 2020 and ETH/LTC cuts.
- **Monitor false alert fixed (not deployed):** 2026-12-19T16:49:26Z one-sample `customer_heartbeat` alert from `(age_s or 1e9)` treating 0.0 as missing; fixed on `fix/v20-monitor-heartbeat-zero` @ `217609c` with `age_within()` + 3 regression tests; targeted suite 57 passed.
- **VOL transient degradation:** one cycle at 2026-12-19T20:00:10Z `ATOM/USDT:USDT: invalid OHLCV`, recovered next cycle, no restart/state/trade loss, `funding_unresolved=0`.
- **Forward snapshot 2026-12-20T14:34Z:** all 8 services active, monitor heartbeat ok (468 samples, 0 critical/missed, no restart); C2 original 4053 cycles/996.2974/18 closed; C2 FT 1569/959.2511/8; C2 short 1568/959.2575/8; VOL 1250/984.5757/3; staging Adaptive 11 closed −0.9903, Gold two XAU shorts, cumulative 100.0110, unrealised null (no mark feed).
- **Tests:** V20 research + V19 QA/policy targeted 25 passed; monitor-fix targeted 57 passed. No paid credits/models; no production/live/real-money/config/risk/strategy change. Consolidated report `V20_CONSOLIDATED_REPORT.md`.

### V21 — pre-registered breadth and portfolio exposure trials (2026-12-20)

- **V21 pre-registration** (`7eb85f4`) fixed four trials before replay: T1 C2-BREADTH, T2 VOL-FUND-BREADTH, T3 PORTFOLIO-CORR (`correlation_limit=0.8`, 30 closed 4h bars), T4 PORTFOLIO-SAMESIDE (`same_side=1`), staged dev → holdout → unseen with no tuning. Data: 20-pair 730d and 20-pair pre-2024 unseen (8 core + 12 fresh pairs); funding audits 20/20 complete, zero overlap; six adapter parity checks 0 mismatches before results.
- **All four trials REJECTED_AT_DEV** (holdout/unseen not evaluated per pre-registration): T1 dev cand n=1141 +0.0086 R PF 1.013 vs base n=1381 +0.0225 R PF 1.034 (expectancy/PF fail); T2 dev cand n=218 +0.4023 R PF 1.846 maxDD −16.83 R vs base n=284 +0.4620 R PF 2.021 maxDD −15.75 R (expectancy/PF/maxDD fail); T3 dev cand +21.337 %/DD 16.830 %/ratio 1.268 vs base +38.077 %/DD 17.374 %/2.192 (return retention & ratio fail, 432 correlated rejections); T4 dev cand +12.956 %/DD 12.534 %/ratio 1.034 vs base (return retention & ratio fail, 695 same-side rejections). No rescue tuning.
- **Reference comparison** (`reference_comparison.json`): existing books full/365d, monthly/cost-stress, V19 portfolio cases, 365d daily-R correlations recorded (c2_ft vs c2_short 0.963; c2_ft vs vol 0.215; vol vs gold 0.179; adaptive vs gold 0.175).
- **V16.7 third window `20261219T1019Z-24h` = FAIL** solely from the known one-sample `customer_heartbeat` false alert (`age_s=0.0`), committed/pushed `ec1983b` on `ops/release-evidence`; FAIL kept as history. Two prior windows remain PASS.
- **Monitor fix** `fix/v20-monitor-heartbeat-zero` @ `217609c89213b613a447c8b2ef3288ca46e57294`: targeted tests re-run **57 passed, 2 warnings**; staging deployment proposal `V20_MONITOR_FIX_STAGING_PROPOSAL.md` prepared for owner approval — **not deployed**.
- **Forward snapshot 2026-12-20T19:43Z:** all 8 services + report timer active; monitor heartbeat 19:34:27Z ok (488 samples, 0 critical/missed, no restart); C2 original 4115 cycles/996.2974/18 closed/PF 0.922; C2 FT 1631/959.2511/8; C2 short 1630/959.2575/8; VOL 1312/984.5757/3; all health ok, 0 open, funding_unresolved 0; staging Adaptive 11 closed −0.9903, Gold two XAU shorts, heartbeat 19:43:08Z, unrealised null (no mark feed). No strategy qualified (100-trade floor unmet); no production/live/real-money/config/risk/strategy/paper-state change; no paid credits.
- **Tests:** `tests/test_v21_breadth.py` (7 new) + `tests/test_v20_research.py` → **11 passed**; monitor-fix targeted **57 passed**. Consolidated report `V21_CONSOLIDATED_REPORT.md`.
- **Owner decision requested:** approve or decline the monitor-fix staging deployment in `V20_MONITOR_FIX_STAGING_PROPOSAL.md`. No live promotion or risk/config change is proposed.

### V22 — root-cause investigation and master improvement plan (2026-12-21)

- **Scope:** investigation/audit only; no strategy, experiment, architecture, config, risk, paper-state or service change. Base `a82c162`, branch `research/v22-root-cause`, worktree `/home/ubuntu/edge-v22`.
- **Evidence delivered:** `V22_ROOT_CAUSE_INVESTIGATION_REPORT.md`, `V22_MASTER_IMPROVEMENT_PLAN.md`, `research/external_tech/evidence/v22/ROOT_CAUSE_EVIDENCE_MATRIX_V22.md/.json` (23 rows), `AUDIT_REGISTER_V22.md/.json` (103 rows → 13 families, 309 source hashes), `EXTERNAL_RESEARCH_V22.md` (R1–R25), `data/dataset_manifest.json` + `trade_inventory.json`, `DATA_QUALITY_AUDIT_V22.md/.json`, `FORWARD_TRADE_REPLAY_V22.md/.json`, `FORWARD_PARITY_V22.md/.json`, `STAGING_TESTNET_AUDIT_V22.md/.json`, `forward_paper_snapshot.json`, and reproducible `tools/v22_*.py`.
- **Root cause:** no engine/parity/execution/data/funding defect explains forward losses. Exact parity 34/34 C2 + 3/3 VOL trades and 11/11 filtered events; 1m replay 48 trades 0 errors, 28/28 mainnet stops touched first, 0 gap-through/ambiguous; Binance 19/19 complete, funding reconciles max diff 4.7e-05 USD. Forward window was a broad rally (BTC +8.93 %, ETH +17.61 %) with all 37 closed C2/VOL trades SHORT; historical edge is modest, short/regime-concentrated and selected through 103 trials; sample far below 100-trade floor. No book qualified; no decay proven.
- **Confirmed issues (staging/monitoring only):** CD-01 staging uses Binance Futures testnet market data (`use_testnet: true`; 11/11 testnet replay match, 10/11 mainnet; AVAX #2 TP→SL); CD-02 monitor `age_s=0.0` false alert fix `217609c` still not deployed; CD-03 staging has no mark feed (unrealised null, XAU open users 2/3).
- **Forward snapshot 2026-12-21 05:49Z:** all 8 services + timer active; c2_original 4236 cycles/996.2974/18 closed (all SHORT, 9 SL/9 Time, sumR −0.5185); c2_ft 1752/959.2511/8 (8 SL, sumR −8.2069); c2_short 1751/959.2575/8 (8 SL, sumR −8.2068); vol_funding 1433/984.5757/3 (3 SL, sumR −3.0921); all healthy, 0 open, funding_unresolved 0; staging Adaptive 11 closed −0.9903, fees 0.5046, 3 TP/8 SL; unrealised null.
- **Owner decisions requested:** D-V22-01 adopt master plan; D-V22-02 deploy monitor fix per proposal; D-V22-03 staging testnet policy (recommended: declare staging ops/testnet-only and exclude from strategy evidence; any mainnet migration separately approved); D-V22-04 staging mark handling. **No implementation done; no production/live/real-money/config/risk/strategy/paper-state change; no paid credits.**



### V22 P0/P1 implementation (2026-12-21)

- **Decisions executed:** D-V22-01 plan adopted; D-V22-02 monitor fix `217609c` deployed 06:10:53Z (only `vizhi-stability-monitor` restarted; trading PIDs unchanged); D-V22-03 Option A staging labelled `staging_ops_testnet_only` and excluded from strategy evidence; D-V22-04 staging unrealised P&L explicitly `unavailable` with per-position reasons (never fabricated/zero/complete).
- **P0:** monitor deploy verified (`P0_4_MONITOR_FIX_DEPLOYMENT.md`, expected one-sample restart alert then recovery); staging all-books audit (`staging_all_books_audit.md`); canonical trial ledger + pre-registration template + `v22_trial_register_check.py` (`ok:true`, 103 entries/13 families, 24 binding IDs); refreshable read-only forward refresh + observability/drift check (`forward_refresh_status.md`, `observability_check.md` `ok:true`; 37 closed mainnet trades, 0 open, funding_unresolved 0, parity/replay covered 37/37, services active).
- **P1:** reusable data-quality gate PASS (19 pairs, 104 files, 223,263 rows, 0 missing/duplicate/misaligned/OHLC/hash errors, 3,979 funding events); statistical validation (PSR/DSR/BH-FDR/CSCV PBO, cost stress); portfolio/risk tools ported (portfolio bootstrap, MTM, sequential monitor, regime diagnostic); descriptive market-condition study (n=37; corrected 2026-12-21 T0/P23 for causal bar alignment; P23 causal study supersedes; no rule/experiment); external research R26–R32 added.
- **Tests/audit:** new V22 tests 14 passed; targeted related suite 102 passed; full suite **1859 passed, 16 skipped, 31 subtests passed in 298.06s**; separate read-only audit `tools/v22_p0_p1_audit.py` **46/46 PASS** (`research/external_tech/evidence/v22/INDEPENDENT_AUDIT_V22_P0P1.md`); `v22_forward_refresh.py --replay` 5 commands rc=0, 37/37 parity+replay. **No strategy qualified** (37 vs 100 floor); **P2 items remain deferred awaiting separate owner approval**; no production/live/real-money/config/risk/strategy/paper-state change; no paid credits.

### P2-3 investigation — regime, short-bias and trade-quality evidence (2026-12-21)

Owner approved P2-3 investigation only; no strategy correction implemented; no strategy/risk/config/paper-state/service/production/live change.

- **Pre-registration:** `evidence/p23/P23_PREREGISTRATION.md` @ `2665185` before analysis; addenda 01–05 (`f583490`, `851159e`, `8f4489e`, `ccf0c9c`, `797f20d`).
- **Data:** 20 Binance USD-M pairs 2019-09..2026-12 unified verified panel, 1,063,442 1h bars, 133,082 funding events, 0 gaps/duplicates/OHLC/NaN/hash errors, 20/20 boundary fetches/funding complete; manifest `evidence/p23/data_manifest.json` PASS. Parity exact same-source C2 850/321/290/850 + VOL 357/357 (0 diffs >1e-8).
- **Evidence:** per-trade MFE/MAE/giveback/capture/regime CSVs for C2/VOL/Adaptive/Gold-Oil/S&D/forward/staging ops; `side_bias_summary.md`, `REGIME_SUMMARY_P23.md`, `TRADE_QUALITY_SUMMARY_P23.md`, `FORWARD_QUALITY_P23.md`, `STATISTICS_P23.md`.
- **Key conclusions:** predominantly SHORT is mechanical from frozen trend rules + funding gate (C2 gate 88.1% SHORT, VOL gate 92.8% SHORT; C2 raw 57.8% SHORT; Adaptive committed balanced; forward 37/37 SHORT in 2026 bear context) not a parity/execution defect. 5/16 primary causal regime tests BH-significant; C2 baseline/Adaptive CIs include 0; costs thin. Giveback large (C2 baseline 33.3%/15.7% reach ≥0.5R/≥1R then ≤0; forward 43.2%/13.5%, 28 stops/0 TP/0 gap-through). Forward 37 closed: −0.541R, PF 0.303, maxDD 27.7R, CI includes 0; causal low-vol 27 −1.027R vs high 8 +0.729R. Legacy S&D negative; Gold/Oil actual 81 +0.319R CI includes 0 (paper-only). V22 descriptive lookahead defect corrected (P23-CD1; original preserved, V22 script/evidence regenerated).
- **External research:** R33–R71 in `EXTERNAL_RESEARCH_P23.md`; `COMPARISON_MATRIX_P23.md`; actual OSS source/licence/commit inspection metadata `oss_metadata_p23.json`; no external code copied/adopted; vectorbt Commons Clause/backtesting.py AGPL rejected for product.
- **Deliverables:** `CONFIRMED_WEAKNESSES_VS_UNCERTAINTY.md`; `P23_CORRECTION_PLAN.md` (T0–T7 recommendations only, **NOT IMPLEMENTED**); `P23_FINAL_REPORT.md`; tests `tests/test_p23_investigation.py` 8 passed; targeted combined 22 passed; full suite **1867 passed, 16 skipped, 31 subtests passed in 372.28s**, exit 0. **Next owner decision:** accept P2-3 evidence/correction plan; keep freeze/four paper books running; authorize any future pre-registered trial separately (fresh/unseen/forward data + all gates); P2-1/P2-2/P2-4..P2-7 deferred; no live/real-money.

### V23 autonomous mode & T0 corrections (2026-12-21)

- **Owner acceptance:** P2-3 evidence accepted; T0 corrections implemented; T1–T4 independent investigation enabled in isolated worktrees; no strategy/risk/config/paper-state/service/production/live change; no paid usage.
- **V22 lookahead resolved:** causal closed-bar/hold-window fix in `tools/v22_market_condition_study.py`; evidence regenerated; original preserved; V22/P23 docs/defect ledger consistent (`tests/test_v22_market_condition_causal.py`; V22 audit 46/46).
- **FreePI native CLI:** `/usr/bin/free-pi-cli` 0.6.41, signed-in Free Unlimited verified for DeepSeek V4.1 Flash 1214 (primary) and GLM 5.3 Flash (reviewer); native `/usage` credit 0, bonus 1,000, free 4,000/4,000 unchanged across controlled probes; evidence `research/external_tech/evidence/autonomous/freepi_native_verification.json/.md`; no FreePI API/key/custom endpoint/OpenCode API.
- **Runner:** `tools/freepi_native.py`, `tools/vizhi_autonomous_runner.py`, `tools/v24_fetch_fresh_data.py`, `FRESH_DATA_SPEC.json`, tests 6 passed; service `vizhi-autonomous-research.service`; state `/home/ubuntu/vizhi-autonomous`; checkpoints pushed to `research/v23-autonomous`; alerts/progress in `research/external_tech/evidence/autonomous/`. T1–T4 queue sequential pre-register→GLM review→commit→fresh data→implement→independent review→auto-reject/owner gate; monitoring mode if fresh data insufficient; pause AI on model/credit issue while paper monitoring continues.
- **Next checkpoint:** see `research/external_tech/evidence/autonomous/PROGRESS_REPORT.md` and runner state; owner approval still required before any candidate promotion or strategy change.

#### V24-T1 pre-registration and fresh data (2026-12-21 16:00 UTC)

- T1 pre-registered at `871954f` (sha256 `138cc1c8…7d4f7`) before any fetch; GLM review PASS no required changes; BTC 4h context-only authorized; fresh unseen T1 manifest `ac2c25a5…babd` (8/8 pairs, 467,313 1h bars, 63,076 funding events, BTC context 15,926 4h bars, zero data-quality errors).
- Runner parser/copy-back/funding pagination defects fixed and tested; erroneous auto-reject withdrawn and documented; honest failed results auto-reject with no retry/tuning. Next: implementation → independent reproduction → auto-reject/owner gate; T2–T4 queued. No strategy/config/risk/paper-state/service change.

#### V24-T1 result — honest auto-reject (2026-12-21 16:27 UTC)
- T1 fixed experiment on fresh unseen data (`result.json`, `T1_RESULT.md`, `17528e8`): **REJECT** (C2 arm fails expectancy/PF/drawdown/stability/cost/MTM/multiplicity; VOL arm passes return/risk/stability/halves/cost/MTM/bootstrap but fails pre-registered multiplicity: BH2 adj p=0.3188, DSR=0.0151). No tuning/retry; ledger decision `3ba761e`. Tests 10 passed; parity/causality/truncation pass. T2 pre-registration running next; T3/T4 queued; paper monitoring active; no live/config/risk change.

### CREDIT GUARD PAUSE — 2026-12-21 19:05 UTC (ACTION REQUIRED)
- Native FreePI CLI free-credit balance dropped **4,000 → 3,885** (−115 free credits) during T3 implementation; `credit_remaining=0` and `bonus_remaining=1,000` unchanged. Controlled native `/usage` recheck confirmed (evidence `research/external_tech/evidence/autonomous/CREDIT_DROP_INVESTIGATION_20261221.json`).
- Per owner requirement, **AI research is PAUSED** (`paused_credit_violation`), T3 implementation was stopped, no further AI calls were made, and T3 sandbox is preserved uncommitted at `/home/ubuntu/vizhi-autonomous/sandboxes/T3/implementation-65800956`. Runner continues monitoring-only checkpoints/paper alerts; T4 not started.
- Completed: T1/T2 pre-registered, run on fresh unseen data, honestly auto-rejected (no tuning); T3 pre-registered `84cb921`, fresh data `884aa03b…fcaf`; T0/V22 fixes, native driver, runner, tests, docs/evidence committed/pushed on `research/v23-autonomous`. Paper services/books active, unchanged.
- Owner next action: verify/restore Free Unlimited zero-credit access; decide whether to resume/retry/abandon interrupted T3 and start T4. No promotion/candidate exists; no live/strategy/config/risk/paper-state change made.

### Final pause verification — 2026-12-21 19:09 UTC
- Runner user service `vizhi-autonomous-research.service` active in monitoring-only `paused_credit_violation` (cycle 22, checkpoint 19:07:46 UTC); no native CLI session or AI prompt active; restart-safety bug fixed (`d7fce63`, test added). Post-pause native `/usage`: free 3,885/4,000, credit 0, bonus 1,000 unchanged for both models after the pause (evidence `CREDIT_RECHECK_AFTER_PAUSE.json`). Targeted tests 18 passed. Paper services/books active; no candidate/promotion; owner action required before resuming AI research.

### V24-T3 credit attribution, isolated verification & attached resume result — 2026-12-22 18:50 UTC
- **Attribution:** 2026-12-21 19:05Z −115 free credits (4,000→3,885) came from a concurrent non-VIZHI SK Player `free-pi-cli` session's `web_search` tool call at 18:59:41Z (`cost_usd 0.011550000` = 115.5 credits; CLI 0.6.41 charges server tools to daily allowance even on Free Unlimited models). VIZHI T3's 59 DeepSeek V4.1 Flash calls used local tools only (0 server tools, 0 credits). Same SK session's second `web_search` on 2026-12-22T11:19Z re-created the 3,885 balance after UTC reset. Evidence: `research/external_tech/evidence/autonomous/CREDIT_ATTRIBUTION_20261222.json/.md`.
- **Isolated verification:** both allowed models (`deepseek-v4.1-flash`, `glm-5.3-flash`) showed Free Unlimited, passed `PI_NATIVE_OK` probes, and native `/usage` balances were unchanged (3,885/4,000 free, credit 0, bonus 1,000; deltas 0) on 2026-12-22 18:38–18:39Z. Evidence: `freepi_native_verification_20261222.json`. Guard unchanged.
- **Resume & T3 result:** runner support added (`912092a`) for sandbox resume overlay + `RESEARCH_DONE` marker + latest-sandbox preservation on new credit trips; tests 10 passed. T3 resumed from preserved checkpoint and reproduced deterministically; **13/13 tests passed**, credits unchanged after resume (`CREDIT_RECHECK_AFTER_T3_RESUME_20261222.json`). T3 fixed experiment honestly **REJECTED** (`59c7a18` evidence, `24807c8` decision; failed `vs_baseline_return`, `chronological_halves`, `regime_context`, `multiple_testing`, `portfolio_risk`; candidate +0.0865R/PF 1.1881/maxDD −37.38R vs baseline +0.1110R/PF 1.1844/maxDD −51.39R).
- **State:** T1/T2/T3 rejected; T4 queued next; no candidate/promotion; no strategy/config/risk/paper-state/live change; paper monitoring active. Evidence committed/pushed on `research/v23-autonomous`, `research/v24-t3`, and ledger.


### 

V25 Research Reset — 2026-12-23 (all 3 hypotheses REJECTED; experiments stopped)

- **Process:** audited all historical failures (103 V22 rows / 13 families + V24 T1–T4 = 107; T4 reporting correction resolved, verdict REJECTED unchanged), independent academic/OSS research, max 3 new non-duplicate hypotheses selected, each pre-registered before data fetch: commit `d5909e0` + locked hash record `5c1367c`; GLM 5.3 Flash native CLI review required 2 correction cycles then **VERDICT PASS** (review 3); validation data fetched only after commit; single fixed evaluation; clean-room verifier `verification_v25.json` parity true; each of the 4 native CLI V25 stages verified unchanged (4000/4000 free, credit 0, bonus 1000; delta 0; no server tools); a final no-prompt recheck at 10:39Z read 3769/4000 because the concurrent SK session made 2 web_search calls at 10:36:41Z (2×115.5=231 credits, exact match 4000→3769); V25 native CLI consumption was 0 credits (see V25_FINAL_CREDIT_CHECK.json).
- **Validation data:** 12 new unseen Binance USD-M pairs (`STRK, ONDO, TAO, MEME, XLM, EGLD, ETHFI, LDO, PENDLE, JTO, CKB, NOT` vs USDT; zero pair-token matches in prior VIZHI worktrees/config), 391,256 1h bars, 71,051 funding rows, 0 missing/duplicate/OHLC/NaN/funding-boundary errors; window `2025-01-06..2026-12-22` (715 daily buckets), cutoff `2026-12-22T00:00Z`, 7bps/side + all settled funding, 2x/3x stress, 1x gross, seeds fixed. Manifest file SHA `fd183597…`, canonical self-hash `88b49a50…`; both recorded.
- **V25-H1-SESSION-MOMENTUM** (intraday first-hour→last-hour momentum): **REJECT**. n=8458 trades, total net -101.36%, PF 0.6337, Sharpe -5.332, maxDD 103.73%; 0/8 quarters positive; both sides negative; failed G2–G8; G1/G9/G10 pass.
- **V25-H2-XS-FUNDING-CARRY** (weekly cross-sectional long 3 lowest-funding / short 3 highest-funding equal-weight factor, 102 weeks): **REJECT**. Total net +143.09%, PF 2.260, Sharpe 2.164, maxDD 12.04%, 7/8 quarters positive, both legs positive, pair concentration 26.4% — passed G1–G6, G9, G10, but **failed G7 risk** (calendar-day stationary bootstrap P(DD>=15%)=0.4636 >0.10) and **G8 multiple testing** (DSR=0.0 at n_trials=110; BH q=0.0048 passes, PBO=0.00). Rejected, not tuned.
- **V25-H3-VOLSHOCK-REVERSAL** (1h 3σ + 2× median quote-volume shock, 4h contrarian hold): **REJECT**. n=2602 trades, total net -77.24%, PF 0.7115, Sharpe -2.372, maxDD 83.09%; same-event CONTINUATION benchmark positive (+16.53%, Sharpe 0.515); failed G2–G8; G1/G9/G10 pass.
- **Benchmarks:** NO_TRADE 0%; BUY_HOLD −108.08% (Sharpe −0.653, maxDD 131.8%); ALWAYS_LONG_SESSION −99.52% (Sharpe −3.716); STATIC_LS −20.46% (Sharpe −0.510); CONTINUATION +16.53% (Sharpe 0.515).
- **Decision:** no candidate qualified; honest failure report `research/external_tech/evidence/v25/V25_FAILURE_REPORT.md` and `RESULT_V25.json`; **stop new experiments**. Binding rejections extended: `V25-H1-SESSION-MOMENTUM`, `V25-H2-XS-FUNDING-CARRY`, `V25-H3-VOLSHOCK-REVERSAL`. No strategy/config/risk/paper-state/service/production change; paper monitoring continues unchanged; no production/live/real-money action. Evidence pushed on `research/v25-reset`; T4 correction on `research/v24-t4`; validator fix `e5e9815` on `research/v23-autonomous`.
