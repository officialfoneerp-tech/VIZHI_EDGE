# STRATEGY AUDIT — every registered engine

Discovery: `main.engines` and `dashboard.app.STRATEGIES` (a test pins the two
sets equal). Three strategies are registered; Supply & Demand V2 remains
registered **only** so rows it already opened are managed and closed.

| Key | Label | Plan | Paper only | Real money |
|---|---|---|---|---|
| `supply_demand` | Supply & Demand zones (V1) | all | no | owner-enabled 2026-11-23 live test |
| `adaptive` | Adaptive · Pro plan | Pro | no | owner-enabled 2026-10-17 |
| `gold_oil` | Gold & Oil breakout | all | **yes** | no |
| `supply_demand_v2` | retired, alias → V1 | — | — | no |

## Supply & Demand V1 (`core/supply_demand.py`)
- **Registration & selection:** active; saved `supply_demand_v2` is read as V1
  (`STRATEGY_ALIASES`), while an existing V2 row is still managed by the V2
  engine because it is in `engines`.
- **Rules:** confirmed pivot (15) high/low creates an ATR-thick zone; entries
  are resting limits at zone mid; HTF EMA50 trend filter; stop is the zone edge
  ± 1.0 ATR20; target is 2.5 × ATR(14) from the entry; fill-or-cancel.
- **Risk:** account risk % (0.1–5), max open slots, margin caps, same-side cap,
  total open-stop risk, daily loss and losing-streak holds.
- **Paper/live parity:** same signals; paper requires trade-through
  (`fill_through_atr`) and the same fees; a resting entry that does not fill is
  cancelled by the same TTL rule. **Parity bug fixed 2026-12-04:** paper
  break-even is now applied chronologically (see `ROOT_CAUSE_ANALYSIS.md` D2).
- **Verdict:** software path sound after fixes; **strategy edge NOT validated**.
  Independent replay: −22.6 R over 83 trades, 30.1 % win, PF 0.66. It should
  not take real money on this evidence.

## Adaptive (`core/adaptive_strategy.py`, Pro)
- **Registration & eligibility:** Pro only. `core.strategy_access.is_pro` fails
  closed; a trial/expired/unconfirmed plan is not Pro. Admin always.
- **Rules:** breakout and retest of a level, only while the leader’s
  (BTC/USDT) 4h ADX ≥ 35 and in the leader’s 7-day direction; its own fixed
  risk % (1.0) and 2.6R target. Reversal sub-modes are disabled by config.
- **Protection:** same live bracket/verify/reconciliation machinery as V1,
  with its own `resting_orders_ttl_only` policy.
- **Paper/live parity:** same entry check; paper management honours the same
  break-even parameter.
- **Verdict:** code reviewed; no independent replay in this session (requires
  the leader-trend market filter and multiple frames). **Not validated here.**
  The owner’s Live switch is preserved; it is not recommended for real money
  without a forward record after the paper-accounting fix.

## Gold & Oil (`core/gold_oil.py`)
- **Registration:** separate engine, separate pair list (`XAU/USDT`,
  `CL/USDT`); crypto pairs are never handed to it.
- **Rules:** 4h Donchian-20 breakout with EMA50/200 trend; fixed SL 3 %;
  target **6 %** (tuned 10 → 6 on 2026-11-27; sweep below).
- **Paper only:** `paper_only: true`, `live_enabled: false`; the engine refuses
  a live cycle for it. Config drift (example/test still 10 %) **fixed**.
- **Verdict:** paper-only and correct. Backtest is thin (9–54 trades/venue);
  positive in this sample but not enough to clear it for real money.

## Supply & Demand V2 (retired)
- Removed from the user-facing list on the owner’s instruction (2026-11-26);
  kept in `engines` so a row it already opened is still managed and closed.
- A saved `supply_demand_v2` selection runs V1. Not silently deleted.
- **Verdict:** retired by owner; no new entries.

## Cross-strategy safety
- `run_live` is only given pairs that strategy may trade; gold/oil candles are
  filtered out of the crypto market and vice versa.
- The exchange nets a symbol, so a pair held live by another strategy is
  passed as a blocked pair (`adaptive.set_blocked_pairs`) and hidden from the
  other engines’ live market.
- One strategy may never manage another’s row: `engines` is the only name →
  code map, and an unknown name runs nothing and logs a warning once.

## Findings in this audit
| ID | Finding | Severity | Status |
|---|---|---|---|
| S1 | Shipped gold TP 6 vs example/test 10 | High (config drift) | fixed |
| S2 | Paper break-even path dependence | Critical for any account with BE > 0 | fixed |
| S3 | V1 negative expectancy after costs | **Release-blocking for live use only** | documented; keep paper-only |
| S4 | No real fill data to validate live behaviour | Evidence gap | BLOCKED on owner exports |
