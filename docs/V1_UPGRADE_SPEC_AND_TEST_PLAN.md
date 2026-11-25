# V1 Supply & Demand — 6-Upgrade Spec, Test Plan, Rollout (Agent Brief)

> Owner approval for the 6 upgrades: **GIVEN** (per owner, 2026-11-25).
> This file replaces the two earlier proposals. It merges the useful parts of both and fixes what the code review found wrong.
> Source files reviewed: `main.py` (816 lines), `core/supply_demand.py` (2209 lines), `V1_SUPPLY_DEMAND.md`.
> **Not reviewed (agent must read first):** `core/supply_demand_v2.py` (V2 scoring), `database/db_handler.py`, `core/exchange_handler.py`, `core/gateio_handler.py`, `config.yaml`, `CLAUDE.md`, the existing `tests/`.

---

## 0. Agent instructions (read first)

1. Work in this order: **read → write tests → implement → run full suite → report**. Do not skip the tests-first step.
2. Every new behaviour is behind a config flag that **defaults to OFF in code**. With all flags off, behaviour must be byte-for-byte what it is today (prove it with a regression test, see T0).
3. Live real money is currently ON for V1 (`LIVE_ENABLED_STRATEGIES`, `main.py:58`). **Do not change live behaviour in a way that activates on deploy.** Deploy = flags OFF. Enabling is a separate, later, config-only step.
4. Do not rewrite the paper book retroactively. Stamp every new-rule trade so old and new can be separated (see §3.4).
5. Do not copy snippets from the earlier proposals verbatim; they contain the bugs listed in §2.
6. Anything not answerable from the code → list it under "Open questions" in your report. Do not guess.
7. Final report format is in §9. `UNINTENDED CHANGES = 0` must be proven by `git diff --stat` and the T0 regression test.

---

## 1. Verified facts about the current code

| # | Fact | Where |
|---|---|---|
| F1 | `check_entry` returns on the **first** zone that passes (a `return {...}` inside `for z in zones`). A new filter must use `continue`, not `return None`, for per-zone gates. | `supply_demand.py` ~L184-290 |
| F2 | `entry_at: near` → Supply limit = `z['bottom']`, Demand limit = `z['top']`. Stop stays `edge ± stop_buf_atr*atr20`. So **risk gets wider** than `mid` (see §4-U1 geometry). | L246-256 |
| F3 | `signal_score` is hard-coded `None` in the signal dict, but it is already read via `sig.get('signal_score')` when rows are written (L1330, L1669, L2049, L2170) and `_serialize_metadata` already whitelists it (L317). So **persistence needs no new plumbing** — just fill the value, and test it. | L284, L311 |
| F4 | Live TTL today = `risk.max_resting_hours` (read from `exchange.config`, ~L1011). `entry_fill_or_cancel` **overrides** it: if true, any still-resting order is cancelled next cycle ("Not filled on placement"). | L1011-1075 |
| F5 | `run_live` step order: 0 reconcile closed → 1 settle resting entries → **1.5 reconcile active positions & brackets** → 2 re-place missing stops (EMERGENCY CLOSE + SAFE_MODE if it cannot) → 3 drop dead-zone orders → 4 place new orders. Step 2 re-places a stop for any OPEN row with no `stop_order_id`. | L~1100-1240 |
| F6 | Step 1.5 treats **exchange amount < DB amount** as "shrink" and cancels the stops to re-size (L~1165-1185). A partial close done outside this logic will collide with it. | L1165 |
| F7 | `bracket()` is idempotent, writes the stop id to DB immediately, verifies the stop with `_bracket_status`, and an `unknown` status **keeps** the old id (never double-places). Any live break-even must go through this, not around it. | L659+ |
| F8 | Paper break-even already exists: `manage_paper(..., breakeven_at_r)`, fed from `config['risk']['breakeven_at_r']` (`main.py:686`), currently `0`. It moves the stop **after** scanning bars, using best favourable price since entry (candle high/low), not the last price. | L1825-1845 |
| F9 | `max_same_side_positions` is already wired live and paper (`main.py:668, 705`). `None` → auto `max(2, (max_open+1)//2)` = **3** with `max_open_trades: 5`. Setting it to `2` is a real (small) tightening, config only. | L1301, L2028 |
| F10 | Engines are registered in a dict (`main.py:229`): `supply_demand`, `supply_demand_v2`, adaptive. V2 already has the 0-100 score (9 components, per `V1_SUPPLY_DEMAND.md` §13). | `main.py:200-229` |
| F11 | Code defaults differ from config: `stop_buffer_atr` code default 0.5 / config 1.0; `tp_atr_mult` code default 2.0 / config 2.5. Read **effective** values from the running config when reasoning about R. | L58-60 |
| F12 | Trend labels from `htf_trend()` are `'UP' / 'DOWN' / 'FLAT'`; `FLAT`/None already means no trade. Zone `type` is `'Supply'`/`'Demand'`. | L119-135 |

