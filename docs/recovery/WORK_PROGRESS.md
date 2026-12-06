# WORK PROGRESS — VIZHI EDGE production recovery

Updated: 2026-12-04 (session 1, final)
Branch: `recovery/production-v2`
Base commit: `2f95934` (clean tree at start)
Verified tree: current HEAD (release package filename encodes the commit)

## Current work
- Baseline inventory and full test suite (3 pre-existing failures found).
- Fixing confirmed defects; building independent replay + real-client verification.

## Completed
- Workspace verified: `~/edge`, origin `VIZHI_EDGE.git`, branch `recovery/production-v2`, clean.
- Environment: Python 3.12 venv at `.venv` with `requirements.txt` + `pytest`.
- Baseline: `PYTHONPATH=.:tests .venv/bin/python -m pytest tests -q`
  → **1037 passed, 3 failed, 18 skipped** before fixes.
- Final: **1147 passed, 0 failed, 0 skipped, 31 subtests passed** (with `STAGING_DATABASE_URL`; 2 conditional skips without it) after all fixes.
- **D1 (fixed):** shipped `gold_oil.tp_pct` was tuned 10 → 6 in `config.yaml`
  (commit `2f95934`) but `config.example.yaml` and the shipped-config test were
  left at 10.0. Example synced, test updated, geometry test helper kept at 10.0
  so the 3%/10% formula is still verified independently of tuning.
- **D2 (fixed):** paper break-even was applied only AFTER scanning the whole
  price history, so a later bar was judged against the ORIGINAL stop. A trade
  that reached +1R, returned through entry and then hit target was booked as a
  full win; live (exchange stop already at entry) would have stopped at ~0R.
  `core/supply_demand.py:manage_paper` now applies break-even chronologically,
  from the bar after the trigger. New regression test
  `test_short_protected_at_break_even_is_stopped_when_price_crosses_entry`.
- **D3 (fixed):** duplicate `ExchangeHandler.place_take_profit_order`
  definition (the first was dead code shadowed by the second, with different
  Binance order semantics). Dead copy removed, live implementation unchanged.
- Added `tools/strategy_replay.py`: drives the REAL `SupplyDemand.check_entry`
  over historical Gate.io candles with the shipped fill/cost rules.
- Added `tools/live_client_verify.py`: real Binance + Gate.io public-client
  verification (OHLCV, clock skew, metadata, precision, min size, rate limit).
  Result: **17 PASS, 0 FAIL public; 8 BLOCKED authenticated/testnet checks**
  (no testnet keys — reported, never faked).

## Milestone: full strategy matrix, drawdown guard, MariaDB staging

- **20-pair independent replay (real `check_entry()`, identical costs/exits):**
  - S&D V1: 177 trades, 30.5 % win, **−0.212 R**, −37.5 R, PF 0.73, max DD
    −43.0 R, 15 consecutive losses. Both halves negative.
  - S&D V2: 59 trades, 37.3 % win, **−0.159 R**, −9.4 R, PF 0.77, DD −14.4 R.
    First half +0.5 R, second −9.9 R.
  - Adaptive: 68 trades, **58.8 % win**, **+1.046 R**, +71.1 R, PF 3.38, DD
    −5.3 R. Both halves (+39.0 R / +32.1 R) and both regimes positive.
- **Adaptive mode-filter A/B (8 pairs, same candles/costs):** filter on 30
  trades, +0.845 R, PF 2.69, DD −4.35 R; all modes 39 trades, +0.555 R, PF
  1.93, DD −4.89 R. The shipped filter is an evidence-backed improvement.
- Added `risk.max_drawdown_percent: 15` peak-to-trough entry hold (real and
  paper), `realized_pnl_curve()`, `peak_drawdown_limit_reached()`, 5 tests.
- Installed isolated MariaDB 10.11 staging, added `test_mariadb_staging.py`:
  migrations + users/settings/trades/signals + report + real
  `mysqldump`/restore round trip → **2 passed**.
- Started persistent paper forward runner on real public feeds: S&D V1 plus
  Adaptive. Latest checkpoint 122 cycles / ~2 h 4 m, 0 entries. Honest
  short duration; Adaptive is filtered by BTC ADX 32.9 < 35.
- Full suite: **1086 passed / 0 skipped / 0 failed / 31 subtests** with `STAGING_DATABASE_URL` (2 conditional skips only when it is unset).
- New evidence: `STRATEGY_MATRIX.md`, `/tmp/ve/matrix20_final.json`,
  `/tmp/ve/adaptive_ab.json`, `/tmp/ve/forward_session.log`.

## Milestone: funding, 5,000-bar extension, live-rule sweep, Adaptive frequency

- **Funding costs added** to `tools/strategy_replay.py` (Gate.io settled rates,
  charged after entry and at/before exit). 375 settlements per pair over the
  3,000-bar window; aggregate +0.043 R on V1, +0.056 R on V2, +0.405 R on
  Adaptive.
- **3,000-bar funded replay (20 pairs):** V1 −0.2119 R / PF 0.727 / DD
  −42.89 R; V2 −0.1597 R / PF 0.772 / DD −14.40 R; Adaptive +1.0401 R /
  PF 3.350 / DD −5.38 R.
- **5,000-bar funded extension (8 pairs):** V1 −0.2110 R (both halves
  −0.211); V2 +0.0246 R but halves −0.280/+0.329; Adaptive +0.9826 R, halves
  +1.476/+0.509, all regimes positive.
- **S&D V1/V2 sweep:** entry-at-near, TP 1.5/3.0, stop 0.5/1.0/1.5, ADX 20,
  zone score 65, trend EMA 100, long-only, and combinations. Every S&D
  variant that went positive on the full window reversed in the second half.
  **No live rule or parameter was changed.**
- **Adaptive low frequency quantified:** 80 raw setups in 11,000 bars; 55
  blocked by leader ADX, 1 by direction, 24 allowed. ADX 35 shipped beats
  30/25 on expectancy/PF (+0.845/2.69 vs +0.668/2.20, +0.640/2.12).
- Added `tests/test_funding_costs.py` (4 tests), `tools/sd_sweep.py`,
  `tools/adaptive_frequency.py`; `strategy_matrix.py` now includes funding.
- Full suite after changes: **1086 passed / 0 skipped / 0 failed / 31
  subtests** with MariaDB staging.

## Milestone: evidence pack, integrity tests, trend candidate

- Added `RESEARCH_EVIDENCE.md`, `STRATEGY_DISPOSITION.md`,
  `BACKTEST_INTEGRITY_AUDIT.md`, `ADAPTIVE_ENGINE_DESIGN.md`,
  `STRATEGY_VALIDATION_MATRIX.md`, `PORTFOLIO_RISK_REPORT.md`,
  `FORWARD_TEST_REPORT.md`, `SYSTEM_STATUS_AUDIT.md`.
