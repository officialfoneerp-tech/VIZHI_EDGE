# GLM INDEPENDENT AUDIT — UNIFIED DEFECT REGISTER

Date: 2026-12-05 · Auditor: GLM 5.3 Flash (independent) · Branch `recovery/production-v2`
Sources: (a) this auditor's own deep audit (D-series, commit `c5ac7a2` baseline),
(b) the Codex independent audit (`audit/codex-independent-v1`, audited source
`c5ac7a2`, 42 findings: 3 critical, 30 high, 9 medium) with 40 imported
regression cases (`tests/test_independent_audit_cases.py`, Codex IDs preserved).

Classification keys:
- **FIXED_AND_VERIFIED** — fixed in source and pinned by a passing regression
  test (or a measured check) on this branch.
- **PARTIALLY_FIXED** — the demonstrated failure mode is fixed and verified;
  part of the acceptance remains open, stated explicitly.
- **OPEN** — not fixed; stated with evidence.
- **EXTERNALLY_BLOCKED** — cannot be progressed without owner infrastructure.

## A. Codex findings F01–F20 (financial / execution)

| ID | Sev | Classification | Evidence |
|---|---|---|---|
| F01 | High | FIXED_AND_VERIFIED | `close_trade` is an idempotent conditional transition (row lock, second settlement refused, existing close returned). `test_F01` |
| F02 | High | FIXED_AND_VERIFIED | DailyStats updated with one atomic upsert (SQLite `ON CONFLICT`, MySQL `ON DUPLICATE KEY`). `test_F02` (MariaDB) |
| F03 | Critical | FIXED_AND_VERIFIED | Reconciliation closes book the closing fills' own quantities: VWAP exit, lifecycle gross, fee basis from the fills (F03/F05 numbers reconciled; both pin the two-sided taker estimate over fill quantities). `test_F03` |
| F04 | High | FIXED_AND_VERIFIED | A fill-history outage leaves the row OPEN and retries; nothing is posted on a guess. `test_F04` |
| F05 | High | FIXED_AND_VERIFIED | Lifecycle P&L booked from the fills, not the reduced row; entry notional from the fills' total. `test_F05` |
| F06 | High | FIXED_AND_VERIFIED | Live peak-drawdown uses the caller's marked equity (open loss included); realized wallet only anchors the curve. `test_F06` |
| F07 | High | FIXED_AND_VERIFIED | ccxt `precisionMode=TICK_SIZE` interpreted as an explicit step; digit-count heuristic only for DECIMAL_PLACES. `test_F07` × 3 step sizes |
| F08 | High | FIXED_AND_VERIFIED | Paper break-even trigger recomputed deterministically per cycle AND stamped (`signal_metadata.be_trigger_close_ms`); the trigger bar can never be re-judged against the stop it created, on-cycle or after restart. `test_F08` + `test_sd_live_breakeven` parity suite |
| F09 | High | FIXED_AND_VERIFIED | A failed close leaves the row OPEN, cancels nothing, cools down nothing; retried next cycle. `test_F09` |
| F10 | Medium | FIXED_AND_VERIFIED | The resume orphan sweep owns `be_stop_order_id` (a break-even replacement stop is no longer "orphaned" and cancelled). `test_F10` |
| F11 | High | FIXED_AND_VERIFIED | A bracket verifies its stop-id write landed (engine read-back, gated to real SQLAlchemy engines) before reporting protected; a failed write takes the emergency-close path. `test_F11` |
| F12 | Critical | FIXED_AND_VERIFIED | Cross-strategy pair ownership enforced for EVERY strategy at the `run_live` boundary (foreign live/pending non-paper rows block the pair) and generalized in the orchestrator (was Adaptive-only); paper rows never own live symbols. `test_F12` |
| F13 | High | FIXED_AND_VERIFIED | Settled signed funding cashflow is imported into the realized close: idempotent per event id, symbol/quote/entry-window scoped, best-effort on unreadable endpoints (logged loudly). `test_F13` |
| F14 | High | FIXED_AND_VERIFIED | `paper_momentum_equity` raises on a failed read instead of returning the starting stake. `test_F14` |
| F15 | Critical | FIXED_AND_VERIFIED | A confirmed fill whose DB promotion fails is protected immediately from the pending row's intent — bracket placed from the intent; if the intent has no stop, emergency close + SAFE; step 1 and the instant-fill path both covered. `test_F15` |
| F16 | Medium | FIXED_AND_VERIFIED | A payment confirmation whose plan grant fails restores `pending` so the confirmation can be retried idempotently. `test_F16` |
| F17 | High | FIXED_AND_VERIFIED | Paper sizing converts base units to venue contracts at the validator boundary and back; min_amount/step in contracts, min_cost on true base notional. `test_F17`; legacy minimum-cost test rewritten to the base-units semantics with its floor invariant preserved |
| F18 | High | FIXED_AND_VERIFIED | A recovered paper fill is stamped at its fill bar's close (`promote_pending(entry_time=...)`) and the post-fill candles replay in order. `test_F18` |
| F19 | Medium | FIXED_AND_VERIFIED | Strategy R uses the immutable `original_stop_loss` (legacy fallback to the recorded stop), not the trailed stop. `test_F19` |
| F20 | High | FIXED_AND_VERIFIED | A roster outage holds new entries (`can_enter=False`) as well as Pro gating; runtimes are kept for management. `test_F20` |