---

## 2. Corrections to the earlier proposals

| # | Earlier claim | Problem | Fix in this spec |
|---|---|---|---|
| C1 | "main.py line 474 → pass `supply_demand.breakeven_at_r`" | Wrong line; the call is `main.py:682-686` and already reads `risk.breakeven_at_r`. | Keep **one** source of truth: `risk.breakeven_at_r`. No change to `main.py` for BE. |
| C2 | Remove `supply_demand` from `LIVE_ENABLED_STRATEGIES` to paper-test | That changes live behaviour for the current live account; it is not a paper test. | Don't touch it. Test via flags / a separate paper book (§3.3). |
| C3 | `entry_fill_or_cancel: false` + `entry_ttl_bars: 3` "cuts cancels 62% → <20%" | `V1_SUPPLY_DEMAND.md` §14 and the file header say later fills (second return to a touched zone) were the **whole loss** in the 159-day replay (864 trades, −0.20R vs +0.03R for fill-on-placement). Resting orders are exactly that population. | U1 is an **A/B/C paper study**, not a switch. No promised numbers. |
| C4 | Second TTL (`entry_ttl_bars`) alongside `max_resting_hours` | Two TTLs = two sources of truth. | One effective TTL = `min` of the configured ones (§4-U1). |
| C5 | Own invented 5-part score | V2 already has a tested 9-component score; a new one makes "≥60" meaningless and omits the **sweep** component, which is the known loss source. | Port/reuse V2's scorer (§4-U2). |
| C6 | ADX helper returns 25 (pass) when data is short | Contradicts the file's own rule: no usable read ⇒ no trade (see trend filter comment). | Fail **closed** (§4-U3). |
| C7 | Live BE: cancel SL, then update DB, "Step 2 will place it" | Position is unprotected between cancel and re-place; no confirmation the cancel worked before DB is changed; trigger uses last price (60 s polling misses spikes) while paper uses candle high/low. | §4-U4: place-then-cancel or confirmed-cancel with fail-safe, candle-based trigger for paper/live parity. |
| C8 | Partial TP snippet | Ignores F6 (size-mismatch logic), realized-PnL accounting of the closed half, original size for R maths, TP re-size, restart recovery, and paper parity. | §4-U5, plus a **reachability gate** (C9). |
| C9 | "Partial at 1.5R, rest to 2.5R target" | `tp_atr_mult: 2.5` is **ATR-based, not R**. With config values: `mid` entry risk ≈ 1.5 ATR20 → TP ≈ 1.67R; `near` entry risk ≈ 2.0 ATR20 → TP ≈ **1.25R**. A 1.5R partial is then at/after the final target and **never triggers**. | §4-U5 prerequisite: reachability analysis before any code. |
| C10 | "Correlation guard already done, just set 2" | Partly true (same-side cap, F9). The doc's #6 also mentions a cross-pair "same-coin beta" guard, which does not exist. | U6 = config change now; beta/cluster guard is optional phase 2. |
| C11 | Expected results (cancel <20%, WR 48-55%, avg R +0.25..+0.40) | No evidence; sample is 8 days / 57 paper trades. | Removed. Success criteria in §7 are about correctness and no-harm, not promised edge. |

---

## 3. Global design rules

### 3.1 Feature flags (all default OFF in code)
```yaml
supply_demand:
  # U1
  entry_at: mid                # mid | near              (today: mid)
  entry_fill_or_cancel: true   # today's default
  entry_ttl_bars: 0            # 0 = off; >0 only meaningful when FOC is false
  # U2
  min_zone_score: 0            # 0 = off
  # U3
  min_adx: 0                   # 0 = off
  adx_period: 14
  # U5
  partial_tp_r: 0              # 0 = off
  partial_tp_pct: 50
risk:
  breakeven_at_r: 0            # U4 — single source, paper AND live (today 0)
  max_same_side_positions: null   # U6 — set to 2 when approved
```

