# VIZHI EDGE post-fix independent verification

**Verdict: HOLD software deployment and all live trading. HOLD release of paper results as validated performance.** Offline development and explicitly experimental paper testing can continue. Pinned implementation **`1b82159887a1a7a3eed91b4c6aac45dcd6b9220c`**, `recovery/production-v2`. Original acceptance criteria **`6ecf80960b71c9ee80e95f8c29256c7177ad837f`**, `audit/codex-independent-v1`, audited baseline `c5ac7a2a7c2a527f0431fa1158df5afa44f408ab`.

The reported **1,325 current tests and 40 original cases passed**. The imported test file and original committed file are byte-for-byte identical. The **46 of 49 fixed** figure does not meet the original acceptance criteria. Of the 42 original Codex findings, **17 satisfy acceptance in the audited scope, 24 are partial, and 1 remains open**. The seven additional GLM findings stayed green in the current suite. I did not repeat that separate audit or count its seven as independently accepted end to end.

## Independent verification results

| Check | Result |
|---|---|
| Current committed suite | **1,325 passed, 0 failed, 0 skipped; 31 subtests passed**, MariaDB staging and a separate MariaDB defect schema. [Full output](postfix_evidence/full-suite.log) |
| Original suite | **40 passed, 0 failed, 0 skipped** on the same pinned source with fresh fixture DB state before the full suite. [Original output](postfix_evidence/original-suite.log) · [File digests](postfix_evidence/original-suite-digests.txt) |
| Acceptance extensions | **24 case failures** in offline fault and financial fixtures. These tests encode the outstanding behavior, separately from the developer's green suite. [Tests](postfix_evidence/postfix_checks.py) · [Output](postfix_evidence/postfix-checks.log) |
| Dependencies | Fresh Python 3.12 environment installed the shipped requirements and passed `pip check`. OSV reported **0 findings across 46 frozen installed runtime packages** before test tooling was added. The current `requirements.txt` is a direct-pins file, and there is no fully resolved, hash-locked Python runtime in the release tree. [Install](postfix_evidence/clean-install.log) · [Resolved runtime](postfix_evidence/clean-install-freeze.txt) · [OSV](postfix_evidence/runtime-osv.json) |
| Release checks | Compile and shell syntax checks passed. Eight JavaScript tests passed. App Bandit scan found 0 high and 11 medium flags, principally interpolated internal SQL and the Telegram timeout heuristic. The flagged Telegram call supplies an explicit timeout. Playwright rendered 26 views with zero layout problems and two no-exchange quote 503s. The desktop My Bot view was visually spot-checked. All 28 research artifact hashes matched. [JS](postfix_evidence/js-tests.log) · [Bandit](postfix_evidence/bandit.json) · [UI](postfix_evidence/ui-audit.json) · [Artifact hashes](postfix_evidence/research-hashes.log) · [Pinned source digest](postfix_evidence/source-archive.sha256) |
| Private venue and deployment | Authenticated venue conservation and recovery, exchange-specific fees and funding statements, and a production workload ceiling remain unverified. No private venue calls or real orders were used. |

## Critical financial and operational failures

### F03 and F05 · exact settlement and partial fills

`core/supply_demand.py:1214–1259,1684–1742` reads up to 20 same-symbol fills and filters by side. It still applies a fixed two-sided taker rate, ignores actual fill IDs and fees, and trusts stored entry price for the lifecycle. The original F03 fixture's fees coincidentally match the taker estimate. The original F05 fixture tests a reduction; a later entry partial-fill average is still discarded.

- With buy 2 at $100 and exits 1 at $95 plus 1 at $105, the gross is $0.00 and actual entry and exit fees of $0.12 + $0.21 + $0.37 imply **−$0.70**. Posted **−$0.20**. Repeating the first exit fill ID changes the observed VWAP from $100 to **$98.3333**.
- Later entry fills increasing size from 1 to 2 with cumulative VWAP $105 leave the recorded entry price at $100. An empty history response also triggers the old assumed-stop fallback (F04). A timeout has the new retry behavior.
- **Acceptance:** match immutable venue/account/fill identities to the entry and exit executions, reconcile quantities and basis across all legs, book venue-reported signed fees in their asset with conversion where needed, and leave incomplete evidence unsettled. Use actual event timestamps. `-k 'test_F03 or test_F04 or test_F05'`.