## B. Codex findings R01–R12 (research integrity)

| ID | Sev | Classification | Evidence |
|---|---|---|---|
| R01 | High | FIXED_AND_VERIFIED | Replay entries labeled at the close they fill on (observable time) in both `strategy_matrix` and `strategy_replay`. `test_R01` |
| R02 | High | FIXED_AND_VERIFIED | Gap-through-stop fills at the bar OPEN in both replay loops. `test_R02` × 2 |
| R03 | High | FIXED_AND_VERIFIED (code) / caveat recorded (evidence) | The leader's 1h window is clipped by closed timestamp; causality probe pins it. **Every committed Adaptive replay number was produced by the row-position join and is annotated in `ADAPTIVE_STABILITY_RESEARCH.md` §4b as carrying an unquantified degree of leader leakage until re-run.** `test_R03` |
| R04 | High | FIXED_AND_VERIFIED | `funding_cost_r` canonicalises settlements by timestamp; duplicates collapse once, conflicting rates raise. `test_R04` |
| R05 | Medium | FIXED_AND_VERIFIED | A target gapped through at the opening print fills at the open before any later intrabar stop. `test_R05`; regenerated gold/oil artifact is identical (no trade affected) |
| R06 | High | FIXED_AND_VERIFIED | The day rolls BEFORE a timestamp's settlements: the first settlement of a UTC day counts against that day's loss. `test_R06` |
| R07 | High | FIXED_AND_VERIFIED | `audit_funding` flags duplicate and conflicting settlement timestamps as incomplete coverage. `test_R07` |
| R08 | Medium | FIXED_AND_VERIFIED | `_fold_trades` forwards the requested warmup to `replay_pair`. `test_R08` |
| R09 | High | FIXED_AND_VERIFIED | Gold/oil paper management shares the chronological fill policy (gap-throughs at the open). `test_R09` |
| R10 | Medium | FIXED_AND_VERIFIED | An expired candle cache is never served when the fetch yields nothing. `test_R10` |
| R11 | High | FIXED_AND_VERIFIED | Holdout slices bound both ends (half-open `[start, end)`). `test_R11` |
| R12 | High | PARTIALLY_FIXED (evidence corrected) | The appendix's false claim is corrected in `GOLD_OIL_EXTENDED_VALIDATION.md`: doubled-cost **expectancy** stays positive for all five (+0.33 R…+0.98 R) but the PF ≥ 1.5 gate is **missed by two** (Binance XAU 1.4817, Binance CL 1.4794); doubled cost covers **fees only** (no funding/slippage); Binance CL first half −0.75 R stated. The artifact itself was regenerated under the corrected execution semantics and is identical to the committed one. **Open:** all-in costs (funding, slippage) and frozen chronological partitions are still not modelled in the lab — the candidate stays PAPER_ONLY. |

## C. Codex findings V01–V10 (verification / operations)

