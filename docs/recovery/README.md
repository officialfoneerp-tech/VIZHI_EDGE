# VIZHI EDGE — recovery evidence pack

Read in this order:

1. `FINAL_REPORT.md` — verdict, root causes, test counts, owner actions.
2. `ROOT_CAUSE_ANALYSIS.md` — why the bot profits briefly then bleeds; what is
   proven and what is not.
3. `BACKTEST_RESULTS.md` / `STRATEGY_MATRIX.md` / `STRATEGY_ENGINEERING.md` — reproducible crypto,
   gold/oil and the required strategy comparison table.
4. `PRODUCTION_LAYER_AUDIT.md` — all thirteen layers and their status.
5. `REAL_CLIENT_TEST_REPORT.md` / `EMULATOR_TEST_REPORT.md` — client and
   emulator verification, including what is BLOCKED.
6. `UI_TEST_REPORT.md` / `SECURITY_AUDIT.md` / `RISK_AUDIT.md` /
   `LOAD_TEST_REPORT.md`.
7. `BACKUP_RESTORE.md` — restore and rollback procedure.
8. `RELEASE_CHECKLIST.md` / `RELEASE_NOTES.md` / `RELEASE_PACKAGE.md`.
   `FINAL_AUDIT_1.md` (release) and `FINAL_AUDIT_2.md` (strategy/risk) are the
   two independent final audits.
9. `RESEARCH_EVIDENCE.md`, `STRATEGY_DISPOSITION.md`,
   `BACKTEST_INTEGRITY_AUDIT.md`, `ADAPTIVE_ENGINE_DESIGN.md`,
   `STRATEGY_VALIDATION_MATRIX.md`, `EXTENDED_RESEARCH.md`,
   `EXIT_RESEARCH.md`, `ADAPTIVE_EXTENDED_VALIDATION.md`, `ADAPTIVE_ROOT_CAUSE.md`,
   `GOLD_OIL_RESEARCH.md`, `SD_UNIFIED_FAILURE_ANALYSIS.md`,
   `PORTFOLIO_RISK_REPORT.md`,
   `FORWARD_TEST_REPORT.md`, `SYSTEM_STATUS_AUDIT.md`,
   `STRATEGY_LIFECYCLE.md`, `PORTFOLIO_SIMULATION_REPORT.md`,
   `STRESS_TEST_REPORT.md`, `REGIME_RESEARCH.md`, `HOLDOUT_REPORT.md`, `FINAL_AUDIT_3.md`, `FINAL_AUDIT_4.md`.
10. `FINANCIAL_INTEGRITY_AUDIT.md` — every research engine against look-ahead,
    sizing, costs, funding, stops, exposure, margin, drawdown and venue
    minimums, each row naming the test that proves it.
11. `RISK_PROFILES.md` / `MIN_ORDER_AUDIT.md` — the versioned risk budgets and
    what a small account can actually execute.
12. `SD_REJECTION_RESEARCH.md` / `FUNDING_CARRY_RESEARCH.md` /
    `DRAWDOWN_CONTROL_RESEARCH.md` / `CORRELATION_CONTROL_RESEARCH.md` /
    `GOLD_OIL_EXTENDED_VALIDATION.md` — the V3.1/V3.2 hypotheses, including the
    ones that failed and why.
13. `WORK_PROGRESS.md` / `TASK_LEDGER.md` — persistent state and every task.
14. `OVERNIGHT_REPORT.md` — the most recent overnight pass and its resume
    checkpoint.

Artifacts:
- `backtest_crypto_8pairs.json`, `backtest_crypto_20pairs_funding.json`,
  `backtest_crypto_8pairs_5000_funding.json`, `adaptive_adx_ab.json`,
  `sd_v1_sweep.json`, `sd_v2_sweep.json`, `backtest_gold_oil_sweep.txt`,
  `portfolio_adaptive.json`, `portfolio_sdv1.json`, `portfolio_all_strategies.json`,
  `stress_validation.json`, `regime_research.json`, `holdout_eval.json`,
  `backtest_8x9000_all.json`, `portfolio_aggressive_5pct.json`,
  `exit_research_summary.json`, `adaptive_binance_8x12000.json`,
  `adaptive_gate_8x3000.json`, `gold_oil_independent.json`,
  `research_artifact_hashes.txt`,
  `portfolio_aggressive_10pct.json`, `docs/recovery/extended_dataset_manifest.json`
  (independent data manifest; raw candles stay outside git)
- `real_client_verify.json`, `screenshots/` (desktop + mobile PNGs)

Nothing in this pack contains an API key, password, encryption key, customer
record or production trade data.
