# Signal Deck — handover

Everything another session needs to pick this up cold. Written 2026-08-27.

---

## 1. The one thing to read first

**No strategy here is proven to make money.** One is proven to lose. Treat
every claim below as measured, not hoped for, and do not put real money behind
anything that has not cleared the bar in §6.

| Strategy | Backtest (in-sample / out-of-sample) | Status |
|---|---|---|
| Mean reversion | −0.000 / **−0.164** avg R over 969 trades | **No edge.** Real-money only (no paper path). Not recommended. |
| Momentum | $100 → $574 / $100 → $219 over 120d | The only one positive on both windows. Needs ≥$10 to trade. |
| Supply & Demand | +0.028 / +0.068 avg R **if fills are good**, −0.031 / −0.003 if not | Whole result hinges on fill quality, which only live trading settles. |

Mean reversion's live record matches its backtest: 11 trades, 1 win, −$1.97.

---

## 2. What runs where

Two systemd services on the VPS (`ssh my-vps`, source at `/home/ubuntu/trading-bot`):

- **`tradingbot`** — the engine (`main.py`), one 60-second loop
- **`signaldeck-web`** — the dashboard under gunicorn (`wsgi.py`), localhost:5000
  behind nginx → Cloudflare → `bot.blackmonster.xyz`

Marketing site: `home.blackmonster.xyz`, source in `site/`, built with
`bash site/build.sh` (it stamps a cache-buster — deploying without it serves
stale CSS).

Database: MariaDB `signaldeck` on 127.0.0.1:3306, URL in `.env`.

**Restart both after changing shared code.** They are separate processes and
each holds its own copy of everything.

---

## 3. Deploying

There is no CI. Deploy is `scp` then restart:

```bash
scp core/momentum.py my-vps:~/trading-bot/core/
scp main.py my-vps:~/trading-bot/
ssh my-vps 'sudo systemctl restart tradingbot signaldeck-web'
```

**`config.yaml` is the one file where the VPS is the source of truth.**
`expand_pairs.py --apply` rewrites it in place on the server, so a local copy
goes stale silently. Pull before you push:

```bash
scp my-vps:~/trading-bot/config.yaml config.yaml
```

Pushing a stale one has already cost a live 70-pair list and two risk settings.
After any config deploy, diff the non-pair keys.

---

## 4. Architecture, in the order a request or a cycle moves

**Engine (`main.py`)** — per cycle:
1. Fetch candles + indicators **once**, shared by every user
2. Per user, inside try/except so one account cannot stop the others:
   - `manage_open_positions` / `reconcile_open_trades` — **always, before any
     permission check**
   - then branch by `user_settings.strategy_mode`

**`_ScopedDB`** wraps the DB per user and yields **only that user's real
mean-reversion rows**. This is a safety boundary, not a convenience:
`RiskManager` calls `get_open_trades()` with no arguments, and unscoped that
would hand one account's positions to another's exchange connection.

**`core/user_runtime.py`** — one `UserRuntime` per trading user, rebuilt when
`settings_fingerprint` changes. A cached runtime bakes in credentials and risk
limits, so anything they depend on must be in that fingerprint or a change is
ignored until restart.

**Strategies**
- `core/strategy.py` — mean reversion (real orders only)
- `core/momentum.py` — portfolio rebalance, paper + live
- `core/supply_demand.py` — zones on resting limit orders, paper + live

---

## 5. Invariants — break these and something silently goes wrong

**Paper and real money never share a field.** A real-money endpoint returns
real money or nothing. `REAL_ONLY` in `db_handler.py` keeps simulated rows out
of every aggregate; `/api/my_paper` is the only place simulated figures live,
and `#paperView` / `#realView` are mutually exclusive. Putting paper numbers
into a real widget means one figure means two things depending on a flag.

**A paper runtime gets NO credentials.** `ExchangeHandler(..., allow_env_fallback=False)`.
Passing empty strings is not enough — the constructor reads them as "no
per-user key" and loads the platform's `.env`, producing a client
authenticated as the owner.

**Exits run before permission checks.** Anything that closes a position must
happen before `can_enter` is consulted, or stopping a bot strands an open
position with no stop and no exit ever recorded.

**Intent is written before the order.** `supply_demand` writes a `PENDING`
trade row, then places the limit order, then saves the order id. A fill during
a restart must find its stop and target on disk.

**Whatever the UI says is possible, the action must allow.** Two bugs of this
shape so far: a green "running" state the bot could not act on, and a page
saying "press Start" while Start demanded an API key.

**A customer's figures go only to that customer.** Telegram cards are sent to
the chat linked to the owning account, plus the owner channel. The owner copy
is the only one that carries an account number. The shared `ExchangeHandler`
held by the notifier is for PRICES ONLY — it is authenticated with the owner's
keys, and reading a balance or a position from it for a customer is the leak
that once put the owner's wallet on every subscriber's dashboard.

---

## 5b. Alerts

`core/alerts.py` composes every Telegram message; `core/notifier.py` decides
who gets it and when. Nothing else should build a message body — six inline
f-strings is what this replaced.

- Cards are a `<pre>` block, labels padded to 10, body lines ≤ ~30 chars so
  they do not wrap on a phone.
- Every close card carries R, held-time and the day's record, because money
  alone is not comparable across pairs or account sizes.
- `fmt_money` is 2dp above a dollar, 4dp below it — PnL here is cents.
- **Drawdown needs a known starting equity**, so paper tracks get one and
  funded accounts do not (deposits and withdrawals are not in the trades
  table). Measured against running PnL instead of equity it produced −2985%.
- The daily push fires once after the UTC day rolls over; the last-sent date
  lives in `bot_state.tg_last_daily_report`, stamped *before* the send so a
  crash cannot re-send the roster. Idle accounts are skipped.