| ID | Sev | Classification | Evidence |
|---|---|---|---|
| V01 | High | FIXED_AND_VERIFIED | The load-test write probe raises on a failed close. `test_V01` |
| V02 | Medium | PARTIALLY_FIXED | A restore whose post-import row count cannot be verified raises. `test_V02`. **Open (hardening):** a trusted multi-table manifest comparison is not implemented. |
| V03 | High | FIXED_AND_VERIFIED | The entry-risk status publishes for the primary supply_demand strategy (the legacy-engine `continue` no longer skips the publish block). `test_V03` |
| V04 | High | FIXED_AND_VERIFIED | Approval fingerprints cover `core/order_constraints.py` (the shared risk implementation) for every strategy. `test_V04` |
| V05 | High | FIXED_AND_VERIFIED | `bot_state.value` widened to TEXT (model + MariaDB migration); a legitimate lifecycle transition persists on MariaDB. `test_V05` |
| V06 | High | FIXED_AND_VERIFIED | The full risk-status snapshot persists and reads back on MariaDB. `test_V06` |
| V07 | Medium | FIXED_AND_VERIFIED | `enabled` (config flag) and `alive` (fresh heartbeat) are separated: `/api/my_bot` publishes `engine_alive`, and mybot.html shows "Bot is enabled, but the engine is not reporting" instead of "running". Verified end-to-end via the Flask test client (no heartbeat → False; fresh → True; stale → False). No imported Codex test existed. |
| V08 | High | FIXED_AND_VERIFIED | Dependency conflicts resolved: ccxt 4.5.96, cryptography 50.0.2 (ccxt pins <51), charset_normalizer 3.4.7, pycparser 3.0, setuptools 84.1.0; `pip check` clean; requirements.txt updated. |
| V09 | High | FIXED_AND_VERIFIED | The RESOLVED runtime tree (76 packages) scanned with pip-audit/OSV: **0 known vulnerabilities** after the setuptools fix (the single finding GHSA-xmj3-9gf7-h52w was upgraded away). Codex's 51-record scan applied to the old broken tree. |
| V10 | Medium | PARTIALLY_FIXED | The benchmark-vs-production mismatch is documented in `LOAD_TEST_REPORT.md` (thread-pool scan vs serial production loop; 60.18 s/12.71 s independent reading quoted). **Open:** the benchmark does not yet measure the serial production loop shape. |

## D. This auditor's own findings (D-series, found at `c5ac7a2`)

| ID | Sev | Classification | Evidence |
|---|---|---|---|
| D1 | High | FIXED_AND_VERIFIED | `funding_cost_r` refuses non-finite rate/entry/risk0 (`ValueError`), never NaN/inf. Commit `6f4dcd6`; mutation-tested (sign flip caught by 5 tests) |
| D2 | Med | FIXED_AND_VERIFIED | `fit_notional_to_margin` returns `None` on non-finite/non-positive inputs. Commit `6f4dcd6` |
| D3 | Med | FIXED_AND_VERIFIED | `slots_within_total_risk` returns 1 (fail closed) on NaN, never the full slot count. Commit `6f4dcd6` |
| D4 | Med | FIXED_AND_VERIFIED | `apply_order_rules` refuses non-finite price/amount; NaN venue limits → "rules unknown"; negatives clamped at source. Commit `6f4dcd6` |
| D5 | Med | FIXED_AND_VERIFIED | `close_trade` refuses a NaN P&L (the close would vanish from equity queries); the position stays OPEN and the failure is logged. Commit `6f4dcd6` |
| D6 | High | FIXED_AND_VERIFIED | The total stop-risk cap is enforced dynamically (`open_stop_risk + planned > cap × current equity`), fail-closed on unmeasurable stops, in both `run_live` and `run_paper`, via one shared helper. Commit `ec2d7ac`; 4 tests |
| D7 | Med | FIXED_AND_VERIFIED | `/api/set_strategy` returns 400 for a non-string strategy instead of an unhandled 500. Commit `f37072f` |

Supplementary work by this auditor (not defects, recorded for completeness):
paper funding ledger (`PaperFunding` table, idempotent settlements, funding in
paper equity/daily-loss/realized curve, runner integration — commit `2a88d2a`);
adaptive concentration reproduced from raw trades (top-2 ≈ 99.8 % of +25.78 R);
12k/3k study overlap quantified (32 %); Gold/Oil reproduced to 4 decimals;
small-account minimum matrix; 12 API probe tests; mutation testing of the
funding sign and order-amount rounding.

## E. Tally

- Codex: 42 findings — **39 FIXED_AND_VERIFIED, 3 PARTIALLY_FIXED** (R12, V02, V10), 0 OPEN, 0 not-reproducible.
- This auditor: 7 findings — all FIXED_AND_VERIFIED.
- All 40 imported regression cases pass (37 + 3 MariaDB-only), plus the full
  1325-test suite with MariaDB staging.
- The three PARTIALLY_FIXED items are evidence/hardening gaps, not demonstrated
  failure modes: R12 (all-in costs still unmodelled → gold/oil stays
  PAPER_ONLY), V02 (multi-table restore manifest), V10 (serial-loop benchmark).
