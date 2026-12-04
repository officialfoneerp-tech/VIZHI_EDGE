# VIZHI EDGE test gap report

Pinned source `c5ac7a2a7c2a527f0431fa1158df5afa44f408ab`.

## Evidence runs

| Verification | Observed result | Artifact |
|---|---|---|
| Committed Python suite | **1,243 passed, 0 failed, 0 skipped, 31 subtests passed** with MariaDB 10.11.14, Python 3.12.3 and nginx available. The initial restricted-PATH run skipped 14 nginx checks. The nginx-specific rerun passed all 25 cases. | [First run](audit_evidence/full-suite.log) · [Nginx](audit_evidence/nginx-tests.log) · [Pinned suite log](audit_evidence/baseline-pinned.log) |
| New audit regression oracles | 40 expected-invariant failures across 37 defect IDs on the pinned code. Integer tick and dual replay runs account for three extra cases. | [Fixtures](audit_evidence/independent_audit_cases.py) · [Observed failures](audit_evidence/regression.log) |
| JavaScript tests | 8 passed. | [Node test evidence](audit_evidence/js-tests.log) |
| Syntax and bytecode | Tracked deploy and site shell scripts passed `bash -n`. Python application and tools passed `compileall`. | [Audit summary](CODEX_INDEPENDENT_AUDIT.md) |
| UI | 26 rendered views across two viewport sizes, no horizontal overflow or placeholder flags. Two expected no-exchange quote failures. Pixel spot-check found contradictory My Bot running and stale states. | [Browser results](audit_evidence/ui/ui_audit.json) · [Desktop](audit_evidence/ui/desktop-mybot.png) |
| Static and dependency scans | Bandit reported 0 high and 43 medium across app and tools. The direct OSV scan found 0 advisory records in 14 requirements. The copied executable environment produced 51 records, 26 distinct IDs in five packages. Clean resolution failed and `pip check` flagged conflicts. | [Bandit](audit_evidence/bandit.json) · [Direct pins](audit_evidence/pip-audit-osv.json) · [Executable environment](audit_evidence/pip-audit-installed-osv.json) · [Clean resolution](audit_evidence/resolve.log) |
| MariaDB load and restore | 250 accounts × 20 synthetic markets × 40 workers. Scan 60.18 s, p95 12.71 s. Independently verified 250 CLOSED probe records. Restore digest and counts matched all 11 tables. | [Load](audit_evidence/load-250-synthetic.json) · [Restore verification](audit_evidence/restore-manifest.json) |

The baseline venv was copied into the clone. The audit also tested clean dependency resolution separately, which failed. The benchmark used generated OHLCV and the shipped harness with an isolated MariaDB, on a shared host where the baseline and audit processes also ran. It gives a workload sample. The application's serial account loop, live venue latency, retries and order-path load need their own measurement.

## Why existing tests stayed green