- Added `tools/trend_candidate.py`: EMA-pullback trend continuation tested on
  the same candles/costs. 20 pairs × 3,000: **551 trades, −0.056 R, PF 0.92,
  DD −70.5 R**; 8 pairs × 5,000: **−0.191 R**, both halves negative.
  **REJECTED**, not registered.
- Added `tests/test_replay_integrity.py`: future bars do not change past
  trades; stop is taken before target in a bar printing both. **2 passed**.
- Full suite after all changes: **1086 passed / 0 skipped / 0 failed / 31
  subtests** with MariaDB staging.
- Documentation now separates SOFTWARE_RELEASE_READY from
  STRATEGY_RESEARCH_VALIDATED / PAPER_TRADING_READY / LIVE approval.

## Remaining work
- Owner decision: take Supply & Demand V1 off real money.
- Blocked: testnet keys (8 client checks), staging MariaDB (restore drill),
  VPS (install/update), production fills (exact loss reconstruction),
  pixel-level UI review.
- Do not merge `main` or deploy to production without owner approval.

## Confirmed defects
| ID | Severity | Status | Evidence |
|---|---|---|---|
| D1 | High (config drift) | fixed | `config.example.yaml`, `tests/test_gold_oil.py` |
| D2 | Critical (paper P&L overstates live) | fixed | `core/supply_demand.py`, new test |
| D3 | Medium (two order-path implementations) | fixed | `core/exchange_handler.py` |

## Modified files
- `core/supply_demand.py`
- `core/exchange_handler.py`
- `config.example.yaml`
- `tests/test_gold_oil.py`
- `tests/test_review_fixes.py`
- `tools/strategy_replay.py` (new)
- `tools/live_client_verify.py` (new)
- `tools/gold_oil_lab.py` (parameter sweep)

## Test results
- Targeted: `tests/test_review_fixes.py tests/test_paper_upgrades.py tests/test_gold_oil.py` → 44 passed.
- Full suite before fixes: 1037 passed / 3 failed / 18 skipped.
- Full suite after fixes: **1086 passed / 0 skipped / 0 failed / 31 subtests** with `STAGING_DATABASE_URL` (2 conditional skips only when it is unset).
- MariaDB staging integration: **2 passed** (real dump/restore).

## Blockers
- No real historical trade exports in the workspace → live-loss root cause
  cannot be reconstructed from actual fills; independent replay is used and
  the historical diagnosis is marked **incomplete**.
- No exchange testnet credentials → authenticated order/stop/partial-fill
  verification **BLOCKED**.

## Latest verified commit
- The release package filename encodes the commit it was built from
  (`dist/vizhi-edge-recovery-<commit>.tar.gz`); `git log -1` is the same
  commit. Full suite on that tree: **1086 passed / 0 skipped / 0 failed /
  31 subtests** with `STAGING_DATABASE_URL`. No push, merge or deploy.

## Exact next action
1. Owner decision: retire V1/V2 from real money (evidence says they are not
   repaired) or explicitly authorize a different strategy direction.
2. Keep Adaptive paper-only until a forward record with enough elapsed time
   and trades exists; the current forward book has no entries.
3. Supply testnet keys + a VPS host to clear authenticated order/stop and
   real install checks. MariaDB staging is done.
4. Approve or reject merge/deploy; nothing was merged, deployed or switched
   to live by this work.

## Milestone: real implementation of all 11 outstanding items

Date: 2026-12-04 · branch `recovery/production-v2`

- **Capital-constrained portfolio simulator** (`tools/portfolio_sim.py`) built
  on the real `slots_within_total_risk` / `fit_notional_to_margin` interfaces,
  same-side cap, chronological entries. Adaptive-only **+136.85 % / DD
  −5.96 %**; S&D V1 **−55.97 % / DD −59.33 %**; all three **−1.02 % / DD
  −40.65 %**. Aggressive 5 % book **−30.24 % / DD −67.63 %**; 10 % book
  +15.19 % / DD −62.28 % but non-monotonic. **Defaults not raised.**
- **9,000-bar history + untouched holdout:** added ~4,000 older hours; froze all
  rules; read oldest 2,000 h once. Adaptive holdout **+0.545 R/PF 1.90 (n=20)**
  then +0.771 R; S&D V1 +0.179 R then −0.281 R; V2 holdout **−0.245 R**. No
  rule changed. `HOLDOUT_REPORT.md`.
- **Adaptive stress:** doubled costs +0.969 R/PF 3.06; 1,000 block
  bootstraps p05 +0.489, P(exp≤0)=0.00; all four walk-forward folds positive.
- **Regime/routing research:** no routing rule adopted. `REGIME_RESEARCH.md`.
- **Persistent lifecycle registry:** `core/strategy_lifecycle.py` (DB
  `meta.strategy_lifecycle_v1`, 8 tests), admin GET/POST API, forced real-entry
  gate in `main.py`, existing positions still managed. Defaults: V1/V2
  REJECTED, Adaptive/gold-oil PAPER_TEST. `STRATEGY_LIFECYCLE.md`.
- **Legacy V2→V1 routing:** alias and engine-set regressions in
  `tests/test_legacy_strategy_attribution.py`; history never relabelled.
- **Honest runtime status:** `core/runtime_status.py` + `/api/runtime_status`
  + My Bot banner (8 tests); engine publishes Adaptive leader ADX so
  WAITING_MARKET_FILTER is real, not guessed.
- **Regression found and fixed:** holdout evaluator crashed on an empty
  "after" window; caught by `tests/test_holdout_eval.py` before release.
- Full suite: **1112 passed / 0 skipped / 0 failed / 31 subtests** with
  `STAGING_DATABASE_URL`. `compileall` clean; pyflakes has no new undefined
  names; bandit **0 HIGH** (the 17 MEDIUMs are dev temp dirs and constant SQL).
- No strategy promoted, no main merge, no production deploy, no real-money
  order.

## Milestone: independent source-review fixes

Date: 2026-12-04 · branch `recovery/production-v2`

- **Portfolio drawdown corrected:** each observation now compares equity to
  the peak *at that observation*; the maximum percentage is no longer diluted
  by a later, higher final peak. Simultaneous exits aggregate before the next
  entry is judged.
- **Mark-to-market portfolio:** open positions are marked to the last closed
  1h candle; equity is realized + floating P&L; shared free margin and
  per-trade sizing use marked equity. Realized-only mode is reported as
  `mtm=False`.
- **Drawdown guards:** `max_drawdown_percent` (15) and a sticky daily loss
  limit (10) hold new entries in the simulator; rejected counts are reported.
  Results recalculated:
  - Adaptive **+139.66 % / DD −12.72 %** (46 closed)
  - S&D V1 **−18.23 % / DD −20.01 %** (16 closed, 159 drawdown holds)
  - All three **+13.50 % / DD −18.33 %** (23 closed, 267 drawdown holds)
  - Aggressive 5 % **+45.66 % / DD −16.97 %**; 10 % **+32.10 % / DD −21.12 %**
  The earlier `−30.24 %/−67.63 %` aggressive figures came from the pre-fix
  simulator and are superseded.