- Inbound commands (`/today`, `/report`, `/open`, `/status`, `/help`) are
  answered from `db.user_by_telegram_chat(chat_id)` — never from any other
  account.
- A running PnL shown for an open position is **clamped to its bracket**: a
  candle-based strategy cannot realise a price its candle has not closed at.

---

## 6. The bar for real money

A strategy earns real money only when **both** hold:

1. It is positive on **both** backtest windows — `lab.py oos`, never a
   single-window sweep, and
2. Its paper run has **20–30 closed trades** whose numbers sit near what the
   backtest predicted — `compare_paper.py`

Both halves. Positive in-sample and negative out-of-sample is the exact shape
of a fitted number: the ADX-ceiling result looked like a clean monotonic
gradient and inverted completely out-of-sample.

---

## 7. Tools

| Command | What it answers |
|---|---|
| `./venv/bin/python lab.py oos` | does a filter survive an unseen window |
| `lab.py sdtrend` / `sdtrendstress` | the zone strategy with a trend filter, and whether it holds up |
| `lab.py momexit` | should momentum take profit (answer: no) |
| `lab.py tiers` / `filters` / `tf` | universe, filter and timeframe sweeps |
| `compare_paper.py` | live paper record vs the backtest expectation |
| `compare_live.py [date] [uid]` | live real record vs a replay of the same rules |
| `status.py` | are the exchange-side stops actually there |

`lab.py` caches candles in `scratch/lab_cache` — the first `fetch` is slow,
every sweep after it is free.

---

## 8. Traps that have already cost time

- **Log timestamps are VPS-local (UTC+8); the DB and ccxt are UTC.** An
  eight-hour offset has sent me to the wrong window more than once.
- **Filtering bot.log by date with `awk '$0 >= "..."'` lets every traceback
  through** — continuation lines carry no timestamp and sort above any date.
  Filter on `^2026-…` lines only.
- **When ADX blocks every pair the loop logs nothing**, so a healthy bot looks
  dead for hours. `bot_state.last_cycle` used to be the answer — **it is not
  any more.** It is written at the end of a cycle (`main.py:354`) and the loop
  has not reached that line in weeks, so the value is frozen and the
  dashboard's "last scan" is permanently stale. See §9.
  To tell a live engine from a dead one today, sample its CPU time:
  `awk '{print $14+$15}' /proc/<pid>/stat` twice, a minute apart. Advancing
  ticks mean the loop is executing. `strace -c -p <pid>` for 15s is the
  follow-up: a working engine shows a steady trickle of `sendto`/`recvfrom`.
- **Stops are ALGO orders and never appear in `fetch_open_orders` or
  `fapiPrivateGetOpenOrders`.** They live under `fapiPrivateGetAlgoOrder`,
  which is what `fetch_order_status(order_id, symbol)` queries. Checking the
  regular endpoint shows an empty list and looks exactly like an unprotected
  position. This trap has now been walked into twice — **never conclude a stop
  is missing from anything but `fetch_order_status` on the stored id.** Note
  the argument order: `(order_id, symbol)`, not the other way round.
- **Minimum notional is not the only size floor.** Each market has an amount
  step, and on an expensive coin one step can exceed the whole position —
  BTC's is 0.001 ≈ $79.
- **`SESSION_COOKIE_SECURE=1`** means an HTTP client can never hold a session.
  Test the dashboard with `app.test_client()` + `session_transaction()`.
- **DBHandler methods call `Session.remove()` in `finally`** — a session
  captured before the call reads a stale snapshot afterwards.
- **CSS here uses `td .pos` (descendant).** A class on the `<td>` itself
  matches nothing.
- **If an edit "did not apply", check for a duplicate before re-applying.**
  Two methods ended up defined twice; Python silently takes the second.

---

## 9. Open items

- **The VPS password has never been rotated.** It was pasted into a chat
  transcript more than once and is one character away from an old dashboard
  password. Rotate it. (Key-based `ssh my-vps` works regardless, so the
  password itself is rarely needed day to day.)
- Passwords for user 4 (`earnsk@gmail.com`) and user 17 (`logesh13307@gmail.com`)
  were overwritten by a test script and need resetting — admin panel 🔑 Reset,
  or the users change them on `/mybot`. The values are deliberately not
  written down here; this file is committed.
- `.env` secrets are still present in git history from an earlier repo —
  rotation pending.
- The dashboard is served over plain HTTP on :5000 behind nginx; it is
  localhost-bound, but the app itself has no TLS.
- Momentum's live path is built but has never filled an order (it needs ≥$10
  and the only real account holds $8).
- **The cycle does not run at the 60-second cadence the config claims.**
  Measured 2026-08-27: `bot_state.last_cycle` last moved on 2026-08-15, and
  the `Cycle took …s (>60s)` warning — which fires at the end of every cycle
  longer than a minute — has not appeared in two days. Both sit after the
  per-user loop, so **no cycle has finished in that time**, across several
  restarts. The engine is not hung: it burns ~2s of CPU per 75s and issues a
  steady ~2.7 HTTP requests/second. It simply never gets to the bottom of the
  loop. Trades still open, because execution happens *inside* the user loop —
  which is why this went unnoticed.
  Not yet diagnosed. The obvious suspect is request volume: market data is
  fetched once for ~70 pairs, but each momentum user then scans its own
  candidate universe every cycle, and that cost multiplies by user. Worth
  timing each phase before changing anything.
  Consequence for mean reversion: a 5-minute strategy whose scan takes hours
  is not the strategy that was backtested. Momentum (24h hold) barely cares.
- **Leaked sockets.** Six connections sat in `CLOSE-WAIT` with unread bytes —
  the far end hung up and the fd was never closed. Slow, but it accumulates in
  a long-lived process.