| Area | Existing coverage | Missing behavioral assertion | New evidence |
|---|---|---|---|
| Transactional close | MariaDB round trip makes a single close per trade. Paper isolation checks distinct book scoping. | Retrying a settlement is idempotent. Concurrent, independently committed closes preserve the aggregate. | F01, F02 |
| Exit reconciliation | Fake exchange tests cover bracket presence, flattening and basic position drift. | Across fill history ordering, actual size, average price, funding and fees reconcile to the independently computed lifecycle ledger. A failed history read cannot finalize settlement. | F03–F05, F09, F13 |
| Capital risk | Drawdown tests feed realized sequences or paper current equity. Read-failure tests cover individual brakes. | Live open mark loss, stale roster permission and cross-strategy pair/risk ownership are exercised together. | F06, F12, F20 |
| Recovery and writes | The stop placement test double records method calls as success. Persistent paper tests exercise single-cycle break-even and historical scans. | Crash at each exchange/DB boundary, update persistence, restart with both protection IDs, replay same candle twice, and process all bars after a recovered fill. | F08, F10, F11, F15, F18 |
| Price and quantity | Paper parity explicitly expects a numeric 3 to mean three decimal places in its mock. Other tests validate minimum notional assuming their inputs already denote contracts. | Use an explicit CCXT precision mode and the same size in live and paper at integer steps and non-unit multipliers. | F07, F17 |
| Funding | Unit tests check sign and the selected interval. A helper test explicitly expects zero for absent data. | Assert unique events and authentic coverage at the full-harness boundary. Reconcile wallet and attributed trade P&L without double posting. | F13, R04, R07 |
| Replay causality | `test_replay_integrity.py` varies a future suffix on an aligned stub and checks exit availability. `test_portfolio_sim.py` verifies last closed marks, same-time exits and realized compounding. | Test offset leader timestamps, decision-time entry availability, gaps, midnight accounting, and holdout inclusivity. | R01–R03, R06, R11 |
| Walk-forward | `test_walkforward_alignment.py` tests common boundary construction with a 250-bar window. | Non-default warmup reaches the replay. The reports include boundary-open positions and record how those positions are resolved. | R08 and source review |
| Gold and Oil | `test_gold_oil.py` covers a lab stop gap and paper ordinary stop/target tests. | Verify known opening target ahead of a later intrabar stop, the corresponding paper stop-gap behavior, and ancient cached data after refresh failure. | R05, R09, R10 |
| Monetization | Sequential payment and confirmation succeed in account integration tests. | Fail after decision persistence, resume entitlement provisioning exactly once. | F16 |
| R reporting | Several tests check R from original stops on specific summary or notification routes. | Apply the original risk oracle to the strategy Lab payload after the stop moves. | F19 |
| Lifecycle and status | Lifecycle business rules use the default SQLite fixture. An engine call-order test checks source text. Status tests supply risk and heartbeat records to the reader. | Write and read a real registry in MariaDB. Verify real risk JSON fits on MariaDB and the primary engine path reaches publishing. Require fingerprint coverage of shared code. | V03–V06 |
| Restore and scaling | MariaDB dump/restore test searches for a marker account. The load probe counts raised errors. | Assert the post-import verification call succeeds and compare checksums and row counts for every table. Read back actual close status. | V01, V02 and independent manifest |
| UI/operations | Layout smoke looks for overflow, placeholder strings and unexpected redirect. | Assert semantic cross-surface agreement among the green running indicator, heartbeat, enabled state and entry hold. | V07 |
| CI/packaging | The Server workflow is operator-dispatched. A preassembled environment can pass tests. | Build from a fully resolved, hashed runtime set on a clean worker before attaching a release verdict. | V08, V09 |
| Auth and account isolation | Existing security and cross-user tests exercise access boundaries in SQLite, and the browser fixture uses actual sign-in with CSRF enabled. | Add MariaDB tenant-policy integration, verify revocation and billing across partial writes, validate typed request schemas, and enforce endpoint coverage inventory. | Defensive source review and existing suite. No new security exploit reproduction was used. |

## Existing test sensitivity checks

In-memory mutations leave the tracked source intact. The current stop-first test detected target-first same-bar ordering. The current positive-funding test detected a reversed cost sign. The suffix-invariance test and the exit-availability test both stayed green after setting entries a further two hours earlier. Those are useful positive controls for the checks they name, and direct evidence that they do not validate the entry clock in R01. [Mutation results](audit_evidence/mutation-sensitivity.json) · [Audit code](audit_evidence/check_test_sensitivity.py)

## High-value regression sequence

1. Adopt the closed-trade journal arithmetic tests on SQLite and MariaDB. Add concurrent first-close-of-day, duplicate exchange events, partial close followed by a later fill, and precision/commission currency checks.
2. Run venue-adapter contract tests with a persistent emulator and fault injection after each observable fill, bracket, cancel and write boundary. Require owner-approved testnet confirmation before treating the adapters as production-verified.
3. Put stage lifecycle suspension, active risk snapshot and post-restart safety in a release smoke test. Treat missing or obsolete telemetry and failed eligibility refresh as explicit entry holds.
4. Measure test sensitivity with bounded mutations such as wrong-side/last-price ledger math, current-stop R, skipped margin/stop caps, wrong leader clock, golden trade-day reset and duplicate funding sequence. Every corresponding test should fail when the incorrect behavior is substituted.
5. Correct research event ordering, windows, data manifests and upfront gates before ordering another broad backtest. The targeted cases are sufficient to prove the audited defects.
6. Run a staged full-cycle benchmark with realistic account state and an immutable runtime package, then compare row-level balances and risk events through restart and restore.

## Reproducing audit cases

Run from the detached audit clone. For the MariaDB cases, set `AUDIT_DEFECT_DB_URL` to a fresh local disposable schema explicitly named `vizhi_defect_test`. The F02 fixture clears trades and daily aggregates in that schema to synchronize the two transactions. The baseline staging suite uses a separate throwaway schema. Do not point either harness at a data-bearing account.

```bash
PYTHONPATH="$PWD:$PWD/tests" .venv/bin/python -m pytest -q audit_evidence/independent_audit_cases.py
.venv/bin/python audit_evidence/research_readback.py
node --test tests/js/ve_core.test.js
git archive --format=tar c5ac7a2a7c2a527f0431fa1158df5afa44f408ab | gzip -n | sha256sum
```
