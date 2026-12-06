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

---

## Addendum: H-F5 order-book depth imbalance (pre-registered 2026-12-06, before computing)

Binance publishes historical `bookDepth` files: 3-second aggregate depth at
each integer percentage level from −5 % to +5 % (bid side negative, ask side
positive), ~520 KB zipped per pair-day. That is the only free historical
order-book data; the REST depth endpoint is a live snapshot only.

**Feature**: `depth_imb` = hourly mean of
`(Σ|depth at −1..−5 %| − Σ|depth at +1..+5 %|) / (Σ both sides)`,
standardised within pair. Known at the bar close.

**Target**: next-open 1 h return.

**Sample (fixed)**: 5 pairs (BTC, ETH, SOL, XRP, DOGE) × 30 days
(2026-10-01 → 2026-10-30), non-overlapping hourly rows.

**Decision rule**: same as above (|IC| ≥ 0.05, 95 % block-bootstrap CI excludes
0, both halves share sign, BH q < 0.10). Because the sample is 30 days and one
regime, even a PASS is labelled **exploratory** and cannot be adopted; it would
only justify a 12-month study. A FAIL rejects the feature for this engine.

Data cost measured: 150 files ≈ 78 MB zipped / ~270 MB uncompressed.

---

## Results (2026-12-06)

Data actually used: 20 pairs, 2 500 metrics files (≈30 MB), 125 days,
2026-08-03 → 2026-12-06. Confirmation run for H-F5 used 5 pairs × 125 days of
`bookDepth` (620 files). Everything below is from the committed evidence JSON.

### H-F1–H-F4: pooled rank IC (non-overlapping)

| ID | Feature | Horizon | Pooled IC | 95 % CI | n | Halves | q (BH) | |IC| ≥ 0.05 | Verdict |
|---|---|---|---|---|---|---|---|---|---|
| H-F1 | taker imbalance | 1 h | **+0.0222** | [+0.0147, +0.0297] | 59 920 | +0.017 / +0.030 | 0.000 | **no** | REJECTED (too small) |
| H-F2 | OI 1 h change | 1 h | +0.0001 | [−0.0085, +0.0083] | 59 900 | +0.007 / −0.006 | 0.989 | no | REJECTED |
| H-F3 | funding percentile | 24 h | +0.0071 | [−0.0341, +0.0417] | 2 480 | +0.077 / −0.074 | 0.951 | no | REJECTED |
| H-F4 | top-trader vs retail | 4 h | +0.0095 | [−0.0053, +0.0233] | 14 980 | −0.016 / +0.003 | 0.390 | no | REJECTED |

H-F1 is statistically real (CI excludes zero, 17/20 pairs positive, both
halves positive) but its effect is **less than half the pre-registered 0.05
floor**. A 0.022 rank IC on a 1 h horizon is far below what the 14 bps taker
round trip can pay; it was rejected on effect size, exactly as the rule
required. H-F2–H-F4 show nothing beyond noise and neither funding extremes nor
positioning divergence carry usable 1–24 h information in this window.

### H-F5 order-book depth imbalance

| Sample | Pooled IC | 95 % CI | Halves | Spread Q5−Q1 | CI | Beats 14 bps? | Verdict |
|---|---|---|---|---|---|---|---|
| 30 d, 5 pairs (pre-registered) | +0.0568 | [+0.0245, +0.0891] | +0.079 / +0.046 | — | — | — | exploratory PASS |
| **125 d, 5 pairs (out-of-window)** | **+0.0281** | [+0.0137, +0.0428] | +0.014 / +0.025 | **+2.71 bps** | [−0.64, +6.51] | **no** | **REJECTED** |

The 30-day pass did not survive the longer window, and the economic test is
decisive: the top-minus-bottom quintile spread is 2.7 bps against a 14 bps
round trip. The feature is real but unusable at taker fees on a 1 h horizon.
This is recorded as a rejection; no strategy is registered.

### Conditioning of the existing trade streams (exploratory)

Funded trades joined to the signal-bar regime, relative volume (RVOL, 20-bar),
funding percentile and prior 1 h return. Block-bootstrap CIs per bucket,
two-sided difference test vs the rest, BH-FDR across buckets.

| Strategy | Trades joined | Expectancy | Win rate | PF | Buckets tested | Buckets surviving FDR |
|---|---|---|---|---|---|---|
| adaptive | 68 | +1.040 R | 0.588 | 3.35 | 11 | **0** |
| supply_demand | 177 | −0.212 R | 0.305 | 0.73 | 12 | **0** |
| supply_demand_v2 | 59 | −0.160 R | 0.373 | 0.77 | 12 | **0** |

