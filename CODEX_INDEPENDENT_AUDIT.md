# VIZHI EDGE independent adversarial audit

**Release readiness: HOLD software deployment. Withhold financial signoff. Keep live strategy promotion paused.**

Reviewed repository `officialfoneerp-tech/VIZHI_EDGE`, branch `recovery/production-v2`, source **`c5ac7a2a7c2a527f0431fa1158df5afa44f408ab`**. The local branch and its recorded origin ref agreed at capture. The audit used a detached, independent clone at `/home/ubuntu/vizhi-codex-audit-c5ac7a2`. It included no uncommitted implementation work from the primary checkout.

The register records **42 findings**, including **3 critical**. **40 failing regression cases** directly demonstrate 37 defect entries, with three extra cases from parameterization. Five additional entries have browser, dependency, benchmark or committed-artifact evidence. All 1,243 committed tests and 31 subtests passed, with zero failures and zero skips. That coverage and the defect evidence can both be valid.

## Release blockers

1. **Live reconciliation can reverse the sign of P&L.** Two exits averaging $100 with $0.20 fees were reported at $105 and **+$9.795** instead of **−$0.20**. A history timeout also wrote a final P&L using the assumed stop. Partial reductions can discard realized legs and funding is absent from the trade ledger. F03–F05, F13.
2. **Confirmed exchange fills can remain unprotected when DB promotion fails.** A separate case accepted an order for an account and symbol already owned by another strategy on a one-way venue. Local recovery also reports success in some unsuccessful persistence states. F09, F11, F12, F15.
3. **MariaDB cannot persist routine control records.** A legitimate lifecycle suspension fails with “Data too long” and is surfaced as a concurrent update conflict. The engine's normal risk JSON exceeds the same metadata column limit independently. V05, V06.
4. **The ledger fails retry and concurrent close invariants.** A retry doubles one loss in the platform aggregate. In MariaDB, two separately committed −$10 losses produced an aggregate of only −$10. F01, F02.
5. **The runtime cannot be built cleanly from the declared pins in the audited package environment.** The resolver rejected the requirements and the executable environment fails `pip check`. The installed dependency scan found advisories outside the direct pin list. V08, V09.
6. **Research and paper results miss execution and validation invariants.** Clock alignment, opening gaps, restart chronology, stop risk, funding deduplication and holdout selection can all change outputs. The recorded forward evidence has zero traded round trips. Adaptive and Gold/Oil remain paper-only experiments.

## Thirteen production engineering layers

The checklist follows the layer order in the repository's engineering kit and production-audit document. Positive controls are local to the audited scope.

| # | Layer | Verdict | Independent evidence |
|---|---|---|---|
| 1 | Frontend/UI and UX | **Partial** | 26 browser views across desktop/mobile, zero automated layout flags. Pixel spot-check reproduced simultaneous running and stale/unverified indicators. V07. |
| 2 | Backend and API | **Fail** | Core API tests run successfully. Status and reported operation success can diverge from real persisted state. Legacy JSON and error handling merit defensive schema tightening. F09, F16, V03, V06. |
| 3 | Database and financial integrity | **Fail** | MariaDB round trips succeeded for ordinary trades. Closing under a retry or concurrent commits corrupts DailyStats, and metadata writes exceed the schema. F01–F05, V05, V06. |
| 4 | Authentication and authorization | **Partial** | Existing route tests cover login, role/scope denials and session versions. The audit observed no verified cross-user disclosure. Entry eligibility retains earlier permission after a roster failure. Session revocation under partial persistence and MariaDB tenant constraints merit additional defensive tests. F20. |
| 5 | Hosting and deployment | **Fail** | Shell syntax and local nginx tests passed. The exact committed requirements do not resolve cleanly in the audited package environment. Production install, reverse proxy configuration and rollback were outside this isolated audit. V08. |
| 6 | Compute, jobs and trading engine | **Fail** | Offline tests exercise real integration points with synthetic venue responses. Confirmed fill protection, position ownership, live drawdown and restored paper chronology fail. F06, F08–F12, F15, F18. |
| 7 | CI/CD and testing | **Fail** | The repo tests and manual Server workflow provide coverage. A clean dependency build and the 37 independently exercised failure invariants are absent from the release gate. V01, V08. |
| 8 | Security and privacy | **Fail** | Source controls include CSRF, account scoping, restricted static serving and encrypted credential storage. Bandit reports zero high and 43 medium across app and tools. Executable dependencies have 26 distinct OSV IDs across five packages. External penetration testing and production credential/secret handling were outside scope. V09. |
| 9 | Rate limiting and exchange reliability | **Fail** | Public-only client verified 17 checks, including documented contract metadata, timing and closed candles. Missing private fill data can nonetheless finalize invented P&L. Authenticated Binance and Gate testnet cases were blocked. F03, F04, F15. |
| 10 | Caching and data integrity | **Fail** | Known strengths include closed-tail validation and many isolated cache tests. Gold/Oil can reuse expired data after failed refresh, leader context can extend beyond decision time, and funding acceptance permits duplicate timestamps. R03, R07, R10. |
| 11 | Scaling and performance | **Partial** | Local synthetic workload verified all 250 close writes. The 250-account parallel benchmark took 60.18 s scan wall and 12.71 s p95. The production loop is serial per account and includes private I/O. A safe production ceiling is unestablished. V01, V10. |
| 12 | Monitoring and logging | **Fail** | Per-account risk telemetry can be skipped, exceed database capacity, or conflict with a green running label. The platform heartbeat alone does not establish per-account readiness. V03, V06, V07. |
| 13 | Backup, recovery and rollback | **Partial** | Local MariaDB dump and restore matched row counts and hashes for 11 tables. The restore command can still announce success when its own verification query fails. Production restore and key escrow remain unverified. V02. |

