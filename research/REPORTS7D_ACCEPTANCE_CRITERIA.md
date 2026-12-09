# Seven-day paper-data collection — acceptance criteria (pre-registered)

**Registered:** 2026-12-09 (V14, before the 2026-12-15 close of the window and
before any strategy result of this window was examined).

These criteria are fixed now so the answer cannot be chosen after seeing the
data. They are the only criteria that will be applied to the window that began
`2026-12-08T08:31:36Z` and ends `2026-12-15T08:31Z`.

## 1. Collection integrity (gate — must pass before any P&L is read)

| # | Criterion | Threshold | Source of truth |
|---|---|---|---|
| C1 | Collector runs completed | ≥ 28 of 29 six-hourly slots | `reports7d/collector_state.json` |
| C2 | Unrecorded gaps | 0 (every miss is in `missed_slots`) | same |
| C3 | Reports preserved | 100 % of pre-V14 reports still present and byte-identical | `reports7d/` listing |
| C4 | Financial validity per run | `status=complete` for ≥ 90 % of runs | `financial_validity` in each run |
| C5 | Deployment boundary recorded | every run carries `boundary.commit` | state file |

If C1–C5 do not all pass, the window is **INVALID** and no performance claim is
made from it. It is not "nearly valid".

## 2. Execution validity (gate)

| # | Criterion | Threshold |
|---|---|---|
| E1 | Real-money orders placed | 0 |
| E2 | Strategy parameters changed inside the window | 0 |
| E3 | Paper books with a funding-coverage gap at window close | 0 unresolved pairs for books that traded |
| E4 | Ledger conservation `equity_realised − (start + realised + funding) = 0` | exact, for every book, every run |

## 3. Market-to-market reporting (descriptive, no threshold)

Every report must publish, per book: start equity, realised P&L, fees, funding,
unrealised P&L, realised equity, mark-to-market equity and the count of open
positions. A book whose open positions cannot be priced reports
`unrealised_pnl = null` and `equity_mtm = null` — never zero.

## 4. Strategy performance (evaluated only if §1 and §2 pass)

The window is **evidence of absence of disaster, not evidence of edge**. With
`n ≤ 5` closed trades per book a performance verdict is not statistically
possible; therefore:

* the primary statistic is the **realised R distribution** and the
  **deflated Sharpe ratio** (`tools/trial_statistics.py`) at the number of
  trials already declared (25), not the raw P&L;
* a book is reported as **PROMISING** only if all of: `n ≥ 20` closed trades,
  positive realised expectancy after fees and funding, `DSR ≥ 0.95`, and
  `P(DD ≥ 10 %) ≤ 5 %` at the traded risk from `tools/portfolio_bootstrap.py`;
* otherwise the verdict is **INSUFFICIENT EVIDENCE** (the default for this
  window) or **REJECTED**;
* no book may be promoted to real money on the basis of this window alone.

## 5. Cross-window comparability (deployment boundary)

The H1/H2 fixes change what a paper book's equity *is*: funding is now booked
where V13 booked none. Reports generated before the V14 deployment and after it
are therefore **not** directly comparable on equity or P&L. Any comparison must
state both sides' `boundary.commit` and recompute the pre-boundary side with
funding applied (or declare it a different measurement).

## 6. What is explicitly NOT claimed

* No claim that any strategy has an edge.
* No claim that paper fills equal live fills.
* No claim that funding is complete for instruments that had no authoritative
  settlement evidence at the time they traded; such pairs are reported as
  unresolved, and a book carrying one is excluded from §4.
