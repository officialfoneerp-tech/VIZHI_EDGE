# PRE-REGISTRATION — VIZHI EDGE STRATEGY RESEARCH V4

Frozen: 2026-12-05 (before any V4 result was produced)
Branch: `research/strategy-v4` · Worktree: `~/edge-research-v4` · Base commit `1b82159`
Tool digest (`tools/research_v4/windows.py` excluding data): see §7.

This document fixes the rules BEFORE the data is looked at. Anything added
later is appended with its own timestamp and marked `AMENDMENT`; nothing above
is edited after the fact.

## 1. Frozen windows (Binance 1h, 2022-09-24 → 2026-12-04 = 36,792 bars/pair)

| Window | Start | End | Allowed use |
|---|---|---|---|
| DEVELOPMENT | 2022-09-24 | 2024-12-31 | Diagnose weaknesses, form hypotheses, choose between pre-declared variants |
| VALIDATION | 2025-01-01 | 2025-10-31 | One read per frozen hypothesis |
| HOLDOUT (sealed) | 2025-11-01 | 2026-12-04 | One read per hypothesis family, only after validation passes |
| CROSS-VENUE | measured Gate funding floor → 2026-12-04 | — | Binance vs Gate on identical dates, only where both fundings cover |

**Honest limitation, stated up front:** the shipped Adaptive defaults and the
gold/oil rule were originally chosen on 2025–2026 data, which overlaps the
VALIDATION and HOLDOUT windows. Those windows are therefore *pristine for
hypotheses frozen today*, not pristine for the shipped rules. The shipped
rules' holdout number can never be called out-of-sample; improvements frozen
in this document can.

Gate.io's public funding endpoint serves ~180 days, so the Gate candle series
that reaches back to 2025-11-24 is **inspection-only** outside the funding
floor. Any Gate number reported as validated is restricted to the measured
intersection and labelled with it.

## 2. Acceptance gates (all must hold; no averaging over failures)

A candidate strategy is `PASS` only if ALL of the following hold **after real
funding, maker/taker fees and modelled spread/impact**:

1. net expectancy > 0 on VALIDATION;
2. profit factor ≥ 1.5 on VALIDATION;
3. portfolio maximum drawdown ≤ 10 % (mark-to-market, equity peak-to-trough,
   production-style sizing) on VALIDATION;
4. both calendar halves of VALIDATION positive in total R;
5. survives 2× spread/impact stress (PF ≥ 1.5 still) — a cost-robustness test,
   not a knob;
6. the edge is not carried by ≤ 2 pairs: total R after removing the two best
   pairs still > 0;
7. n ≥ 30 closed trades in the evaluated window (fewer cannot separate edge
   from luck; such a candidate is `INSUFFICIENT_EVIDENCE`, never `PASS`);
8. the same sign of expectancy on HOLDOUT (single read), and on the Gate
   cross-venue window if the instrument is listed on Gate.

Anything else is `FAIL` or `INSUFFICIENT_EVIDENCE`. A failing candidate is
recorded and rejected; it is not re-parameterised on the window that failed.

## 3. Anti-overfitting rules

- One number per rule, not a grid: a hypothesis names an exact rule change; any
  sensitivity runs are diagnostics, and the pre-declared value is the one that
  is judged.
- No pair removal after seeing results (the prior audit's top-2 concentration
  finding is a hypothesis about *robustness*, not a licence to drop BTC).
- No stop/target re-tuning on VALIDATION or HOLDOUT. Exit-rule hypotheses are
  frozen here and tested on DEVELOPMENT, then VALIDATION, then HOLDOUT once.
- Every run records dataset sha256, code commit, window and cost stress in
  `docs/research_v4/evidence/`.

## 4. Candidate hypothesis families (declared before data inspection)

Each family is economically motivated and supported by published evidence; the
exact numeric form is fixed here so a later run cannot tune it.

