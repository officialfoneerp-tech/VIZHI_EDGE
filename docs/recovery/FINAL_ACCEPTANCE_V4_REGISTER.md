# Final acceptance v4 defect register and recovery checkpoint

**Release verdict: HOLD deployment and real-money trading. Hold strategy promotion and validated forward-performance claims.**

Implementation baseline `1b82159887a1a7a3eed91b4c6aac45dcd6b9220c`. Original audit `6ecf80960b71c9ee80e95f8c29256c7177ad837f` on `audit/codex-independent-v1`. Controlling post-fix evidence `f984e3fb8e631d60c97a5a8c0c21b9c5d1fc4359` on `audit/codex-post-fix-verification-v1`. Implementation and evidence belong to `recovery/final-acceptance-v4`. Original test assertions remain available at their published hashes.

The table distinguishes a local acceptance case from release acceptance. **Partial** identifies a specific outstanding invariant, an evidence gap, or both. **Inherited** identifies a previous acceptance that must stay covered by the candidate’s regression run. File and function identifiers below are source anchors. Case selectors reference the original or post-fix evidence suite unless a different test is named.

| ID | Disposition | Source, reproduction, correction and remaining acceptance |
|---|---|---|
| F03 | Partial, critical | `core/execution_settlement.py:executions,summarize` and `core/supply_demand.py:run_live` link identified fills to entry and exit orders, reject missing fees, retain exact charge strings and decimal settlement evidence. The strict split-fill fixture posts −$0.70 once. `-k F03` in the unchanged suites lacks complete order linkage, timestamps or an entry execution. Need authenticated evidence for Gate and Binance, and verified conversion for non-settlement-currency fees. |
| F12 | Partial, critical | `database/db_handler.py:create_pending` and `database/models.py:PositionReservation` atomically reserve by platform user/pair and venue account/pair before leverage setup and order submission. `-k F12` produced one placement on SQLite and MariaDB. The separate native-account alias check passed on SQLite. Verify aliases, cross-process restart overlap and credential rotations against the actual venue adapters. Pre-v4 exposure without a bound venue account needs an audited migration. |
| F15 | Partial, critical | `core/supply_demand.py:run_live` checks remaining venue size after reduce-only execution. `claim_protection_intent` serializes submission and stable client IDs support restart lookup. `-k F15` and the concurrent SQLite intent test cover the old counterexamples. Verify Gate and Binance client-ID round trips and ambiguous submission recovery on testnet. An intent with neither conclusive venue evidence nor a stored order ID remains held for reconciliation. |
| F01 | Local acceptance | `database/db_handler.py:close_trade` conditionally transitions OPEN once with the aggregate in the same transaction. `-k F01` reproduces the two SQLite closers, with one −$10 posting. The original distinct-row MariaDB test covers aggregate concurrency under F02. |
| F02 | Inherited | `database/db_handler.py:close_trade` retains atomic dialect-specific aggregate upserts. Original `-k F02` with disposable MariaDB expects −$20 across two separate −$10 closes. |
| F04 | Local acceptance | `core/supply_demand.py:run_live` keeps an unresolved close OPEN with `settlement_status=UNSETTLED`. `-k F04` tests empty and failed history. The missing-fee strict fixture shows no posting. |
| F05 | Partial | `database/db_handler.py:update_entry_fill` stores the new cumulative size and VWAP together. Replay obtains exact basis from venue executions. `-k F05` verifies the cumulative $105 update. The unchanged partial-reduction fixture omits order linkage. Validate a real partial reduce and later fill before accepting. |
| F06 | Partial | `core/user_runtime.py:refresh_balances,peak_drawdown_limit_reached` receives marked equity from runtime. `observe_cashflow_adjusted_equity` persists a Gate cash-flow-adjusted peak. The restart fixture preserves a $120 peak and $95 adjusted equity through transfers. Binance needs a verified cash-flow-adjusted source. |
| F07 | Inherited | `core/exchange_rules.py` still applies decimal tick and step constraints. Use original `-k F07` decimal grid cases. |
| F08 | Inherited | `core/supply_demand.py` retains break-even activation time and excludes the activation candle from retrospective stop handling. Use original `-k F08` plus shipped break-even tests. |
| F09 | Local acceptance | `close_trade,get_pending_cleanup,complete_cleanup` preserve reservation and sibling-cleanup state after the financial close. Strict venue evidence plus a false cancel leaves cleanup pending, then a second cycle completes it. Original post-fix F09 fixture lacks evidence sufficient to reach the close. |
| F10 | Inherited | `core/user_runtime.py:_account_orphans` recognizes persisted replacement stop identity. Use original `-k F10` restart-orphan fixture. |
| F11 | Partial | `core/supply_demand.py:run_live` no longer calls a real DB persistence/readback failure durable protection. `-k F11` injects failures in both operations. Verify actual venue recovery through the order lookup and journal writes. |
| F13 | Partial | `core/execution_settlement.py:funding_events,require_funding` normalizes derivatives symbols, journals immutable event IDs, and delays the financial post while a scheduled cash entry is missing. A strict retry with a repeated signed −$3 event posts −$3.70 once including execution costs. Need historical repair of previously closed rows, account statement reconciliation, funding-day attribution, and proof of schedule completeness across cadence changes and retention limits. |
| F14 | Inherited | `database/db_handler.py:paper_momentum_equity` propagates unavailable equity under the original `-k F14` fault fixture. |
| F16 | Local acceptance | `dashboard/accounts.py:decide_payment` and `database/db_handler.py:grant_subscription` use a persistent payment ID receipt. The paid-marker fault followed by retry leaves one grant. A separate confirmed-payment restart fixture verifies retry idempotency. |
| F17 | Inherited | `core/gateio_handler.py` continues converting contract quantities to base units. Use original `-k F17` and Gate sizing fixtures. |
| F18 | Inherited | `database/db_handler.py:promote_pending` preserves the first effective entry time. Use original `-k F18` historical restart-fill case. |
| F19 | Local acceptance for new rows | `database/db_handler.py:strategy_trades` and `core/supply_demand.py:paper_r_multiple` use initial entry price and quantity. `-k F19` preserves 1R after a reduction. Pre-v4 rows without provable initial basis need backfill. |
| F20 | Inherited | `core/user_runtime.py:RuntimeRegistry` keeps management while clearing entry permission after registry failure. Use original `-k F20` fault case. |
| R01 | Local acceptance | `tools/strategy_matrix.py:replay_pair` and `tools/strategy_replay.py:replay` execute at the next contiguous opening print. The 100 signal / 101 open case executes at 101. |
| R02 | Local acceptance | Both replay paths resolve opening stop and target events before using intrabar bounds. `-k R02` covers a known target open before a later stop. |
| R03 | Partial | `tools/adaptive_walkforward.py:_fold_trades` retains native BTC timestamps. `replay_pair` requires timely closed BTC observations. `-k R03` no longer fabricates leader timestamps. Exact independently frozen dataset and corrected Adaptive results are pending. |
| R04 | Inherited | `tools/strategy_replay.py:funding_cost_r` keeps duplicate-rate and conflict checks. Use original `-k R04`. |
| R05 | Inherited | `tools/gold_oil_lab.py:simulate` retains opening-target priority. Use original `-k R05`. |
| R06 | Inherited | `tools/portfolio_sim.py` has the prior UTC-day reset behavior. Use original `-k R06` midnight-loss case. |
| R07 | Partial | `tools/momentum_lab.py:audit_funding` rejects the 4h sequence with an 8h gap. A median cadence alone cannot prove instrument-specific schedule history under all regime changes. |
| R08 | Inherited | `tools/adaptive_walkforward.py:_fold_trades` retains configured warmup. Use original `-k R08` 100-bar probe. |
| R09 | Inherited | `core/gold_oil.py:manage_paper` retains gap-at-open processing. Use original `-k R09` $80 stop case. |
| R10 | Partial | `core/gold_oil.py:candles` rejects the stale successful fetch under `-k R10`. Complete validation should exercise cache rollover and stale-state publication through the UI. |
| R11 | Local acceptance | `tools/holdout_eval.py:main` reads frozen UTC bounds, excludes pre-window entries from later metrics, and uses an explicit cross-boundary exit policy. Historical generated-at reports are marked unvalidated. |
| R12 | Partial | `tools/gold_oil_lab.py:evaluate_frozen` accepts hashed candle and mark/funding data, calendar splits, trade-count thresholds, expectancy and PF under standard and doubled friction. Need actual frozen venue histories and results against the original thresholds. |
| V01 | Inherited | `tools/load_test.py` retains its explicit failed-close check. Use original `-k V01`. |
| V02 | Local acceptance | `tools/backup_manifest.py` and `tools/restore_db.py:restore` verify a trusted dump digest and independently re-export each restored table. The disposable MariaDB drill also compares source and target rows through SQLAlchemy and rejects an altered users dump before import. Confirm operations can distribute trusted sidecars separately and drill again on the deployment topology. |
| V03 | Inherited | `main.py:trading_loop` continues to publish entry-risk state. Use original `-k V03` and the serial management probe. |
| V04 | Partial | `core/strategy_lifecycle.py:SOURCE_FILES,runtime_profile_fingerprint` binds shared code, startup config and the effective account profile. `test_active_runtime_profile_cannot_borrow_another_approval` verifies a profile or code mismatch. Bind the deployed immutable package and prove the production profile evidence workflow before release. |
| V05 | Local implementation | `database/db_handler.py:compare_and_set_meta` and `core/strategy_lifecycle.py:_persist_transition` distinguish storage errors from update conflicts. Need repeated MariaDB fault injection at the suspension boundary. |
| V06 | Inherited | `database/db_handler.py:set_meta` retains the ordinary published risk document. Use original `-k V06` with MariaDB. |
| V07 | Partial | `dashboard/app.py:_describe_runtime` feeds the header, status sheet, My Bot API and admin status flows. `ve-core.js` renders the canonical state. Eight JS unit cases passed. Browser verification of stale heartbeat and every UI component remains open. |
| V08 | Local acceptance on Linux ARM64 | The build and runtime lock files pin hashes. Fresh CPython 3.12 installed from offline artifacts and passed `pip check`. Rebuild for any different deployment platform. |
| V09 | Inherited | Runtime resolution is unchanged from the 46-package independently scanned set. A fresh advisory scan remains a release-time gate. |
| V10 | Partial | `acceptance_evidence/serial_loop_probe.py` runs the actual serial engine against MariaDB, with 48 accounts, 20 shared markets, 384 synthetic private reads, and 48 persisted risk snapshots. The pinned checkpoint measured 19.517 s at 40 ms per read. Authenticated latency, candidate evaluation under active entries, peak workload and rate-limit capacity remain unverified. |
| PF-N01 | Local acceptance | `tools/paper_forward.py:apply_paper_funding` and `record_paper_funding` scope closed candidates and journal rows by account and trade. `-k N01` prevents the unrelated account debit. |
| PF-N02 | Partial | `mark_at,venue_mark_at` use completed bar timestamps. The runner asks for historical venue mark candles and exposes missing marks. `-k N02` prioritizes the $100 completed candle over the $999 forming candle. Validate exact settlement marks and complete cadence across real paper history. |