## Claims checked against the pinned tree

| Prior claim | Independent conclusion |
|---|---|
| “Software release candidate: PASS” and database/financial integrity PASS | Opposed by the clean resolver failure, the concurrent close counterexample, split-fill sign reversal, and MariaDB control-record failures. [Previous release report](docs/recovery/FINAL_REPORT.md) |
| Paper and live share venue constraints, liquidation treatment and restart-safe break-even | They share parts of the implementation, but paper and live use different code paths and unit contracts. Venue sizing and replaying the same candle after a break-even update fail independently. [Previous parity map](docs/recovery/PAPER_LIVE_PARITY.md) |
| The load run proves zero failed writes and a 250-account process ceiling | The supplied probe misses failed close returns, and the load code uses 40 parallel workers while the main loop iterates accounts serially. Independent row verification was added for the local run. [Previous load report](docs/recovery/LOAD_TEST_REPORT.md) |
| Security and dependency scan found zero advisories | Reproducible for direct pins in this scan. The copied runtime contains affected dependencies and is internally inconsistent. V08 and V09 describe the actual scan boundary. |
| Warmup verification and genuine walk-forward are complete | Common calendar bounds are present. The inner replay ignores a non-default warmup and drops trades still open at fold end. The separate holdout selector has an independently reproduced boundary failure. [Previous layer claims](docs/recovery/PRODUCTION_LAYER_AUDIT.md) |
| Gold/Oil passes doubled costs and otherwise only needs more trades | Both Binance perp doubled-fee PFs fall below the research skill's 1.5 gate. Binance CL's first trade-count half is negative, and actual funding is absent from the two-fee simulation. [Gold and Oil appendix](docs/recovery/GOLD_OIL_EXTENDED_VALIDATION.md) |
| Adaptive positive replay alone cannot establish live readiness | Supported. Raw positive aggregates concentrate by pair, a production scenario loses, fold 1 fails at all budgets, and no closed forward record is supplied. [Independent strategy report](CODEX_STRATEGY_AUDIT.md) |

## Re-evaluation criteria

Resolve exact settlement and capital-protection failures first. Require idempotent reconciliation against replayed fills, atomic platform totals, tested failure recovery and proper risk/approval persistence on MariaDB. Build a clean hashed runtime and pass both the committed suite and the independent oracles. Repeat quantitative validation only after correcting the shared replay engine, using frozen and complete data and reproducible gate records. Confirm separate, authorized testnet behavior and instrumented end-to-end load before assessing any deployment.

## Provenance and scope

- The source archive is the tracked pinned tree. SHA-256 `2bdd3a9c50a9d6cd907b0805d152986384ce3f49c9597373a8774ab0e364379b`. Both the tracked working tree and index were verified clean. Audit files are untracked in the detached clone. [Source fingerprint](audit_evidence/pinned-source.sha256)
- Engineering tests used disposable SQLite, a loopback-only MariaDB 10.11.14 instance, simulated exchange states and the repository's public-only clients. The browser check rendered offline fixture accounts. A full pixel review of every page and an authenticated testnet lifecycle were outside the verified scope. [Public adapter evidence](audit_evidence/public-client.json)
- Security work covered source/control review, existing defensive auth tests, and dependency/static scans. The audit used clean-room fault fixtures for runtime and finance behavior and retained open security review observations separately from evidenced defects.
- No implementation changes, branch pushes, merge, deployment or real-money orders occurred. The primary workspace and existing paper processes were left alone. Production credentials and production databases were outside the audit.

[Defect register](CODEX_DEFECT_REGISTER.md) · [Financial audit](CODEX_FINANCIAL_AUDIT.md) · [Strategy audit](CODEX_STRATEGY_AUDIT.md) · [Test gap report](CODEX_TEST_GAP_REPORT.md)