- **Runtime status hardened:** missing, unreadable and future heartbeats now
  return `HEARTBEAT_MISSING`/`HEARTBEAT_INVALID`/`STALE` with entries blocked;
  engine-published daily-loss, streak and peak-drawdown holds return
  `BLOCKED_RISK`; the payload carries the actual limits. Unpublished live risk
  state fails closed.
- **Lifecycle strengthened:** promotion requires the platform owner, a
  non-empty reason, `confirm == strategy`, and version-bound evidence with all
  eight mandatory gates true. Writes use SQL compare-and-set; stale concurrent
  writers retry and cannot overwrite.
- **Suspension execution verified:** pending entries are cancelled and
  confirmed gone; a fill that landed first is promoted/protected; a failed or
  unconfirmed cancel keeps PENDING; open positions are still bracketed and
  managed while `can_enter=False`; no new entries are sent.
- **Regression:** `tests/test_portfolio_sim.py` (8),
  `tests/test_runtime_status.py` (13), `tests/test_strategy_lifecycle.py` (11),
  `tests/test_strategy_suspension.py` (4), plus the live-entry suite (87).
- **Full suite:** **1147 passed / 0 skipped / 0 failed / 31 subtests** with
  `STAGING_DATABASE_URL`.
- No main merge, no production deploy, no real-money order.

## Milestone: final targeted hardening

Date: 2026-12-04 · branch `recovery/production-v2`

- **Candle alignment:** candle timestamps are now treated as OPEN times. A mark
  becomes usable only at `open_time + bar_seconds`; the still-forming bar can
  no longer provide the close used for mark-to-market. Regression:
  `test_marks_use_the_last_closed_candle_not_the_still_forming_bar`.
- **Data completeness:** every pair with trades must have candles from its
  first entry to its last exit and no gap > 1.5 bars. Missing/incomplete data
  returns `validation_ok=False` with `data_errors`; the CLI exits **2** and
  prints `DATA INTEGRITY FAILED`. Results are written for inspection but are
  not called validated.
- **Risk freshness:** engine risk state now carries `published_at`; missing,
  future or >180 s stale risk state returns `BLOCKED_RISK`. Missing live risk
  state (no publisher) also fails closed.
- **Lifecycle evidence hardening:** promotion now requires the platform owner,
  matching live source SHA-256 (`code_sha256`), matching effective-config
  SHA-256 (`config_sha256`), version-bound gates with status `PASS`, and each
  gate backed by an existing artifact whose SHA-256 matches. Boolean-only
  evidence and path traversal are refused. Regression: 13 lifecycle tests.
- **Portfolio results regenerated** after the open-time shift:
  Adaptive **+139.66 % / DD −12.72 %**; S&D V1 **−18.23 % / DD −20.01 %**;
  all three **+13.50 % / DD −18.33 %**; aggressive 5 % **+45.66 % / DD
  −16.97 %**, 10 % **+32.10 % / DD −21.12 %**. All JSON `validation_ok=True`.
- **UI/staging:** 26-page browser audit re-run, problems=0; MariaDB 10.11
  staging tests **2 passed**.
- **Forward paper:** **259 cycles / 15,878 s (~4 h 25 m)**, 0 entries, equity
  100.0. Still not a forward record.
- **Full suite:** **1147 passed / 0 skipped / 0 failed / 31 subtests** with
  `STAGING_DATABASE_URL`.
- No production change, no main merge, no real-money order.

## Milestone: V3 strategy research and approval lifecycle

Date: 2026-12-04 · branch `recovery/production-v2`

- **Supply & Demand Unified candidate** (`core/supply_demand_unified.py`):
  V2 zone/structure engine + V1 near-edge entry + BOS confirmation + structure
  TP + stricter scores. 8p × 5k funded: 45 trades, **+0.0483R**, PF **1.078**,
  first half **−0.0346R**, doubled cost **−0.0866R/PF 0.877**. **REJECTED**;
  not registered, not routed, no account migrated.
- **VIZHI Momentum M1/M2/M3** (`tools/momentum_lab.py`): fixed, pre-registered
  rules, next-bar-open entry, 24-bar hold, funding. M1 −0.0459R/PF 0.950;
  M2 −0.0849R/PF 0.909; M3 +0.0790R/PF 1.095 but doubled cost −0.0455R/PF 0.950.
  **All rejected**; no momentum module registered or live-ready.
- **Approval invalidation:** approved rows now store `code_sha256` and
  `config_sha256`; engine and status verify them with `verify_code=True`. A
  code/config edit immediately holds new real-money entries until re-approval.
  Tested.
- **Risk-state freshness:** `published_at` required and ≤180s; missing, stale
  and future risk state returns `BLOCKED_RISK`. Tested.
- **Portfolio integrity:** MTM marks use open time + bar; incomplete pair data
  returns `validation_ok=False` and the CLI exits 2. Data hashes recorded in
  `DATASET_MANIFEST.md`; full suite **1147 passed / 0 skipped / 0 failed /
  31 subtests**.
- UI audit re-run (26 pages, 0 layout problems), MariaDB staging 2 passed,
  paper forward continuing (latest checkpoint 259 cycles / ~4h25m, 0 entries).
- No production change, no main merge, no deployment, no real-money order.


## Milestone: independent datasets + momentum integrity fixes

Date: 2026-12-04 · branch `recovery/production-v2`

- **Position sizing fixed:** momentum risk now uses ATR from the signal close,
  not the future entry candle. Regression test added.
- **Portfolio ownership fixed:** M1/M2/M3/H4/H5 signals are filtered through
  shared equity, max open positions, per-pair ownership, stop-risk, margin,
  exposure and drawdown guards before results are called a portfolio.
- **Funding fails closed:** empty/unavailable funding sets
  `funding_valid=False`, `validation_ok=False` and the CLI exits 2; unavailable
  funding is never silently charged as zero.
- **Extended independent data:** `tools/extended_dataset.py` built 20 Binance
  pairs × 12,005 1h bars and 20 Gate.io pairs × 9,005 1h bars with 0 gaps and
  0 duplicates, recorded in a SHA-256 manifest. Gate funding is only available
  for 180 days, so the 9,000-bar Gate run is inspection-only; the 3,000-bar
  Gate and 12,000-bar Binance runs are validated.
- **New bounded hypotheses:** H4 range mean reversion and H5 volatility
  expansion. H4 flips sign by venue/raw-portfolio; H5 is negative on both.
  Both **REJECTED**; M1/M2/M3 remain rejected. Nothing registered, routed or
  paper-promoted.
- **Credential cleanup:** removed the hardcoded staging DB password from the
  review handoff and rotated the live staging MariaDB credential; staging tests
  still pass with the new unrecorded password.
