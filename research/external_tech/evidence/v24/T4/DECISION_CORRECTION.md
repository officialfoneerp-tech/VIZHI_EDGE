# V24-T4 decision — CORRECTED REPORTING (verdict unchanged: REJECTED)

- Corrected UTC: 2026-12-23
- Trial: V24-T4 Adaptive volatility/regime context
- Branch: `research/v24-t4`
- Original implementation evidence commit: `0e5b0184ad0a32bd3e3e5ee715f7f95524b5fea6`
- Original decision commit: `94c6556f4ec24b726bdd8fbbf2d9ff917208d7c5`
- Pre-registration commit: `36bea583608add77aa744e9813e36530c875fac5`
- **Decision: REJECTED_AT_DEV** — genuine pre-registered gate failures and K4 subset violation; no gate or rule weakened.
- **Actual failed gates (9):** `G2_profit_factor`, `G5_sample_adequacy`, `G6_calendar_year_buckets`, `G7_chronological_halves`, `G8_cost_stress`, `G9_sides`, `G11_concentration`, `G12_portfolio_bootstrap`, `G14_parity_causality`.
- **Actual passed gates (6):** `G1_net_expectancy`, `G3_improvement_vs_baseline`, `G4_drawdown`, `G10_funding_integrity`, `G13_mtm_cross_check`, `G15_independent_reproduction` (deterministic local self-reproduction only; independent reviewer rerun pending/K7).
- **Kill criteria:** K4 parity subset audit failed (one path-dependent BEL entry mismatch); K7 independent reviewer rerun pending.
- **Why the prior decision text was misleading (mechanical, corrected):** runner `validate_result` did not recognise the result's `"pass"` gate key and expected the canonical manifest self-hash (`9e1cfd…`) while the result recorded the manifest file SHA-256 (`54cfa4…`). Both hashes are verified against the committed manifest; no data or evidence tampering occurred. Runner validator is fixed with regression tests; original `result.json` retained unchanged. See `EVIDENCE_INTEGRITY_CORRECTION.md`.
- No strategy/config/risk/paper-state/service/production change; failed experiment not repeated; owner approval required before any promotion.
