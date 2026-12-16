# V18 Continuation Report — Free Pi Policy Integration, Execution Audit Preparation, Research Continuation and V16.7 Monitoring Baseline

**Base:** accepted V17 `c8aad40`, V18 branch `research/strategy-v6`, deployed staging
`cbf4dee` (V16.7), paper-engine repo `edge-research-v4` at `00b36f0`.
**Scope:** integrate the verified Free Pi policy fix, correct the stale V16.7
monitoring baseline, continue research on the existing cached data, monitor all
paper books, verify credits after the daily reset, and complete the pending
independent execution audit when capacity permits. No deployment, strategy,
risk-limit, position or live/production change was made.

## 1. Free Pi policy integrated into the active V18 workflow

`fix/freepi-model-policy` commit `14beed61b4e7e77269a55168d91358c16444046a`
was cherry-picked cleanly as `02a1864` on `research/strategy-v6`.

- `tools/freepi_audit.py` and `tools/freepi_provider.mjs`: strict three-id
  server-verified `free_unlimited` allowlist (`glm-5.3-flash`,
  `deepseek-v4.1-flash`, `particle`); extra free-unlimited, `free`,
  `premium_only` and legacy ids rejected; disallowed `--models` refused before
  any request; no automatic paid fallback.
- Account-level/time-based server limits (`hourly_ceiling`, `global_cap`,
  `rolling_cap`, `queue_wait`, `concurrent*`, `daily_cap`) now stop immediately
  and record `retry_after`; they are not retried in a loop. Per-model capacity
  may fall through once to another allowlisted model.
- Added `tools/freepi_credit_check.py`; policy tests pass (`17 passed`).
- Earlier 2026-12-15 audit evidence remains in
  `research/external_tech/evidence/freepi_model_audit/` and
  `FREEPI_MODEL_USAGE_AUDIT.md`.

## 2. Complete-funding correction for V18 mechanisms (V18-CORR2)

While extending the research, the continuation review found 10 of 20 Binance
funding caches (`APT`, `ARB`, `ATOM`, `BCH`, `DOT`, `INJ`, `NEAR`, `OP`,
`SUI`, `TRX`) held only the last 365 days. 324 early trades in the 730-day
mechanism stream therefore had missing funding history and were silently
charged zero funding on those pairs.

- Fetched the full public 730-day funding history for all 20 pairs from Binance
  USD-M: **2,196 events per pair**, `2024-12-14T00:00Z` → `2026-12-15T16:00Z`
  (`mechanisms_funding_coverage.json`, updated `data_manifest.json`).
- Added a fail-closed funding coverage gate to `tools/v18_mechanisms.py`: every
  pair must start at/before the first closed bar, end at/after the last bar
  close, and have ≥98 % of expected 8 h settlements; otherwise the run exits
  non-zero (no silent zero funding).
- Reran mechanisms, robustness, portfolio and the new overlay on complete-funding
  data. Corrected numbers (all verdicts unchanged):
  - MOM_BREAKOUT n=1926 +0.010 R PF 1.01, holdout −0.062 → REJECTED.
  - TREND_RETEST n=1714 −0.027 R PF 0.96, holdout +0.091 → REJECTED.
  - VOL_EXPANSION n=1203 +0.197 R PF 1.36, dev +0.248, holdout +0.048 (303),
    20/20 pairs, 4/4 folds (+0.331/+0.073/+0.358/+0.048), doubled cost +0.156
    PF 1.27 (3× +0.115 PF 1.19), MC P(E≤0)=0.5 %, DD p95 59.2 % at 1 % risk,
    Gate 180 d cross-check n=126 +0.134 PF 1.24 → **PROMISING_RESEARCH_CANDIDATE
    (weakening; no forward book)**. Risk flag re-stated: 59 % DD p95 at 1 % risk.
  - MEANREV_RSI2 n=777 −0.073 R PF 0.70, holdout −0.104 → REJECTED.
  - FUNDING_DIVERGENCE n=31 +0.060 R PF 1.10, dev +0.124, holdout −0.546 (n=3)
    → **INSUFFICIENT** (holdout negative, too few).
- Portfolio VT/other rows unchanged (VOL alone +22.4 % / DD 11.7 % after exit
  timestamp fix). `V18_STRATEGY_MASTER_REPORT.md`,
  `STRATEGY_COMPARISON_REPORT.md`, `STRATEGY_EXPERIMENT_LEDGER.md`,
  `WORK_PROGRESS.md` and `FINAL_OWNER_HANDOFF.md` updated with the corrected
  numbers and a `V18-CORR2` correction row.

## 3. New research continuation (V18-CONT-1)

