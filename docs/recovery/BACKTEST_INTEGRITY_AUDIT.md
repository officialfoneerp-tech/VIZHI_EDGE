# BACKTEST INTEGRITY AUDIT

Date: 2026-12-04 · `tools/strategy_replay.py`, `tools/strategy_matrix.py`

## 1. Verified by code inspection
| Risk | How the replay handles it | Evidence |
|---|---|---|
| Future candle leakage | Decisions at bar i use `df.iloc[..i+1]`; higher-timeframe rows are cut at the bar close (`htf_close + step <= bar_ts + tf`) | `replay_pair`, `simulate_pair` |
| Indicator warm-up | First decision at bar 250; `len(df) <= warm+20` returns no trades | `simulate_pair` |
| Entry timestamp | Signal/fill at the close of the signal bar; exits from the next bar | `simulate_pair` |
| Impossible intrabar fill | Fill only if the close is at/through the level (`_legacy_fill_ok` for S&D; Adaptive's own `_paper_fill`); a bar that already ran the stop is skipped | `test_sd_fill_or_cancel`, `test_replay_integrity` |
| Stop/target sequencing | Stop checked first; if both print, stop wins | `test_stop_is_taken_before_target_in_the_same_bar` |
| Long and short P&L | Directional multiplier and stop/target mirror | `test_funding_costs`, replay tests |
| Fees | Per side, applied to entry+exit notional | `metrics`, all results after 0.07 %/side |
| Funding | Settled Gate.io rates charged after entry and at/before exit; long pays positive, short receives | `test_funding_costs` (4), funded JSON |
| Position sizing | R denominator is the original stop distance; no compounding/leverage in replay | `simulate_pair` |
| Duplicate/overlapping trades | One position per pair, cooldown and max-fills gates | `simulate_pair`, `test_entry_ttl` |
| Drawdown | Chronological sum of closed R, not per-pair grouping (fixed 2026-12-04) | `FINAL_AUDIT_2.md`, corrected JSON |
| Capital | No unlimited-capital assumption: results are in R, not in dollars | `BACKTEST_RESULTS.md` |
| Survivorship/selection | Fixed 20 liquid Gate perps chosen before runs; TON missing → ATOM substituted and stated | `STRATEGY_MATRIX.md` |

## 2. Automated regression
- `tests/test_replay_integrity.py` — 2 passed:
  - future bars after a cut do not change any trade closed before the cut;
  - a bar printing both stop and target exits at the **stop**.
- `tests/test_funding_costs.py` — 4 passed: long pays, short receives,
  settlement boundary rules, empty history.
- `tools/replay_causality_check.py` — full vs 2,400-bar cut: S&D prefix 9,
  V2 prefix 4, Adaptive prefix 4, **causal=True**.

## 3. Known limitations (not hidden)
- **No partial fills or exchange outages in the historical replay.** Those are
  covered by the emulator suite (336 tests), not by every historical trade.
- **No exact intrabar path.** Stop-first is conservative, but a bar that
  touches entry and target in the same bar is still an approximation.
- **No liquidation model** in replay; the live engine's liquidation-distance
  guard is tested separately.
- **Funding uses settled rates, not intra-bar funding marks.**
- **Trials are correlated.** Twelve V1 variants plus five V2 variants is a
  multiple-testing surface; no variant was adopted, which is the safe outcome.
- **No untouched final holdout.** The 5,000-bar extension overlaps the 3,000
  window in time; it is a robustness check, not a fresh holdout.
- **The earlier 8-pair pool was already used** and is not an untouched
  out-of-sample set.

## 4. Verdict
**Historical replay integrity: PASS with the named approximations.** The
positive Adaptive result is not promoted to live money; the negative V1/V2
results are strong enough to reject.