## Recovery

Recreate the original suite from the immutable original audit commit and run it with the branch-local MariaDB runner. Keep full failed assertions when archiving the evidence.

```bash
git show 6ecf80960b71c9ee80e95f8c29256c7177ad837f:audit_evidence/independent_audit_cases.py > /tmp/vizhi-original-cases.py
AUDIT_ORIGINAL_SUITE=/tmp/vizhi-original-cases.py AUDIT_PYTHON="$VIZHI_TEST_PYTHON" bash acceptance_evidence/run-suites.sh all
AUDIT_PYTHON="$VIZHI_TEST_PYTHON" AUDIT_SERIAL_ACCOUNTS=48 AUDIT_SERIAL_PAIRS=20 AUDIT_SERIAL_DELAY_S=.04 bash acceptance_evidence/run-drills.sh
PYTHONPATH="$PWD:$PWD/tests" "$VIZHI_TEST_PYTHON" -m pytest -q tests/test_acceptance_execution_evidence.py
node --test tests/js/*.test.js
```

Build the runtime with the separate build and runtime hash locks. Download the declared artifacts to a verified local wheelhouse. Install the build lock in a fresh CPython 3.12 ARM64 environment, then install the runtime lock with `--require-hashes --no-build-isolation` and run `pip check`.

Private venue statements, testnet order and recovery tests, corrected research datasets and a representative capacity envelope remain release blockers. Use testnet credentials in a dedicated environment for adapter qualification. Preserve the existing forward process and its historical logs. See [research handoff](RESEARCH_ENGINE_V4_HANDOFF.md).
