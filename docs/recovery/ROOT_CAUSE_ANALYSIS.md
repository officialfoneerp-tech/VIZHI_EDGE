# ROOT CAUSE ANALYSIS — “two days of profit, then thirty days of loss”

Status: **historical fills unavailable → production loss reconstruction is
INCOMPLETE**. What follows separates (A) what the code proves, (B) what an
independent replay on real candles proves, and (C) what cannot be claimed
without the owner’s trade exports.

## A. Historical evidence in this workspace
- No trade exports, production database dump, exchange fill history or
  customer records exist in `~/edge`. Searching the tree finds no `.csv`,
  `.db` or fill export. The production database was not and must not be
  copied here.
- Therefore the exact sequence “+X on days 1–2, −Y on days 3–32” **cannot be
  reconstructed** and is not invented. The diagnosis is marked incomplete.

## B. Independent replay (real Gate.io candles, shipped rules, real costs)
Tool: `tools/strategy_replay.py`. It drives the real
`SupplyDemand.check_entry()` on a rolling 250-bar frame, with the shipped
fill-or-cancel rule, stop-first exits, real fees/slippage, and no look-ahead.
Data: 8 liquid Gate.io USDT perps, 3,000 × 1h bars each (**2026-08-01 →
2026-12-04**).

| Metric | Result |
|---|---|
| Closed trades | 83 |
| Win rate | **30.1 %** (25 W / 58 L) |
| Average win | **+1.754 R** |
| Average loss | **−1.146 R** |
| Realised reward:risk | **1.53 : 1** |
| Break-even win rate at that R:R | **≈ 39.5 %** |
| Expectancy | **−0.272 R / trade** |
| Net | **−22.6 R** |
| Profit factor | **0.66** |
| Max drawdown | **−21.5 R** |
| Best pair | ADA +5.3 R (12 trades) |
| Worst pair | LTC −10.9 R (12 trades, 8.3 % win) |
| Per regime | up: −3.6 R (34.5 % win), down: −10.2 R (30.3 %), flat: −8.7 R (23.8 %) |

Reproduce: `.venv/bin/python tools/strategy_replay.py --pairs 8 --bars 3000 --cached`
(full JSON in `docs/recovery/backtest_crypto_8pairs.json`).

### Confirmed root cause
The shipped Supply & Demand entry rule has **negative expectancy after
costs** on the most recent four months. The stop/target geometry produces a
1.53:1 realised R:R while the entry only wins 30 % of the time; it would need
~39.5 % to break even. This is a **strategy-edge failure**, not a stop-loss
parameter that can be nudged: the loss is spread across every regime and every
pair except ADA, and 58 of 83 exits are stops.

That is sufficient to explain the shape of the owner’s report — a short
profitable run when a trend favours the entries, followed by a long bleed as
the market stops paying that entry rule. It does **not** prove the exact
dates or amounts, which need the fills.

## C. Software defects that can also distort the picture
| Defect | Effect | Status |
|---|---|---|
| Paper break-even applied only after a full history scan | A paper trade that reached +1R and later returned through entry could be booked as a **winner** while live was stopped at ~0R. Paper overstated live. | **Fixed 2026-12-04** (`core/supply_demand.py`) + regression test. Inactive at the shipped `breakeven_at_r: 0`, active for any account that enables it. |
| V2 config drift (`tp_pct` 6 vs example/test 10) | Deploying the example would have changed the shipped strategy. | **Fixed**. |
| SQLite DATETIME returned as text in raw SQL | Admin Lab page showed **no tracks** on SQLite, silently. | **Fixed** (`_iso`, both dialects) + tests. |

## D. Not supported by the evidence
- “The stop-loss is too tight” — replay stops are 3–5 %/structure based and
  the loss comes from entry quality, not early exits alone.
- “More leverage / larger size would recover it” — expectancy is negative
  per trade; scaling it increases losses.
- “Adding trades will fix it” — the engine already takes few trades
  (83 over 4 months across 8 pairs); the issue is not frequency.
- “Paper results are proof” — the paper book was demonstrably optimistic
  before the D2 fix, and remains paper.

## E. Remaining owner actions
1. Supply the sanitized exchange trade exports for the loss window, so the
   historical reconstruction can be completed and the software-vs-market
   split measured exactly.
2. Keep Supply & Demand on **paper only** until a forward paper record with
   the fixed accounting is positive after costs. The code currently still
   lists it as live-enabled from the owner’s 2026-11-23 test; this recovery
   does not silently override that owner switch, but the evidence says it
   should be switched off.