### 3.2 One effective TTL
`effective_ttl_hours = min(positive values of: risk.max_resting_hours, entry_ttl_bars * timeframe_hours)`; if none positive → no TTL. Cancel reason text must say `TTL Expired`. FOC=true keeps priority exactly as in F4.

### 3.3 Keeping the baseline clean (decision for the agent)
The live account and the V1 paper book are the baseline (V1 paper: 57 trades, +0.11R; live: 8 trades). Upgrades must not contaminate them. Options, in order of preference:
- **A.** A separate paper-only engine/strategy name (e.g. `supply_demand_v1_1`) registered in the `engines` dict (`main.py:229`), **not** in `LIVE_ENABLED_STRATEGIES`. Cleanest comparison. Agent: check what else keys on strategy name (dashboard strategy page, `PER_USER_RISK_STRATEGIES`, `PAPER_BOOK_STRATEGIES`, DB `strategy` column, `settle_paper_fill_bar_stops`) and report the cost.
- **B.** Same strategy, flags in config, every new trade stamped (§3.4), compare by cutoff date. Cheaper, weaker comparison.
Pick A if the cost is small; otherwise B and say why.

### 3.4 Stamping
Add to `signal_metadata` (via `_serialize_metadata` whitelist) an `upgrades` field, e.g. `{"entry_at":"near","min_zone_score":60,"min_adx":20,"be_r":1.0,"partial":[1.5,50]}`, containing only the active flags. Also write the numeric `signal_score` (U2) and `adx` (U3) so rejected/accepted signals can be analysed in `signal_events`.

### 3.5 Safety invariants (must hold after every change; each has a test)
- I1: no OPEN live position is ever without a verified stop for longer than one cycle; failure ⇒ existing EMERGENCY CLOSE + SAFE_MODE path.
- I2: DB is written before the exchange is touched, and DB state never claims something the exchange has not confirmed.
- I3: restarting the engine at any point leaves a recoverable state (no half-applied BE/partial).
- I4: paper and live use the same trigger definition (candle high/low since entry) and the same sizing.
- I5: with all flags OFF, output is identical to current behaviour.

---

## 4. Upgrade specs

### U1 — Entry mode study (near edge ± TTL)
**Goal:** reduce the 62% "Not filled on placement" cancels *without* re-admitting the adverse later fills.

**Geometry (config values stop_buf 1.0, zone_height 1.0, tp 2.5 ATR):**
- `mid`: risk = 0.5·H + 1.0·ATR20 ≈ 1.5 ATR20
- `near`: risk = 1.0·H + 1.0·ATR20 ≈ 2.0 ATR20 → **33% wider stop → ~25% smaller size for the same % risk, lower R:R (TP ≈1.25R), more setups rejected by `max_stop_loss_percent` (5%)**.
- Changing `entry_at` changes the strategy's economics; the existing +0.11R evidence is for `mid`. Treat `near` as a new variant.

