# V1 — Supply & Demand (`supply_demand`)

> இந்த doc = V1 எப்படி இப்போ run ஆகுது, என்ன rule follow பண்ணுது, எப்படி update பண்றது, support எப்படி பண்றது.
> Code: `core/supply_demand.py` · Engine: `main.py` · Config: `config.yaml` · Tests: `tests/test_sd_*.py`

---

## 1. What V1 is

The owner's Pine indicator "Supply Demand Pro", ported to a bot. Only one block of that 1816-line script actually placed trades; everything else was drawing.

Two deliberate departures from the chart script:

| Chart script | Bot (V1) |
|---|---|
| Marks entry at `close[1]` (a bar of hindsight) | Places a **resting LIMIT order at the zone** — price must come to it |
| Judges the entry bar for the target | Judges the entry bar **only for the stop** (a limit fills mid-bar; the rest of that bar can run through the stop) |

Fill-or-cancel (since 2026-11-21): the limit either fills at once or is cancelled next cycle. It never rests waiting for price to return.

---

## 2. Live status right now (2026-11-26)

| Flag | Value | Where |
|---|---|---|
| V1 real money | **ON** (owner's live test, 2026-11-23) | `LIVE_ENABLED_STRATEGIES` in `main.py` |
| V2 real money | OFF | same |
| Adaptive real money | ON (Pro only) | same |
| Default for a new account | `supply_demand_v2` | `DEFAULT_STRATEGY` |

Current books:

| Book | Trades | Win % | Avg R | Total R |
|---|---|---|---|---|
| V1 paper | 57 | 42 % | +0.11 R | +6.5 R |
| V1 live | 8 | 25 % | −0.41 R | −3.3 R |
| V2 paper | 8 | 38 % | +0.23 R | +1.8 R (6 manual closes) |
| Adaptive | 0 | — | — | — |

**Open problem:** 13 of 21 live entry orders (62 %) were cancelled "Not filled on placement" while paper filled 65/65. The fills V1 *does* get are the adverse ones → live win rate 25 % vs paper 42 %. Strategy is not the bottleneck; **fill quality** is.

---

## 3. Files

| File | Role |
|---|---|
| `core/supply_demand.py` | `SupplyDemand` class + `run_live` / `run_paper` / `manage_paper` |
| `main.py` | 60 s loop, market data, per-user routing, risk gates |
| `core/user_runtime.py` | account state, balances, daily loss, safe mode |
| `core/exchange_handler.py` | Binance orders (limit entry, SL/TP, positions) |
| `core/gateio_handler.py` | Gate.io adapter (same interface) |
| `core/quality_gate.py` | shadow scoring only — **does not block** V1 |
| `database/db_handler.py` | all trade rows |
| `tests/test_sd_fill_or_cancel.py` etc. | regression tests |

---

## 4. How it runs — the 60 s cycle

```
every cycle (≈60 s)
 1. bot_state = db.get_bot_state()            # global kill switch
 2. runtimes = registry.sync(db)              # who trades this cycle
 3. market data fetched ONCE per exchange     # 1h candles + 4h HTF
 4. for each user:
      reconcile_startup / refresh_balances
      reconcile_cycle  -> orphan position/order => SAFE_MODE, no entries
      re-read settings (strategy/mode changed mid-cycle => wind down only)
      daily loss limit / losing-streak brake   (entries only)
      for each strategy this user holds + active strategy:
          LIVE  -> run_live()
          PAPER -> manage_paper()  then  run_paper()
 5. sleep until ~60 s from cycle start
```

Hard rules in the loop:

- Management **always** runs; only *entries* are blocked by gates.
- A strategy only manages its own rows (`trades.strategy`).
- `can_enter = False` still manages open positions and resting orders.
- Real money needs a **saved** strategy (unsaved → no live entries).

---

## 5. Zone building (`zones_for`)

Stateless: rebuilt from the same 250-bar window every cycle.

```
for each bar i:
  pivot candidate p = i - swing_len           (swing_len = 15)
  Supply  if high[p] == max(high[p-15 : p+16])
  Demand  if low[p]  == min(low[p-15 : p+16])

  skip if (p - last_same_type_pivot) < min_zone_distance   (44 bars)
  height = ATR20 * zone_height_atr                          (1.0)
  zone   = [mid - h/2, mid + h/2]   where mid = (high[p]+low[p])/2

  merge into an overlapping same-type zone if one exists
  zone dies when a close pushes through it (close > top for Supply,
                                              close < bottom for Demand)
  keep max 40 active zones, drop zones older than 200 bars
```

Zone identity = `born_ts` (the bar's timestamp, not its index), so fill counts survive a sliding window and a restart.

---

## 6. Entry rules (`check_entry`)

Runs on the **last closed bar only**. One judgement per (user, pair, bar).

```
1. cooldown: pair stays out for cooldown_bars_after_exit (3) after an exit
2. HTF trend (4h, EMA50, last closed bar):
      price > EMA and EMA rising  -> UP
      price < EMA and EMA falling -> DOWN
      anything else (FLAT)        -> NO TRADE
3. direction:  Demand zone only in UP,  Supply zone only in DOWN
4. zone must be armed (born before this bar) and under max_fills (1)
5. fill test:  Supply -> bar high >= limit ;  Demand -> bar low <= limit
      limit = zone mid (entry_at: mid)
6. levels:
      SHORT  stop = zone_top    + 1.0 * ATR20(zone)
             target = limit - 2.5 * ATR(14)
      LONG   stop = zone_bottom - 1.0 * ATR20(zone)
             target = limit + 2.5 * ATR(14)
7. reject if:
      risk <= 0
      risk < limit * 2 * taker_fee * 5     (fee-sized noise)
      risk / limit > max_stop_loss_percent (5 %)
8. stop already hit on the fill bar -> flagged, paper books it as a loss
```

Every signal is written to `signal_events` (accepted or rejected with a reason).

---

## 7. Sizing and risk guards

| Guard | Value (config) | Effect |
|---|---|---|
| Risk per trade | user setting, else `supply_demand.risk_percent` = 2 % | amount = equity × risk % ÷ stop distance |
| Max open trades | `risk.max_open_trades` = 5 | slots |
| Total stop risk | `risk.max_total_stop_risk_pct` = 10 % | all stops at once ≤ 10 % equity; slots shrunk to fit |
| Max stop distance | `risk.max_stop_loss_percent` = 5 % | wider setups skipped |
| Leverage | 10× isolated | margin = notional / 10 |
| Margin per trade | `max_margin_per_trade_pct` = 30 % | trade taken **smaller**, not skipped |
| Margin total | `max_margin_utilization_pct` = 80 % | same |
| Reserve | `margin_reserve_pct` = 5 % | never fully allocated |
| Same side cap | `max_same_side_positions` (auto = half slots, min 2) | e.g. max 2 longs |
| Daily loss limit | `daily_loss_limit_percent` = 10 % | no new entries that day |
| Losing streak | `risk.losing_streak_limit` (0 = off) | brake on slow bleeds |
| Liquidation buffer | `liq_stop_buffer` = 0.2 | stop must sit inside 80 % of the way to liq |
| Min notional | `min_trade_value` = 5 USDT | dust skipped |

---

## 8. Exits

| Path | Behaviour |
|---|---|
| Live stop / target | Placed on the exchange as bracket orders; they fire without the bot |
| Bot sees a closed position | Reconciles from `fetch_my_trades` (real fill price, not assumed stop), cancels the other bracket leg, starts cooldown |
| Paper stop / target | `manage_paper()` walks **every bar since entry**, skips the entry bar |
| Paper fill-bar stop | Booked at the stop on the next cycle (`settle_paper_fill_bar_stops`) |
| Break-even | Paper only, `risk.breakeven_at_r` — currently **0 (off)** so paper = live |
| Trailing | V1 has none, live or paper |
| Manual | Dashboard close → `Closed by the account holder` |

No target extension, no partials, no time stop (the resting entry has a TTL: `risk.max_resting_hours` = 24).

---

## 9. Live order lifecycle (`run_live`)

Ordered so a crash at any point is recoverable — every step is written down before it is taken:

```
0. reconcile positions that closed on the exchange
1. settle resting entries: filled -> OPEN + bracket | gone -> cancelled
     - looked up by client_id first (identity, not guesswork)
     - partial fill -> cancel remainder, protect what filled
2. bracket anything OPEN without a stop  (the dangerous state)
     - if the stop cannot be placed and verified -> EMERGENCY CLOSE + SAFE_MODE
3. drop orders whose zone has died
4. place new orders:  DB row (PENDING) first, exchange order second
```

If the stop fails and the flatten also fails → `SAFE_MODE`, new entries blocked, stop retried every cycle, Telegram alert.

---

## 10. Paper lifecycle

- `honest_fills` (default ON): a paper entry fills only when price trades **through** the level by `fill_through_atr` (0.05 ATR) — the same test live needs.
- Same sizing, margin caps, same-side cap, total stop risk as live.
- `manage_paper()` runs **before** the entry permission checks, so the book keeps closing even when entries are blocked.
- Positions on pairs that fell out of this cycle's scan are still managed (their candles are fetched separately).

---

## 11. Database rows

| Table | What it holds |
|---|---|
| `trades` | every order/position: `strategy`, `is_paper`, `zone_key`, `status` (PENDING/OPEN/CLOSED/CANCELLED), `original_stop_loss`, `pnl`, `fees`, `exit_reason`, `signal_metadata` |
| `signal_events` | every accepted/rejected signal + reason (`SAME_SIDE_CAP`, `MAX_OPEN`, …) |
| `shadow_signals` | quality-gate shadow evaluation (observation only) |
| `daily_stats` | per-day realised PnL |
| `bot_state` | global pause flag |
| `audit_log` | admin actions |

Zone fill counts are hydrated from `trades` at startup (`zone_key`), so a restart cannot re-enter the same zone.

---

## 12. Config reference (V1 only)

```yaml
supply_demand:
  swing_len: 15              # pivot strength
  min_zone_distance: 44      # bars between same-type zones
  zone_height_atr: 1.0       # zone height in ATR20
  zone_ttl_bars: 200         # zone lifetime
  entry_at: mid              # mid | near
  stop_buffer_atr: 1.0       # stop beyond the zone edge
  tp_atr_mult: 2.5           # target in ATR(14)
  max_fills_per_zone: 1
  cooldown_bars_after_exit: 3
  trend_filter: true
  trend_ema: 50              # 4h EMA
  long_only: false
  risk_percent: 2.0
  entry_fill_or_cancel: true # (default in code; not in yaml)
```

`htf_timeframe: 4h`, `timeframe: 1h`, `market_type: futures`.

Why these numbers: 12-month replay of 35 Gate.io USDT perps, split 8 months / 4 months. A value is adopted only if it beats the old one in **both** halves. Details in the comments next to each key in `config.yaml`.

---

## 13. V1 vs V2 — which to run

| | V1 `supply_demand` | V2 `supply_demand_v2` |
|---|---|---|
| Zone | pivot + ATR height, merged | same base |
| Selection | every valid zone | **score ≥ 60** (freshness 15, HTF 20, impulse 15, sweep 10, volume 10, BOS 10, ATR expansion 10, age 5, departure 5) |
| Entry | limit at mid | dynamic (zone / structure) |
| Target | 2.5 ATR | 2.0 ATR or structure level |
| Evidence | 57 paper trades, +0.11 R | 8 paper trades, +0.23 R |
| Verdict now | **more data, proven process** | promising, sample too small |

Decision rule: V2 needs ~40 closed paper trades with positive R before it earns real money. Until then V1 is the reference implementation.

---

## 14. Known issues (evidence, not opinion)

1. **Fill adverse selection** — 62 % of live entries never fill; the ones that do are the sweeps. Replay on 159 days / 78 Gate pairs: the whole live loss sat in the second-return fills.
2. **Paper optimism** — paper is already fill-through, but it still assumes the full size fills at the level. Live can partially fill.
3. **No trailing / break-even live** — a winner that returns to entry is a full −1 R.
4. **Low ADX regime** — V1 trades chop; its only regime filter is the 4h EMA trend.
5. **Small sample** — 8 days of data. Nothing here is statistically settled.

---

## 15. Upgrade plan (proposed, needs owner approval before any rule change)

Ordered by risk — each step: code + tests → paper 2 weeks → compare R → then live.

| # | Change | Why | Risk |
|---|---|---|---|
| 1 | **Entry mode study**: A) rest at zone with TTL, B) market on touch, C) limit at near edge + FOK | 62 % cancels is the #1 loss source | low (config, not rules) |
| 2 | Add **zone score gate** from V2 (min 60) to V1 entries | filters the swept zones that produce the losses | medium |
| 3 | **Break-even at 1 R** (live too) | converts full −1 R into ~0 on reversals | medium |
| 4 | **ADX / regime filter** (skip ADX < 20) | V1 currently trades chop | medium |
| 5 | **Partial TP** (50 % at 1.5 R, rest 2.5 R) | raises win rate, lowers avg win | medium |
| 6 | **Correlation guard** across pairs (same coin beta) | 3 slots often all long alts | low |

