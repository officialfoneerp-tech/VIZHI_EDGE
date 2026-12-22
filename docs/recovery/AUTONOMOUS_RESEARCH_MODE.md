# VIZHI EDGE — Continuous Autonomous Research & Monitoring Mode (V23)

Status: enabled 2026-12-21 (UTC) · Branch: `research/v23-autonomous` ·
Owner scope: accept P2-3 research evidence; proceed with T0 evidence
corrections; independently investigate T1–T4 in isolated research
environments; keep paper monitoring/services running; pre-register every
experiment; auto-reject failed experiments; do not repeat rejected
approaches or weaken acceptance criteria; stop for owner approval before any
promotion.

## Strict boundaries
- No modification of running strategy rules, frozen strategies
  (`core/supply_demand*.py`, `core/adaptive_strategy.py`), `config.yaml`,
  risk limits, paper balances/state, deployed `/home/ubuntu/edge`, production
  or live/real-money systems.
- No experimental strategy deployment, no real-money orders, no paid APIs or
  credits. Only free resources and verified Free Unlimited native CLI models.
- Stop for owner approval before promoting any candidate.
- Software tests alone are never success evidence: candidate review requires
  independent reproducible trading evidence on fresh unseen data.

## Models and native CLI policy
- **Primary research agent:** DeepSeek V4.1 Flash 1214 (`deepseek-v4.1-flash`).
- **Secondary verification/reviewer:** GLM 5.3 Flash (`glm-5.3-flash`).
- Interface: existing authenticated native `/usr/bin/free-pi-cli` (v0.6.41)
  directly on the VPS, driven through its native interactive TUI/session
  workflow inside an isolated bubblewrap sandbox + private tmux socket.
- **No** FreePI API/HTTP client, API key, custom endpoint, provider extension
  or OpenCode API integration is used by autonomous mode. `tools/freepi_audit.py`/
  old HTTP probes are historical and **not** used by the autonomous runner.
- Only the named primary/reviewer models are allowed, and only while the
  native CLI header labels them `Free Unlimited: limited time`. Particle-1 is
  visible in the native Free Unlimited group but is not used by the runner
  (strict primary/reviewer allowlist).
- Every task captures native `/usage` before/after. If `credit`, `bonus`, or
  free-credit fields change, or the Free Unlimited label/model disappears, AI
  research pauses and only local paper monitoring continues; an alert is
  raised. Never use `/buy-credits`, `/redeem`, `/update`, `/spend-bonus-credits`,
  premium/credit-only models, or paid fallback.
- **Shared-account / server-tool caveat (2026-12-22):** Free Unlimited covers
  model inference only. Server-side tools (`web_search`, `docs_lookup`,
  `generate_image`, etc.) consume the daily free allowance first, then credits,
  even on free models (CLI 0.6.41 source). On 2026-12-21T19:05Z the guard
  detected `4,000 -> 3,885` (-115) during T3 implementation; attribution
  evidence (`research/external_tech/evidence/autonomous/CREDIT_ATTRIBUTION_20261222.json`)
  shows a concurrent non-VIZHI `free-pi-cli` session (`/home/ubuntu/SK`)
  issued one `web_search` tool call at 18:59:41Z with `cost_usd 0.01155`
  (=115.5 credits), while T3's 59 `deepseek-v4.1-flash` calls used only local
  tools and consumed zero credits. Isolated native probes for both allowed
  models then verified Free Unlimited headers, `PI_NATIVE_OK` replies, and
  unchanged credit/bonus fields (`3,885/4,000`, credit 0, bonus 1,000).
  The guard remains unchanged; any other session using a billed server tool
  can still pause VIZHI research.
- **Resuming an interrupted implementation:** after verified attribution and
  owner authorization, put the preserved sandbox path in the experiment's
  `resume_sandbox` state field and return status to `running`. The runner
  seeds a fresh clean sandbox with only allowed preserved research files
  (locked prereg/manifest/review excluded), requires the `RESEARCH_DONE`
  marker instead of trusting an already-present `result.json`, and records
  the latest sandbox on any new credit-guard trip.

## Privacy / sandbox
- Runner `/home/ubuntu/vizhi-autonomous` holds state, isolated runtime HOMEs,
  sandboxes, public-data cache and logs; not committed to git.
- Each model task runs under bubblewrap: host `/home`, `/tmp`, `/mnt`,
  `/media`, `/opt`, `/srv`, `/run`, `/var` are hidden; only the isolated task
  workdir (rw), isolated runtime HOME (rw), read-only public data
  (`/tmp/data/fresh`), VIZHI venv and frozen research code are visible.
- Runtime HOME contains only a 0600 copy of the native CLI's own sign-in
  credentials (consumed by the CLI; its built-in credential guard blocks agent
  tools from reading credentials/Agent Drive), non-secret config/consent,
  and no secret-vault/sessions from other projects. Agent Drive onboarding is
  declined (`answer: no`). Public fd/rg binaries are copied to avoid startup
  downloads. Account email is redacted from captured evidence.
- Workdir is a sanitized copy without `.git`, `.env`, databases or live paper
  directories. Agent changes are copied back only if they match the allowed
  research paths; forbidden strategy/config/risk/paper/live paths reject the
  task.

