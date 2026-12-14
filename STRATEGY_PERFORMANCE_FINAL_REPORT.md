# STRATEGY PERFORMANCE — FINAL REPORT

**Cycle:** V16.5 (post-audit remediation, continuing V16.4 qualification)
**Data cut-off:** replays 2026-12-13T20:32Z; live books 2026-12-13T18:58Z
**Code:** `fix/v16.5-audit-remediation` (base `8dfdbbb`; remediation `04ee882`,
closure `a5e2120`, strategy evidence `9a6e523`)
**Live environment:** staging paper only, `937f4b9` deployed; no production
deployment, no real-money order, no strategy/risk parameter changed.
**Verdict in one line:** none of the four core strategies is qualified for
capital. Adaptive Pro is the only one with a positive out-of-sample expectancy
and a bootstrap loss probability below 5 %, but it is a candidate, not a
qualification; every Supply & Demand variant is rejected in this window; C2 and
Golden Oil stay paper-only.

This report separates three kinds of evidence and never mixes them:

1. **Historical replay** of the shipped strategy code on public candles with
   real costs (this cycle).
2. **Live paper books** as they actually ran (staging DB and the C2 state file,
   read-only snapshot at 18:58Z).
3. **Prior research claims** already recorded in the repository, cited only
   where this cycle did not re-measure them.

---

## 1. What was asked and what was measured

| Strategy | Code path replayed | Book |
|---|---|---|
| Adaptive Pro | `core/adaptive_strategy.AdaptiveStrategy` (a `SupplyDemandPro` subclass, the same family the docs call "Adaptive Pro") | staging `1/adaptive` |
| C2 | frozen `trend_pullback` in `edge-research-v4/tools/research_v4/regime_framework.py` (the code the C2 paper service executes) | `/home/ubuntu/c2-paper/state.json` |
| Supply & Demand V1 | `core/supply_demand.SupplyDemand` | no live book in this window (replay only) |
| Supply & Demand V2 | `core/supply_demand_v2.SupplyDemandV2` (+ the unified variant `supply_demand_unified`) | no live book in this window (replay only) |
| Golden Oil | `tools/gold_oil_lab.py` (XAU/CL, SL 3 %, TP 10 %, 4 h) | staging `2/gold_oil`, `3/gold_oil` |

Windows: 30, 90 and 365 days. Metrics: trade count, win rate, expectancy in R,
profit factor, R drawdown, trade frequency, per-regime expectancy, funding and
fee drag, out-of-sample behaviour and a stationary-bootstrap Monte Carlo.

---

## 2. Method — and why these numbers are not optimistic

**Data.** Binance USD-M 1 h candles (the exchange named in `config.yaml`),
public and keyless, cached per pair. Funding is Binance's settled history, the
same venue as the price, so a trade is not credited with Gate funding while it
fills Binance prices. Every candle file is hashed into the evidence JSON.

**Execution.** Signals are read from a **closed** bar; entry is the **next**
bar's open, and the replay refuses the trade when the next bar's timestamp is
not contiguous. Stops and targets are real OHLC events, the stop is checked
before the target on the same bar, and a gap through the stop fills at the
open. This is the shipped `replay_pair` frame, unmodified.

**Costs.** 0.07 % per side (0.05 % taker + 0.02 % slippage), plus every settled
funding event the trade was held across (`funding_cost_r`). No maker rebate is
assumed.

**No look-ahead, tested not asserted.** `tools/replay_causality_check.py`
reruns the same history cut short and compares every trade that closed before
the cut; the prefix must be identical. Result on 2,160 BTC bars:
`supply_demand 5/5 same`, `supply_demand_v2 1/1 same`, `adaptive 2/2 same` →
CAUSAL (`research/external_tech/evidence/strategy/causality_btc.json`).

**Windows are effective windows.** Every replay spends 250 bars on warm-up, so
the tradeable part of a 30-day run is ~19 days. This is stated with each table
rather than hidden behind the label.