### F12 · transactional ownership

`core/supply_demand.py:2158–2182,2549–2574` reads ownership, then independently commits `DBHandler.create_pending()` at `database/db_handler.py:1149–1187`. The original case proves a preexisting foreign row blocks an entry. A barrier before reservation makes two workers observe the same free account and symbol. Both record a pending live row and both call the synthetic adapter. The SQLite and MariaDB cases each return **two placements and two rows**, against one of each. See the separate MariaDB probe. The production loop's serialization within one process cannot replace a transactional invariant across workers and restart overlap.

**Acceptance:** atomically acquire a unique exchange-account and symbol reservation before any order; resolve it only after terminal venue and bookkeeping state. Retain management during ownership conflicts. `-k test_F12`.

### F15 and F11 · protection while persistence is unavailable

`core/supply_demand.py:1519–1557,2317–2349` now attempts protection after promotion failure. Two remaining paths are observable with the synthetic venue.

- A legacy or incomplete pending intent has no stop. When `close_position()` returns false, the bot logs **position emergency-closed** and flags `PROMOTION_FAILED_NO_STOP`. The same return-value assumption exists in the fresh-fill path. A raised exception is handled differently.
- A persisted stop placed during promotion failure can be placed again on recovery. The fixture records **two stop placements**. The recovery builds intent without existing order IDs, and `DBHandler.promote_pending()` omits them from the returned live row. `bracket()` also reports success when both the ID write and its readback fail because `read_ok=False` bypasses the mismatch check. An acknowledged reduction should likewise be verified against remaining exchange quantity before declaring flat.
- **Acceptance:** failure or unknown reduction must explicitly report exposure and hold further entry; keep retrying protection with deterministic identities and verify remaining size. Use durable recovery state across a successful stop placement, a failed write, and restart. `-k 'test_F15 or test_F11'`.

## Funding and paper regressions

**F13, High.** `core/supply_demand.py:1260–1326` scans a best-effort funding snapshot at close, compares symbol strings literally, uses no exit cutoff, and deduplicates only within that call. When the first read times out, later cycles never revisit the closed trade. The late and settlement-symbol fixtures both leave **−$0.20** in the book, against **−$3.20** with the signed $3 debit. Missing IDs and malformed events also lack a durable attribution contract. **Acceptance:** persist venue/account/event IDs, use normalized contract identity and effective holding intervals, backfill delayed events idempotently, and reconcile cashflows with realized wallet movements. Settlement completeness should have a distinct state from position-flat and sibling cleanup. `-k test_F13`.

**PF-N01, High, introduced by paper funding.** `tools/paper_forward.py:132–154,197–202` filters open rows by user but reads recent closed rows for all users. It writes the caller's user ID into the ledger, regardless of the closed trade's owner. An otherwise empty fixture account received another account's **−$2** funding debit. The helper's cursor also uses pair and strategy without user scope (`database/db_handler.py:1471–1482`). **Acceptance:** scope lookup, cursor and insertion to the same user and trade; enforce that ownership in persistent data. `-k test_N01`.

**PF-N02, High, introduced by paper funding.** `tools/paper_forward.py:88–111` checks candle open timestamps against settlement time. A 04:00 settlement used the close of the 04:00–05:00 candle (**$999**) rather than the last known **$100**. At 1% for one unit, that changes the simulated debit from $1.00 to $9.99. Missing marks also fall back to entry price, and coverage eventually treats a window as valid on any observed event. **Acceptance:** use exchange settlement mark, or an explicitly labeled causal approximation from bars closed by the event; invalid gaps must remain visible and prevent a validation pass. `-k test_N02`.