**Variants to run in paper (each its own book per §3.3):**
| ID | entry_at | FOC | TTL |
|---|---|---|---|
| A | mid | false | `entry_ttl_bars` = 3 |
| B | near | true | — |
| C | near | false | 3 |
| Base | mid | true | — (unchanged) |
(The doc's "market on touch" variant needs a market-order path; out of scope unless the agent finds it trivial — report only.)

**Implementation:** `__init__` reads `entry_ttl_bars`; the TTL block in `run_live` step 1 (~L1011) uses §3.2; paper side (`run_paper` FOC at ~L1971) must expire resting paper entries by the same bar count (paper is honest-fill: fills only on trade-through by `fill_through_atr`).

**Tests:** see T-U1.

### U2 — Zone score gate (min 60)
**Prerequisite (agent):** open `core/supply_demand_v2.py`, find the scorer and its components (freshness 15, HTF 20, impulse 15, sweep 10, volume 10, BOS 10, ATR expansion 10, age 5, departure 5 per the doc). Decide: import/reuse the function, or factor it into a shared helper. **Do not fork a second formula.** If reuse is impossible, report why before inventing anything.

**Placement:** inside `for z in zones:` after the trend/direction/fill-count checks and before limit/stop maths, so it costs nothing on zones that are already filtered out. Use `continue`. Zones need a pivot index: add `'pivot_idx': p` in `zones_for` (note `born = i`, `p = i - swing_len`; for merged zones keep the first zone's pivot).

**Output:** `signal_score` = the score (replaces `None`); rejected-by-score signals must be written to `signal_events` with `rejection_reason='LOW_ZONE_SCORE (<score>)'` using the same logging helper other rejections use (agent: find it; `SAME_SIDE_CAP` is the pattern).

**Edge cases:** missing columns (`rvol`, `open`) → define explicitly (score contribution 0 and a logged note, or fail closed) — whichever V2 does; keep identical. Score is computed on the closed window only (no lookahead: components may use bars up to the signal bar, never beyond).

### U3 — ADX chop filter (min 20)
- Compute ADX(14) on the entry timeframe's last **closed** bar (Wilder smoothing, `ewm(alpha=1/period, adjust=False)`); reuse `df['adx']` only if the engine really supplies it (agent: check indicator pipeline, otherwise compute locally).
- Place it once per `check_entry` call, **before** the zone loop (it is pair-level, not zone-level), after the trend check.
- **Fail closed:** not enough bars (< 2·period) or NaN ⇒ no trade, logged reason `ADX_UNAVAILABLE`. Below threshold ⇒ `LOW_ADX (<value>)` in `signal_events`.
- Note the `_last_bar` mutation: `check_entry` marks the bar as judged **before** the filters. A filter that returns early still consumes the bar — that is existing behaviour and correct (one judgement per bar), but test it.
- Which timeframe's ADX (1h entry vs 4h HTF) is a design choice the earlier proposal didn't state. Default: 1h. Report if 4h is cheap to add as an option.

### U4 — Break-even at 1R, live + paper
Single config key: `risk.breakeven_at_r` (paper already honours it; F8).

**Live implementation requirements:**
1. **Trigger parity:** compute best favourable price since the position's entry from candles (same as `manage_paper`), not only the instantaneous price. Entry bar excluded as in paper.
2. R basis = `original_stop_loss` (fallback `stop_loss`), exactly as paper.
3. **Never create an unprotected window.** Preferred sequence: (a) DB: record intent/new stop price (`update_stop_loss` with the *new* price but keep old `stop_order_id` until replaced — agent: check what `update_stop_loss(id, price, order_id)` actually does), (b) place the new stop at entry price and verify via `_bracket_status`, (c) only then cancel the old stop and clear/replace ids. If placing the new stop fails: leave the old stop untouched, log, retry next cycle (position is still protected). If the exchange rejects a second reduce-only stop, fall back to cancel-first **only if** the cancel is confirmed and the re-place is attempted in the same cycle with the existing EMERGENCY CLOSE/SAFE_MODE fallback.
4. Must run inside step 1.5 alongside existing bracket reconciliation, and reuse `bracket()` where possible; do not add a parallel stop-placement code path.
5. `unknown` order status ⇒ do nothing this cycle (F7).
6. Fees/slippage: BE price = entry price (paper parity). Document that real BE is slightly negative after fees; do not add an offset in this change.
7. Idempotent: running the step twice, or after a restart, must not move the stop again or place duplicates.
8. Enabling `risk.breakeven_at_r` also affects **other strategies' paper books** that go through `manage_paper` (the key is global — `main.py:686`). Agent: confirm and report; if undesirable, scope it per strategy.

### U5 — Partial take-profit (50% @ 1.5R)
**Gate 0 (before any code):** produce a reachability table from the actual config and the paper/signal history: for each entry mode, distribution of `reward/risk` at signal time (`reward` and `risk` are in the signal dict). If the existing target is < partial R for a large share of trades, the feature is meaningless as specified — stop and report; options: (i) express the final target in R (`tp_mode: r`, e.g. 2.5R) as part of this change, (ii) lower partial R, (iii) drop U5. Owner decides; do not silently redefine the target.

**If it proceeds:**
- DB: needs somewhere to record the realized partial PnL, original size and a `partial_done` marker (agent: inspect `trades` schema; `signal_metadata` JSON can hold the marker but PnL should not live only there; a migration may be needed — follow the repo's migration pattern, backwards compatible).
- Final close PnL, fees and R reporting must include the partial leg (`_paper_r_text`, daily stats, dashboard totals). Otherwise stats lie.
- Live: reduce-only market close of `partial_pct` (respect exchange `format_amount` / min notional; if the remaining or closed quantity is below minimum → skip partial, log), then re-size SL and TP for the remainder **through the existing step-1.5 size realign path** (F6) so there is one mechanism, not two. After a partial, DB amount must be updated *before* the next reconciliation reads the exchange size.
- After partial, BE (U4) interacts: define order of precedence explicitly (recommended: partial first, then SL → entry for the remainder; both idempotent).
- Restart recovery: marker + amounts must let a restarted engine finish a half-done partial (closed on exchange, DB not yet updated) without re-closing 50% again. Test this.
- Paper: `manage_paper` walks candles since entry; add the partial leg to the same walk, booked at the partial price (honest fill: trade-through rule), remainder continues. Must preserve the "never judge the entry bar" and "stop before target within a bar" conventions.

### U6 — Correlation / same-side guard
- Config only: `risk.max_same_side_positions: 2` (currently auto = 3). No code change expected. Verify with tests that live and paper both honour it and log `SAME_SIDE_CAP (2)`.
- Optional phase 2 (**needs separate approval**): cross-pair cluster cap (e.g. altcoins vs BTC beta). Only analyse from `signal_events`/trades data first; do not build now.

---

## 5. Final config blocks

**Deploy state (all new behaviour OFF — identical to today):** the §3.1 block exactly as written.

**Paper-study state (per variant; example = variant B + all gates):**
```yaml
supply_demand:
  entry_at: near
  entry_fill_or_cancel: true
  entry_ttl_bars: 0
  min_zone_score: 60
  min_adx: 20
  partial_tp_r: 0            # stays 0 until Gate 0 of U5 passes
risk:
  breakeven_at_r: 1.0        # only after live BE (U4) is merged and tested
  max_same_side_positions: 2
```
Enable one change at a time where possible (so effects can be separated); stacking everything at once makes a 2-week result unattributable.

---

## 6. Test plan

Place new tests in `tests/test_sd_upgrades.py` (+ `tests/test_sd_live_breakeven.py`, `tests/test_sd_partial_tp.py` if large). Use the existing **fake exchange + throwaway SQLite** helpers (see `test_sd_fill_or_cancel.py`, `test_live_entry_safety.py`, `test_bracket_verification.py`). Never touch a real account.

### T0 — Regression / no-op
- T0.1 With all flags OFF, `check_entry` returns the same dict (excluding new optional keys) as before on a fixed fixture of candles (golden test captured from current code **before** changes).
- T0.2 With all flags OFF, `run_live` and `run_paper` produce the same DB rows on a scripted multi-cycle scenario.
- T0.3 Full existing suite passes: `venv/bin/python -m pytest -q`.

### T-U1 Entry mode / TTL
- U1.1 `entry_at: near` sets Supply limit = zone bottom, Demand limit = zone top; stop unchanged formula; risk wider than `mid` by the expected amount.
- U1.2 `entry_ttl_bars=3`, FOC false, 1h timeframe: resting order is kept at 2h59m, cancelled with reason `TTL Expired` at ≥3h.
- U1.3 Both `max_resting_hours=2` and `entry_ttl_bars=3` set ⇒ effective TTL 2h (min rule), single cancel path.
- U1.4 FOC true ⇒ cancelled next cycle regardless of TTL (existing behaviour preserved).
- U1.5 Cancel failure / unconfirmed cancel keeps row PENDING (existing safety), also under TTL.
- U1.6 Partial fill then TTL expiry: remainder cancelled, filled part protected.
- U1.7 Paper: resting paper entry expires after N bars; fills only on trade-through by `fill_through_atr`.
- U1.8 `near` entries rejected when `risk/limit > max_stop_loss_percent`.

### T-U2 Zone score
- U2.1 Score function: table-driven fixtures (a fresh strong HTF-aligned zone ≥ 60; a swept/stale zone < 60) — expected values taken from V2's scorer on the same candles (parity test with V2).
- U2.2 Gate with `min_zone_score=60`: low-score zone skipped via `continue`, a **later** valid zone in the same call is still taken (guards F1).
- U2.3 `min_zone_score=0` ⇒ no scoring cost and no behaviour change.
- U2.4 `signal_score` present in the returned signal, in `trades.signal_score`, and in `signal_metadata` JSON for live and paper rows.
- U2.5 Rejection logged to `signal_events` with `LOW_ZONE_SCORE`.
- U2.6 No lookahead: appending future candles to the fixture does not change the score of an existing signal.

### T-U3 ADX
- U3.1 ADX against a reference implementation on a fixed series (tolerance 1e-6) — trending series > 25, sideways < 15.
- U3.2 `min_adx=20`: value 19.9 ⇒ no signal; 20.1 ⇒ signal passes.
- U3.3 Fewer than 2·period bars or NaN ⇒ no signal (fail closed), logged.
- U3.4 `min_adx=0` ⇒ filter skipped.
- U3.5 Bar still marked as judged when ADX rejects (one judgement per bar).

### T-U4 Break-even
Paper:
- U4.1 Price reaches +1R by candle high ⇒ stop = entry (existing behaviour, regression).
- U4.2 +0.99R ⇒ unchanged. SHORT mirror cases.
- U4.3 Entry bar is ignored for the BE trigger.
- U4.4 After BE, a pullback to entry closes at entry (≈ 0 minus fees), not −1R.

Live (fake exchange with failure injection):
- U4.5 Trigger parity: candle high crossing 1R between two 60 s polls still triggers.
- U4.6 Happy path: new stop at entry verified, old stop cancelled, DB ids updated, exactly one live stop.
- U4.7 **Placement fails** ⇒ old stop untouched, position still protected, retried next cycle, no SAFE_MODE.
- U4.8 Cancel of old stop fails ⇒ no duplicate left unmanaged; state recorded; retried.
- U4.9 Order status `unknown` ⇒ no action, id kept.
- U4.10 Crash simulated after the new stop is placed but before DB update ⇒ next cycle recovers, no duplicate, no unprotected gap.
- U4.11 Idempotent: running the step twice does nothing the second time; restart does nothing.
- U4.12 If the stop genuinely cannot be re-established ⇒ existing EMERGENCY CLOSE + SAFE_MODE path fires (reuse `test_safe_mode.py` assertions).
- U4.13 `risk.breakeven_at_r=0` ⇒ completely inert.
- U4.14 Global-key side effect on other strategies' paper books is documented/tested (C-note in U4.8 of spec).

### T-U5 Partial TP (only if Gate 0 passes)
- U5.1 Reachability: partial trigger price lies before the final TP for the configured geometry; if not, config validation refuses/warns.
- U5.2 Paper: partial booked at 1.5R, remainder continues, final PnL = partial leg + remainder leg, fees on both.
- U5.3 Live happy path: reduce-only close of 50%, DB amount updated, SL and TP re-sized for the remainder through the existing realign path, exactly one SL + one TP.
- U5.4 Min-notional/step-size: tiny positions skip the partial cleanly.
- U5.5 Crash after exchange close, before DB update ⇒ recovery does **not** close another 50% and does not trip `ORPHAN_POSITION_SIZE_INCREASE`/shrink logic wrongly.
- U5.6 Marker prevents a second partial; restart safe.
- U5.7 Stats: trade R, daily stats, dashboard totals include the partial leg.
- U5.8 Partial then BE interplay in both orders.

### T-U6 Same-side cap
- U6.1 `max_same_side_positions=2`: third same-side entry rejected with `SAME_SIDE_CAP (2)`, live and paper, counting open + pending.
- U6.2 `None` ⇒ auto cap unchanged; `0` ⇒ off.

### T-X Cross-cutting
- X.1 Flags combined (all ON) on a scripted scenario: no exception, invariants I1–I5 hold.
- X.2 Multi-user isolation: `_last_bar`, `_cooldown`, `_zone_fills` stay keyed by `(user_id, ...)`; new state (e.g. cached ADX/score) must not leak across users.
- X.3 `_serialize_metadata` round-trips new fields; `upgrades` stamp present.
- X.4 Performance: `zones_for` + scoring on 250 bars × 78 pairs stays well inside the 60 s cycle (record timing, no hard number invented).

### Commands
```bash
cd ~/vizhi-edge
venv/bin/python -m pytest -q tests/test_sd_upgrades.py
venv/bin/python -m pytest -q tests/test_sd_fill_or_cancel.py tests/test_sd_real_money_gate.py \
  tests/test_live_entry_safety.py tests/test_live_safety.py tests/test_bracket_verification.py \
  tests/test_safe_mode.py tests/test_risk_guards.py tests/test_paper_upgrades.py
venv/bin/python -m pytest -q          # full suite — must be green
```

---

## 7. Paper validation protocol

**Duration:** at least 14 days **and** at least 40 closed paper trades per variant, whichever is later.

**Record per variant:** trades, win %, avg R, total R, max drawdown (R), % signals rejected by each new gate, avg risk % of price, avg hold time, number of fill-bar stops, partial/BE counts, and (live only) cancel rate.

**Honest reading of the numbers:** with ~40 trades and R-stdev near 1, the standard error of avg R is ≈ 0.15R. A +0.1R difference cannot be distinguished from noise. So the promotion test is **"no harm + mechanically correct"**, not "proven better":
- Promote a variant to a live trial only if: avg R after fees is ≥ 0 **and** not worse than the Base book by more than 0.10R, drawdown not worse than Base, zero invariant violations (no unprotected position, no SAFE_MODE caused by the change), logs clean.
- A variant that *looks* better is a hypothesis for more data, not a result.
- Pre-register the criteria now; do not change them after seeing results.

**Kill criteria (any):** an invariant breach; SAFE_MODE triggered by new code; paper/live divergence traced to the change; avg R < −0.15R after ≥ 25 trades.

---

## 8. Rollout / rollback

Per `V1_SUPPLY_DEMAND.md` §20 checklist, plus:
1. Backup: DB dump + `git tag pre-v1-upgrades-<date>`.
2. Deploy with **all flags OFF** via `deploy/update.sh`; verify `health.sh` → `HEALTH: OK`, `logs/bot.log` clean for 3 cycles, T0 regression green on the server checkout.
3. Turn on **paper-only** variants first (§3.3). Live stays on current config.
4. Live trial only after §7 promotion criteria, **one change at a time**, smallest account/size first, with a stated stop-loss for the trial (e.g. pause after N R of drawdown — owner sets N).
5. Rollback = set the flag back to its OFF value and restart (`sudo systemctl restart tradingbot`); code rollback = previous commit printed by `update.sh`. Exchange-side stops survive restarts. Never restart while a live entry is mid-settle if avoidable.
6. U4/U5 live paths: ship **disabled**, enable on a single position first, watch the first BE/partial manually on the exchange UI.

---

## 9. Agent report format (the "check" deliverable)

Return exactly:
1. **Summary** — what was implemented, what was deliberately not (with reasons).
2. **Per upgrade:** files/functions touched, flag(s), tests added (names), result.
3. **Findings on this spec** — anything here that is wrong or unsafe after reading the code (list with file:line).
4. **U5 Gate 0 result** (reachability table) and recommendation.
5. **§3.3 decision** (A or B) with cost.
6. **Test output:** full suite pass/fail counts, T0 regression result.
7. **Invariants I1–I5:** one line each — how it is enforced, which test proves it.
8. **Open questions** that need the owner.
9. **Rollback point** (commit + backup path) and `UNINTENDED CHANGES = 0` with `git diff --stat`.

---

## 10. Open questions the agent must resolve from the code

1. Where does V2's scorer live, and can V1 call it without importing V2's entry logic?
2. Does the indicator pipeline already produce `adx` / `rvol`? (`df['atr']` is used in `check_entry`; other columns unknown.)
3. Exact semantics of `db.update_stop_loss(id, price, order_id)`, `db.clear_bracket_ids`, `db.update_open_amount`; is there a migration pattern; is there a column for partial/realized PnL?
4. Can both Binance and Gate.io handlers place a second reduce-only stop while one exists (needed for place-then-cancel BE)?
5. Does `risk.breakeven_at_r` also affect Adaptive / V2 paper books (`main.py:686` is shared)?
6. What else keys on the strategy name if a separate `supply_demand_v1_1` engine is added (§3.3-A)?
7. How are rejections written to `signal_events` today (helper/signature) so new reasons use the same path?
8. Effective `risk.max_resting_hours` in the current `config.yaml`.