**Out of sample.** The last 90 days of the 365-day trade stream are held out;
the earlier 275 days are in-sample. No parameter was fitted in this cycle — the
strategies are frozen — so the split tests regime stability, not tuning.

**Monte Carlo.** Stationary bootstrap with the Politis–White block length,
5,000-path style resampling (2,000 here), 1 % risk per trade, 15 % drawdown
limit. `P(exp<=0)` and `P(DD>=15 %)` are reported, not a single lucky path.

---

## 3. Data quality and reliability

Replays ran on Binance USD-M 1 h candles and Binance settled funding. Every pair in every window has the full bar count and a complete funding series; `validation_ok` is true for all three runs. Candle and config hashes are in each JSON.

| Window | Venue | Pairs | Days | Span (UTC) | Funding events/pair | Pairs with missing bars | Funding errors |
|---|---|---:|---:|---|---:|---:|---:|
| 30d | binance | 20 | 30 | 2026-11-13T19:00 → 2026-12-13T18:00 | 90–90 | 0 | 0 |
| 90d | binance | 20 | 90 | 2026-09-14T20:00 → 2026-12-13T19:00 | 90–270 | 0 | 0 |
| 365d | binance | 10 | 365 | 2025-12-13T19:00 → 2026-12-13T18:00 | 90–1095 | 0 | 0 |

---

## 4. Replay results

Headline, before the tables: the three Supply & Demand variants lose money in
all three windows, in sample and out of sample. Adaptive Pro
is positive in the 90- and 365-day windows and survives the holdout. The 30-day
window is far too short (2–23 trades per strategy) to say anything, which is
why its verdict column is empty.

### Replay tables (generated by `tools/strategy_report.py`)

Costs: 0.07 %/side (0.05 % taker + 0.02 % slippage) and settled Binance funding. Entry is the next 1 h open after a closed signal bar. "Reliable" means every pair had full bars and complete funding.

**30d** — venue binance, 20 pairs, 30.0 d, funding errors 0, pairs with missing bars 0

| Strategy | n | Win % | Exp R | Total R | PF | MaxDD R | Trades/pair/day | Verdict |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| Supply & Demand V1 | 23 | 30.4 | -0.070 | -1.60 | 0.91 | -11.05 | 0.051 |  |
| Supply & Demand V2 | 5 | 40.0 | -0.556 | -2.78 | 0.15 | -3.26 | 0.033 |  |
| Supply & Demand Unified | 7 | 0.0 | -1.111 | -7.77 | 0.00 | -6.71 | 0.039 |  |
| Adaptive Pro | 2 | 100.0 | +2.690 | +5.38 | inf | +0.00 | 0.033 |  |

**90d** — venue binance, 20 pairs, 90.0 d, funding errors 0, pairs with missing bars 0

| Strategy | n | Win % | Exp R | Total R | PF | MaxDD R | Trades/pair/day | Verdict |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| Supply & Demand V1 | 132 | 32.6 | -0.147 | -19.37 | 0.81 | -33.86 | 0.073 |  |
| Supply & Demand V2 | 42 | 33.3 | -0.352 | -14.78 | 0.52 | -17.71 | 0.029 |  |
| Supply & Demand Unified | 47 | 25.5 | -0.549 | -25.78 | 0.35 | -29.64 | 0.026 |  |
| Adaptive Pro | 54 | 40.7 | +0.326 | +17.63 | 1.49 | -14.34 | 0.030 |  |

**365d** — venue binance, 10 pairs, 365.0 d, funding errors 0, pairs with missing bars 0

| Strategy | n | Win % | Exp R | Total R | PF | MaxDD R | Trades/pair/day | Verdict |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| Supply & Demand V1 | 290 | 29.7 | -0.257 | -74.63 | 0.68 | -95.57 | 0.079 | REJECTED |
| Supply & Demand V2 | 116 | 37.9 | -0.298 | -34.54 | 0.57 | -34.47 | 0.032 | REJECTED |
| Supply & Demand Unified | 119 | 41.2 | -0.196 | -23.28 | 0.70 | -23.91 | 0.033 | REJECTED |
| Adaptive Pro | 97 | 43.3 | +0.737 | +71.50 | 2.17 | -14.75 | 0.027 | CANDIDATE |

