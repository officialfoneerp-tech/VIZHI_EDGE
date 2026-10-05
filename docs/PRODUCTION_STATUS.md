# VIZHI EDGE — PRODUCTION STATUS

> **Verified:** 2026-10-03 (UTC). Every figure below was read from the live
> production host or the live database on that date.

**NEVER record credentials in this file** — no API keys, secrets, passwords,
Telegram tokens or chat IDs, credential fingerprints, deploy tokens or server
login details. State and behaviour only.

---

## 1. Architecture

- **Engine:** `main.py` under `systemd` (`tradingbot.service`). One process, one
  ~60 s cycle, all users in sequence.
- **Web:** `dashboard/app.py` via `wsgi.py` under `gunicorn`
  (`signaldeck-web.service`), bound to `127.0.0.1:5000`.
- **File watcher:** `tradingbot-watcher.service` runs `watcher.sh`, an
  `inotifywait -r` over `core/`, `database/`, `main.py` and `dashboard/`; any
  event restarts the engine. `config.yaml` and `tools/` are **outside** its
  scope.
- **Database:** MariaDB. No schema migration is outstanding.
- **Python:** 3.10.12 in `venv/`. ccxt 4.5.68 (note: `ccxt.gateio` does not
  exist in this version, only `ccxt.gate`).
- **Market data:** one platform exchange (`exchange:` in `config.yaml` =
  `binance`) supplies candles for every user. **Execution is per user:** the
  adapter is chosen from `bot_state['excred:<uid>']` by
  `core/exchange_factory.py`.
- **Config reload:** `main.py` reads `config.yaml` **once at startup**. Any
  config change needs an engine restart to take effect.
- **Engine imports the dashboard:** `main.py` line 20 does
  `from dashboard.app import start_dashboard`, so a broken `dashboard/app.py`
  breaks **engine** startup, not just the web.

## 2. Current production state

### Accounts

| User | Exchange | Mode | Strategy | Bot | Health |
|---|---|---|---|---|---|
| 1 (admin) | Binance | **LIVE** (real money) | `supply_demand` | running | READY |
| 24 (`gate@vizhi.me`) | **Gate.io** | **LIVE** (real money) | `supply_demand_pro` | running | READY |
| 21, 23 | Binance (no key) | paper | `supply_demand_pro` | running | — |
| 4, 16–20, 22 | — | — | — | disabled | — |

- **User 1:** `risk_per_trade 3.0 %`, `max_open_trades 10`.
- **User 24:** `risk_per_trade 2.0 %`, `max_open_trades 3`, Telegram **linked**,
  no Live-approval record (see §4 — that gate is inert in production).
- Only user 24 has an exchange-registry row; every other account resolves to the
  platform exchange by default.

### LIVE gates

| Exchange | Execution adapter | LIVE enabled |
|---|---|---|
| Binance | yes | **enabled** |
| Gate.io | yes | **enabled** (`live_enabled_exchanges: [gateio]` in `config.yaml`) |
| MEXC | **none** | **disabled** (and never selectable) |

Gate.io LIVE was switched on 2026-10-03 with a single top-level `config.yaml`
key and one controlled engine restart.

### Safety caps in force on the live path

| Cap | Value | Source |
|---|---|---|
| Margin utilisation | **50 %** of wallet | `main.py` default (absent from `config.yaml`) |
| Per-trade margin | **10 %** of wallet | `main.py` default (absent from `config.yaml`) |
| Reserve held back | **5 %** of wallet | `main.py` default (absent from `config.yaml`) |
| Notional sizing cap | **30 %** (`max_margin_usage_percent`) | `config.yaml`; applied in `ExchangeHandler.calculate_position_size` and in the paper path |
| Minimum trade value | 5.0 USDT | `config.yaml` |
| Margin mode / leverage | isolated / 10× default | `config.yaml` |

`max_open_trades` resolves per user: the account's own setting overrides
`config.yaml` (5), which overrides the literal default (3).

### First real Gate.io trade (canary)

| | |
|---|---|
| Pair / side | ONE/USDT **SHORT** |
| Entry | 0.002275 (375 contracts = 3750 base) |
| Exit | **Take Profit**, PnL **+0.449198 USDT** |
| Protection | SL and TP both placed as Gate price-trigger orders and verified live before the fill |
| After | position closed by its own trigger; **Gate account flat** |

