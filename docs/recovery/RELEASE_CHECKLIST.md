# RELEASE CHECKLIST — VIZHI EDGE recovery

Release candidate: `recovery/production-v2` @ this session’s commit.
Never merge to `main` or deploy to production without the owner’s explicit
approval. Nothing in this recovery touched production services, databases,
keys, orders or positions.

## A. Code & tests
- [x] Workspace and branch verified (`~/edge`, origin `VIZHI_EDGE.git`,
      `recovery/production-v2`); no unrelated changes stashed or deleted.
- [x] `python3 -m compileall` clean.
- [x] `pyflakes` no undefined names (unused imports/vars only; dead duplicate
      method removed).
- [x] `bandit` 0 HIGH; MEDIUM false positives reviewed.
- [x] Full suite executed after the final change
      (`PYTHONPATH=.:tests .venv/bin/python -m pytest tests -q`).
      Recorded result: **1147 passed, 0 skipped, 0 failed, 31 subtests**.
- [x] Every confirmed defect has a regression test.
- [x] MariaDB 10.11 staging integration + real `mysqldump`/restore —
      **2 passed** (`STAGING_DATABASE_URL` set).

## A2. Exit execution + independent validation
- [x] Momentum uses real OHLC stops, gap fills at open, stop-before-target,
      entry-bar stop and signal-time ATR sizing.
- [x] Strategy-specific exits replace universal 24h hold: M1/M2/M3 168h,
      H4 EMA20/72h, H5 2 ATR trail/120h.
- [x] Strict candle completeness and funding coverage/interval/rate audits
      fail closed; missing data sets `validation_ok=False`.
- [x] Benchmarks: buy-hold, always-long and real Adaptive baseline.
- [x] Adaptive/Adaptive Pro family (post-R03): Binance production
      −16.94 %/DD17.33 %, Gate +89.45 %/DD11.34 % → PAPER_ONLY; research
      baseline −14.58 %/15.71 % and +67.06 %/11.12 %.
- [x] Gold/Oil actual Gate + Binance XAU/CL positive both venues → PAPER_ONLY.
- [x] SD Unified down-regime redesign rejected on independent data.
- [x] Point-in-time onboarding metadata recorded; delisted survivorship
      limitation explicit.
- [x] Persistent forward process current: 390 cycles / ~6 h 38 m / 0 entries.

## A3. Independent data + integrity
- [x] Momentum entry size uses ATR known at the signal close; future entry
      candle cannot size the trade.
- [x] Overlapping signals pass shared equity, slots, per-pair ownership,
      stop-risk, margin, exposure and drawdown guards.
- [x] Missing funding cannot be zero-cost validated evidence; CLI exits 2.
- [x] Independent Binance 20p × 12,005 and Gate 20p × 9,005 1h datasets,
      0 gaps/duplicates, SHA-256 manifest. Gate funding is 180-day limited, so
      the 9,000-bar Gate run is inspection-only.
- [x] H4/H5 tested and rejected; nothing registered or routed.
- [x] Hardcoded staging DB password removed and live staging credential
      rotated.
- [x] Reusable skills added under `.agents/skills/`.

## B. Strategy evidence
- [x] Crypto replay, actual strategy code, 20 pairs × 3,000 × 1h, real costs:
      V1 177 trades, **−0.212 R, PF 0.73, DD −43.0 R**; V2 59 trades,
      **−0.159 R, PF 0.77, DD −14.4 R**; Adaptive 68 trades, **+1.046 R,
      PF 3.38, DD −5.3 R**, both halves positive. Full table:
      `STRATEGY_MATRIX.md`.
- [x] Replay causality: full history vs cut at 2,400 bars produces identical
      trades closed before the cut (`causal=True`).
- [x] 9,000-bar extension + oldest-2,000-hour untouched holdout, rules frozen
      before reading: Adaptive **+0.545 R/PF 1.90 (n=20)** then +0.771 R;
      V1 +0.179 R then −0.281 R; V2 **−0.245 R**. `HOLDOUT_REPORT.md`.
- [x] Capital-constrained portfolio on real risk interfaces; aggressive-risk
      stress says **do not raise defaults**.
- [x] Regime/volume routing research; no rule adopted (`REGIME_RESEARCH.md`).
- [x] Gold/oil 4h breakout replay + TP sweep (shipped TP 6).
- [x] Config drift fixed (gold TP 6 in config, example and test).
- [x] Paper break-even parity bug fixed and tested.
- [ ] Production fill exports / exact historical loss reconstruction — BLOCKED
      (no data in workspace).
- [x] Peak-to-trough drawdown hold added (`max_drawdown_percent: 15`).
- [x] Funding settlements charged per trade; S&D V1/V2 repair sweep and the
      8-pair 5,000-bar extension are recorded in `STRATEGY_ENGINEERING.md`.
      No variant was robust enough to adopt.
- [x] Corrected momentum and H4/H5 independent-venue evidence in
      `EXTENDED_RESEARCH.md`; all rejected.