## Research, governance and recovery

- **R03:** The direct BTC feature window in `tools/strategy_matrix.py:87–100,173–184` is clipped to closed timestamps, so the original offset-leader regression passes. In `tools/adaptive_walkforward.py:67–75`, a left as-of join retains the pair timestamp and relabels the last BTC observation as current for each missing hour. The probe turns a leader last seen Jan 11 10:00 into data through Jan 12 15:00. Preserve actual BTC observation time and reject stale coverage. The pinned committed candle manifest did not match the available research cache, so the old replay cannot be reproduced exactly from that cache. A single cache-pinned Binance 8×3,000-hour diagnostic matched the local cache manifest for all eight candle files and matched the committed manifest for none. It produced 40 trades, +14.1021R raw and PF 1.5384. The simulated production book reported +72.660%, 13.370% drawdown and 29 closes. The old published book reported +79.099% and 28 closes. Input provenance, entry time and portfolio semantics differ, so this is not an isolated estimate of the leader fix or independent promotion evidence. [Diagnostic and inputs](postfix_evidence/adaptive-replay.json)
- **R12:** The disclosure is corrected. `tools/gold_oil_lab.py:116–119,217–249` still charges only a constant round-trip fee and makes halves by trade count. Doubled-fee PF is **1.4817** for Binance XAU and **1.4794** for CL. CL's first half is **−0.7533R**. A synthetic 100→110 example on $3 risk yields 3.2867R under the fee-only lab, versus 3.1177R after $0.147 actual price-based fees, $0.30 funding and $0.20 slippage. This example shows sensitivity, not a new market result. Require funding, slippage, frozen calendar partitions, artifact provenance, and the original PF/half gates. No new Gold/Oil sweep.
- **V02:** A missing count now raises. A real 12-table disposable MariaDB restore matched counts and hashes. A second valid SQL import omitted the users table's contents, kept one trade, and the shipped restore command still returned success. Require a trusted multi-table expected manifest, compare counts and content, and verify before cutover. [Restore drill](postfix_evidence/restore-drill.json)
- **V04:** The digest includes `core/order_constraints.py`. V2 still omits the shared `core/supply_demand.py` live executor. `main.py:192–215,700–702,968` uses a startup-loaded config but approval verification reads a fresh disk config via `core/strategy_lifecycle.py:172–189,214–233`. A hash over disk is not an active-configuration binding. Require an immutable executable/config manifest and the actual per-account profile and effective settings. The audit verified these defensive contracts without changing approval state.
- **V10:** The shipped benchmark still runs the account workload in a thread pool, and the production loop remains serial. I ran the real loop over disposable MariaDB with modeled private reads and verified the resulting risk snapshots. This measures the serial management path only. No result here establishes capacity for authenticated venue round trips, write failures under production load, or a 250-account ceiling. See the [serial probe](postfix_evidence/serial_loop_probe.py) and the [24-account run](postfix_evidence/serial-loop-24.json) and [48-account run](postfix_evidence/serial-loop.json). The latter measured **18.152 s** with 20 shared markets, 384 modeled private reads at 40 ms each, and 48 persisted risk snapshots. The 24-account run took 5.180 s with 192 modeled reads at 20 ms.

## Disposition of all 42 original findings

**Accepted** means the original invariant is supported in the audited scope. **Partial** means a prior failure mode improved and an original requirement still fails or lacks evidence. **Open** means the implementation has no qualifying correction for that requirement. Reproduction commands and the exact pinned baseline are in [REPRODUCE](postfix_evidence/REPRODUCE.md).

