# Regime-aware multi-strategy research — final report

Date: 2026-12-05 · Branch `research/strategy-v4` · Corrected engine from
`4e8c36b` · Three candidates only (AMENDMENT 9). No live/production change.

## 1. Causal regime classifier

All inputs are from the last **closed** 4h bar:

| Regime | Rule |
|---|---|
| breakout | close beyond prior 20-bar high/low and volume ≥ 20-bar average |
| pullback | EMA50/EMA200 aligned, ADX ≥ 20, close within 0.5 ATR of EMA20, RSI 40/68 or 32/60 |
| trend | EMA50/EMA200 aligned, ADX ≥ 20, price on the trend side of EMA50 |
| range | ADX < 20 and 20-bar width ≤ 6 ATR |
| uncertain | none of the above; no candidate trades |

No regime label uses the entry bar or any later data.

## 2. Existing strategies by regime (diagnostic)

Trades from the corrected Adaptive and H8 books were re-labelled at the last
closed bar before entry. Evidence: `evidence/existing_regime_v4.json`.

| Book | Breakout | Trend | Pullback | Range | Uncertain |
|---|---:|---:|---:|---:|---:|
| Adaptive total R / n | **+45.3 / 50** | +10.1 / 184 | −11.0 / 14 | −9.1 / 12 | −17.4 / 58 |
| H8 total R / n | **+140.5 / 1255** | −27.2 / 84 | — | +2.8 / 39 | +2.5 / 6 |

Both existing families earn their edge in breakout conditions and lose in
ranges, pullbacks and uncertain states. That is the economic justification for
testing (a) range mean reversion and (b) trend-pullback continuation rather than
another breakout variant.

## 3. Three candidates

| Candidate | Rule |
|---|---|
| C1 `range_meanrev` | range only; RSI ≤32 / ≥68 at the 1.5σ band; stop 1.5 ATR, target SMA20, max 18 bars |
| C2 `trend_pullback` | trend/pullback only; EMA20 pullback with trend alignment; stop 1.5 ATR, target 3R, max 30 bars |
| C3 `regime_router` | C1 in ranges, C2 in trends/pullbacks, stand down otherwise |

Development: 8 core pairs 2022-09→2024-12. **Unseen validation:** ETC, XLM,
FIL, UNI, THETA, VET, SAND, MANA, RUNE on 2020-01→2022-09 — instruments and era
not used to design these rules.

## 4. Results (unseen validation)

| Rank | Candidate | n | PF | Exp R | Total R | Win % | Months | Monthly win | Losing months | Max DD | Cost/trade |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | **C2 trend_pullback** | 908 | **1.245** | +0.146 | +132.2 | 39.1 | 32 | **71.9 %** | 9 | **13.0 %** | 0.020 R |
| 2 | C3 regime_router | 979 | 1.199 | +0.119 | +116.3 | 38.7 | 32 | 65.6 % | 11 | 15.4 % | 0.020 R |
| 3 | C1 range_meanrev | 71 | 0.653 | −0.224 | −15.9 | 33.8 | 29 | 34.5 % | 19 | 8.4 % | 0.023 R |

Development PF was 1.163 (C1), 1.098 (C2) and 1.103 (C3), so the unseen result
is not a development artefact. Signal frequency for C2 is **3.25 trades per
pair-month**; C1 is 0.26 and C3 3.51.

**No candidate qualifies.** C2 has positive expectancy, 908 trades and a 71.9 %
monthly win rate, but PF 1.245 < 1.5 and drawdown 13.0 % > 10 %. C1 is
negative. The dynamic router is worse than the standalone C2: adding range
mean reversion dilutes both return and drawdown.

## 5. Calibrated signal confidence

A logistic model was fitted on development trades using only causal features:
regime confidence, ADX, ATR%, volume ratio and RSI distance. It was tested on
the unseen book.

| Predicted win band | n | Predicted | Actual |
|---|---:|---:|---:|
| 13.8–33.8 % | 367 | 32.7 % | 33.8 % |
| 33.8–38.1 % | 308 | 35.7 % | 42.5 % |
| 38.1–51.3 % | 304 | 41.4 % | 40.8 % |

Brier score **0.238**, base win rate 38.7 %, top-half win rate 42.5 %. The
model is directionally calibrated but weak: it does not separate a high-quality
half strongly enough to gate trades. It is reported, not used as a filter.

## 6. Verdict and next step

**PAPER QUALIFICATION: NOT QUALIFIED / DO NOT PROMOTE.**

C2 is the only credible paper candidate, but it fails two hard gates (PF and
drawdown) on genuinely unseen instruments. The 80 % monthly win rate aspiration
was not reached (71.9 %). Prospective paper forward validation has not started
and cannot be claimed from historical data; it is the required next step before
any promotion. No parameter is tuned on the unseen result.

Evidence: `evidence/regime_dev_v4.json`, `evidence/regime_unseen_v4.json`,
`evidence/existing_regime_v4.json`, `evidence/regime_dev_trades.json`.
