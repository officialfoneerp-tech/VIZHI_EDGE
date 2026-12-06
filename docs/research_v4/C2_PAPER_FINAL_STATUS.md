# C2 paper execution — final status

Date: 2026-12-06 · Branch `research/strategy-v4`

## Service

- `vizhi-c2-paper.service`: **active**, enabled, `Restart=always`.
- Isolated state: `/home/ubuntu/c2-paper/state.json` (600), health every cycle.
- No staging/production database, credentials or orders.

## Current observation

| Item | Value |
|---|---|
| Start equity | 1,000.00 |
| Current equity | 1,000.00 |
| Open positions | 0 |
| Closed trades | 0 |
| Win rate | not yet defined |
| Profit factor | not yet defined |
| Monthly returns | not yet defined |
| Max drawdown | 0.00 % |
| Service status | ok |
| Cycles | 26 |

No C2 signal has fired on the initial closed bars; the first 8 market
observations were `trend` with no pullback trigger. Nothing was forced.

## Historical evidence (not prospective)

C2 on the unseen nine-instrument book: n=908, PF 1.245, expectancy +0.146R,
81.25 % profitable months, 13.05 % max drawdown. **Fails PF ≥ 1.5 and DD ≤ 10 %.**

The paper book is a forward record only. It cannot qualify C2 until it has enough
closed trades; no promotion is claimed from zero trades.

## Defect fixes in this milestone

- Development exits must also fall inside 2022-09-24 → 2024-12-31. Two
  exit-leaking trades removed; C2 development n=833, PF 1.099.
- Monthly equity is portfolio mark-to-market with flat months.
- Router imposes one position per instrument (16 overlaps skipped development,
  15 unseen).
- C2 paper engine: persistent state, flock, restart replay, fees, funding,
  slippage, sizing, P&L, health.

## Verification

- 1,583/1,583 complete execution equivalence (net-R max error 0.00223R).
- 41 tests passed.
- 35/35 reconciled evidence checks.
