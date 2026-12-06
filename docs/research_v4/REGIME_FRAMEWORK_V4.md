# Regime-aware multi-strategy research — final report (corrected)

Date: 2026-12-05 · Branch `research/strategy-v4` · Engine from `4e8c36b`
Three candidates only (AMENDMENT 9/10). No live/production change.

## 1. Audit corrections applied

1. **Frozen development window.** Development now ends at **2024-12-31** and
   starts at 2022-09-24. The development artifact contains no post-2024 entry.
2. **Monthly returns are portfolio equity.** Monthly returns come from the
   marked-to-market equity curve, not raw trade R by entry month. Months with no
   trade are **flat months** and remain in the denominator.
3. **Router ownership.** The router allows one open position per instrument.
   A later signal for a pair is skipped until the earlier position exits.
   15 overlapping entries were skipped in development and 15 in unseen.

## 2. Regimes and existing-strategy evidence

Causal labels from the closed 4h bar: breakout, pullback, trend, range,
uncertain. Existing books were re-labelled at entry (`existing_regime_v4.json`).

| Book | Breakout | Trend | Pullback | Range | Uncertain |
|---|---:|---:|---:|---:|---:|
| Adaptive total R / n | **+45.3 / 50** | +10.1 / 184 | −11.0 / 14 | −9.1 / 12 | −17.4 / 58 |
| H8 total R / n | **+140.5 / 1255** | −27.2 / 84 | — | +2.8 / 39 | +2.5 / 6 |

Both existing families earn in breakouts and lose in ranges, pullbacks and
uncertain states. That justified testing range mean reversion (C1) and
trend-pullback continuation (C2), with a router (C3) as the comparison arm.

## 3. C2 trend pullback — results

C2 only: trend/pullback regime, EMA20 pullback with EMA50/200 alignment, stop
1.5 ATR, target 3R, maximum 30 bars.

| Sample | n | PF | Exp R | Total R | Trade win | Months | Monthly win | Win/loss/flat | Max DD | Cost/trade |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Development 2022-09→2024-12 | 835 | 1.099 | +0.061 | +51.0 | 35.7 % | 28 | 57.1 % | 16/12/0 | 11.85 % | 0.036 R |
| **Unseen 2020–2022 (9 pairs)** | **908** | **1.245** | **+0.146** | **+132.2** | **39.1 %** | **32** | **81.25 %** | **26/6/0** | **13.05 %** | **0.020 R** |

The unseen monthly win rate reaches the 80 % aspiration, but **PF 1.245 < 1.5**
and **max DD 13.05 % > 10 %**. Trade win rate (39.1 %) and profitable-month rate
(81.25 %) are separate metrics and are not conflated.

## 4. C2 losing months, entry quality and exit efficiency

Evidence: `c2_diagnostics_v4.json` (development, 1h MFE before the stop).

- Worst months: 2024-05 −17.73 R, 2024-10 −11.79 R, 2023-09 −11.66 R,
  2022-11 −9.74 R, 2023-04 −8.01 R.
- Longs +54.1 R (PF 1.205); shorts −3.1 R (PF 0.988).
- ADX bands: 0–25 +10.1 R; 25–30 +32.9 R; **30–35 +39.4 R (PF 1.595)**;
  **>35 −31.5 R (PF 0.841)**.
- RSI 47–53 is the productive band (+52.0 R); RSI <47 and >53 are flat/weak.
- 537 losses: **136 reached +1R before stopping**; 248 never reached +0.5R.
  Median loss MFE is only 0.54 R.
- Exit reasons: 486 stops (−506.3 R), 145 targets (+430.2 R), 204 time exits
  (+127.1 R). Median winner captured 70 % of its MFE.
- Regime confidence is inversely related to outcome in this sample: low band
  PF 1.42, high band PF 0.86. Confidence is not used as a filter.

## 5. Limited C2 improvements

Two changes were pre-declared (AMENDMENT 10); no parameter grid.

| Variant | Development n / PF / Total R | Unseen2 n / PF / Total R | Verdict |
|---|---:|---:|---|
| C2 base | 835 / 1.099 / +51.0 | 945 / 1.153 / +88.7 | reference |
| C2-A ADX ≤ 35 | 701 / 1.078 / +34.8 | 815 / **1.232** / +112.8 | **REJECT** — worse development, still <1.5 |
| C2-B BE at +1R | 944 / 1.018 / +8.3 | not run | **REJECT** on development |

Unseen2 = ALGO, XTZ, EGLD, ONE, ZIL, CRV, COMP, SNX, IOTA (2020–2022), never
used before. C2-A improves unseen2 but degrades development and remains below
PF 1.5; adopting it would be a one-window choice.

## 6. Router and other candidates

| Rank | Candidate | Unseen n | PF | Monthly win | Max DD | Verdict |
|---|---|---:|---:|---:|---:|---|
| 1 | C2 trend_pullback | 908 | **1.245** | **81.25 %** | 13.05 % | **NOT QUALIFIED** |
| 2 | C3 regime_router | 964 | 1.207 | 68.75 % | 15.39 % | NOT QUALIFIED |
| 3 | C1 range_meanrev | 71 | 0.653 | 37.50 % | 8.40 % | REJECT |

The router is worse than standalone C2 even after enforcing one position per
instrument. Range mean reversion loses on unseen data.

## 7. Prospective C2 paper book (frozen rules)

Started 2026-12-06 as an isolated observation book. It fetches public 4h bars,
applies the frozen C2 rule and appends one event per pair/bar to
`paper/c2_paper_observations.jsonl`; it cannot place orders and has no database
or staging connection. First 8 observations (BTC, ETH, SOL, XRP, DOGE, ADA, BNB,
LTC) were all `trend`, no C2 signal. **No prospective trades yet.** No
qualification is claimed from zero forward trades.

## 8. Final verdict

**PAPER QUALIFICATION: NOT QUALIFIED / DO NOT PROMOTE.**

C2 is the only credible paper book: positive expectancy, 908 unseen trades and
an 81.25 % profitable-month rate, but it fails the two hard gates (PF ≥ 1.5 and
max DD ≤ 10 %). C2-A/C2-B do not fix that. The prospective book is now running
under frozen rules and is the only route to further evidence.

Evidence: `regime_dev_v4.json`, `regime_unseen_v4.json`,
`c2_dev_*_v4.json`, `c2_unseen2_*_v4.json`, `c2_diagnostics_v4.json`,
`existing_regime_v4.json`, `paper/c2_paper_observations.jsonl`.