- **Reusable project skills:** `.agents/skills/vizhi-research`,
  `vizhi-release-verification`, `vizhi-paper-forward`.
- `EXTENDED_RESEARCH.md` records the exact run, independent windows, costs and
  limitations.
- **Full suite:** **1147 passed / 0 skipped / 0 failed / 31 subtests** with
  `STAGING_DATABASE_URL`.
- No production change, no main merge, no deployment, no real-money order.


## Milestone: real exits, funding audit, independent validation

Date: 2026-12-04 · branch `recovery/production-v2`

- **Real stop execution:** momentum now uses OHLC stops, gap fills at the
  open, stop-before-target, entry-bar stop checks and signal-time ATR sizing.
  The universal 24h hold is gone.
- **Strategy-specific exits:** M1 3 ATR Chandelier trail / 168h; M2 168h
  rebalance; M3 2.5 ATR trail / 168h; H4 EMA20 mean exit / 72h; H5 2 ATR trail
  / 120h. All were fixed before the independent run.
- **Strict completeness:** momentum and adaptive validation default to
  `require_complete_data=True`; missing/gapped marks invalidate results.
- **Funding audit:** per-trade coverage, median settlement interval, maximum
  gap and plausible-rate checks. Empty/missing funding fails closed.
- **Benchmarks:** equal-weight buy-hold, always-long and the real frozen
  AdaptiveStrategy on the same candles. M1/M2/M3/H4/H5 do not beat them
  consistently; all **REJECTED**.
- **Adaptive / Adaptive Pro family (post-R03):** Binance 8p×12k raw +0.205 R/PF
  1.29 but production portfolio **−16.94 %/DD 17.33 %** (baseline 2 %
  −14.58 %/15.71 %; drawdown hold). Gate 8p×3k raw +0.842 R/PF 2.68 and
  production +89.45 %/DD 11.34 % (baseline +67.06 %/11.12 %). On identical 3k
  windows all budgets are positive. Root cause: early 2025 drawdown cluster;
  118 later signals averaged +0.2927R but were correctly held. Diagnostic only:
  0.5 % risk / 3 slots +9.62 %/DD8.40 % on 12k. Venue/window-unstable →
  **PAPER_ONLY**, no live default change. `ADAPTIVE_ROOT_CAUSE.md`.
- **Gold/Oil actual instruments:** Gate and Binance XAU/CL perps both positive:
  XAU +0.532R Gate / +0.338R Binance; CL +0.239R / +0.181R. Small samples →
  **PAPER_ONLY**.
- **Point-in-time metadata:** dataset manifest records onboarding dates and
  listing eligibility; delisted-contract survivorship remains explicit and
  cannot be reconstructed from the public API.
- **Supply & Demand Unified:** down-regime redesign tested on independent
  Binance/Gate 8p×3k; down-only was worse on Binance and negative on Gate →
  **REJECTED**. See `SD_UNIFIED_FAILURE_ANALYSIS.md`.
- **Persistent forward paper:** process alive, **390 cycles / 23,907 s
  (~6 h 38 m)**, 0 entries, equity 100.0 for S&D V1 and Adaptive. Still not a
  forward record.
- **Full suite:** **1147 passed / 0 skipped / 0 failed / 31 subtests**.
- No production change, no main merge, no deployment, no real-money order.


## Milestone: V3.1 risk-profile isolation, walk-forward, rejection research

Date: 2026-12-04 · branch `recovery/production-v2` (resumed session)

- **Risk-configuration inconsistency RESOLVED, and one real defect fixed.**
  `core/risk_profiles.py` makes `production` (derived from live
  `config.yaml`: 3 % / 5 slots, effective 3 slots under the 10 % stop-risk cap)
  a different, named budget from the frozen research baselines
  (`adaptive_baseline_v1` 2 % / 5, `adaptive_conservative_v1` 0.5 % / 3,
  `supply_demand_baseline_v1` 2 % / 5). Unknown names fail closed. 7 tests.
- **Defect:** `tools/adaptive_root_cause.py` called
  `portfolio_kwargs(profile)` without the config, so its "production" scenario
  silently ran the 2 % research default. Every earlier "live defaults" figure
  was therefore mislabelled. Detected because production and baseline returned
  *identical* numbers. Fixed by forwarding the config; regression test added
  (`test_root_cause_tool_passes_config_to_production_scenario`).
  Post-R03 12k Binance: **production −16.94 % / DD 17.33 %** (old reports used
  the mislabelled −14.57 %), baseline −14.58 % / DD 15.71 %, conservative
  +9.62 % / DD 8.40 %.
  Note the production MTM drawdown exceeds the 15 % hold: the hold gates new
  entries and does not liquidate, so "production is capped at 15 %" is false.
- **Isolated paper books:** `tools/paper_forward.py` now runs three separate
  books — `supply_demand` (production budget), `adaptive_baseline_v1` and
  `adaptive_conservative_v1` — each with its own scoped trade rows, equity,
  open count and status entry. No attribution leaks between them.
- **Genuine walk-forward** (`tools/adaptive_walkforward.py`): 12 current
  liquid Binance perps **outside** the 8-pair design universe, 4 contiguous
  non-overlapping windows, 250-bar warm-up only, complete funding audits
  (`validation_ok=True`). Folds: −16.04/+17.24/+57.82/+77.77 % (baseline);
  **−10.45/+2.53/+10.84/+12.08 % with worst DD 10.76 % (conservative)**;
  −15.18/+11.83/+66.60/+47.38 % (production). **Fold 1 is negative in every
  profile → walk-forward FAILS the all-folds-positive gate.** Adaptive stays
  PAPER_ONLY. `HOLDOUT_REPORT.md` §6.
- **Small-account minimum orders** (`core/order_constraints.py`,
  `tools/min_order_audit.py`, 7 tests): a $10 Binance account at 0.5 % risk
  can fill only **5/32** pair/stop combinations; Gate.io 24/32. The 0.5 %/3
  candidate is executable on a $100 book, **not** on $10 Binance without
  per-pair minimum filtering. `MIN_ORDER_AUDIT.md`.
- **Strict funding coverage** enforced in the root-cause, walk-forward and
  S&D tools: incomplete coverage drops the pair and invalidates the run
  instead of charging zero funding.
- **Confirmed-rejection-after-zone-tap S&D** (`core/supply_demand_rejection.py`,
  5 tests): tap → close back out of zone → 35 % range wick, V2 zones/structure
  unchanged. Independent 8×3k on both venues: Binance **−0.3551 R / PF 0.345**
  (n=29, portfolio −13.65 %), Gate **−0.3166 R / PF 0.409** (n=25, −14.95 %).
  Consistently negative on both venues → **REJECTED**, not registered, not
  routed. `SD_REJECTION_RESEARCH.md`.
