# MASTER PLAN — VIZHI EDGE production recovery

Owner objective: move the platform from “sometimes profitable for two days,
then losing for thirty” to a complete, tested, secure, release-ready system —
without hiding unresolved work or enabling real money for an unproven strategy.

## Phase order (dependency-driven, not calendar-driven)
1. **Baseline & environment** — clean branch, repeatable test command, full
   suite, dependency audit, static analysis.
2. **Defect repair loop** — reproduce → root cause → fix → regression test →
   targeted tests → full suite → commit.
3. **Thirteen-layer audit** — every layer gets PASS / PARTIAL / FAIL / BLOCKED
   with the evidence that produced it.
4. **Strategy recovery & evidence** — every registered strategy inspected;
   independent replay on real historical candles with real costs; no tuning on
   the final holdout.
5. **Risk & execution** — position sizing, caps, stops, brackets, restart
   recovery, paper/live parity.
6. **Emulator & real clients** — the actual engine against the in-repo
   simulator; the actual adapters against live public exchange APIs.
7. **UI, security, operations** — browser screenshots, account isolation,
   secrets, backup/restore drill, deployment and rollback.
8. **Release candidate** — final regression, package, release notes, verdict.

## Rules used throughout
- Preserve `main` and production history; work only on
  `recovery/production-v2`.
- Never touch production services, databases, keys, orders or positions.
- Never invent trade records. If data is unavailable, say so and mark the
  affected conclusion incomplete.
- A test is not “passed” unless it was executed in this workspace.
- Software release readiness and live-strategy readiness are separate
  decisions. This recovery can pass the first and, on the evidence, fail the
  second — and must say so.

## Definition of done
- Full suite green on the committed tree, with counts recorded.
- Every confirmed defect fixed with a regression test.
- Every layer status evidenced; every BLOCKED item named with what would
  unblock it.
- Reproducible replay report and real-client report.
- Deployment, rollback and restore instructions verified to the extent the
  workspace permits.
- `FINAL_REPORT.md` states the verdict and the remaining owner actions.
