# V15 — PRE-DEPLOYMENT VERIFICATION

Generated: 2026-12-09T21:27Z
Target: **staging only** — `vizhi-staging-engine` + `vizhi-staging-web`
Production: **untouched**
C2 / seven-day collector: **not restarted or modified**

---

## 1. Release identity

| Item | Value |
|---|---|
| Branch | `release/v14-financial-integrity` |
| Tested code commit | `77a664d471806f8c0dbc3962b5a5a3419a1655cb` |
| Previous deployed checkout | `1d073705e89c7b401133c4ee1056832411530163` (V13) |
| Release worktree | `/home/ubuntu/edge-v14` |
| Live checkout target | `/home/ubuntu/edge` |
| Staging DB | `/home/ubuntu/edge-staging/data/staging.db` |
| Staging env | `/home/ubuntu/edge-staging/staging.env` |

The final change after the last full run only made the deployment helper pass
the real funding-evidence service into runtime acceptance; the full suite was
re-run on that commit.

---

## 2. Test and financial verification before deployment

| Check | Result |
|---|---|
| Full suite (SQLite + disposable MariaDB + browser) | **1646 passed / 0 failed / 0 skipped / 31 subtests (546.27 s)** |
| Funding worker cold/warm benchmark on live DB copy | PASS — warm p95 29.1 ms, 99.95 % cycle headroom, RSS growth 0.0 MB |
| `deploy_preflight.py` on a fresh read-only copy | `ok: true` |
| `v14_deploy_check.py` on a copy | `ok: true` |
| Backup / restore / migration / rollback on copies | PASS |
| Funding coverage on copy | `unresolved: []`, `spot: []` |
| Runbook placeholders / missing steps | none |
| Monitor units render + bounded rotation | PASS |

Evidence:
`research/external_tech/evidence/funding_v14/audit_v15_final.json`

---

## 3. Pre-deployment runtime snapshot (read-only)

| Item | Value |
|---|---|
| `vizhi-staging-engine` | active, PID 718621, NRestarts 0 |
| `vizhi-staging-web` | active, PID 1176188, NRestarts 1 (11:17:45Z, before deployment) |
| `vizhi-c2-paper` | active, PID 682404, NRestarts 0 |
| Staging DB integrity | `ok` |
| Users / settings / trades | 5 / 5 / 4 |
| `paper_funding` / `funding_coverage` | 0 / 0 |
| Open staging trades | **0** |
| Seven-day collector | running, PID 719666, last slot `20:31:42Z rc=0` |
| Stability monitor | inactive (will be installed/enabled after the deploy) |
| Disk / RAM / swap | 68 % used / 4.4 of 11.9 GB / 4.3 of 10.2 GB |

No live writer was opened by this inspection; SQLite was opened `mode=ro`.

---

## 4. Deployment preconditions

| # | Precondition | Status |
|---|---|---|
| P1 | Tested release commit is `77a664d` | PASS |
| P2 | Release tree clean and pushed | PASS |
| P3 | Full suite green | PASS |
| P4 | C2 healthy before deploy | PASS (NRestarts 0) |
| P5 | Seven-day collector running | PASS |
| P6 | Staging writers quiesced only for the deployment window | planned via `staging_deploy.py` |
| P7 | Verified backup before checkout | planned, under `/home/ubuntu/edge-staging/backups/<stamp>` |
| P8 | Paper-only confirmed by verifier | PASS |
| P9 | Rollback target recorded | `1d07370` |

---

## 5. Deployment decision

**GO for staging deployment.**

Authorized scope: stop/start `vizhi-staging-engine` and `vizhi-staging-web`,
checkout the release commit into `/home/ubuntu/edge`, install/enable the
prepared stability monitor units, run runtime acceptance, and start the fresh
24-hour observation. No production, real money, C2 or collector change.