**Out of sample (365-day stream, last 90 days held out)**

| Strategy | IS n | IS exp R | OOS n | OOS exp R | OOS PF |
|---|---:|---:|---:|---:|---:|
| Supply & Demand V1 | 220 | -0.225 | 70 | -0.358 | 0.57 |
| Supply & Demand V2 | 94 | -0.306 | 22 | -0.264 | 0.64 |
| Supply & Demand Unified | 95 | -0.121 | 24 | -0.490 | 0.45 |
| Adaptive Pro | 59 | +1.101 | 38 | +0.173 | 1.23 |

**Monte Carlo (stationary bootstrap, 1 % risk, 15 % DD limit, 365-day trades)**

| Strategy | n | Block | Exp p05 | Exp p95 | DD p95 | P(DD>=15 %) | P(exp<=0) | P(ruin) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Supply & Demand V1 | 290 | 4.99 | -0.420 | -0.091 | 0.728 | 1.000 | 0.995 | 0.000 |
| Supply & Demand V2 | 116 | 1.00 | -0.489 | -0.099 | 0.446 | 0.987 | 0.989 | 0.000 |
| Supply & Demand Unified | 119 | 2.24 | -0.398 | +0.026 | 0.402 | 0.930 | 0.928 | 0.000 |
| Adaptive Pro | 97 | 4.36 | +0.069 | +1.515 | 0.228 | 0.318 | 0.030 | 0.000 |

**Expectancy by causal regime, 365-day window**

| Strategy | up (n / exp R) | down (n / exp R) | flat (n / exp R) |
|---|---|---|---|
| Supply & Demand V1 | 87 / -0.424 | 128 / -0.077 | 75 / -0.372 |
| Supply & Demand V2 | 39 / -0.498 | 49 / -0.166 | 28 / -0.251 |
| Supply & Demand Unified | 38 / -0.342 | 52 / -0.205 | 29 / +0.013 |
| Adaptive Pro | 27 / +0.323 | 69 / +0.874 | 1 / +2.473 |

**Gold / oil (4 h, SL 3 %, TP 6 %, 0.07 %/side — the shipped config)**

| Instrument | n | Win % | Exp R | Total R | PF | Verdict |
|---|---:|---:|---:|---:|---:|---|
| binance:CL/USDT:USDT | 24 | 45.8 | +0.247 | +5.93 | 1.44 | INSUFFICIENT |
| binance:PAXG/USDT | 23 | 56.5 | +0.684 | +15.73 | 2.63 | INSUFFICIENT |
| binance:XAU/USDT:USDT | 27 | 44.4 | +0.314 | +8.48 | 1.57 | INSUFFICIENT |
| gate:CL/USDT:USDT | 23 | 47.8 | +0.303 | +6.98 | 1.56 | INSUFFICIENT |
| gate:XAU/USDT:USDT | 20 | 50.0 | +0.490 | +9.80 | 2.01 | INSUFFICIENT |


---

## 5. Out-of-sample and regime behaviour

What the split says, in words:

* **Adaptive Pro** keeps a positive out-of-sample expectancy (+0.173 R over 38
  trades, OOS PF 1.23) after a much stronger in-sample run (+1.101 R). The edge
  shrinks but does not invert. It is the only core strategy whose bootstrap
  `P(E<=0)` is below 5 % (3.0 %).
* **Every Supply & Demand variant inverts**: negative in-sample, negative out
  of sample, and `P(E<=0)` of 99.5 % / 98.9 % / 92.8 %. V1's bootstrap 95th
  percentile of expectancy is still negative (−0.091 R), i.e. even the
  optimistic tail of the resampled distribution loses money.
