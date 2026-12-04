# FUNDING CARRY — TWO DESIGNS, BOTH REJECTED

Date: 2026-12-05 · branch `recovery/production-v2` · research only

Two independent carry hypotheses were tested against the same economic idea:
perpetual funding is what a crowded side pays to hold its position, so taking
the other side when funding is extreme should collect that payment. They differ
in holding period, which turns out to be the whole story.

## H6 — one-settlement carry (8h hold)

Tool: as recorded by the earlier session · evidence `funding_carry_h6.json`
Direction `-sign(funding)`, entry at the first open after the settlement, exit
8h later, fee 0.07 %/side.

**Result: net negative at both venues.** Gross carry is positive (the signal
does identify who is paying) but a 0.14 % round-trip taker fee is far larger
than a single settlement's payment. Binance mean net ≈ −0.03 %/trade with pair
PF ranging 0.76–1.03; Gate ≈ −0.09 %. REJECTED — the fees alone decide it.

## H7 — carry amortised over a week (168h hold, ATR stop)

The obvious objection to H6 is that carry must be held long enough for funding
to pay back the fee. H7 pre-registers that separately:

| Parameter | Value (fixed before the run) |
|---|---|
| Funding lookback | last 9 settled events (≈3 days) |
| Entry threshold | mean funding ≥ +0.01 % or ≤ −0.01 % per settlement |
| Direction | SHORT when longs pay, LONG when shorts pay |
| Stop | 2 × ATR from the signal bar |
| Max hold | 168 bars (7 days) |
| Costs | 0.07 %/side + funding with its true sign |

Tool: `tools/funding_carry_lab.py` · evidence `carry_long_binance.json`
Universe: 20 Binance perps × 12,000 1h bars, funding audits complete
(`funding_valid=True`).

**Result: REJECTED.**

| Metric | Value |
|---|---:|
| Trades | 769 |
| Expectancy | **−0.0729 R** |
| PF | **0.912** |
| Win rate | 19.8 % |
| Funding P&L | **−30.0 R (a credit, i.e. carry did pay)** |
| Net price + fees | −56.1 R |
| First / second half | −0.0281 R / −0.1175 R |
| Portfolio (0.5 % / 3 slots) | −6.91 % / DD 16.10 % |
| Doubled cost | −0.1437 R / PF 0.837 |
| Design universe only | +0.0151 R |
| Unseen universe only | **−0.0877 R** |

The carry component is real and positive — the trade *does* collect funding
(−30 R of credit). It is still a loser because the adverse price move over the
week is about twice the carry collected. "The crowd is paying" is true but not
informative enough about *direction*.

### Why the neighbour grid does not rescue it

| k | threshold | n | exp (R) | PF | Portfolio |
|---:|---:|---:|---:|---:|---:|
| 6 | 0.005 % | 2913 | +0.0756 | 1.091 | **+10.39 % / DD 15.81 %** |
| 6 | 0.010 % | 1076 | −0.0695 | 0.916 | −15.97 % |
| 6 | 0.020 % | 258 | −0.0547 | 0.934 | −10.29 % |
| 9 | 0.005 % | 2642 | +0.0754 | 1.091 | **−15.57 % / DD 15.72 %** |
| **9** | **0.010 % (pre-registered)** | **769** | **−0.0729** | **0.912** | **−6.91 %** |
| 9 | 0.020 % | 218 | −0.0545 | 0.934 | −8.24 % |
| 12 | 0.005 % | 2362 | +0.1178 | 1.144 | −4.13 % |
| 12 | 0.010 % | 627 | −0.0560 | 0.932 | −2.95 % |
| 12 | 0.020 % | 199 | −0.0536 | 0.935 | −12.01 % |

Every cell is PF ≤ 1.15, far under the 1.5 gate. The three nominally positive
cells have *negative or inconsistent portfolio returns*, which is the signature
of a large number of tiny trades whose aggregate edge is thinner than the
allocation cost. Choosing the (+10.39 %) cell after seeing the table would be
exactly the post-hoc selection the acceptance rules forbid, and it would still
fail the PF gate and the out-of-sample direction (unseen universe −0.0877 R).

## Verdict

**REJECTED — both designs.** Funding carry on this data and these venues does
not survive fees, does not survive the PF gate, and its aggregate edge has the
wrong sign on the genuinely unseen universe. Nothing is registered, routed or
paper-forwarded.

## Honest limitation

One venue family (Binance, plus Gate in H6), one year, 1h execution with a
2-ATR stop. A carry book is normally run at a lower fee tier and with maker
entries; at retail taker fees the hypothesis is not viable regardless of the
signal quality, which is itself the actionable conclusion.