- **Extended Gold/Oil:** quarterly statistics added; Gate/Binance actual XAU
  and CL perps stay positive (Gate XAU +0.532R with 3/4 quarters positive,
  CL +0.229R 2/3; Binance XAU +0.338R 3/4, CL +0.174R 1/3, PAXG +0.695R 5/7).
  Small samples → **PAPER_ONLY**.
- **Persistent paper forward verified:** process alive, **70 cycles /
  4,267 s**, three isolated books, 0 cycle errors, 0 entries, equity 100.0 on
  all books. No local trading records exist to migrate (production DB is on
  the untouched VPS); nothing was deleted or overwritten.
- **Full suite:** **1166 passed / 0 skipped / 0 failed / 31 subtests** with a
  real MariaDB 10.11 staging URL (throwaway credential created for the run and
  dropped afterwards; the existing `vizhi_stage` grant was not modified).
- No production change, no main merge, no deployment, no real-money order.
- **Commit record:** `845d370` on `recovery/production-v2`, pushed and verified
  (`origin/recovery/production-v2` == `845d370`). Append-only history, no force
  push, no `main` merge, no deployment. 34 files, +18,226/−149.

## V3.1 parity + audit pass (2026-12-04, this session)

- [x] Per-book brakes (`core/paper_risk.py`) using profile limits, not config;
      independent curves verified (`test_paper_risk.py`,
      `test_paper_book_isolation.py`).
- [x] Paper entries use the live leverage figure and venue step/min
      amount/min cost/contract size; unknown rules refuse the entry
      (`test_paper_parity.py`, `test_paper_execution_rules.py`).
- [x] `production_profile()` fails closed on a missing/invalid required budget;
      no 2 %/10 %/15 % substitution remains.
- [x] Real isolated paper cycle (3 pairs, 1 cycle): 3 books, own equity
      (100.00), own pending count and risk state, 10x, venue rules 3/3.
- [x] Walk-forward: calendar-aligned folds, reserved 250-bar warm-up,
      timestamp-joined leader, `folds_disjoint` flag. Audit tool:
      `walkforward_alignment_audit.json` -> ok=true, shared timestamp vector,
      unseen universe disjoint, four ~2,938-bar folds.
- [x] Fold 1 re-run after the fix: -16.04 % baseline / -10.93 % conservative /
      -15.18 % production. The failure is real (drawdown cluster + brake), not
      a warm-up artifact; recorded in `ADAPTIVE_FOLD1_ANALYSIS.md`.
- [x] New hypothesis H6 (funding carry) pre-registered, run and REJECTED:
      Binance net -0.032 %/trade (PF 0.963), Gate -0.085 % (PF 0.901);
      gross carry positive, taker fees dominate.
- [x] Reports synced: `RISK_AUDIT.md`, `FORWARD_TEST_REPORT.md`,
      `STRATEGY_TRIAL_LEDGER.md`, `MODEL_REVIEW_HANDOFF.md`,
      `STRATEGY_HYPOTHESES_V3.md`.

Blocked / not claimed:
- A multi-day post-fix paper-forward record (the live process predates the fix).
- H7 (liquidation data), H8 (needs a venue-stable base), H9 (needs
  time-synchronised venues).

## Overnight reconciliation (2026-12-04, single-owner pass)

The previous two sessions both carried uncommitted V3.1 work. Both sets were
merged in the tree (no file was reverted), then audited against the source
rather than against the earlier reports.

- **Verified present in the merged tree** (by inspection, not by report):
  fail-closed `production_profile` (no `2.0`/`15.0` substitution remains),
  `core/paper_risk.py` per-book brakes wired into `tools/paper_forward.py`,
  `db.paper_daily_loss`, `run_paper(market_rules=...)` with
  `apply_order_rules`, and `margin_leverage_for` shared by `main.py` and the
  paper tool.
- **Defects found and fixed during reconciliation:**
  1. `tools/adaptive_walkforward.py` accepted `--warmup` and then ignored it
     (`warm = 250` was hard-coded). Any warm-up comparison silently ran 250.
  2. The same file kept a dead index-based `bounds` computation from the
     earlier layout, superseded by `common_fold_bounds`. Removed, so there is
     one fold definition.
- **Everything else in the merged version is kept**, including the calendar
  time fold alignment and the timestamp-joined BTC leader, which are stronger
  than either session's original code.
- **Full suite:** **1226 passed / 0 skipped / 0 failed / 31 subtests** with a
  real MariaDB 10.11 staging URL (throwaway credential created and dropped;
  the existing staging grant untouched).
- No production change, no merge, no deployment, no real-money order.

## Overnight defect: paper path ignored the liquidation buffer

Date: 2026-12-05 · found by inspecting the live path against the paper path

- **Defect.** `run_live` refuses an entry whose stop sits inside
  `risk.liq_stop_buffer` of the estimated liquidation distance
  (`LIQ_TOO_CLOSE`). `run_paper` had **no such check**, so at the 10x the
  paper books actually run, a wide stop could open a paper position the live
  account would have refused — precisely the paper-vs-live divergence the
  book exists to measure.
- **Fix.** The arithmetic was extracted into one tested helper,
  `core/order_constraints.stop_vs_liquidation()` (isolated one-way estimate,
  `entry*(1/L - mmr)`, buffer 0.2 = "no further than 80 % of the way to liq",
  skipped at <=1x or buffer 0, fails closed on unusable input). `run_live` now
  calls it instead of the inline copy, and `run_paper` calls the same helper
  when `margin_leverage` is supplied. `tools/paper_forward.py` passes
  `liq_stop_buffer`/`maintenance_margin_rate` from the live config, so the two
  can never disagree about the rule.
- **Tests:** 6 new (helper formula, short mirroring, fail-closed cases, paper
  refuses/applies/skips-when-no-leverage). Live regression unchanged.
- Also added `tests/test_engine_no_lookahead.py`: both real engines and the
  funding-carry lab are re-run with every bar after a cutoff violently
  changed, and every trade closed before that cutoff must be bit-identical.
  4 tests, all pass, plus the htf "never includes the forming bar" check.
- **Full suite: 1233 passed / 2 skipped (MariaDB staging, URL unset) /
  0 failed / 31 subtests.**

## Overnight autonomous pass (2026-12-05)

Single-owner pass over the reconciled tree. Four commits: `f2ee59b`,
`864de7b`, `590f376`, `19713e3` (+ this report commit). All pushed.

- **Defect (Critical):** the paper path never enforced `LIQ_TOO_CLOSE` while
  live did, so at 10x a wide stop could open a paper trade live would refuse.
  Fixed with one shared `stop_vs_liquidation()` used by both paths, plus 6
  tests. This was the last paper-vs-live risk divergence I could find.
- **Defect (High):** `adaptive_walkforward --warmup` was parsed and then
  ignored (hard-coded 250). Fixed.
