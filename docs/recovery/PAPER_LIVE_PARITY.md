# PAPER vs LIVE — ENTRY-PATH PARITY MAP

Date: 2026-12-05 · branch `recovery/production-v2`

Purpose: make every difference between the real-money entry path (`run_live`)
and the paper entry path (`run_paper`) explicit, so a reader can see which
differences are intentional and which are gaps. Gaps found here become fixes;
this file is the checklist the independent review can attack.

## 1. Checks that now exist on BOTH paths

| Gate | Live | Paper | Notes |
|---|---|---|---|
| Max open slots | ✅ | ✅ | both reduce slots through `slots_within_total_risk` |
| Same-side cap | ✅ | ✅ | live defaults to half the slots, ≥ 2 |
| One position per pair | ✅ | ✅ | resting entries hold the pair too |
| Total stop-risk cap | ✅ | ✅ | `max_total_stop_risk_pct`, 10 % owner rule |
| Per-trade margin cap | ✅ | ✅ | `max_margin_per_trade_pct` |
| Total margin cap | ✅ | ✅ | `max_margin_usage_percent` |
| Margin computed at live leverage | ✅ | ✅ | one shared `margin_leverage_for()` |
| Exchange min amount / min cost / step | ✅ | ✅ | `market_rules_from_ccxt` + `apply_order_rules`; paper floors and **refuses**, never bumps |
| **Liquidation buffer (`LIQ_TOO_CLOSE`)** | ✅ | ✅ | **fixed this pass** — one shared `stop_vs_liquidation()` |
| Daily loss limit | ✅ | ✅ (per book) | paper uses `paper_daily_loss`, real-money rows can't count |
| Peak drawdown limit | ✅ | ✅ (per book) | paper replays that book's own curve |
| Honest fills / fill-through-ATR | ✅ (limit orders) | ✅ | paper waits for the level to be traded through |
| Fill-or-cancel / entry TTL | ✅ | ✅ | identical branching |
| Stop-before-target, gap-at-open | ✅ | ✅ | same management module |
| Breakeven move | ✅ | ✅ | config-driven, same code |

## 2. Checks that are deliberately LIVE-ONLY

| Gate | Why paper is exempt |
|---|---|
| `can_enter` (subscription, Live approval, bot enabled) | account/entitlement state; the paper runner has no account to entitle |
| Strategy lifecycle registry (rejected strategy cannot enter) | live protection against routing a rejected strategy to real money. The paper runner runs S&D and Adaptive, both PAPER_TEST by design; it is a research book, not a customer |
| Risk-state freshness (`BLOCKED_RISK`, ≤ 180 s) | protects against a stale shared risk publisher; the paper book computes its own risk state each cycle |
| Exchange leverage setup + confirmation | no orders are sent; paper uses the same figure the live margin check would use |
| Safe-mode latch / reconciliation / restart adoption | real-order reconciliation has no paper counterpart |

## 3. Remaining differences that are NOT gaps

- **Fill realism.** Live may not fill a resting limit at all; paper waits for a
  trade-through by `fill_through_atr` and otherwise leaves the order resting.
  Paper is *closer* to live than a close-price fill, but it still cannot model
  queue position or a partial fill. Documented as PARTIAL in
  `FINANCIAL_INTEGRITY_AUDIT.md` row 5.
- **Slippage.** Neither path models slippage beyond the stop-gap rule.
- **Funding.** Paper does not charge funding to the live book; the research
  replays do. This is a known and stated limitation of the paper runner.

## 4. Parity gaps found and closed in this pass

| Gap | Impact if left | Status |
|---|---|---|
| Paper had no liquidation check | a paper trade at 10× that live refuses → optimistic forward record | **closed** (`864de7b`) |
| Paper books enforced neither brake, one shared config | three budgets unguarded | **closed** |
| Paper had no venue step/minimum enforcement | sizes live would reject | **closed** |

## 5. How this is verified

- `tests/test_paper_execution_rules.py` (15) — step flooring, minimums,
  contract size, unknown/inactive market, margin after rounding, liquidation.
- `tests/test_paper_risk.py` (9) + `tests/test_paper_book_isolation.py` (5) —
  per-book limits, isolation, restart persistence.
- `tests/test_margin_policy_20261028.py`, `tests/test_sd_fill_or_cancel.py`,
  `tests/test_entry_ttl.py` — the shared sizing/fill semantics.
- `core/order_constraints.stop_vs_liquidation()` is called by **both**
  `run_live` and `run_paper`; the live regression tests are unchanged and green.

## 6. Known asymmetry to watch

The paper runner has **no lifecycle gate**. That is correct today (it runs only
PAPER_TEST strategies), but if a strategy were ever suspended while a paper book
held positions, the paper book would keep opening new ones. Recorded here so it
is a decision, not an oversight.