**Pre-registered before running** (`tools/v18_vol_funding_overlay.py`): test the
fixed V17 C2 settled-funding tailwind threshold (`carry = −side × last settled
rate ≤ entry_ms ≥ +0.00005`) as an overlay on the committed VOL_EXPANSION_4H
trade stream. No parameter sweep; same entries/exits; causal funding lookup;
fail-closed if funding missing; gate fixed (full and holdout expectancy > 0,
PF ≥ 1.20, stationary-bootstrap P(E≤0) ≤ 0.10, ≥60 % of four span folds
positive).

Result: **CANDIDATE** (`research/external_tech/evidence/v18/vol_funding_overlay.json`):

| Metric | Unfiltered VOL | VOL + funding tailwind |
|---|---:|---:|
| Trades (730 d) | 1203 | **328** |
| Expectancy | +0.197 R | **+0.479 R** |
| Profit factor | 1.36 | **2.07** |
| Development exp (n) | +0.248 | **+0.496 (261)** |
| Holdout exp (n) | +0.048 (303) | **+0.412 (67)** |
| Folds positive | 4/4 | **4/4** (+0.612/+0.280/+0.686/+0.412) |
| Pairs positive | 20/20 | **20/20** |
| Doubled-cost stress | +0.156 PF 1.27 | **+0.440 PF 1.95** |
| MC P(E≤0) / DD95 at 1 % risk | 0.5 % / 59.2 % | **0.0 % / 19.3 %** |
| Win rate / max DD R | 42.4 % / −34.1 R | **52.7 % / −16.8 R** |

**Decision:** `PROMISING_RESEARCH_CANDIDATE` only — the overlay was conceived
after the base V18 mechanism results were seen, so the Jun–Dec 2026 holdout is
not a fresh reserved split for this overlay rule; it needs independent
forward/paper evidence. **No forward book started, no implementation change,
no live promotion** (starting one requires its own implementation audit first).

## 4. V16.7 monitoring baseline corrected without touching historical reports

The active report timer still pointed at `v16_3_report.json` with the V16.3
baseline (`937f4b9`), so V16.7 (`cbf4dee`) reports failed on service identity,
host reboot and `running commit differs from the baseline deployment`.

- Created a new isolated V16.7 evidence window
  `/home/ubuntu/edge-staging/evidence/v16-7/stability` (monitor restarted once
  on the new drop-in at 2026-12-15T17:57:25Z; services engine/web/C2/collector
  not restarted).
- Captured the V16.7 baseline read-only at 17:57:30Z for deployed `cbf4dee`
  with current active services/PIDs, collector PIDs, DB counts/fingerprint,
  current boot id and C2 snapshot; validated clean. This is a **forward**
  baseline, not a reconstruction of the 2026-12-14 deployment instant
  (disclosed).
- New report config `deploy/v16_7_report.json` (committed/pushed on
  `ops/release-evidence` as `a59599ff69e36149406da9c8613e6464e06c523a`), report
  service ExecStart updated, monitor and self-check drop-ins added additively
  (`v16-7-window.conf`), timer aligned to 18:05Z daily (next valid report
  2026-12-16 ~18:09Z).
- Historical preservation: 30 witness files in V16.2/V16.3 baseline/report
  trees verified byte-identical before/after (0 changed, 0 missing). The V16.3
  baseline hash `01461cec…` and historical reports are untouched. The report
  worktree's pre-existing uncommitted `summary.json` metadata writes were left
  untouched and not staged.
- Details: `V16_7_MONITORING_BASELINE_CORRECTION.md` and
  `research/external_tech/evidence/v16_7_monitoring_baseline_correction.json`.

## 5. Paper-trading books monitoring (snapshot 2026-12-15T17:56Z)

All seven services active; positions/strategies/risk unchanged.

| Book | Cycles | Equity | Open | Closed | PF / notes |
|---|---:|---:|---:|---:|---|
| C2 original (`vizhi-c2-paper`) | 2655 | 1045.6977 | 4 | 6 | PF 4.201; created 2026-12-06 |
| C2 funding tailwind (`vizhi-c2-ft-paper`) | 171 | 1000.00 | 0 | 0 | 0 filtered; running since 03:47Z |
| C2 short-only (`vizhi-c2-short-paper`) | 170 | 1000.00 | 0 | 0 | 0 filtered; running since 03:47Z |
| Staging `1/adaptive` | — | — | 0 | 6 | realised +4.3891 |
| Staging `2/gold_oil`, `3/gold_oil` | — | — | 1 each | 0 | positions preserved |
| Staging heartbeat | 17:56Z | — | — | — | active |

(Exact values are in `research/external_tech/evidence/v18/forward_status.json`
after the final snapshot.)

## 6. Free Pi credit verification after the 2026-12-16T00:00Z reset

