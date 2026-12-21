# V24-T2 decision clarification (verdict unchanged: REJECTED)

- UTC: 2026-12-21T17:52Z
- The fixed experiment on fresh unseen T2 data produced `verdict: REJECT`
  (`T2_RESULT.md`, `result.json`, implementation commit `fb8e297`). This is an
  honest failed-gate rejection; no re-tuning, re-run or rescue was performed.
- Correction to the runner's machine-generated decision summary: the
  `validate_result` helper initially expected every `gates` value to be a bare
  boolean and raised `reproduction_command missing`, so its auto-reject log
  listed all gates as "not passed". T2's `result.json` uses structured gate
  records (`{"passed": bool, "value": ...}`) and a `command` field; the helper
  has been fixed to accept both schemas (and a regression test added). The
  underlying pre-registered gate table is authoritative:
  - Passed: `data_quality`, `baseline_parity`, `adequacy`,
    `mechanism_short_share_reduced` (pooled SHORT share 88.98%→68.18%, −20.80
    pp; C2 87.61%→65.06%; VOL 91.18%→75.38%), `cost_stress`,
    `portfolio_risk`, `independent_reproduction`.
  - Failed: `arm_c2_return`, `arm_vol_return`, `pooled_return`,
    `year_stability` (4/7 positive = 57.1%), `chronological_halves`,
    `regime_context` (range −0.089R vs baseline), `side_metrics` (LONG
    −0.0569R n=351), `ci_positive` (pooled CI low −0.0049), `multiple_testing`
    (BH adj p 0.7807, DSR 0.3857), `pbo_diagnostic` (PBO 0.7429).
- Headline: candidate pooled n=1103, exp +0.1042R, PF 1.1763, maxDD −35.30R
  vs baseline n=1660, exp +0.1451R, PF 1.2570, maxDD −52.84R; C2 candidate
  exp 0.0765/PF 1.1249 vs baseline 0.1324/1.2251; VOL candidate exp
  0.1682/PF 1.3104 vs baseline 0.1657/1.3144. Candidate loses on expectancy
  and profit factor in C2 and pooled and slightly worse VOL PF/maxDD; fails
  pre-registered gates. **REJECTED_AT_DEV**, no promotion; no strategy,
  config, risk, paper-state or service change.
- The machine-generated DECISION.md text with the inflated problem list is
  retained as audit history; this file corrects the interpretation.
