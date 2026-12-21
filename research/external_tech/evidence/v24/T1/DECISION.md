# V24-T1 decision — REJECTED

- UTC: 2026-12-21T16:26:28.421142+00:00
- Task: C2/VOL causal regime/side guard
- Branch: `research/v24-t1`
- Decision: **REJECTED**
- Reason: pre-registered gates failed honestly (verdict=REJECT): overall gates net_expectancy, profit_factor, drawdown_no_worse, year_bucket_stability, chronological_halves, cost_stress, mtm_cross_check, multiple_testing failed. C2 arm failed all return/risk gates (cand exp -0.0062R PF 0.990 vs base -0.0050R PF 0.992, maxDD 102.98 vs 95.12R); VOL arm passed return/risk/cost/halves/stability gates (cand exp +0.0838R PF 1.155 vs base +0.0406R PF 1.073, maxDD 32.59 vs 47.98R, 2x/3x positive) but failed pre-registered multiple_testing (BH adj p 0.3188, DSR 0.0151). No re-tuning or retry; auto-rejected.
- Pre-registration commit: `871954fdcf8a106bf5be2c95ac8343fa4395e010`
- No strategy/config/risk/paper-state/production change was made.
- Failed experiments are not repeated; owner approval required before any promotion.