- **Proof added:** `test_engine_no_lookahead.py` — both real engines and the
  carry lab re-run with every bar after a cutoff poisoned; all trades closed
  before it must be bit-identical (4 tests).
- **Research (all pre-registered, all rejected where they failed):**
  - H7 funding carry over a week: 769 trades, **−0.0729 R**, PF 0.912; carry
    itself pays (−30 R) but the adverse price move is twice that; unseen
    universe −0.0877 R. REJECT.
  - H8 progressive de-risk: fixes fold 1 in every profile but costs 10–25 pp in
    folds 2–4; mean return falls for 2 of 3 profiles. REJECT (not supported).
  - H9 correlation guard (≥0.8): hurts 2 %/3 % books; the 0.5 %/3-slot book
    improves (DD 11.24→8.59 %, fold 1 −10.93→−8.21 %). NOT enabled; queued as
    the one control worth a forward A/B.
  - Gold/Oil extended: all five instruments positive (PF 1.57–2.88), doubled
    cost survives, 4/5 positive in both halves. PAPER_ONLY (n = 9–23).
- **Paper forward restarted on the fixed code and verified live:** 3 isolated
  books, 10x, venue rules 8/8, per-profile limits (3 %/2 %/0.5 %, slots 5/5/3),
  brake state present, heartbeat ≤ 60 s, 0 errors, **0 entries** (not forced).
- **Security re-scan:** bandit 0 HIGH; 41 MEDIUM triaged (research `/tmp`
  constants, parameterised SQL with constant fragments, one false-positive
  timeout).
- **Integrity:** 26 research artifacts hashed and verified, 0 mismatches.
- **Full suite:** **1243 passed / 0 skipped / 0 failed / 31 subtests** on real
  MariaDB 10.11 staging (temporary credential created and dropped).
- No production change, no merge to `main`, no deploy, no real-money order.

### Overnight pass — additional research (after the first report)

- **Adaptive edge concentration (descriptive, existing evidence):** BNB + ETH
  are **99.8 %** of the +25.78 R on the 12k window; removing both leaves
  **+0.04 R** over 90 signals. Reproduced on Binance 3k (top-2 = 102.7 %) and
  Gate 3k (80.9 %); BNB is the top contributor in all three windows and BTC is
  negative in all three. Recorded as a fragility finding, **not** as licence to
  drop pairs — that would be universe selection on the evidence that produced
  the verdict. `ADAPTIVE_STABILITY_RESEARCH.md`.
- **H10 cross-asset book:** Adaptive + gold/oil on one risk budget, all arms
  restricted to the window both books cover. Combined +16.61 %/DD 5.84
  (R/DD 2.84) vs metals alone +12.45 %/DD 4.11 (**R/DD 3.03**) → the
  pre-registered criterion fails. `COMBINED_NOT_BETTER`.
  `CROSS_ASSET_PORTFOLIO.md`.
- **Paper-vs-live parity map:** every shared gate, every deliberate live-only
  gate, and the two honest residual asymmetries (no lifecycle gate and no
  funding charge in the paper runner). `PAPER_LIVE_PARITY.md`.
- **Final partition:** **1243 passed / 0 skipped / 0 failed / 31 subtests** on
  real MariaDB 10.11 staging after the last code change; 26+ artifact hashes
  verified with 0 mismatches; one paper runner alive, heartbeat < 1 s, disk
  65 % with 35 GB free.

## Independent audit — batch 2: dynamic total stop-risk (defect D6)

Date: 2026-12-05 · audit finding, fixed and tested

- **Defect (High, risk control).** The engine enforced the owner's
  "every stop firing at once loses ≤ 10 % of equity" rule only as a STATIC slot
  count (`slots_within_total_risk`). That assumes every open position still
  risks exactly `risk_pct` of *current* equity — but a position opened before a
  drawdown risks its ORIGINAL dollars, which are a larger share of the smaller
  equity. The research simulator (`portfolio_sim`) has always enforced the cap
  dynamically; the live and paper engines did not, so the engine could hold a
  book whose concurrent stop risk exceeded the cap the owner set.
- **Fix.** New shared helper `core/order_constraints.concurrent_stop_risk_dollars()`
  (open positions + resting entries; a resting entry holds its slot, side and
  risk). Both `run_live` and `run_paper` now refuse a new entry when
  `open stop risk + planned stop risk > cap × current equity`, and — fail
  closed — when any open position has no measurable stop, because then the cap
  cannot be proven. Open positions and resting entries keep being managed.
- **Tests:** 4 new (`test_paper_execution_rules.py`): cap consumption, the
  drawdown case that the static cap cannot see, the unmeasurable-stop refusal,
  and cap-off preserving the old behaviour. Live-path regression green.
- **Full suite:** 1266 passed / 2 skipped (staging URL unset) / 31 subtests.

## 2026-12-05 (later) — GLM independent audit continued; Codex audit integrated

- Fetched `audit/codex-independent-v1` (no merge) and imported all 40 of its
  regression cases as `tests/test_independent_audit_cases.py` (Codex IDs and
  assertions preserved). Initial run: 37 failed / 3 skipped.
- Fixed every feasible confirmed finding. Financial settlement: idempotent
  close (F01), atomic DailyStats upserts (F02), fill-quantity reconciliation
  with VWAP exit (F03), outage-safe settlement (F04), lifecycle P&L from the
  fills (F05), marked-equity drawdown (F06), TICK_SIZE precision (F07),
  durable break-even trigger (F08), failed-close retry (F09), BE-order
  ownership (F10), bracket id write verification (F11), signed funding in the
  realized close (F13), idempotent payment grants (F16), base↔contract
  conversion at the paper validator boundary (F17), fill-time stamping +
  candle replay (F18), R from the original stop (F19), roster-outage entry
  hold (F20). Criticals F12 (cross-strategy pair ownership for every
  strategy at the engine boundary) and F15 (protect a confirmed fill whose
  promotion fails) fixed at both the engine and orchestrator layers.
- Research integrity: observable entry timestamps (R01), gap-through fills at
  the open in both replay loops + gold/oil lab + gold/oil paper (R02/R05/R09),
  leader window joined by closed timestamp (R03), funding settlement
  canonicalisation (R04/R07), warmup forwarding (R08), two-ended holdout
  (R11), day-rollover before settlements (R06), cache freshness (R10).
- MariaDB-only defects: `bot_state.value` VARCHAR(255) → TEXT (V05/V06 —
  SQLite silently accepted what MariaDB rejected).
- Platform verification: risk telemetry for the primary strategy (V03),
  fingerprints cover the shared risk code (V04), unverifiable restore raises
  (V02), write probe asserts outcomes (V01), enabled-vs-alive split in
  mybot (V07, verified via the Flask test client).
- Dependencies: conflicts resolved (ccxt 4.5.96, cryptography 50.0.2,
  aligned pins; `pip check` clean) and the resolved 76-package tree scanned:
  0 known vulnerabilities (V08/V09).