- [ ] Positive post-fix forward paper record — **not yet** (390 cycles / 0 trades).

## C. Risk & execution
- [x] Per-trade risk, margin caps, slot cap, total-stop-risk cap, same-side
      cap, daily loss, losing streak reviewed and tested.
- [x] Disabling entries never blocks management of existing positions.
- [x] Persistent lifecycle registry: only `APPROVED_FOR_LIVE` opens real
      money; V1/V2 REJECTED, Adaptive/gold-oil PAPER_TEST; admin + reason +
      `confirm == strategy` required. 8 tests, `STRATEGY_LIFECYCLE.md`.
- [x] Honest runtime status API + My Bot banner; WAITING_MARKET_FILTER uses
      the published leader ADX. 8 tests.
- [x] Bracket placed and verified; failure → flatten + SAFE.
- [x] Break-even never leaves the position unprotected.
- [x] Duplicate order / adoption / ambiguity paths tested against the emulator.
- [ ] Real testnet stop/partial-fill/cancel/reconcile — BLOCKED (no keys).

## D. Clients
- [x] Real Binance and Gate.io public adapters: 17 PASS / 0 FAIL
      (`REAL_CLIENT_TEST_REPORT.md`, JSON saved).
- [ ] Authenticated testnet path — BLOCKED (8 checks).

## E. UI
- [x] 26 screenshots across desktop/mobile; no horizontal overflow, no
      placeholder leakage, real DB figures.
- [ ] Pixel-level visual review — PARTIAL (vision API 403). Owner/human should
      open `docs/recovery/screenshots/desktop-mybot.png` and
      `desktop-dashboard.png` once.

## F. Security
- [x] CSRF, session flags, role/subscription gates, cross-user isolation,
      encryption, redaction, static allowlist reviewed and tested.
- [x] Dependency advisories fixed: Flask 3.1.3, python-dotenv 1.2.4,
      cryptography 51.0.1; OSV re-audit 0.
- [ ] Independent penetration test — PARTIAL / not performed.
- [ ] `SESSION_COOKIE_SECURE=1` and HTTPS in production — owner/server action.

## G. Deployment & recovery
- [x] `deploy/*.sh` syntax clean; install/update/preflight/health/HTTPS/rollback
      reviewed; nginx simulation tests pass.
- [x] `tools/restore_db.py` + 9 backup/restore tests.
- [x] Real MariaDB 10.11 staging: migrations + `mysqldump`/restore round trip
      (2 tests). Production drill not performed.
- [ ] Real install/update on a server — BLOCKED (no VPS/SSH here).
- [ ] Production MariaDB dump/restore — BLOCKED (production untouched).
- [ ] Encryption-key escrow — owner action.

## H. V3 research closure
- [x] Supply & Demand Unified tested against V1/V2 on identical data/costs —
      **REJECTED** (first half negative, doubled cost negative).
- [x] Momentum M1/M2/M3 pre-registered and tested — **all REJECTED**.
- [x] Approval evidence artifact/version-bound and invalidated by code/config
      change.
- [x] Missing/incomplete candle data cannot validate portfolio results.
- [x] UI 26 pages/0 problems and MariaDB staging 2 passed.
- [ ] Live promotion of Unified/Momentum — **NOT APPROVED**.

## H. Release artifacts
- [x] `docs/recovery/WORK_PROGRESS.md` and `TASK_LEDGER.md`
- [x] `MASTER_PLAN.md`, `ARCHITECTURE_AUDIT.md`, `ROOT_CAUSE_ANALYSIS.md`
- [x] `STRATEGY_AUDIT.md`, `BACKTEST_RESULTS.md`
- [x] `RISK_AUDIT.md`, `EMULATOR_TEST_REPORT.md`, `REAL_CLIENT_TEST_REPORT.md`
- [x] `UI_TEST_REPORT.md`, `SECURITY_AUDIT.md`, `BACKUP_RESTORE.md`
- [x] `PRODUCTION_LAYER_AUDIT.md`, `RELEASE_CHECKLIST.md`, `FINAL_REPORT.md`
- [x] `STRATEGY_MATRIX.md`, `FINAL_AUDIT_1.md`, `FINAL_AUDIT_2.md`
- [x] Screenshots and machine-readable replay/client JSON
- [x] Persistent paper forward runner started on public feeds (`paper_forward.py`); ~53 min, 0 trades at audit time — **not** a long-term record
- [x] Push recovery branch to GitHub — `recovery/production-v2`, no secrets
- [x] Load/concurrency: 250 accounts × 20 pairs, MariaDB staging, 0 errors
- [ ] Merge/deploy — **requires owner approval**

## I. Verdict
| Question | Answer |
|---|---|
| Software release-ready? | **YES**, with the PARTIAL/BLOCKED layers named above. |
| Live-money strategy-ready? | **NO.** V1/V2 negative; V1 loses in both halves and all regimes. Adaptive is paper-only until forward-proven. |
| Safe to deploy to production now? | Only after owner approval and the blocked server checks. |
