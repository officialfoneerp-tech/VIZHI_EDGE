# CROSS-ASSET BOOK — ADAPTIVE + GOLD/OIL

Date: 2026-12-05 · research only · tool `tools/cross_asset_portfolio.py`

Question: Adaptive (crypto) and gold/oil (metals) are the only two candidates
that survive doubled costs. If they share one risk budget, does the book improve
or does it just add trades?

Method: both books keep their own rules, costs and venue; only equity, slots and
the stop-risk cap are shared. 1R is each trade's own stop distance, fees and
funding are already inside each R, and — the important correction — **every arm
is restricted to the window both books cover**, so calendar differences cannot
be mistaken for diversification. Equity is realized-only (the metals trades use
4h candles that are not cached on the crypto bar clock); that understates
drawdown and is applied identically to all three arms.

## Result (common window)

| Profile | Arm | Closed | Return | Max DD | Return/DD |
|---|---|---:|---:|---:|---:|
| production (3 %) | adaptive | 6 | −16.97 % | 16.97 % | −1.00 |
| | metals | 38 | +50.03 % | 20.11 % | 2.49 |
| | **combined** | 23 | −20.17 % | 20.43 % | −0.99 |
| conservative (0.5 %/3) | adaptive | 93 | +10.81 % | 8.21 % | 1.32 |
| | metals | 39 | +12.45 % | 4.11 % | **3.03** |
| | **combined** | 105 | **+16.61 %** | 5.84 % | 2.84 |

## Verdict: **COMBINED_NOT_BETTER** (pre-registered criterion: return per unit
of drawdown must beat the better single book in *both* profiles)

- In the 0.5 % profile the combined book has the **highest absolute return**
  (+16.61 % vs +10.81 % adaptive, +12.45 % metals) with drawdown between the
  two arms — so diversification is visible — but **metals alone is more
  efficient per unit of drawdown** (3.03 vs 2.84). It fails the pre-registered
  test.
- In the production profile the result is not informative about diversification:
  the 3 % crypto book hits its drawdown brake early (6 closed), and the combined
  book inherits that state, so the arm measures the brake, not the mix.

## Reading

The metals book is small and highly efficient (39 trades, DD 4.11 %), and the
crypto book is thin and concentrated (see `ADAPTIVE_STABILITY_RESEARCH.md`).
Combining them raises return but dilutes the metals book's drawdown efficiency
rather than improving it. Nothing here justifies a combined live book, and
nothing was changed: the paper runner keeps its three isolated books, which is
the right structure precisely because it does not force a mix that has not
earned one.

## Limits

- Realized-only equity (no MTM) — stated, symmetric, and a lower bound.
- The two books use different bar clocks (1h vs 4h) and venues.
- 39–105 trades is a small sample for an allocation claim.