The entry, bracket placement, fill detection, exit and reconciliation all
behaved. Gate account balance afterwards: 11.631726821695 USDT, fully available,
one-way (`single`) classic mode.

### Services

Recorded 2026-10-03 for reference only — **PIDs change on every restart and are
not identifiers**: engine `22617`, watcher `42235`, web `8260`.

## 3. Completed

- **Gate.io USDT-perpetual execution adapter** (`core/gateio_handler.py`) —
  whole-contract sizing, isolated one-way mode with verified leverage, limit
  entry, SL/TP price-trigger orders, reduce-only close, fail-closed on any
  ambiguous state. Deployed 2026-10-02 (9 engine files).
- **Exchange-agnostic trade reporting** — one Telegram path for every venue;
  cards carry Exchange / Leverage / Order / Protected on open and
  Exchange / Fee / Order on close.
- **Admin onboarding CLI** (`tools/gateio_admin_connect.py`) — read-only
  preflight by default, verifies a key against Gate.io before storing it,
  enforces one active exchange per account and the open-position guard.
  Deployed 2026-10-02.
- **Dashboard Gate.io onboarding** — Binance/Gate.io selector on My Bot,
  Gate.io verification through the adapter, encrypted credential storage, the
  `excred`/`exkey`/`exsel` registry, and a refusal to switch an account to real
  money on a venue whose LIVE execution is off. Deployed 2026-10-03.
- **`core/exchange_credentials.py`** — one canonical implementation of the
  registry and its guards, shared by the dashboard and the CLI.
- **Gate.io LIVE enabled platform-wide** and **user 24 moved to real money**
  on `supply_demand_pro`, with the first canary closing in profit.
- **Credential-change safety guard** — a credential cannot be removed or
  replaced while the account holds an open real-money position or resting
  order, and an unreadable position count also blocks.

## 4. Known issues / follow-ups

- **Gate market-data fix is NOT deployed.** `main.py` in production is still the
  Binance-sourced version. The patch is built, tested (905 tests) and
  preflight-passed, with `deploy-market-data.ps1` ready — but it has not been
  applied. Until it is, **a Gate user's candles, indicators, zones and
  entry/SL/TP levels are derived from Binance prices** while the orders are
  placed on Gate. This is not theoretical: on 2026-10-03 ONE/USDT traded
  0.0027026 on Binance and 0.002294 on Gate — 18 % apart.
  - When deployed, it gives non-platform users venue-native data, capped at
    **150 pairs** fetched with **2 workers**; the Binance pass keeps its full
    universe and **5 workers**, and a platform user receives the identical
    market object.
  - Measured cost: 15.30 s for a cold 150-pair Gate build, 149/150 usable, zero
    rate-limit errors. At 5 workers Gate throttles (49 of 150 pairs rejected),
    which is why the second pass uses 2.
  - Projected cycle after deploy: ~45–56 s against the 60 s cadence (today
    30–40 s), so slack narrows to roughly 4–15 s.
- **Dashboard Patch B is NOT deployed.** A Gate position's price and PnL on the
  dashboard still come from the platform exchange, so both are wrong for a Gate
  user by the venue spread. The patch exists and is tested; it is display-only
  and can ship independently.
- **Gate pair universe is Binance-shaped.** Even after the market-data fix, the
  universe starts from the Binance-ranked 500, is intersected with the
  Gate-tradable set (470), then capped to 150. A Gate-native universe needs a
  per-exchange `PairManager` — a larger change.
- **Live-approval records are inert.** `bot_state['live:<uid>']` is read by **no
  deployed file**; it belongs to the undeployed account system. The only real
  gates on real-money trading are the global `live_enabled_exchanges` switch and
  the account's own `paper_mode` flag. Do not count Live approval as a safety
  layer.
- **Account System v1 is not deployed** — `dashboard/accounts.py` is absent from
  production, along with its payment, email-verification and Live-approval UI.
- **`supply_demand_pro` has almost no live sample.** All 181 of its recorded
  trades are paper, on Binance data, from users 21 and 23. User 24's Gate run is
  its first real-money use on any venue.
- **Known benign startup ERROR:** every engine start logs
  `Failed to authenticate: binance requires "apiKey" credential` because the
  platform-level keys are commented out in `.env`. Per-user credentials are
  unaffected; the line is cosmetic.