## T0 evidence corrections (accepted from owner)
- `tools/v22_market_condition_study.py` + V22 evidence corrected for causal
  closed-bar BTC context (`ts + 4h <= entry_ms`) and hold window
  (`entry_ms <= ts < exit_ms`); original non-causal artifact preserved at
  `research/external_tech/evidence/p23/V22_market_condition_study_original_non_causal.*`.
  V22 report/P2-3 row, WORK_PROGRESS, FINAL_OWNER_HANDOFF, RESEARCH_DEFECT_LEDGER
  and P23 reports updated consistently. Regression tests:
  `tests/test_v22_market_condition_causal.py`.
- P2-3 accepted as evidence; P23 correction plan T1–T4 are now investigation
  queue items only, not implementation/promotion approvals.

## T1–T4 autonomous investigation queue
Each task runs in its own git worktree/branch `research/v24-t1` .. `research/v24-t4`
(derived from `research/v23-autonomous`), with a disjoint fresh unseen pair
group defined in `research/external_tech/evidence/v24/FRESH_DATA_SPEC.json`
(8 unused Binance USD-M perps each, not in P23 20-pair panel or prior
V4/V18/V19/V21 universes; cutoff 2026-12-15 00:00Z; 7 bps/side + settled
funding; fail-closed data gate). Fresh raw data stays under
`/home/ubuntu/vizhi-autonomous/public-data/<task>` and is not committed; the
validated SHA-256 manifest is committed on the task branch after the
pre-registration commit.

Stages (checkpointed in `/home/ubuntu/vizhi-autonomous/state.json`):
1. `prereg_draft` (primary DeepSeek): writes pre-registration only, no data
   analysis/result, following `EXPERIMENT_PREREGISTRATION_TEMPLATE.md`;
   must not repeat binding rejections (`V21-T1..T4`, `V19-IMP-1..3`,
   `V20-C2-E4`, `DERISK`, `CORR-0.8`, `XASSET`, M1–M3/H4–H5/H6/H7,
   CARRY-8H/7D, SD-V1/V2/U/RJ) or manipulate gates.
2. `prereg_review` (reviewer GLM): independent review of template, leakage,
   duplicate rejected approach, fresh-data disjointness, gate strength,
   feasibility; writes `VERDICT: PASS|REJECT`. One revision cycle allowed
   before pre-registration commit; failure auto-rejects the task.
3. Commit+push pre-registration BEFORE fresh data fetch/analysis.
4. `data`: runner fetches/validates fresh public Binance USD-M data keyless
   (`tools/v24_fetch_fresh_data.py`), fail-closed; if insufficient/unavailable
   -> global `monitoring_insufficient_data` mode (no results manufactured;
   retried after 6h while paper monitoring continues).
5. `implementation` (primary DeepSeek): implements the fixed pre-registered
   experiment/rules in new `tools/v24_*`/`tests/test_v24_*` and writes
   `result.json`/`RESULT.md`/`REPRODUCE.md` on the fresh data only; pre-reg
   hash and manifest hash locked; no rule/config/risk/paper changes; no
   parameter sweep.
6. `review` (reviewer GLM): independently reruns reproduction/tests on fresh
   data, checks hashes/gates/costs/funding/DSR/PBO/BH/bootstrap/MTM and writes
   `VERDICT` + `INDEPENDENT_REPRODUCTION`. If any gate/reproduction/review
   fails, automatic REJECT, recorded in task branch + ledger, no retry of the
   rejected approach; next task. If all pass -> `candidate_pending_owner`,
   alert, no promotion/deployment until owner approval.
7. After T1–T4 are processed or all rejected, runner enters monitoring mode
   and continues read-only paper monitoring/availability checks; no invented
   results.

## Runner, checkpoints, recovery, alerts
- `tools/vizhi_autonomous_runner.py` under systemd user service
  `vizhi-autonomous-research.service` (`Restart=always`, bounded retries,
  single-instance lock, atomic state updates). State dir
  `/home/ubuntu/vizhi-autonomous`; logs `runner.log` + `events.jsonl` +
  `alerts.jsonl`.
- Progress checkpoints committed+pushed to `research/v23-autonomous` under
  `research/external_tech/evidence/autonomous/PROGRESS_REPORT.md` and
  `progress.json`; alerts in `ALERTS.md`/`alerts.jsonl`; task branches/reviews
  pushed to origin. Push failure raises warning and retries next checkpoint;
  no force-push.
- Paper monitoring read-only checks all 8 services + report timer active,
  each mainnet book health/equity/closed/open/funding_unresolved, and monitor
  heartbeat; never starts/stops/restarts services or modifies paper state.
- Recovery: corrupt state backed up and recovered; lock prevents concurrent
  runners; systemd restarts runner; stale worktrees/sandboxes reused/cleaned;
  unfinished stages resume from persisted state. Fresh-data retries/backoff
  bounded. Provider limits pause AI; paper monitoring continues.
- Native verification evidence:
  `research/external_tech/evidence/autonomous/freepi_native_verification.json/.md`
  (CLI 0.6.41; DeepSeek V4.1 Flash 1214 and GLM 5.3 Flash both Free Unlimited;
  usage before/after unchanged: 4,000/4,000 free credits, 0 credit remaining,
  1,000 bonus remaining; no credit/bonus consumption; probes returned expected
  markers in isolated sandbox).

## Owner approval gate
Any validated candidate is marked `candidate_pending_owner` only; the runner
stops AI research/keeps paper monitoring until explicit owner approval.
Implementation of strategy changes, risk changes, config changes, deployment,
live promotion or real-money trading is prohibited without separate explicit
owner approval.