- Evidence corrections: GOLD_OIL_EXTENDED_VALIDATION.md doubled-cost claim
  corrected (2/5 miss PF ≥ 1.5 under doubled fees; fees only), artifact
  regenerated under the corrected semantics and confirmed identical;
  ADAPTIVE_STABILITY_RESEARCH.md §4b leakage caveat; LOAD_TEST_REPORT.md
  scope caveat.
- One regression introduced and caught during verification (a JS syntax
  error in the V07 template edit, caught by test_ui_layout) — fixed and
  re-run; recorded rather than hidden.
- **Final full suite: 1325 passed / 0 failed / 31 subtests** (MariaDB staging
  + disposable audit schema). All 40 imported regression cases pass.
- Documents: GLM_INDEPENDENT_AUDIT.md, GLM_DEFECT_REGISTER.md,
  FINAL_VERIFICATION_REPORT.md, FINAL_OWNER_HANDOFF.md.
- Verdicts: software release (paper) and paper trading READY; strategy
  research claims corrected, all candidates PAPER_ONLY; live trading and
  deployment HOLD (unchanged).
- Commits: `7e4e550` (batch A/B), `850c0a2` (batch C), `e179f45` (docs/deps),
  plus the docs commit recorded after this entry.

## Post-R03 Adaptive rerun (2026-12-05)

The last open item in `FINAL_OWNER_HANDOFF.md` was the Adaptive evidence
rerun through the corrected leader join (R03). It is now complete.

- Regenerated `adaptive_root_binance_8x12000.json`,
  `adaptive_root_binance_8x3000.json`, `adaptive_root_gate_8x3000.json` and
  `adaptive_walkforward_unseen.json` with the timestamp-clipped leader window.
- Raw 12k unchanged: 126 signals, +0.2048R, PF 1.293. Production 3 % portfolio
  **−16.94 %/DD17.33 %**, research baseline 2 % **−14.58 %/DD15.71 %**; first
  drawdown breach 2025-08-22 and 118 later signals averaging +0.2927R held.
- Identical 3k: production Binance +72.66 %/13.37 %, Gate +89.45 %/11.34 %;
  baseline Binance +43.65 %/14.68 %, Gate +67.06 %/11.12 %.
- Unseen-pair walk-forward: fold 1 negative for all profiles
  (baseline −16.01 %, conservative −11.89 %, production −15.15 %); folds 2–4
  positive. Conservative 0.5 %/3 remains the only profile that never breaches
  15 % DD (worst 12.20 %) and still loses fold 1.
- Concentration unchanged: BNB +15.57R + ETH +10.20R = 99.8 % of the +25.80R
  total; excluding them leaves +0.04R over 90 trades.
- Verdict unchanged: **PAPER_ONLY**, no default changed, conservative profile
  is a paper candidate only.
- Docs updated: `ADAPTIVE_ROOT_CAUSE.md`, `ADAPTIVE_EXTENDED_VALIDATION.md`,
  `HOLDOUT_REPORT.md` §6, `ADAPTIVE_STABILITY_RESEARCH.md` §4b,
  `GLM_DEFECT_REGISTER.md` R03, `FINAL_OWNER_HANDOFF.md`,
  `FINAL_VERIFICATION_REPORT.md`.

## Session recovery + Phase 2/3 work (2026-12-05, resumed)

The interrupted session had committed nothing since `1b82159`: its T151
artifacts and doc edits were sitting uncommitted. Recovery first:
`git fetch` (no merges), branches compared (`audit/codex-*` are ancestors of
this branch's fixes, `research/strategy-v4` is a separate worktree at
`/home/ubuntu/edge-research-v4`), the running research process identified
(`adaptive_validate` gate re-run, still writing `/tmp/ve/postfix_*`), and the
T151 artefacts re-derived identically (binance 12k baseline −14.579 % /
DD 15.715 % / 7 trades; gate 3k baseline +67.061 % / DD 11.117 %) — so the
uncommitted work was checkpointed in `3a3f5ed` rather than discarded.
The paper-forward runner (`tools/paper_forward.py`, PID 83774) was left
running untouched; 0 forward trades, unchanged.

### Exchange isolation (T152/T153)

Three real defects, each with a failing case first:

1. **A credentialless paper account silently traded the platform exchange.**
   `RuntimeRegistry.sync` read the venue registry only when a key existed
   (`exchange_id = user_exchange_id(...) if key else platform_exchange`), and
   `UserRuntime.__init__` dropped `exchange_id` for a credentialless runtime.
   An account that selected Gate.io therefore traded Binance candles: Binance
   entry/SL/TP, Binance ATR, a paper book the owner could not reproduce on the
   venue they were watching. Fixed with `paper_exchange_id()` (connection
   registry → `exsel:<uid>` selection → platform) and a public-data-only Gate
   adapter for that runtime (`public_only=True`, never the platform `.env`
   key).
2. **A venue switch never rebuilt the runtime.** Nothing in
   `settings_fingerprint` carried the venue, so switching to Gate.io left the
   old Binance runtime in place. The runtime now records `venue`; a change
   rebuilds it — unless the book is not flat, in which case entries are held
   and the old venue keeps managing (the dashboard's own rule for swapping a
   connection).
3. **Rows had no venue.** `trades` and `signal_events` recorded the pair but
   never the venue, so a Gate and a Binance position on the same pair were
   indistinguishable. `main.py build_market` now stamps every pair's market
   entry with the adapter that fetched it, `venue_of()` carries it into
   `log_trade` / `create_pending` / `log_signal_event`, and the column is
   added by the engine's own migration. A row with no provenance stays NULL —
   never guessed.
4. **Leader availability (Adaptive).** The leader pair is fetched explicitly
   when an account runs Adaptive and the ranked universe omitted it; its
   absence used to read as "trend too weak" and hold every entry.

Synthetic regression: `tests/test_exchange_venue_isolation.py` drives three
venues with deliberately different books (BTC 68,000 Binance vs 71,400 Gate,
plus a Gate-only and a Binance-only symbol), and
`tests/test_exchange_provenance.py` pins the schema, the NULL rule and
cross-venue row separation.

### Adaptive no-trade diagnostics (T154)

See `docs/recovery/ADAPTIVE_NO_TRADE_DIAGNOSTICS.md`. In short: the runtime
now records WHICH gate held each cycle (`bot_state['entry_diag:<uid>:<s>']`)
and which Adaptive stage refused each setup (`adaptive_stages:<uid>`:
`no_setup`, `cooldown`, `foreign_owner`, `zone_exhausted`, `market_filter`,
`insufficient_bars`, `bar_already_judged`), and
`tools/no_trade_diagnostics.py` turns that plus `signal_events`/`trades` into
one verdict — `TRADING`, `BLOCKED_BY_GATE`, `SIGNAL_STARVATION` or
`EXECUTION_REJECTION`. No gate was relaxed; the counters exist to prove a
hold, not to lift one.