- **Pre-rounding trade amounts.** A row is written with the pre-rounding size
  and corrected to the exchange-accepted size at fill. Transient, but a
  `PENDING` row can disagree with the exchange until then.
- **Recurring Binance min-precision rejections** on low-precision symbols
  (BTC, AVAX, UNI): the engine sizes below the symbol's step and the order is
  refused. Costs nothing but recurs.
- **Telegram daily report can exceed the message limit** (HTTP 400 "message is
  too long"), so that report silently fails for the affected chat.
- **Deploy-script hazard, fixed but worth knowing:** the old dead-man timer was
  unconditional and once resumed the watcher inside a later deploy's apply
  window, restarting the engine mid-apply. See §6.

## 5. Next recommended tasks

1. **Deploy the Gate market-data fix** (`deploy-market-data.ps1`) — the single
   highest-value item, because Gate levels are currently derived from the wrong
   venue. Watch the first few cycles for the new slack.
2. **Deploy dashboard Patch B** so a Gate user's displayed price and PnL are
   their own venue's. Display-only, no trading effect.
3. **Decide the margin-policy question** — three places name limits and only one
   set governs the live path. Confirm the 30 % notional cap and the 50/10/5
   budget are both intended for Gate.
4. **Chunk the Telegram daily report** so it stops failing on length.
5. **Fix the min-precision sizing** so low-precision symbols are rounded up to
   the step or skipped before the order is sent.
6. **Let the `supply_demand_pro` live sample grow** before drawing any
   conclusion from it, and keep the per-venue cohorts labelled separately.
7. **Gate-native pair universe** (per-exchange `PairManager`) once the
   market-data fix has settled.

## 6. Deployment safeguards — do not weaken

- **Release trees built from production bytes.** Each deploy builds its release
  by patching the exact bytes production holds (`scratch/*-release/`), with every
  patch anchored and asserted to match exactly once, and CRLF preserved.
- **SHA-256 pinning both ways.** The deploy refuses to run unless each file
  matches its release pin *and* production matches the expected baseline, so a
  change made by anyone else aborts it.
- **Frozen-file list.** Files a deploy must not touch are hashed before and
  re-verified after the apply.
- **Read-only preflight by default.** `-Execute` plus a typed `-Confirmed
  DEPLOY` is required to write anything. The preflight runs the full test
  suite, the released-bytes tree, every server state assertion, and a
  compile-and-import check in a `/tmp` overlay on the production interpreter.
- **Tokenised dead-man lock** (replaces the unconditional timer that caused the
  2026-10-02 mid-apply restart):
  - the run claims `/home/ubuntu/.deploy-watcher.lock` atomically (`mkdir`) and
    writes its own token; a second run **cannot** claim it and aborts;
  - the 20-minute timer carries that token and resumes the watcher **only if the
    lock still holds its token** — a superseded timer does nothing;
  - the run resumes the watcher and releases the lock only while it still owns
    it. No token, no action.
- **Watcher paused for every apply** that touches `core/`, `database/`,
  `main.py` or `dashboard/`, with the engine PID asserted unchanged during the
  apply.
- **One restart, at an idle point.** The script waits for a `Sleeping for` line,
  restarts once, and asserts exactly one start afterwards. Web restarts are
  separate and only when the web's own code changed.
- **Before/after snapshots** with User 1 invariants hard-failing and volatile
  values (balances, counts, cycle time) reported but never failed on.
- **Backups and a stated rollback** for every modified file, retained after the
  deploy.

## 7. Do not change

- **Do not place, cancel or modify an exchange order by hand**, and never use
  the database to close a real position.
- **Do not put MEXC on the live path** — it has no execution adapter.
- **Do not write credentials anywhere** but the encrypted store; never into
  logs, audit details, documentation or chat. The registry keeps only an
  irreversible key fingerprint.
- **Do not deploy `dashboard/accounts.py`** or the rest of Account System v1
  until it is finished and reviewed.
- **Do not remove or weaken** the one-active-exchange rule, the open-position
  credential guard, the margin caps, the fail-closed market-list behaviour, or
  the paper/real isolation.
- **Do not bypass the watcher pause** or restart the engine twice in one deploy.
- **Do not treat `live:<uid>` as a gate** (§4), and do not treat PIDs as stable
  identifiers.
- **Do not change `config.yaml` without planning an engine restart** — it is
  read once at startup and is not watched.
