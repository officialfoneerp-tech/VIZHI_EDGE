# Research defect ledger — V5 overnight audit

Baseline: `research/external-tech` @ `0e4ad94` (2026-12-06).
Every entry below was found by reading the implementation and then reproduced
with a test or a numeric cross-check **before** the fix. "Recomputed" means the
affected evidence files were regenerated and the report numbers updated.

| ID | Where | Defect | Reproduced by | Fix | Recomputed |
|---|---|---|---|---|---|
| D1 | `tools/mc_robustness.py::max_drawdown`, `tools/portfolio_bootstrap.py::compound_stats`, `tools/portfolio_mtm.py` | Drawdown started at the first **post-trade** equity, so a loss on the first trade counted as 0 % drawdown. For a book with a front-loaded loss the probability of a 10 % drawdown was understated. | `test_starting_equity_counts_in_first_bucket_drawdown` (one −1 R bucket at 1 % risk must give 1 %, old code gave 0 %) | Starting equity is prepended to every path (`start=1.0`, must be positive) | All `portfolio_*`, `mtm_*`, `regime_*` evidence |
| D2 | `tools/portfolio_bootstrap.py::book_metrics`, `tools/edge_monitor.py` | Equity curves and sequential monitoring used **entry** order. A trade entered first but closed last is realised last; monitoring falsely consumes future outcomes. | `test_book_metrics_use_realised_exit_order` (+3/−2/−1 entered in one order, realised in another: 3 R vs 2 R drawdown) | Sort realised metrics and monitor streams by `exit_dt`; concurrency still uses entry | `portfolio_*`, `edge_monitor_*` |
| D3 | `tools/meta_label.py::_num` | Missing feature values were filled with the **test frame's own median**, leaking test-set distribution into test features. | code inspection; no NaNs in the V4 features, so results happened not to move — the leak is latent, not harmless | Train medians are computed once and applied to train and test; medians persisted in the JSON | `meta_label_h8/c2` |
| D4 | `tools/edge_monitor.py` | (a) Detection delay was censored at the horizon and reported as a delay, mixing "never detected" with "slow"; (b) CUSUM was calibrated to a *median* run length but called ARL; (c) the baseline cutoff used entry dates, so a trade closed after the cutoff could enter the baseline; (d) CUSUM/Bayes were compared at unmatched false-alarm rates; (e) dead placeholder line. | `test_monitor_requires_positive_baseline`; simulation of H0/H1 streams in the tool | Detection probability and uncensored median reported separately; CUSUM and Bayes calibrated to a **matched 5 % false-alarm rate at 600 trades**; baseline uses exit dates; dead code removed; Bayes monitor added | `edge_monitor_h8/c2/adaptive` |
| D5 | `tools/portfolio_bootstrap.py::load_family` | Gold/Oil book contained 21 **spot shorts** of PAXG (not executable: no spot borrow) and 26 futures trades with `funding_complete=false` (understated cost). All previous Gold/Oil risk numbers were contaminated. | `test_gold_oil_drops_spot_shorts_and_incomplete_funding` | Executability and funding rules applied in `clean_trades`; drops counted in `data_quality` | `portfolio_gold_oil`, `mtm_gold_oil`, `regime_mc_gold_oil` |
| D6 | `tools/portfolio_bootstrap.py::_norm` | Rows with bad timestamps, non-finite R or duplicates were silently kept/skipped with no count; no validation of entry/exit ordering across the book. | tests for the loader and the data-quality block | Every drop is counted (`bad_timestamps`, `non_finite_r`, `missing_r`, `duplicate`) and surfaced as `data_quality` in all outputs | all portfolio/MTM evidence |
| D7 | `tools/portfolio_mtm.py::_run_one` | P&L was added as `risk_frac × R` although the position was sized on **equity at entry**; cash was additive instead of compounding. At 0.25 % risk the H8 drawdown read 10.6 % instead of 15.3 %. | cross-check against `prod(1+f·r)`; after fix `dd_realised == 0.153` vs direct 0.155 | Realised and unrealised P&L use `risk_amount` (currency at entry) | `mtm_*` |
| D8 | `tools/portfolio_mtm.py::bootstrap_dd_samples` | New coverage sampler computed **absolute** peak−equity instead of peak-relative drawdown, inflating the percentile comparison at high equity. | direct comparison with `compound_stats`, which divides by the peak | Divide by the running peak, same as `max_drawdown` | `mtm_*` historical percentile |
| D9 | `tools/portfolio_mtm.py::_run_one` | 39 s per book (pandas scalar lookups per bar). Correct but needlessly expensive on a 2-OCPU VPS. | `/usr/bin/time -v` before/after | Price matrix and event indices precomputed once; identical results to 1e-12 | `mtm_*` (2.5 s) |
| D10 | `tools/meta_label.py` (H8) | Six diagnostic rows have no matching base trade, and exit times are derived as `entry + bars×4h`. Verified that derived exits equal the recorded exits exactly on all 1 384 matched rows, so this is a documented limitation, not a live leak. | join check on `(pair, entry_dt)` | none (documented) | — |

## Verification of the fixes

```bash
PYTHONPATH=.:tests .venv/bin/python -m pytest tests/test_v4_research_tools.py -q
# 19 passed
```

Numeric cross-checks used during the audit (all passing):

* H8 mtm realised drawdown 0.153 vs the direct compounded `prod(1+0.0025·r)`
  drawdown 0.155 (difference is the intra-trade cost accrual timing).
* `_replay_realised` reconciliation is 0.0 for a synthetic two-trade book.
* HMM parameter recovery on a simulated 2-state series: state accuracy 0.943,
  |Δμ| ≤ 0.011, relative σ error ≤ 0.011
  (`evidence/regime_hmm_validation.json`).

## Unresolved limitations (not defects)

1. **C2 unseen has no 1 h cache** for its 9 alt pairs in 2020-2022, so the
   mark-to-market engine cannot replay it. Its bootstrap risk remains valid
   but is not cross-checked against MTM.
2. **MTM is one historical path.** Bootstrap/regime distributions are the
   sampling evidence; the single path is used for calibration, not as a
   probability.
3. **Cost split inside a trade is an approximation.** Fees/slippage are charged
   half at entry and half at exit; funding is accrued on the 00/08/16 UTC grid.
   Total `cost_r` is exact (it reconciles to the dataset R), only its timing
   within the hold is modelled.
4. **Liquidation** triggers only when book equity reaches zero. Isolated-margin
   liquidation per position is not modelled because the datasets do not carry
   leverage or margin mode.
5. **Regime model** is 2-state Gaussian on daily R, fitted in-sample (a 70/30
   split is reported for parameter stability). It is a risk estimate, never a
   trading signal.