Verified with a positive refreshed allowance (`raw/post_reset_baseline.json`,
`post_reset_credit_check.json`, `raw/post_reset_after_execution_audit.json`,
`evidence.json` §post_reset_verification / `post_reset_after_execution_audit`):

- Baseline after reset (00:00:18Z): `remaining_credits_today=4000`,
  `allowance_credits=4000`, `remaining_usd_today=0.4`, `spent_usd_today=0`,
  `credit_usd=0`, premium/bonus 0, `request_count_today=0`, `lane=standard`.
- One minimal request per allowlisted model via
  `tools/freepi_credit_check.py`: GLM 5.3 Flash 200 (1.6 s, `PI_VERIFY_OK`),
  DeepSeek V4.1 Flash 200 (1.1 s), Particle-1 200 (1.8 s). Immediate
  before/after deltas for each probe: credit fields **0**, `request_count_today`
  +1 each (total 3), tokens +149 prompt / +44 completion.
- **Correction after real workload:** the immediate tiny-probe zero delta did
  **not** prove zero marginal credit cost. The subsequent independent execution
  audit made 78 additional requests on `glm-5.3-flash` (`free_unlimited`) and
  `/me/stats` at 00:12Z showed `remaining_credits_today` 4000 → **2228**
  (**−1772**), `remaining_usd_today` 0.4 → **0.222773**, `spent_usd_today` 0 →
  **0.177227697**, `request_count_today` 3 → **81**, prompt tokens
  149 → 4,487,785, completion tokens 44 → 29,303. Purchased `credit_usd` and
  all premium/bonus fields stayed **0**, and `blocked` was null.
- **Result:** after the reset, `free_unlimited` requests consume the **free
  daily allowance** (1,772/4,000 credits, $0.1772; 2,228 remained) but consume
  **zero purchased or premium/bonus credits**. The earlier "zero credit
  consumption" wording is withdrawn and corrected in `FREEPI_MODEL_USAGE_AUDIT.md`
  §8. No paid purchase, no paid API/model, no quota bypass and no retry loop.

## 7. V18 independent execution audit — completed, ACCEPT

The pending execution audit was run through `tools/freepi_audit.py` immediately
after the reset on the final V18 continuation commit `7e602f4`, using the first
allowlisted model `glm-5.3-flash` (`free_unlimited`):

- Single attempt, rc 0, 583.5 s (00:01:25Z → 00:11:09Z), 24,633-byte report,
  `blocked: null`, no retry/fallback needed; policy strict allowlist active
  (`glm-5.3-flash`, `deepseek-v4.1-flash`, `particle`).
- Report: `V18_EXECUTION_AUDIT.md` and
  `research/external_tech/evidence/v18/execution_audit_r1/V18_EXECUTION_AUDIT.md`
  (plus meta, attempt log and session JSONL in the same evidence dir).
- **Verdict: ACCEPT** across all four areas: (A) strict Free Pi policy and
  credit evidence, (B) V18-CORR2 complete funding + independently recomputed
  V18-CONT-1 overlay numbers, (C) V16.7 baseline correction and historical
  preservation, (D) scope/paper-book/safety checks.
- Findings: 1 MEDIUM + 4 LOW, no CRITICAL/HIGH. MEDIUM C-2: the historical
  witness JSON listed counts and two anchor hashes but not per-file hashes;
  mitigated by a new per-file SHA-256 addendum
  `research/external_tech/evidence/v16_7_historical_witness_sha256.json`
  (30/30 unchanged against the pre-change witness). LOW: dated V17 audit
  retains pre-correction VOL number (preserved history); future baselines
  should include c2-ft/c2-short in service-identity gate (C-1); server
  `spent_usd_today` meter behaved differently across the reset boundary
  (recorded truthfully); repo-wide pytest collection needs the project venv.
- The audit made no source changes and no live API calls of its own; the
  orchestrator reran/validated policy tests (`17 passed`) and kept
  `core/`/`config.yaml` untouched (`git diff c8aad40..HEAD -- core config.yaml`
  empty). First green V16.7 daily report is still future (timer 2026-12-16
  ~18:07Z) and is not claimed.

## 8. Paper-trading books — continued monitoring

`/tmp/opencode/v18_paper_watch.jsonl` samples every 25 min from 18:08Z
through the reset; all seven services stayed active, all books preserved their
cycles/positions/risk, original C2 moved from 4 to 5 open positions (equity
peaked/marked 1051.87 at 00:11Z, 5 open/6 closed, PF 4.201), both new C2 books
remain at 0 closed/0 open and equity 1000 (cycles 246/245). The final snapshot
is in `research/external_tech/evidence/v18/forward_status.json` / `.md`; the
staging paper books keep the two gold positions and Adaptive 6 closed +4.3891.
No interference with strategy/risk/service state.

No paid credits purchased, no paid API/model used, no production deployment, no
real-money trading.