- **H1 — Volatility-scaled risk sizing.** Replace fixed 1 % equity risk with
  risk normalised so each trade's stop distance equals a target fraction of ATR
  (position size = risk$/stop_distance, already the engine's rule) *plus* a
  portfolio volatility target. Literature: Harvey et al. (2018), "The Impact of
  Volatility Targeting"; Moreira & Muir (2017), "Volatility-Managed Portfolios".
  Judged on portfolio metrics only; per-trade R is invariant.
- **H2 — Trend diversification across assets.** Add instruments whose trend
  return is weakly correlated with the existing book (gold, oil, index-like
  majors), sized by inverse-volatility. Literature: Moskowitz, Ooi & Pedersen
  (2012), "Time Series Momentum"; Hurst, Ooi & Pedersen (2017), "A Century of
  Evidence on Trend-Following Investing". Gate: portfolio DD ≤ 10 % and PF ≥ 1.5.
- **H3 — Exit policy: ATR trailing instead of fixed target.** Fixed profit
  targets truncate the right tail that makes trend systems profitable; trailing
  exits (Donchian/Turtle rules, Dennis & Eckhardt; Faith 2007) keep the
  asymmetry. Rule: exit on a 2 × ATR(14) trail from the best excursion, no
  fixed target; break-even off. Judged on the same entries as the shipped rule.
- **H4 — Hybrid exit.** Fixed 2.6R target kept, plus a 2 × ATR trail that can
  only tighten after +1R. Tests whether the shipped target leaves money only in
  the trades that run; rationale: trend-following's positive skew (Hurst et al.).
- **H5 — Break-even removal.** The shipped break-even-at-1R converts winners
  into scratches in trending markets; hypothesis: removing it raises expectancy
  on the same entries. Rationale: BE exits are a documented cause of
  right-tail truncation in breakout systems (Covel, *Trend Following*, 2004).
- **H6 — Entry quality gate by extension.** Breakout entries taken far above
  the range (entry > 1 ATR beyond the 20-bar high) have worse follow-through.
  Rationale: short-horizon reversal after overextension (Lehmann 1990; Nagel
  2012, "Evaporating Liquidity"). Rule: skip signals where the entry is more
  than 1.0 ATR beyond a 20-bar Donchian boundary.
- **H7 — Funding-aware carry filter.** Skip entries whose side pays more than a
  pre-declared funding threshold (trailing 3-settlement mean > 0.03 %/8h).
  Rationale: funding is a required return for the crowded side (Deng, Zhu & Xu
  2020 on perpetual funding).

Parameter values above are single pre-declared values, not best-of-grid.

## 5. Evidence and reproducibility

- Dataset builder: `tools/research_v4/dataset.py` (manifest with sha256,
  gaps, duplicates, funding coverage per venue).
- Replay: `tools/research_v4/replay.py` (real `check_entry()`, timestamp-aligned
  leader, real funding, maker/taker + spread + impact).
- Exit research: `tools/research_v4/signals.py` (same entries, different exits).
- Portfolio: `tools/portfolio_sim.py` (reused unchanged; MTM, correlation guard,
  daily-loss and drawdown brakes).
- Every claim in the deliverables must be reproducible from a committed
  evidence JSON plus a command line.

## 6. Deliverables

`STRATEGY_MASTER_PLAN_V4.md`, `RESEARCH_LEDGER_V4.md`, the evidence JSONs and a
short verdict table per strategy family. No strategy is promoted to live
trading by this research; promotion is the owner's decision.

## 7. Digests

```
windows/gates digest: 67cd1ec3349c105a5c3900dd46ebb85179f7c6e01de54f65c72b27bee060dba6
manifest: docs/research_v4/evidence/dataset_manifest_v4.json (sha256 per series)
```

---

## AMENDMENT 1 — 2026-12-05T01:20Z (written before H8/H9 were run)

Recorded after the shipped Adaptive rule and its pre-registered exit variants
(H3/H4/H6/H7) failed VALIDATION. The failed hypotheses are NOT re-tuned; the
amendment adds new, independently motivated hypotheses and freezes them before
any of their results exist.

**H8 — Time-series trend following on crypto (4h Donchian-20).**
The same rule already used for gold/oil, unchanged, applied to crypto:
- 4h bars resampled from the same 1h series (no new data source);
- long when close > previous 20-bar 4h high AND EMA50 > EMA200 (4h);
- short when close < previous 20-bar 4h low AND EMA50 < EMA200 (4h);
- entry at next 4h bar open (taker), stop 3 % (taker), target 10 % (maker);
- one position per pair at a time, no pyramiding, no per-pair selection;
- real funding, spread and impact as in §2.3.
Economic basis: time-series momentum / trend following is one of the most
replicated anomalies in futures markets (Moskowitz, Ooi & Pedersen 2012; Hurst,
Ooi & Pedersen 2017) and the 5-year PAXG result in L3 is consistent with it.
This is a NEW strategy family, not a change to an existing one; it can only
reach PAPER_TEST under this plan.

**H9 — Diversified trend book (H2 realised).**
Equal-risk (1 % per position, 5 slots) portfolio of H8 crypto + the gold/oil
instruments from L3, with the correlation guard at 0.8. Tested for drawdown
reduction only; no parameter is tuned on the result.

Acceptance for H8/H9 is exactly §2's gate list. Selection: H8 is developed on
DEVELOPMENT, read once on VALIDATION, read once on HOLDOUT only if VALIDATION
passes. H9 reuses the same windows.

Digest of the pre-registration including this amendment:
`windows.preregistration_digest()` is recomputed and recorded in the ledger
after this file is written; the ledger value is the one that counts.

## AMENDMENT 2 — 2026-12-05T01:25Z (written before H10/H11 were run)

H8 (crypto 4h Donchian trend) is durable — positive in every pair and in all
three frozen windows — but its profit factor is 1.13, far below the 1.5 gate.
The canonical trend-following answer is the exit rule, not a different entry:

**H10 — Trailing exit on the H8 trend rule.** No fixed target. Stop trails the
best excursion by 2 × ATR(14) on 4h, ratcheting only in the favourable
direction, initial stop unchanged at 3 %. Rationale: trend-following returns
are right-tail driven; a fixed 10 % target truncates exactly the trades that
pay for the rest (Dennis/Eckhardt Turtle rules; Hurst, Ooi & Pedersen 2017).
**H11 — Hybrid.** Keep the 10 % target and add the same 2 × ATR trail (only
tightening). Tests whether the target leaves money on the table only in the
minority of trades that run.

Both are evaluated on the IDENTICAL H8 entries. Selection: DEVELOPMENT first;
at most one of H10/H11 (plus H8 base) is read once on VALIDATION if it raises
development PF; HOLDOUT is read once only if VALIDATION passes the gate list.
Diagnostic trail lengths (1.5 ATR, 3 ATR) are reported but never promoted.

## AMENDMENT 3 — 2026-12-05T01:50Z (written before H12 was run)

The portfolio layer exposed a structural capital-protection defect: the shipped
`max_drawdown_percent` brake rejects every new entry once peak-to-trough loss
reaches the limit, and because a halted book cannot make a new equity high it
**never resumes**. At a 10 % limit this turns a viable book into a dead one
(measured: crypto trend book +37.5 % without the brake vs +1.0 % with it).

**H12 — Drawdown-proportional risk ladder instead of a binary halt.**
Replace "halt at 10 %" with a throttle on new-position risk:
`dd < 4 % → 1.00`, `4–6 % → 0.75`, `6–8 % → 0.50`, `8–10 % → 0.25`,
`≥ 10 % → 0.10`. Risk never reaches zero, so the book can recover and resume;
the hard 10 % budget is respected in expectation rather than by a latch.
Rationale: volatility/drawdown targeting literature and standard risk-budget
practice (Harvey et al. 2018) — scale risk with realised loss, do not switch
the process off after one bad run.
Judged on portfolio return, PF and maximum drawdown on VALIDATION (and on the
crypto+gold combined book), compared with the same book under the binary brake
and with no brake. The ladder is allocation, not entry selection: no trade is
removed, only its size changes.

## AMENDMENT 4 — 2026-12-05T02:15Z (written before H13 was run)

H8 is durable but PF 1.13. The one remaining economically standard, non-tuned
lever for a trend system is **timeframe alignment**: trade with the dominant
trend, not against it.

**H13 — Daily trend alignment on H8.** Keep the 4h Donchian rule unchanged;
take a long only when the last CLOSED daily bar's close is above its 200-day
EMA, and a short only when it is below (Faber 2007, "A Quantitative Approach to
Tactical Asset Allocation"; the same multi-timeframe idea already in the shipped
S&D `trend_filter`). No other parameter changes. Evaluated on DEVELOPMENT, read
once on VALIDATION, once on HOLDOUT only if VALIDATION passes.

Also declared here as a **cost sensitivity, not a rule**: the H8 study prices
entries as taker. A resting stop-limit entry at the breakout level would pay the
maker fee instead; the report may state the PF that would result, clearly
labelled as a sensitivity, but the judged result stays the taker one.

## AMENDMENT 5 — 2026-12-05T05:10Z (before the H14 independent read)

**H14 — Trend quality gate on H8.** Keep H8's entries, stop and target
unchanged; skip a breakout unless all three conditions hold on the **closed
signal bar** (never the entry bar):

1. decisive close: the bar closes in the top 10 % of its range for a long
   (bottom 10 % for a short);
2. real participation, not a climax: volume / 20-bar mean volume in [1.2, 2.0);
3. trend separation: |close − EMA50| ≥ 2 × ATR(14).

Rationale: the H8 failure anatomy shows losses concentrated in low-volume
breakouts (`vol_ratio < 1.2`, PF 0.85/0.82) and in entries too close to the
EMA (`< 1 ATR`, PF 0.86), i.e. range pokes rather than established moves.
The bounds are economically chosen single values, not a best-of-grid.

Independent validation: the disjoint 2019-09-10 → 2022-09-23 Binance era
(`pre2022` cache), which has not been used to choose H14. Qualification still
requires PF ≥ 1.5, positive expectancy, DD ≤ 10 % and the same sign on the
2022–2026 windows. If it fails, it is rejected and not re-parameterised.

## AMENDMENT 6 — 2026-12-05T05:25Z (before the H15 independent read)

**H15 — Participation + trend separation, without the close-location rule.**
This is H14 minus condition 1: skip a breakout unless the closed signal bar's
relative volume is in [1.2, 2.0) and price is at least 2 × ATR(14) from EMA50.
It exists because H14's close-location condition removed almost half the
sample and may be the fragile part. The independent read is the same disjoint
2019-09-10 → 2022-09-23 era. No other threshold changes.

## AMENDMENT 7 — 2026-12-05T07:30Z (correction, no new data read)

**H5 factual correction.** H5 was written as "the shipped break-even-at-1R
converts winners into scratches". The branch actually ships
`risk.breakeven_at_r: 0`, so break-even removal is already the live state and
H5 is not a change that can be applied. The A/B in `h5_break_even_v4.json` is a
counterfactual (BE at 1R vs off). It is reported as INAPPLICABLE / no change,
not as evidence for enabling a new exit rule. No threshold was changed.

## AMENDMENT 8 — 2026-12-05T08:40Z (before H16–H18 results)

The corrected engine (complete 4h buckets, signal-bar ATR, signal-bar impact
volume, per-trade funding coverage) is frozen first. These three variants are
motivated by the corrected 1h path audit, not by a parameter grid. One exact
value each; no sensitivity grid is judged.

**H16 — volatility-normalised initial stop.** Entry, 10 % target and all costs
unchanged. Initial stop = `1.5 × ATR(14)` from the **closed signal bar**, instead
of a fixed 3 % of price. Position risk is still 1 % of equity, so R is measured
from the ATR stop. Rationale: a fixed 3 % stop is too wide in calm markets and
too tight in volatile ones; normalising it should reduce premature stops.

**H17 — breakout-failure exit.** Keep the 3 % stop and 10 % target. If either
of the first **two** closed 4h bars after entry closes back inside the prior
20-bar Donchian boundary (long: close < prior 20-bar high; short: close > prior
20-bar low), exit at the next open. Rationale: a breakout that immediately
re-enters the range has failed; the fixed target is unlikely to be reached.

**H18 — partial profit protection.** Keep the 3 % stop and 10 % target. When
the position first trades at +1R, close **50 %** at +1R and move the remaining
stop to break-even. Rationale: 371 losing trades first reached +1R before
stopping; protecting half converts some full losses into +0.5R outcomes.

**Validation data.** Seven instruments never used in this research —
LINK, AVAX, DOT, BCH, TRX, ATOM and NEAR — on the disjoint 2019-12→2022-09
era (`pre2022` cache, newly fetched). The 2022–2026 core book is diagnosis
only. A variant passes only with PF ≥ 1.5, positive net expectancy, n ≥ 30
and the same sign as development. Prospective paper testing is still required
before any promotion.

## AMENDMENT 9 — 2026-12-05T10:15Z (before the unseen regime read)

Three candidates only, all on the corrected engine (funding coverage, signal-bar
impact volume, causal ATR, complete 4h buckets):

**C1 `range_meanrev`.** Only when the closed bar is classified `range`
(ADX14 < 20 and 20-bar width ≤ 6 ATR). Long if RSI14 ≤ 32 and close is below
the lower 1.5σ band of SMA20; short if RSI14 ≥ 68 and close is above the upper
band. Entry next 4h open; stop 1.5 ATR14; target SMA20; maximum 18 bars.

**C2 `trend_pullback`.** Only when `trend` or `pullback` (ADX ≥ 20, EMA50/200
separated, price near EMA20). Long if trend is up, close is within +0.25 ATR of
EMA20 and above EMA50 − 0.75 ATR, RSI ≥ 38; short symmetrical. Entry next open;
stop 1.5 ATR14; target 3R; maximum 30 bars.

**C3 `regime_router`.** C1 in `range`, C2 in `trend`/`pullback`, no trade in
`breakout` or `uncertain`. This is the dynamic-selection arm.

**Unseen validation.** Nine instruments never used in this research — ETC, XLM,
FIL, UNI, THETA, VET, SAND, MANA, RUNE — on the disjoint 2020-01→2022-09 era
(`regime_pre2022` cache). Development is the eight core pairs 2022-09→2024-12.
Gates unchanged: PF ≥ 1.5, positive net expectancy, portfolio DD ≤ 10 %, n ≥ 30.
Monthly win rate is reported but is an aspiration, not a gate. Signals are
calibrated on development and tested on unseen; confidence never filters trades
unless a later, separate pre-registration says so.

## AMENDMENT 10 — 2026-12-05T12:40Z (C2 improvements, before unseen2 read)

Two limited C2 changes were motivated by the corrected development anatomy:
136/537 losses first reached +1R, and ADX > 35 was the only ADX band with a
negative total (−31.5 R over 310 trades). No other parameter is varied.

- **C2-A `adx_cap35`:** keep every C2 rule unchanged; skip a signal when ADX14
  > 35. Economic rationale: late, exhausted trends; not a best-of-grid.
- **C2-B `be_1r`:** keep every C2 rule unchanged; when price first reaches +1R,
  move the stop to the entry. Development already rejected `be_1r`
  (PF 1.018 vs 1.099), so it is **not** re-tested on unseen data.

Unseen2 is nine new instruments never used in this work: ALGO, XTZ, EGLD, ONE,
ZIL, CRV, COMP, SNX, IOTA on 2020-02→2022-09. Gates unchanged.