Rules of engagement (from `CLAUDE.md`):

- Never change strategy rules without explicit authorization.
- Never enable Adaptive live or switch V2 live on evidence that does not exist.
- Any change ships with tests; paper book must not be rewritten retroactively.

---

## 16. Update / deploy

### Normal update (git pull + restart)

```bash
cd ~/vizhi-edge
git status                  # must be clean; .env / config.yaml are local-only
git pull --ff-only
bash deploy/update.sh       # installs deps, restarts, health-checks, prints rollback commit
```

`deploy/update.sh` keeps `.env`, `config.yaml` and the database. If the health check fails it prints the previous commit:

```bash
git reset --hard <previous-commit> && bash deploy/update.sh --no-pull
```

### From GitHub (no SSH needed)

Actions → **Server** → Run workflow:

| Task | Use |
|---|---|
| `check` | read-only: OS, memory, disk, ports, exchanges |
| `status` | health + recent errors + last cycle |
| `update` | copy code, reinstall, restart, health check |
| `live-check` | can this account go to real money? |
| `tools-sync` | copy only `tools/` — safe with open positions |
| `reboot` | refused while any real-money position is open |

### Manual restart

```bash
sudo systemctl restart tradingbot        # engine
sudo systemctl restart vizhi-edge-web    # dashboard
```

