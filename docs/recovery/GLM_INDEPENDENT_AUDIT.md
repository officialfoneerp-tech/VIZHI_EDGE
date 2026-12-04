# GLM INDEPENDENT AUDIT — FULL REPORT

Date: 2026-12-05 · Auditor: GLM 5.3 Flash (independent) · Branch `recovery/production-v2`
Baseline audited: `c5ac7a2` · Final verified: this branch's HEAD (see `WORK_PROGRESS.md`)

## 0. Scope and method

Five-hour independent audit of VIZHI EDGE, continued from the Codex
independent audit (`audit/codex-independent-v1`, audited source `c5ac7a2`,
42 findings, 40 regression cases). Work performed:

1. Reproduced the baseline (1243 passed at `c5ac7a2`, MariaDB staging).
2. Probed financial integrity with malformed inputs; traced every settlement
   path (paper close, live reconciliation, funding, DailyStats).
3. Audited the risk engine, exchange execution parity, API security, strategy
   research pipeline, test quality (mutation testing), database/migrations,
   monitoring, and the dependency tree.
4. Imported all 40 Codex regression cases preserving IDs and assertions
   (37 runnable + 3 MariaDB-only), fixed every feasible confirmed finding,
   and re-ran everything to green.

## 1. What was found and fixed (summary)

Full register with per-finding evidence: `GLM_DEFECT_REGISTER.md`.

- **Financial settlement** — closes are idempotent conditional transitions
  (F01); reconciliation books the fills' own quantities (VWAP exit, lifecycle
  gross, fee basis from fills) instead of the last fill price over a possibly
  reduced row (F03/F05); settled signed funding enters the realized close
  (F13); a failed close leaves the row OPEN and retried, never partially
  cleaned up (F09); DailyStats increments are atomic upserts (F02).
- **Protection and recovery** — a confirmed fill with a failed DB promotion
  is protected immediately from the pending row's intent (F15, critical);
  cross-strategy pair ownership is enforced for every strategy at the engine
  boundary (F12, critical); the resume sweep owns break-even replacement
  orders (F10); a bracket verifies its stop-id write before claiming
  protection (F11).
- **Risk** — live peak-drawdown uses marked equity including open loss (F06);
  the total stop-risk cap is dynamic and fail-closed (D6).
- **Research integrity** — replay timestamps are observable times (R01);
  stops and targets gapped through at an open fill at the open in both
  replay loops, the gold/oil lab and gold/oil paper management (R02, R05,
  R09); the Adaptive leader window is joined by closed timestamp (R03);
  funding cost and coverage canonicalise settlements (R04, R07); the
  walk-forward forwards its warmup (R08); holdout slices bound both ends
  (R11); candle caches cannot serve expired bars (R10); the day rolls before
  a timestamp's settlements so the daily-loss brake sees midnight losses
  (R06); malformed financial inputs fail closed everywhere (D1–D5).
- **Platform verification** — MariaDB-only defects surfaced and fixed
  (`bot_state.value` TEXT, V05/V06); entry-risk telemetry publishes for the
  primary strategy (V03); approval fingerprints cover the shared risk
  implementation (V04); restores fail loudly when unverifiable (V02);
  payment grants are retryable (F16); the load-test probe asserts outcomes
  (V01); "enabled" and "alive" are separated in the bot panel (V07).
- **Dependencies** — conflicts resolved (ccxt 4.5.96, cryptography 50.0.2,
  aligned transitive pins); `pip check` clean; the resolved 76-package tree
  scanned: **0 known vulnerabilities** (V08/V09).
- **Evidence corrections** — Gold/Oil doubled-cost claim corrected (two
  instruments miss the PF ≥ 1.5 gate; fees only, no funding/slippage — R12);
  Adaptive replay numbers annotated as carrying unquantified leader leakage
  until re-run (R03); load-test scope caveat recorded (V10).

## 2. Verification passes

- Full suite: **1325 passed / 0 failed / 31 subtests** with MariaDB staging
  and the disposable audit schema (all 40 Codex regression cases included).
- Mutation testing: funding sign flip caught by 5 tests; order-amount
  round-UP mutant caught by 7 tests (both restored cleanly, `git diff` clean).
- Research artifacts: `docs/recovery/research_artifact_hashes.txt` re-verified
  (28 entries, 0 mismatches); gold/oil artifact regenerated under the
  corrected execution semantics and confirmed **identical** to the committed
  one.
- Strategy evidence: Adaptive concentration reproduced independently from raw
  trades (+25.78 R, top-2 ≈ 99.8 %); 12k/3k overlap quantified (32 % of
  trades inside the window — not independent samples); Gold/Oil reproduced to
  4 decimals before and after the R05 fix.
- API probes: 12 tests (malformed bodies, no tracebacks, no cross-account
  rows, admin isolation) — all pass.
- Secrets: final diff scanned (credential patterns) — clean; `.runtime/`,
  credentials and owner data never committed.

## 3. Verdicts

| Verdict | Status | Basis |
|---|---|---|
| **SOFTWARE_RELEASE_READY** (paper, no live keys) | **YES** | 1325/0/31 green with MariaDB staging; 42/42 Codex findings addressed (39 fixed+verified, 3 partially fixed with the remainder stated); dependency tree clean; no secrets in the repo. |
| **PAPER_TRADING_READY** | **YES** | Funding accounting, total stop-risk cap, idempotent settlement, recovery replay and pair ownership all fixed and test-pinned; the forward paper runner runs on the fixed code with prior records preserved (0 forward trades — not manufactured). |
| **STRATEGY_RESEARCH_VALIDATED** | **NO — claims corrected, candidates remain PAPER_ONLY** | Gold/Oil: positive expectancy on 2 venues × 2 instruments survives doubled *fees*, but 2/5 miss the PF ≥ 1.5 doubled-cost gate, funding/slippage unmodelled, n = 9–23. Adaptive: concentration reproduced (top-2 ≈ 100 %); committed replay numbers carry unquantified leader leakage until re-run (R03); 12k/3k overlap 32 %. Momentum and carry remain rejected. No profitability is claimed beyond what the committed data shows. |
| **LIVE_TRADING_READY** | **NO** | No authenticated testnet/production keys exercised, no external penetration test, no owner sign-off, and the lifecycle registry currently holds no `APPROVED_FOR_LIVE` strategy. Release verdict: **HOLD deployment and live trading**, unchanged from the Codex audit. |

## 4. Externally blocked items (unchanged)

- VPS/SSH access, authenticated testnet keys, external penetration test,
  human pixel-level UI review (the vision tool cannot read this workspace's
  screenshots; DOM-measured evidence stands in).
- Forward paper record still empty — no trades manufactured to fill it.

## 5. Recommended next steps

1. Re-run the Adaptive source-data replay through the corrected leader join
   (R03) to quantify or clear the leakage before any Adaptive claim is cited.
2. Add funding + slippage to the gold/oil lab's cost gate (R12) and re-run
   the doubled-cost gate on all-in costs.
3. Implement the multi-table restore manifest (V02) and a serial-loop
   benchmark (V10).
4. After owner authorization only: deployment and live-trading checklist
   (keys, allowlist, pen test, lifecycle approval).
