# Remaining defect ledger — 24 h audit

Read-only audit at 2026-12-08T05:53:46.935642+00:00. No fix has been applied.

| ID | Severity | Status | Defect | Acceptance impact |
|---|---|---|---|---|
| S24-1 | High | OPEN | CL/USDT BadSymbol loop: `core/exchange_handler.fetch_ohlcv` logs and returns None, so gold/oil `note_error` never runs and the guard never learns. 2 828 errors in 23.3 h. | API-error criterion FAIL |
| S24-2 | High | OPEN | `staging_verify.errors_since_start.ok` is true with zero tracebacks; ERROR/BadSymbol counts never affect monitor criticals. | Monitor criterion FAIL |
| S24-3 | Medium | OPEN | Fees check counts NULL fees on OPEN trades; WIF open since 16:01 caused 56 false fees alerts. | Monitor noise |
| S24-4 | Medium | OPEN | Log window falls back to the last 100–300 kB when the literal start timestamp is absent; counts can be understated. | Evidence quality |
| S24-5 | Low | OPEN | No staging account selects Supply & Demand; no forward book exists. | S&D evidence N/A |
| S24-6 | Low | OPEN | C2 fees/funding not separately exposed (0 closed trades); only cash drift known. | Metrics partial |
| S24-7 | Low | OPEN | Adaptive per-pair rejection reasons not persisted. | Explanation partial |

No code, service, strategy or deployment change was made during this audit.