⚠️ Restarting the engine does **not** touch exchange-side stops, but it does stop paper management for a few seconds. Do not restart while a live entry is mid-settle if you can avoid it.

### Verify after any update

```bash
bash deploy/health.sh          # expects: HEALTH: OK
systemctl is-active tradingbot vizhi-edge-web
tail -50 logs/bot.log
```

---

## 17. Tests

```bash
cd ~/vizhi-edge
venv/bin/python -m pytest -q                     # full suite
venv/bin/python -m pytest -q tests/test_sd_fill_or_cancel.py tests/test_live_entry_safety.py
```

Relevant files: `test_sd_fill_or_cancel.py`, `test_sd_real_money_gate.py`, `test_live_entry_safety.py`, `test_live_safety.py`, `test_bracket_verification.py`, `test_safe_mode.py`, `test_risk_guards.py`, `test_paper_upgrades.py`.

Tests use fake exchanges and throwaway SQLite — they never touch a real account.

---

## 18. Support playbook

| Symptom | Check | Fix |
|---|---|---|
| No trades at all | `tail logs/bot.log` — `raw candidates: 0`? | normal if no zone + trend match; check `signal_events` rejections |
| Entries never fill | `SELECT COUNT(*) FROM trades WHERE is_paper=0 AND status='CANCELLED'` | fill-or-cancel behaviour, see upgrade #1 |
| Position open, no stop | `SELECT * FROM trades WHERE status='OPEN' AND stop_order_id IS NULL` | engine should bracket next cycle; if not → SAFE_MODE |
| SAFE_MODE | `SELECT health_status, safe_mode_reason FROM user_settings` | reason says which guard tripped; clear only after the cause is gone |
| Engine down | `systemctl status tradingbot`, `journalctl -u tradingbot -n 100` | `systemctl restart tradingbot` |
| Dashboard 502 | `systemctl status vizhi-edge-web`, `ss -tlnp \| grep 5000` | restart web service |
| Wrong strategy running | `SELECT user_id, strategy_mode, paper_mode FROM user_settings` | dashboard → strategy page |
| Paper ≠ live results | compare `is_paper` rows in `trades` | expected: paper fills 100 %, live ~38 % |
| Alerts missing | `.env` `TELEGRAM_BOT_TOKEN`, `telegram_chat_id` in `users` | re-link via Telegram `/start` code |