Directionally, Adaptive does better in an up regime (+1.45 R) than down
(+0.77 R) and better in the top funding tercile (+1.58 R), but the adjusted
q-values are 0.20–0.23 at n ≈ 27 per bucket. Those are **not** findings, and
no filter is proposed. The S&D books have no positive regime, volume or
funding bucket at all, which is consistent with their existing REJECT verdicts.

## Verdicts

| Item | Verdict | Reason |
|---|---|---|
| Taker-flow imbalance signal | **REJECTED** | statistically real, economically trivial (IC 0.022) |
| OI change signal | **REJECTED** | zero IC, unstable sign |
| Funding-percentile signal | **REJECTED** | zero IC, sign flips across halves |
| Top-trader / retail divergence | **REJECTED** | zero IC |
| Book-depth imbalance | **REJECTED** | 30-day pass did not replicate; 2.7 bps vs 14 bps cost |
| Regime/volume/funding filters on our trades | **NOT PROPOSED** | no bucket survives FDR at current n |

No strategy, config, registry entry or running service was changed. These
features remain tooling-level measurements that future pre-registered strategy
work can cite — the negative results are as useful as the positive ones, and
they stop the same ideas being re-run blindly.

## Reproduce

```bash
.venv/bin/python tools/crypto_features.py --pairs 20 --bars 3000 \
  --start 2026-08-03 --end 2026-12-06 \
  --json research/external_tech/evidence/crypto_features.json
.venv/bin/python tools/depth_features.py --pairs 5 \
  --start 2026-08-03 --end 2026-12-06 \
  --json research/external_tech/evidence/depth_hf5_full.json
.venv/bin/python tools/trade_conditioning.py \
  --trades docs/recovery/backtest_crypto_20pairs_funding.json --strategy adaptive
PYTHONPATH=.:tests .venv/bin/python -m pytest tests/test_crypto_features.py -q
```

---

## Addendum 2: H-F6 crypto Fear & Greed sentiment (pre-registered 2026-12-06, before computing)

Source: Alternative.me Fear & Greed index, public API, daily since 2018-02
(3 227 rows measured), keyless.

**Feature**: the index value of day D (0–100). To avoid any publication-delay
argument, the target deliberately skips day D entirely.

**Target**: BTC/USDT spot 24 h return from the **open of day D+1 to the open of
day D+2** (and, secondarily, the 7-day return from open D+1 to open D+8).

**Sample**: all available days, one observation per day (non-overlapping for
the 1-day target).

**Decision rule**: same as H-F1–H-F4 (|IC| ≥ 0.05, 95 % block-bootstrap CI
excludes 0, halves same sign, BH q < 0.10 across the H-F6 tests).

**Mandatory honesty check**: the index is built from recent price and volume
action, so it must correlate strongly with the **past** 7-day return. That
correlation is reported alongside the forward IC. A forward pass is only
interesting if the backward correlation does not fully explain it; a forward
fail is a rejection either way.

**No strategy** is defined or registered from this study.

---

## H-F6 results: crypto Fear & Greed (2018-02 → 2026-12, 3 227 days)

| Test | Rank IC | 95 % CI | n | Halves | Pass |
|---|---|---|---|---|---|
| F&G vs next-day BTC return (open D+1 → D+2) | +0.0270 | [−0.0097, +0.0620] | 3 225 | +0.040 / +0.010 | **no** |
| F&G vs next-7-day BTC return | +0.0428 | [−0.0485, +0.1298] | 3 219 | +0.062 / +0.012 | **no** |

| Bucket | Days | Mean forward 24 h | 95 % CI |
|---|---|---|---|
| Extreme fear (≤ 25) | 762 | +7.3 bps | [−18.9, +34.1] |
| Greed (≥ 75) | 331 | +42.7 bps | [−1.6, +85.1] |

The backward-looking diagnostic is decisive: the index's correlation with the
**past** 7-day return is **0.41**, while its correlation with the next 1–7 days
is 0.03–0.04 with CIs spanning zero. It is a description of what price already
did, not a forecast. The greed-minus-fear spread (35 bps/day) is smaller than
the 14 bps round-trip cost even before its CI is considered. **REJECTED.**

## Selection-bias statistics for the existing streams (Bailey & López de Prado)

Per-trade Sharpe, skew, kurtosis, PSR and DSR with the 25 ledger trials and the
cross-stream Sharpe variance as the search-variance proxy:

| Strategy | n | SR/trade | Skew | Kurt | PSR(SR>0) | SR benchmark | DSR | MinTRL95 |
|---|---|---|---|---|---|---|---|---|
| adaptive | 68 | +0.583 | −0.35 | 1.1 | 1.000 | 0.825 | **0.036** | 11 |
| supply_demand | 177 | −0.152 | +0.95 | 2.1 | 0.030 | 0.825 | 0.000 | ∞ |
| supply_demand_v2 | 59 | −0.111 | +1.36 | 4.1 | 0.217 | 0.825 | 0.000 | ∞ |

Reading: Adaptive's own sample makes SR > 0 look certain (PSR = 1.000), but
once the 25-hypothesis search is priced in, the chance that its true Sharpe
beats the expected maximum of that search is only **3.6 %**. That does not
change its PAPER_ONLY status — it reinforces it, and it is the honest number to
quote next to the +1.04 R expectancy. The two S&D streams are negative before
and after correction.

Caveats recorded: the cross-trial variance is a 3-stream proxy (the ledger
stores expectancies, not Sharpes), and DSR assumes independent trials, so it is
a conservative correction, not a proof. It should be recomputed when the ledger
starts storing per-trial Sharpe.

## Reproduce

```bash
.venv/bin/python tools/sentiment_features.py \
  --json research/external_tech/evidence/sentiment_hf6.json
.venv/bin/python tools/trial_statistics.py \
  --trades docs/recovery/backtest_crypto_20pairs_funding.json --batch \
  --trials 25 --json research/external_tech/evidence/trial_statistics.json
PYTHONPATH=.:tests .venv/bin/python -m pytest tests/test_trial_statistics.py -q
```

---

## Data-alignment validation (required before trusting any IC)

A feature study is worthless if the join is offset. Two independent checks were
run on all 20 pairs:

| Check | Expected | Measured |
|---|---|---|
| taker imbalance vs the **same** bar's return | strongly positive (5-min flow is contemporaneous with price) | median IC **0.401**, minimum 0.283 |
| taker imbalance vs the **next** bar's return | near zero | median IC **0.0195** |

A timezone or one-bar offset would invert that pattern. The archive timestamps
are therefore aligned as UTC and the forward IC in the H-F1 table is not a
leak. Evidence: `evidence/feature_alignment.json`.

A unit test enforces the same property synthetically
(`tests/test_crypto_features.py::test_build_frame_is_causal`): a feature built
to be contemporaneous must not show a forward IC.

## Robustness note: RVOL bucket definitions disagree

Two defensible relative-volume definitions give opposite rankings on the
Adaptive book:

| Definition | Low RVOL | High RVOL |
|---|---|---|
| `regime_research.py`: entry bar / trailing 20-bar mean, no shift | +1.172 R (n=37) | +0.882 R (n=31) |
| `trade_conditioning.py`: signal bar / prior 20-bar mean (shifted) | +1.101 R (n=23) | +1.270 R (n=23) |

Neither bucket survives the FDR-corrected difference test in the conditioning
tool. The disagreement across two reasonable definitions is itself evidence
that the apparent RVOL effect is definition noise, not a durable edge — and it
is why no volume filter is proposed.

---

## Addendum 3: meta-labeling on corrected V4 signals (pre-registered 2026-12-06, before fitting)

Question: can a simple, linear meta-model trained only on **pre-trade features**
filter losing signals from the corrected V4 books better than chance?

* Data: H8 corrected diagnostics (1 390 trades, 2022-10→2026-12) and C2
  `trend_pullback` (dev 833 + unseen 908). Features already recorded at entry:
  ADX, ATR%, volume ratio, trend direction, EMA distance (H8), RSI and regime
  confidence (C2).
* Model: L2-regularised logistic regression (numpy IRLS, no new dependency),
  standardised on the training split only. Label = trade R > 0.
* Split: chronological with a **purge/embargo** — train on trades whose exit is
  before `T`, test on trades whose entry is at or after `T`. `T` = the date at
  70 % of the stream by trade count, rounded to a day. No test trade can share
  time with a train trade.
* Decision rule (fixed): the meta-label is **useful** only if, on the held-out
  segment with 0.5 probability threshold, all of:
  1. filtered n ≥ 100,
  2. filtered expectancy > unfiltered expectancy,
  3. block-bootstrap 95 % CI of the difference excludes 0,
  4. both chronological halves of the test segment show a non-negative difference.
* If it fails, the meta-label is rejected as a filter (it may still be reported
  descriptively). No strategy is changed in any case.