* **Regime split (365 d)**: Adaptive earns where the 200-EMA regime is down
  (+0.874 R over 69 trades) and less when it is up (+0.323 R over 27); the
  S&D family loses in every regime. A one-regime edge is exactly the kind of
  result that must not be sized on.

The last 90 days of the 365-day trade stream are held out (cut-off 2026-09-14T18:00:00+00:00). No parameter was fitted in this cycle, so the split measures regime stability rather than tuning.

| Strategy | In-sample n | IS exp R | IS PF | OOS n | OOS exp R | OOS PF |
|---|---:|---:|---:|---:|---:|---:|
| Supply & Demand V1 | 220 | -0.225 | 0.72 | 70 | -0.358 | 0.57 |
| Supply & Demand V2 | 94 | -0.306 | 0.55 | 22 | -0.264 | 0.64 |
| Supply & Demand Unified | 95 | -0.121 | 0.80 | 24 | -0.490 | 0.45 |
| Adaptive Pro | 59 | +1.101 | 2.96 | 38 | +0.173 | 1.23 |

---

## 6. Live paper books (actual, not replayed)

Snapshot `research/external_tech/evidence/strategy/live_books_20261213T1900Z.json`
(staging DB opened read-only; C2 read from its own state file; marks timestamped
from the public ticker).

| Book | Closed | Win rate | Realised | Open | Notes |
|---|---:|---:|---:|---:|---|
| `1/adaptive` (Adaptive Pro) | 6 | 50.0 % | +4.389 | 0 | 6 signals rejected `SAME_SIDE_CAP (2)`; 12 signals all-time, 0 in the last 24 h |
| `2/gold_oil` | 0 | — | 0 | 1 XAU short | MTM −0.288 at 3,735.22 |
| `3/gold_oil` | 0 | — | 0 | 1 XAU short | same entry, separate book |
| C2 (file book) | 5 | 80.0 % | +9.991 | 5 | MTM +0.780; max DD 2.24 %; 2,083 cycles at the 18:58Z snapshot (the live book keeps counting; the auditor saw 2,092 minutes later) |

These books are **too small to qualify anything**: 6 and 5 closed trades are
an observation, not evidence. Their value is that the replay and the live book
agree in direction and that no signal was forced.

---

## 7. C2 — frozen rule, full replay

C2 is not in `core/`; the live book executes the frozen simulator in
`edge-research-v4` (commit recorded in the evidence JSON). Replaying *that*
code on 8 pairs with its own costs (commission + spread + impact + settled
funding):

| Window | n | Win % | Exp R | PF | Note |
|---|---:|---:|---:|---:|---|
| 30 d | 35 | 48.6 % | +0.210 | 1.40 | 8 pairs, 4 h bars |
| 90 d | 106 | 50.9 % | +0.567 | 2.25 | strongest window |
| 365 d | 391 | 38.6 % | +0.126 | 1.21 | consistent with the previously recorded historical PF 1.245 |

C2 clears the old PF ≥ 1.5 gate **only in the 90-day window**; over a year it
is +0.126 R/trade at PF 1.21, which fails the pre-existing PF ≥ 1.5 and
DD ≤ 10 % conditions. The honest reading: a real but thin edge, highly
regime-dependent, not a qualification.

---

## 8. Golden Oil (XAU/CL)

