# Crypto feature research — pre-registration (2026-12-06)

Written **before** any feature was computed on the data, per
`AGENTS.md` §2. This study asks whether free, public derivatives data carries
forward-looking information. It does **not** define a trading strategy, does
not change any frozen strategy and cannot promote anything to paper/live.

## Data

* Candles: the cached 1 h Binance USDT-perp series in `/tmp/ve-replay`
  (20 pairs, 2026-08-03 04:00 → 2026-12-06 03:00 UTC).
* Derivatives metrics: Binance UM daily `metrics` files
  (`data/futures/um/daily/metrics/<PAIR>/`), 5-minute rows, same window.
  Columns used: `sum_open_interest`, `count_long_short_ratio`,
  `sum_toptrader_long_short_ratio`, `sum_taker_long_short_vol_ratio`.
  Measured cost: ~12 KB per pair-day, 20 pairs × 125 days ≈ 30 MB.
* Funding: the cached 8 h settled rates (`funding_binance_*.csv`).

All features at bar `t` use only rows whose `create_time` is **at or before the
bar close** (`t + 1 h`). Targets enter at the **next bar open** `t+1` and exit
at the open `t+1+H`, matching the engine's fill-at-next-open convention.

## Hypotheses (fixed before looking)

| ID | Feature | Target | Direction expected |
|---|---|---|---|
| H-F1 | `imbalance = (taker_long_short_vol_ratio − 1) / (+ 1)`, averaged over the bar's 5-min rows | next-open 1 h return | positive (buy pressure) |
| H-F2 | `oi_change = log(mean OI last 12 rows / mean OI previous 12 rows)` | next-open 1 h return | none fixed (two-sided) |
| H-F3 | `funding_pct` = percentile of the last settled rate in the previous 30 settlements | next-open 24 h return | negative (crowded longs) |
| H-F4 | `top_retail_div = log(sum_toptrader_long_short_ratio / count_long_short_ratio)`, last row before bar close | next-open 4 h return | none fixed (two-sided) |

## Statistics

* Primary estimand: **Spearman rank IC** between feature and target, pooled
  across pairs after within-pair z-scoring of both (equal weight per pair).
* Secondary: per-pair IC, reported but never used for adoption (avoids
  cherry-picking).
* Uncertainty: stationary bootstrap over time blocks, block length from
  `optimal_block_length` of the target, 2 000 replications, 95 % percentile CI.
* Inference sample: **non-overlapping** targets (step = H bars), so serial
  correlation from overlapping windows cannot inflate significance. Overlapping
  ICs are reported for precision only.
* Multiplicity: Benjamini–Hochberg FDR at q < 0.10 across all pooled tests.
* Stability: sign must agree in both chronological halves.

## Decision rule (fixed)

A feature **PASSES** only if all four hold:

1. pooled non-overlapping |IC| ≥ 0.05;
2. its 95 % block-bootstrap CI excludes 0;
3. both halves have the same sign;
4. BH q < 0.10.

A pass is **not** an adoption. It creates a *candidate hypothesis* that would
need its own pre-registered strategy trial in `STRATEGY_TRIAL_LEDGER.md`
(entry, exit, costs, funding, walk-forward, doubled-cost, holdout). A failure is
`REJECTED` and recorded with the measured IC so the idea is not re-run blindly.

## Known limitations stated up front

* One 125-day window in one market regime; a pass would be suggestive only.
* Metrics files are 5-minute and can have gaps; a bar with < 6 rows is dropped.
* Order-**book** depth (bid/ask imbalance) is not in this dataset. Historical
  `bookDepth` files exist from 2023 (3-second snapshots, ~50 MB/pair-day
  uncompressed), but a 125-day × 20-pair download is not justified for this
  study; the pipeline is checked separately on one day and no edge claim is
  made from it.
* Open interest **alone** in the public REST endpoint covers only ~21 days
  (measured: 500 hourly rows), so the metrics archive is the only viable
  source and is used instead.