| ID | Disposition | Verified correction and residual acceptance |
|---|---|---|
| F01 | Partial | Sequential retries pass. Barrier-aligned close calls on the same row still post **−$20** instead of **−$10**. `database/db_handler.py:983–1036` performs a plain read and then updates the row. Require a conditional update or row serialization with one posting. `test_F01_two_sqlite_closers`. |
| F02 | Accepted | Atomic upsert replaces aggregate read-modify-write on both dialects. The original MariaDB case, two committed −$10 trades, produces −$20. |
| F03 | Partial, critical | Correct VWAP for distinct matching rows of the fixture. Actual fees and fill identity fail, as above. |
| F04 | Partial | History exceptions defer settlement. An empty successful response finalizes an assumed price instead of preserving an unresolved state. `test_F04_empty`. |
| F05 | Partial | Reduction fixture books the earlier leg when the history contains it. Later entry fills update quantity and keep stale cost basis. `test_F05_later`. |
| F06 | Partial | The risk method uses passed marked equity. Runtime calls at `main.py:575,770,904` still supply wallet-only inputs, `core/user_runtime.py:560–564` never refreshes marked equity, and the peak is reconstructed from realized events. Require a live marked-equity feed and a cash-flow-adjusted persistent peak. `test_F06_live_call_site`. |
| F07 | Accepted | CCXT tick mode uses actual steps. All three original Decimal quantity-grid cases pass. |
| F08 | Accepted | Break-even activation timestamp is persisted and the activation candle is protected from retroactive reevaluation. Original repeat-poll and shipped break-even tests pass. |
| F09 | Partial | A failed close commit no longer reports success. After a successful commit, a false sibling-cancel return is ignored and never retried because the row is closed. Require separately verifiable, durable cleanup. `test_F09_failed_post_close`. |
| F10 | Accepted | Persisted replacement stop is recognized by the account orphan sweep. Original restart-context case passes. |
| F11 | Partial | Known disagreement in stop-ID readback triggers a guard. Unavailable readback still yields successful durable-bracket reporting. `test_F11_unknown`. |
| F12 | Partial, critical | Established owner blocks sequentially. The synchronized race yields two placements and two intents on SQLite **and MariaDB**. [MariaDB counterexample](postfix_evidence/mariadb-ownership.log) |
| F13 | Partial | First-response signed totals and duplicate IDs in one response work in the original shape. Delayed posting, normalized contract symbols and cross-cycle event persistence remain open. `test_F13_late`, `test_F13_derivative`. |
| F14 | Accepted | Paper equity query failure propagates instead of resetting to starting stake. Original read failure passes. Paper funding introduces distinct cashflow availability risks tracked above. |
| F15 | Partial, critical | Attempts protection from pending intent. Failed emergency reduction can be reported as success, and DB recovery can place a second stop. `test_F15_failed`, `test_F15_recovery`. |
| F16 | Partial | The simple grant failure resets pending and allows retry. When the grant itself commits but persisting the paid marker fails, retry creates **two grants** for one payment. `dashboard/accounts.py:645–678`. Require a durable idempotency key across entitlement writes. `test_F16_retry`. |
| F17 | Accepted | Base quantity, venue contract minimum and quote notional match in the original Gate-shaped fixture. The verification is scoped to the unit conversion. |
| F18 | Accepted | Paper pending fills store historical effective time and the manager processes the subsequent stop. Original restart-fill case passes. |
| F19 | Partial | Uses the immutable original stop, but still multiplies by mutable `Trade.amount` at `database/db_handler.py:1105–1127`. A +$10 close with $10 original risk reports **2R** after quantity halves. Separate immutable initial size/risk from remaining size. `test_F19_partial`. |
| F20 | Accepted | Registry fault clears cached Pro and entry permissions and preserves the runtime for management. Original fault fixture passes. |
| R01 | Partial | Clock labels now use observable time. Both replays still execute the already-used close or signal price. With signal at 100 and next open 101, the matrix books **100**. Preserve the original next-eligible-open acceptance. `test_R01_next_open`. |
| R02 | Partial | Both adverse stop-gap tests pass. The matrix still books a later stop before a target crossed at an observable opening print. Require opening events before intrabar ambiguity. `test_R02_known_open`. |
| R03 | Partial | Direct offset-series causality passes. Stale walk-forward leader observations are relabeled to the pair's timestamp. Historical artifact validation remains incomplete. `test_R03_walkforward`. |
| R04 | Accepted | Research funding deduplicates identical rates at a timestamp and rejects conflicting rates. Original duplicate-cost regression passes. |
| R05 | Accepted | Gold/Oil lab applies an opening target before later intrabar events. Original opening-price probe passes. |
| R06 | Accepted | The simulator initializes the new UTC day before settlement; the original midnight loss triggers the 5% hold. |
| R07 | Partial | Duplicate timestamps fail coverage, but the 12-hour floor for allowable gaps accepts one missing scheduled interval for a known 4h contract. `tools/momentum_lab.py:358–399`. Require venue/instrument cadence and explicit interval coverage. `test_R07_known_four_hour`. |
| R08 | Accepted | Configured warmup reaches the fold replay. The 100-bar original assertion passes. |
| R09 | Accepted | Gold/Oil paper closes through a known stop gap at the opening print. Original $80 case passes. The broader costs and research policy are R12. |
| R10 | Partial | Failed refresh no longer serves the expired cache. A successful response containing day-old candles is still accepted and recached `core/gold_oil.py:76–117`. Enforce latest closed-candle freshness and publish the hold. `test_R10_old_rows`. |
| R11 | Partial | Both ends of the selector are now bounded. `tools/holdout_eval.py:32–56` still infers start from report generation minus bar count, mixes pre-window trades into “after,” and strips timezone offsets instead of normalizing them. Require manifest bounds and UTC attribution, including an explicit policy for cross-window exits. |
| R12 | Partial | Corrected report. Exact funding, slippage, frozen calendar partitions and thresholds remain outstanding. |
| V01 | Accepted | The load write probe raises on failed trade close. Original failure injection passes. |
| V02 | Partial | Unreadable post-import count fails. A real missing-user import still reports success. Require trusted multi-table verification. |
| V03 | Accepted | Default-strategy cycle publishes risk state. Original fixture and serial management drill show it. |
| V04 | Partial | Order constraints added. Shared executor coverage and active config/profile binding remain incomplete. `test_V04_shared_execution`. |
| V05 | Partial | Lifecycle transition now persists on MariaDB. `database/db_handler.py:899–912` returns false on storage error and `core/strategy_lifecycle.py:347–353` still reports it as concurrency. Keep distinct failure states and assert them through suspension. |
| V06 | Accepted | Full ordinary risk payload persists and reads back through the MariaDB schema. Original real-dialect case passes. |
| V07 | Partial | My Bot panel reports enabled without heartbeat, but the shared header and bot-status sheet still show a green **RUNNING** concurrently with **STALE**. `dashboard/static/js/ve-core.js:414–440` derives the badge from configured state. Use canonical heartbeat status for every running label. [Browser screenshot](postfix_evidence/ui-desktop-mybot.png) |
| V08 | Partial | Clean runtime install and `pip check` verified. No hash-locked Python transitive set supports reconstructing the same environment from the candidate. |
| V09 | Accepted | OSV reported zero known vulnerabilities in the 46-package fresh resolved runtime set. That is the scanned dependency scope. |
| V10 | Open | Documentation now concedes the mismatch, but the product benchmark still cannot support a process ceiling. Two independent serial management samples give a bounded local observation. |

## Release gates

Require exact, idempotent fill/fee/funding reconciliation and transactional account-symbol ownership. Verify bounded protection and explicit outcomes through incomplete DB writes, unconfirmed reduction, and recovery. Correct paper owner attribution and the funding clock before treating forward performance as evidence. Verify trusted restore manifests and the active deployment fingerprint, and build from a reproducible runtime lock. Keep Adaptive and Gold/Oil **PAPER_ONLY** under the original research gates. A scoped authenticated testnet exercise and representative production-cycle capacity measurement remain release prerequisites.

The verification and evidence commits contain audit material only. No application source was changed, and the implementation branch, existing paper processes, production credentials and deployment were outside operational scope.