### Verification (T155)

`PYTHONPATH=.:tests .venv/bin/python -m pytest tests -q` →
**1346 passed / 0 failed / 5 skipped / 31 subtests** (baseline 1325; +21 net
new tests), plus the MariaDB staging pair on a disposable schema (2 passed,
real `mysqldump` restore; the disposable database and user were dropped
afterwards). The forward paper runner was restarted on the new code with its
book flat and its database preserved (`/tmp/ve-forward/forward.db`), so the
new provenance and diagnostics are now under live paper observation. Two pre-existing tests were updated rather than broken:
`test_market_sourcing` asserts the exact market-entry key set (the new
`exchange` stamp is now part of it, for both venues) and
`test_sd_real_money_gate` asserts the opt-in gate's source line (the gate is
unchanged; it now also records its reason).

- Final regression after the post-R03 rerun and doc corrections:
  **1367 passed / 3 environment-conditional skipped / 0 failed /
  31 subtests** with MariaDB staging. No code was changed by this rerun; the
  new tests from T152–T156 account for the delta.

## V5 platform readiness (2026-12-06)

- Added `core/market_intelligence.py`: exchange-native regime (trend/range/
  transition), trend strength, volatility regime, liquidity regime, structure/
  bias, signal quality, strategy performance and degradation, conflict
  resolution, shared exposure limits and a shadow-only AUTO router. 10 tests.
- Added `tools/market_intel_report.py` (read-only performance/degradation
  report over real closed trades).
- Added public `/health` endpoint: process + real `SELECT 1`, 200 ok / 503
  error, no account data.
- Added `tests/test_platform_v5_routes.py`: auth boundaries, admin isolation,
  cross-account trade isolation, security headers, static allowlist and a
  no-500 sweep of signed-in GET routes.
- Re-measured capacity: 10/25/50/100/250 paper accounts, 20 pairs, 20 workers.
  250 accounts complete in **33.26 s**, per-account p95 **3.31 s**, **0**
  scan/write errors. `PLATFORM_CAPACITY_V5.md`.
- Re-verified restore/MariaDB (11 passed), launch/account E2E (129 passed),
  security/API/credential tests (115 passed, 3 skipped because they require a
  separate disposable MariaDB schema on port 43367), Telegram/UI/chart tests
  (31 passed).
- Refreshed 26 desktop/mobile browser screenshots; 0 layout problems. Two
  expected console errors are `/api/ohlc` 503 when no exchange client is
  attached in the audit fixture; the page shows the unavailable message.
- Full suite: **1383 passed / 3 skipped / 0 failed / 31 subtests** with
  MariaDB staging. `bandit` 0 HIGH severity; `pip check` clean;
  `pip-audit` 0 known vulnerabilities.
- Documents: `PLATFORM_MASTER_PLAN_V5.md`, `PLATFORM_ACCEPTANCE_MATRIX.md`,
  `PLATFORM_CAPACITY_V5.md`, `PLATFORM_V5_FINAL_REPORT.md`.
- No deployment, no live trading, no strategy promotion, no risk-default
  change.

## V6 final security and release qualification (2026-12-06)

- Recovered `78543da`; preserved the running paper process and all evidence.
- Replaced process-local login/password-reset throttles with the shared
  `rate_limit_counters` table and atomic dialect-specific UPSERT. Storage
  failure fails closed. Fixed a MariaDB-only reserved-`key` SQL defect found
  by running the new counter on real staging.
- Ran the previously skipped audit cases on a disposable MariaDB at
  127.0.0.1:43367: **40/40 passed**; the 3 skips are gone.
- Added `tools/exchange_qualification.py`; Binance/Gate BTC/ETH/SOL metadata
  and candles qualify independently with different hashes and venue-native
  contract sizes.
- Re-measured capacity: 100 accounts 11.93 s, 250 accounts **28.18 s**,
  p95 2.82 s, **0 scan/write errors**.
- Reviewed `recovery/final-acceptance-v4` and `research/strategy-v4`. The v4
  execution-journal/reservation fixes are **not merged**: a trial merge caused
  four regressions in existing acceptance contracts. They remain explicit
  release blockers. H8 Crypto Trend is not merged or qualified.
- Full suite with MariaDB staging + disposable audit schema:
  **1392 passed / 0 skipped / 0 failed / 31 subtests**.
- `bandit` 0 HIGH; `pip check` clean; `pip-audit` 0 known vulnerabilities.
- Paper forward: 606 cycles / 10.3 h, 0 trades, equity 100.0 in all three
  profiles; no trading was forced.
- V6 documents: master plan, acceptance matrix, security audit, exchange
  qualification, performance, disaster recovery, deployment runbook, final
  verification and owner handoff.

## Final production closure (2026-12-06)

- Attempted to integrate `recovery/final-acceptance-v4` in an isolated worktree
  and on the branch. The merge regressed **67** existing acceptance tests
  (bracket/stop safety, exchange provenance, Gate lifecycle, risk guards).
  Integration was rejected and the tree restored to `cee480e`; it is not
  claimed as merged.
- Added per-profile Adaptive stage publishing to the paper runner. The live
  paper books now show `no_setup=8` per cycle for both Adaptive profiles; the
  actual no-trade cause is **SIGNAL_STARVATION**, not a gate.
- `tools/no_trade_diagnostics.py` now supports versioned Adaptive paper
  profiles and off-roster paper accounts.
- Documented all blockers, owner actions and separate verdicts in
  `FINAL_PRODUCTION_READINESS.md`; future work moved to `FUTURE_ROADMAP.md`.

## V4 integration accepted (2026-12-06)

- Merged `recovery/final-acceptance-v4` under the frozen feature scope.
- Resolved all 67 regressions: venue provenance, pending/signal exchange
  columns, bracket/lifecycle compatibility, payment recovery, backup manifest,
  risk guards and strategy lifecycle checks.
- Wired exact settlement into the live reconciler: assigned fills, actual
  fees, funding postings, UNSETTLED on incomplete evidence, protection journal
  and queued cleanup retry.
- Final suite with staging + audit + native-account schemas:
  **1409 passed / 0 skipped / 0 failed / 31 subtests**.

## Final release work (2026-12-06)

- CSP: every inline `<script>` gets a per-response nonce; `script-src` no
  longer contains `unsafe-inline`. Inline `on*` attributes remain allowed only
  through `script-src-attr` because the templates are frozen.
- Backup/restore drill: staging dump restored into disposable MariaDB; 18
  tables and row fingerprints verified (838 users / 824 trades).
- Public exchange qualification refreshed (Binance/Gate, 3 pairs, 300 1h
  candles, 0 errors). Authenticated execution remains external.
- Final suite: **1410 passed / 0 skipped / 0 failed / 31 subtests**.