4 h bars, SL 3 %, **TP 6 %** (the value in `config.yaml`, not the lab default
of 10 %), 0.07 %/side, no funding charge on the spot-proxy instruments (the
lab's disclosed limitation).

Thresholds per instrument at TP 6 % / SL 3 % (the shipped config), 4 h bars, 0.07 %/side, no funding charge on the spot proxies (disclosed in the lab). The 365-day slice is too small for a verdict under the pre-registered rule (n ≥ 30), so every instrument is **INSUFFICIENT**, not qualified.

| Instrument | 365 d n | Win % | Exp R | Total R | PF | Within the 365-day slice |
|---|---:|---:|---:|---:|---:|---|
| binance:CL/USDT:USDT | 24 | 45.8 | +0.247 | +5.93 | 1.44 | 2026 +5.9R |
| binance:PAXG/USDT | 23 | 56.5 | +0.684 | +15.73 | 2.63 | 2025 +2.0R (1), 2026 +13.8R (22) |
| binance:XAU/USDT:USDT | 27 | 44.4 | +0.314 | +8.48 | 1.57 | 2026 +8.5R |
| gate:CL/USDT:USDT | 23 | 47.8 | +0.303 | +6.98 | 1.56 | 2026 +7.0R |
| gate:XAU/USDT:USDT | 20 | 50.0 | +0.490 | +9.80 | 2.01 | 2026 +9.8R |

All-time (since each instrument's listing, which is where the 2021–2024
figures belong): PAXG n=81 +36.0R (2021 +5.6, 2022 +0.5, 2023 +0.5, 2024 +6.6, 2025 +9.1, 2026 +13.8); XAU Gate n=20 +9.8R; CL Gate n=23 +7.0R; Binance XAU n=27 +8.5R; Binance CL n=24 +5.9R.

`gold_oil_lab_tp6.json` reports `validation_ok: false`. That is **by design**:
the lab only sets it true when a frozen `--validation-manifest` contract is
supplied, and none was; it means "not a contract-validation run", not "the
numbers failed a check". The JSON now states this itself. A doubled-cost run
(fee 0.14 %/side) is recorded per instrument and is **positive for all five**
(exp +0.20 to +0.44 R, PF 1.34–1.87), so this cycle does not reproduce the
earlier cycle's doubled-cost rejection; the paper-only verdict rests on sample
size, not on cost fragility. Every per-trade row is committed in
`gold_oil_trades_tp6.json` (175 trades).

Every instrument is positive over the last year, but 20–27 trades each. PAXG
over five years is the only long sample (+36.0 R) and it was flat in 2021–2023
before the 2024–2026 run. That is not a qualified edge: the sample cannot
separate a 0.25 R expectancy from noise at the pre-registered power. The live
book has one open XAU short across two books and no closed trade, so it
contributes nothing either way.

---

## 9. Rejected signals and candidates

**Live rejections (this window).** 14 signals, 6 rejected, all for
`SAME_SIDE_CAP (2)` — the portfolio guard refusing a second same-side position
when two were already open. That is the risk layer working, not a strategy
defect. No signal was suppressed for a data reason.

**Research rejections carried forward** (measured in earlier cycles, not
re-litigated here):

| Candidate | Measured result | Status |
|---|---|---|
| Momentum M1/M2/M3, H4 range reversion, H5 vol expansion | no policy cleared the funded PF gate on 8 pairs × 5,000 bars | REJECTED |
| Adaptive binance 8×12,000 raw | ~+0.205 R/PF below the qualification threshold, fold 1 negative, venue-unstable | PAPER_ONLY |
| C2 development book | PF 1.099 after removing two exit-leaking trades | PAPER_ONLY |
| Gold/oil doubled-cost gate | the earlier cycle's TP 10 measurement failed at 2× costs; **this cycle's TP 6 run is positive at 2× costs** (exp +0.20…+0.44 R, PF 1.34–1.87). The earlier row is kept as that cycle's measurement, not as this one's | REJECTED for sizing, on sample size (n=20–27), not on cost |

**Candidate ranking for the next forward test** (no risk increase implied):

1. **Adaptive Pro** — the only candidate with a positive out-of-sample
   expectancy and `P(E<=0) < 5 %` over a year (+0.737 R, PF 2.17, 97 trades,
   10 large-cap pairs). It stays a **candidate**: the edge is concentrated in
   down-regimes, the historical Binance 8×12k run was negative, and the live
   book is 6 trades. Next step: forward paper until ≥ 100 closed trades and a
   second 10-pair universe.
2. **C2** — positive in all three windows and in the 365-day replay (+0.126 R,
   PF 1.21, 391 trades), but below its own PF ≥ 1.5 gate over a year. Next
   step: keep the forward book running; re-run this replay at 100 closed
   forward trades.
3. **Golden Oil** — positive in every window and instrument, but underpowered
   (20–27 trades). Paper-only; do not size.
4. **Supply & Demand V1** — **REJECTED** for this window: −0.257 R/trade,
   PF 0.68, bootstrap 95th percentile still negative, and the worst drawdown
   (−95.6 R at 1 % risk).
5. **Supply & Demand V2 / Unified** — **REJECTED**, same direction, smaller
   samples, `P(E<=0)` 98.9 % / 92.8 %.

No candidate is promoted, no risk limit is raised, and nothing here changes
`config.yaml`.

---

## 10. Limitations (read before quoting any number)

1. **30-day window:** ~19 tradeable days after warm-up; trade counts of 5–35
   are noise. No verdict is drawn from them.
2. **365-day window:** 10 pairs (BTC, ETH, SOL, XRP, DOGE, ADA, BNB, LTC, AVAX,
   LINK) because the full 20-pair × 4-strategy replay at 1 h × 8,760 bars did
   not fit the cycle budget. The 30- and 90-day runs use 20 pairs, so
   **cross-window comparisons for the S&D family are not like-for-like**; the
   365-day column is the large-cap view and the only one with a holdout.
   Adaptive Pro's 30-day count (2 trades) is not usable at all.
3. **Funding venue:** Binance funding with Binance candles. Gate funding is
   only available for the last ~179 days and is not used.
4. **No maker rebates, no queue position, no partial fills.** Taker cost plus a
   fixed 0.02 % slippage is assumed; real slippage in thin pairs would be worse.
5. **Regime labels are computed causally from price vs its 200-bar EMA**, not
   from a forward-looking regime model.
6. **Live books are days old.** 5–6 closed trades cannot confirm or refute a
   replay.
7. **The C2 replay runs a separate repository's code**; its commit is recorded
   in the evidence JSON so the number is reproducible, but it is not covered by
   this repository's test suite.

---

## 11. Independent audit of these claims

Round 3 of the independent Free Pi audit recomputed every table in this report
from the committed trade lists, with its own aggregation rather than this
repository's `metrics()`:

* **Adaptive Pro 365 d** n=97, win 43.30 %, +0.7371 R, PF 2.169, maxDD −14.75 R
  → exact match.
* **Supply & Demand V1 365 d** n=290, win 29.66 %, −0.2573 R, PF 0.679,
  maxDD −95.57 R → exact match.
* OOS split, bootstrap inputs, regime split, 30- and 90-day tables, C2 windows
  and gold instruments → all exact.

It found **no look-ahead** (next-open entry, contiguity refusal, htf frame drops
the forming bar, BTC leader time-clipped), **no cost or funding error** (fee on
round-trip notional, funding charged once per settlement with the correct
sign), **no hidden selection** (the 10-pair 365-day universe is a disclosed
compute-budget choice, strategies are frozen), and confirmed the verdict rule
was applied consistently — no strategy was quietly exempted.

Its follow-ups were document/evidence corrections, all closed:

* R3-2 — the OOS text now says "in sample and out of sample" (one holdout, not
  two halves);
* R3-4 — gold `validation_ok:false` is explained (no frozen manifest supplied;
  not a failed check), and the doubled-cost figures are recorded per instrument
  (exp +0.20…+0.44 R, PF 1.34–1.87);
* R3-5 — the gold per-trade rows are committed
  (`gold_oil_trades_tp6.json`, 175 trades);
* the causality caveat (one pair, 3–5 trades) is answered by the committed
  fixture now driving the no-lookahead tests in five cases with zero skips.

Maintainer spot check: recomputing Adaptive Pro from `win365.json` reproduces
43.30 % / +0.7371 R / PF 2.169 / −14.75 R.

Round 4 runs against the corrected commit; this report does not pre-empt it.