Useful one-liners:

```bash
# today's trades
mysql -e "SELECT id,pair,strategy,is_paper,status,pnl,exit_reason FROM trades WHERE DATE(entry_time)=CURDATE()"

# open live exposure
mysql -e "SELECT pair,side,amount,entry_price,stop_loss FROM trades WHERE status='OPEN' AND is_paper=0"

# why signals were rejected
mysql -e "SELECT rejection_reason,COUNT(*) FROM signal_events WHERE DATE(timestamp)=CURDATE() GROUP BY 1 ORDER BY 2 DESC"
```

(Database name/credentials: `DATABASE_URL` in `.env`.)

---

## 19. Backup / rollback

| What | Where |
|---|---|
| Nightly DB dump | `~/db-backups/vizhi_edge-YYYYMMDD-HHMMSS.sql.gz` (03:30) |
| Pre-change code snapshot | `~/db-backups/vizhi-edge-preconnect-*.tar.gz` |
| Git rollback point | `deploy/update.sh` prints the previous commit before pulling |
| Exchange-side protection | stops/targets live on Binance/Gate — a VPS crash does not remove them |

---

## 20. Change checklist (for any V1 upgrade)

- [ ] Read `core/supply_demand.py` header — it states what was tried and what failed
- [ ] Write the test first (`tests/test_sd_*.py`)
- [ ] Run the full suite — no unrelated failures
- [ ] Paper for ≥ 2 weeks, compare R per trade against the current book
- [ ] Owner approves the rule change explicitly
- [ ] Backup: DB dump + `git tag pre-v1-<change>`
- [ ] Deploy with `deploy/update.sh`
- [ ] `health.sh` → OK, `logs/bot.log` clean for 3 cycles
- [ ] Report: changes, tests, version, health, rollback point, `UNINTENDED CHANGES = 0`
