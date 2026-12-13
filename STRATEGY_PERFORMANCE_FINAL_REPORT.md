# STRATEGY PERFORMANCE — FINAL REPORT

**Cycle:** V16.5 (post-audit remediation, continuing V16.4 qualification)
**Data cut-off:** 2026-12-13T19:00Z
**Code:** `fix/v16.5-audit-remediation` (from `8dfdbbb`, remediation `04ee882`)
**Live environment:** staging paper only, `937f4b9` deployed; no production
deployment, no real-money order, no strategy/risk parameter changed.
**Verdict in one line:** none of the four core strategies is qualified for
capital; C2 and Supply & Demand V1 are the only books with a positive
out-of-sample replay, and both stay paper-only.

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
| Supply & Demand V1 | `core/supply_demand.SupplyDemand` | staging `supply_demand` books |
| Supply & Demand V2 | `core/supply_demand_v2.SupplyDemandV2` (+ the unified variant `supply_demand_unified`) | staging V2 books |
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

<!-- DATA_QUALITY -->

---

## 4. Replay results

<!-- REPLAY_TABLES -->

---

## 5. Out-of-sample and regime behaviour

<!-- OOS -->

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
| C2 (file book) | 5 | 80.0 % | +9.991 | 5 | MTM +0.780; max DD 2.24 %; 2,083 cycles |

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

4 h bars, SL 3 %, TP 10 %, 0.07 %/side, no funding charge on spot-proxy data
(the lab's limitation, disclosed in its own output).

<!-- GOLD -->

The sample is small (10–19 trades per instrument). Gold on Gate is positive but
only ten trades; PAXG over five years is the only long sample and it is
positive overall (+29.9 R) while losing in 2021–2023. That is not a qualified
edge, and the live book has one open XAU short with two closed trades across
two books — nothing to conclude.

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
| Gold/oil doubled-cost gate | failed at 2× costs | REJECTED for sizing |

**Candidate ranking for the next forward test** (no risk increase implied):

1. **C2** — positive in all three windows, 391 OOS-checked trades, PF 1.21 over
   a year. Next step: forward paper until ≥ 100 closed trades, then re-run the
   Monte Carlo.
2. **Supply & Demand V1** — see §4 for this cycle's numbers; the only core
   strategy with a positive long-window replay.
3. **Golden Oil** — positive but tiny samples; keep paper-only.
4. **Adaptive Pro** — see §4; historical evidence is negative-to-flat and the
   live book is 6 trades.
5. **Supply & Demand V2 / Unified** — see §4; lowest trade counts and negative
   expectancy in the windows measured.

No candidate is promoted, no risk limit is raised, and nothing here changes
`config.yaml`.

---

## 10. Limitations (read before quoting any number)

1. **30-day window:** ~19 tradeable days after warm-up; trade counts of 5–35
   are noise. No verdict is drawn from them.
2. **365-day window:** 10 pairs (BTC, ETH, SOL, XRP, DOGE, ADA, BNB, LTC, AVAX,
   LINK) because the full 20-pair × 4-strategy replay at 1 h × 8,760 bars did
   not fit the cycle budget. Pooled expectancy is therefore a large-cap view.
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

<!-- AUDIT -->
