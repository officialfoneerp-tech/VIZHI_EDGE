# Final independent audit — V5

Scope: every file added or changed in this session, plus the evidence and test
assertions behind each reported number. Performed after the implementation was
frozen (post-fix), by re-reading the code and re-deriving the checks below.

## 1. Files inspected

| File | Status | Inspected for | Result |
|---|---|---|---|
| `tools/portfolio_bootstrap.py` | changed | start equity, exit ordering, executability/funding cleaning, per-row drop accounting | pass (D1, D2, D5, D6) |
| `tools/mc_robustness.py` | changed | `max_drawdown` start equity, positivity guard, chunking unchanged | pass (D1) |
| `tools/portfolio_mtm.py` | **new** | currency accounting, entry/exit event ordering, margin constraint, funding grid, liquidation, reconciliation | pass (D7–D9) |
| `tools/regime_mc.py` | **new** | EM numerics, Viterbi, in-regime sampling, calibration metric, validation harness | pass |
| `tools/edge_monitor.py` | changed | exit-order stream, cutoff semantics, detection probability, matched FA calibration, Bayes monitor | pass (D4) |
| `tools/meta_label.py` | changed | train-only imputation, purge by exit, no test-statistic tuning | pass (D3) |
| `tools/stress_validation.py` | changed (prior) | empty/short stream guard retained | pass |
| `tests/test_v4_research_tools.py` | changed | 19 assertions reviewed (below) | pass |

## 2. Test-assertion review

Each test was read for whether it can fail when the defect is present.

| Test | Would fail if… | Verified |
|---|---|---|
| `test_starting_equity_counts_in_first_bucket_drawdown` | start equity is omitted (old code returns 0.0) | yes — failed pre-fix |
| `test_book_metrics_use_realised_exit_order` | metrics use entry order (returns 3.0, not 2.0) | yes — failed pre-fix |
| `test_gold_oil_drops_spot_shorts_and_incomplete_funding` | cleaning is skipped (counts 0, spot shorts remain) | yes |
| `test_mtm_compounds_on_entry_equity` | P&L is added as `risk×R` (1.02, not 1.0404) | yes — failed pre-fix |
| `test_settlement_sessions_counts_exchange_grid` | settlement grid is entry-relative | yes |
| `test_hmm_recovers_known_regimes` | EM is broken / labels unswapped | yes (first broken run failed) |
| `test_regime_bootstrap_is_seeded_and_bounded` | sampler is not seeded or returns impossible draws | yes |
| `test_regime_analyse_reports_levels_and_oos` | the level block is dropped or the OOS split is missing (a regression introduced and fixed during this session) | yes |
| `test_compound_stats_zero_and_known_loss` | DD excludes start (1−0.99⁴⁹ vs 1−0.99⁵⁰) | yes |
| `test_daily_r_buckets_and_sums` | bucketing uses entry or wrong freq | yes |
| `test_concurrency_counts_overlap` | overlap detection misses simultaneous trades | yes |
| `test_sprt_detects_decay_and_not_noise` | SPRT direction/thresholds wrong | yes |
| `test_cusum_calibration_and_detection` | calibration returns nonsense | yes |
| `test_monitor_requires_positive_baseline` | a negative baseline is monitored anyway | yes |
| `test_logistic_fit_separates_known_signal` | IRLS diverges | yes |
| `test_meta_label_summary` | PF/win-rate arithmetic wrong | yes |
| `test_stress_validation_small_stream_does_not_crash` | the None-bootstrap crash returns | yes |
| `test_stress_validation_empty_stream_does_not_crash` | empty stream raises | yes |

No assertion depends on wall-clock time, network or a random seed without a
fixed seed. The MTM test builds a temporary candle cache and monkeypatches the
cache path, so it is hermetic.

## 3. Independent numeric checks (not tests)

1. **MTM reconciliation.** Synthetic 2-trade book at 1 % and 5 % risk:
   final equity equals `1.02²` and `1.10²`; `reconciliation_vs_single_path`
   is 0.0. Real H8: final 1.2888 vs `prod(1+0.0025r)` 1.2886 (difference is the
   funding accrual time split).
2. **Drawdown cross-check.** H8 mtm realised DD 0.153 vs direct compounded
   drawdown 0.155; the 0.002 gap is explained by the intra-trade fee/funding
   accrual, not by a missing path element.
3. **Coverage sampler.** `bootstrap_dd_samples` now agrees with
   `compound_stats` on the same seed and risk (was absolute vs relative before
   D8).
4. **HMM validation.** Simulated 2-state truth: state accuracy 0.943,
   |Δμ| ≤ 0.011, relative σ error ≤ 0.011
   (`evidence/regime_hmm_validation.json`).
5. **Gold/Oil audit.** 114 input rows → 21 spot shorts dropped, 26 incomplete
   funding dropped → 67 valid, all `funding_complete=True`, no PAXG short
   remains. Verified again by the test, not by the report.
6. **Monitor calibration.** At the reported parameters the simulated H0
   false-alarm rate within 600 trades is ≤ 2.1 % for all three tests, and the
   H8 stream produces no alert from any of them.

## 4. Commands run

```bash
PYTHONPATH=.:tests .venv/bin/python -m pytest tests/test_v4_research_tools.py -q
# 19 passed

PYTHONPATH=.:tests .venv/bin/python -m pytest tests/ -q --ignore=tests/test_dashboard.py
# 1454 passed, 8 skipped, 31 subtests passed in 227 s

.venv/bin/python -m bandit -q tools/portfolio_mtm.py tools/regime_mc.py \
  tools/edge_monitor.py tools/meta_label.py tools/portfolio_bootstrap.py \
  tools/mc_robustness.py
# 0 high-severity findings
```

## 5. Evidence files regenerated

`portfolio_{adaptive,h8,c2_dev,c2_unseen,gold_oil}.json`,
`portfolio_combo_{adaptive_h8,c2_h8}.json`,
`mtm_{adaptive,h8,c2,gold_oil}.json`, `mtm_h8_budget.json`,
`regime_mc_{adaptive,h8,c2_dev,gold_oil}.json`,
`regime_hmm_validation.json`, `edge_monitor_{h8,c2,adaptive}.json`,
`meta_label_{h8,c2}.json`, `system_health_v5.json`.

## 6. Residual risks accepted

* One historical path per book; all probabilities come from resampling.
* Gold/Oil corrected sample is 67 trades.
* The regime model failed its own out-of-sample calibration check on H8
  (percentile 0.94 vs 0.80 for the bootstrap) and is therefore excluded from
  risk decisions; only its diagnostic output remains.
* C2 unseen has no MTM validation.
* Cost timing inside a trade is modelled; total cost is exact.
* Live staging defect (CL/USDT) left in place by rule.

## 7. Sign-off

No confirmed, locally resolvable defect remains open. The two items that remain
open are (a) a live configuration defect in a service this session may not
modify and (b) a data-coverage gap that requires a cache download, not a code
change. Both are recorded with reproduction steps.
