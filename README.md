# VIZHI EDGE

An automated crypto futures trading bot with a web dashboard. A user signs up,
connects a **Binance** or **Gate.io** USDT-M futures API key, picks a strategy,
and the bot trades that account on its own. Every account can also run on
paper (simulated money, live prices) with no key at all.

- Dashboard: `https://app.vizhi.me`
- Public site: `https://vizhi.me` (static, in `site/`)

## Strategies

| Strategy | What it does |
|---|---|
| Supply & Demand zones (`supply_demand`) | Resting limit orders at pivot-built zones, traded with the 4h trend; target 2.5 ATR. |
| Supply & Demand V2 (`supply_demand_v2`) | Scores each zone (freshness, impulse, sweep, volume, structure) and takes only the high-scoring ones. |
| Adaptive (`adaptive`, Pro plan) | Trades a breakout and its retest, and only while BTC's 4h trend is strong (ADX ≥ 35) and in BTC's direction (`adaptive.market_filter` in `config.yaml`). Target 2.6R where no structure level sets one. It can go weeks without a trade when the market is not trending. |

Each user picks one. Strategy parameters live in `config.yaml`.

**Real money is allowed only for a strategy the platform owner has promoted to
`APPROVED_FOR_LIVE`** in the persistent lifecycle registry
(`core/strategy_lifecycle.py`, DB `meta.strategy_lifecycle_v1`). Rejected,
suspended, validation and paper-test strategies keep managing positions they
already hold but cannot open new ones. Current defaults: S&D V1/V2 `REJECTED`,
Adaptive/gold-oil `PAPER_TEST`. See `docs/recovery/STRATEGY_LIFECYCLE.md`.

## How settings were chosen

Strategy settings change only on evidence: a 12-month replay of 35 Gate.io
USDT perpetuals (1h candles, paper fill rules, fees in R), split into the
first 8 months and the last 4. A new value is adopted only if it beats the old
one in both parts and its neighbour does too. The numbers behind each value
are in comments next to it in `config.yaml`. Replays assume a resting order
fills at its price and ignore funding, so they read better than live; treat
them as a comparison between settings, not a forecast.

## Layout

| Path | Purpose |
|---|---|
| `main.py` | The trading engine: one loop, every 60 s, for all users. |
| `wsgi.py`, `gunicorn.conf.py` | The dashboard web process (separate from the engine). |
| `core/` | Strategies, exchange adapters (Binance via ccxt, Gate.io), risk guards (`risk_profiles.py` for the versioned budgets, `paper_risk.py` for the per-book paper brakes, `order_constraints.py` for venue minimums/precision/liquidation), Telegram alerts. |
| `dashboard/` | Flask app, templates, static files. |
| `database/` | SQLAlchemy models and queries (MariaDB in production, SQLite for tests). |
| `site/` | Public marketing site. `bash site/build.sh` assembles the pages. |
| `tools/` | Daily DB backup, audit-log purge, Gate.io admin/canary tools, and the research labs (`walkforward_audit.py`, `adaptive_walkforward.py`, `fold1_diagnosis.py`, `derisk_study.py`, `correlation_study.py`, `funding_carry_lab.py`, `min_order_audit.py`, `gold_oil_lab.py`). Research tools never touch a real account. |
| `deploy/` | Install, update and health-check scripts; systemd, nginx and logrotate templates. |
| `tests/` | Test suite (fake exchanges, throwaway SQLite — never touches a real account). |
| `config.yaml` | All non-secret settings. Secrets go in `.env` (see `.env.example`). |

## Deploying to a new server

Ubuntu 22.04 or 24.04, logged in as a normal user with sudo.

```bash
git clone <this repo> ~/vizhi-edge && cd ~/vizhi-edge
bash deploy/install.sh                      # packages, venv, MariaDB database, .env
nano .env                                   # optional: Telegram token etc.
bash deploy/set_server_ip.sh <public ip>    # config.yaml + the public API guide
bash deploy/install.sh                      # preflight, services, nginx, start, health check
```

| Script | What it does |
|---|---|
| `deploy/install.sh` | Fresh install. Safe to re-run; never overwrites `.env`, `config.yaml` or the database. |
| `deploy/preflight.sh` | Read-only "is this server ready to trade?" check. `--tests` also runs the test suite. |
| `deploy/set_server_ip.sh` | Puts the server's public IP in `config.yaml` and the API guide. |
| `deploy/update.sh` | Later updates: pull, install, restart, health check. Prints the rollback commit. |
| `deploy/health.sh` | Both services up and the dashboard answering. |
| `deploy/retire_old.sh` | Switches off an earlier install on the same server (report first, `--apply` to act; deletes nothing). |
| `deploy/enable_https.sh` | Let's Encrypt HTTPS for both hosts, then `SESSION_COOKIE_SECURE=1`. Run once DNS points here. |

### On a server that ran the old bot (43.134.185.193)

The old SignalDeck install may still be there. Before `install.sh`:

```bash
bash deploy/retire_old.sh            # report: what is still running from the old install
bash deploy/retire_old.sh --apply    # stop and switch it off (deletes nothing)
```

It refuses while the old database still holds real-money positions or resting
orders - close those first. `preflight.sh` (run by `install.sh`) stops the
install if an old engine, the old dashboard on port 5000, or CloudPanel's
web server is still running.

### Before the first deploy — checklist

1. **Server region.** Binance refuses some countries (HTTP 451). On the server run
   `curl -s -o /dev/null -w '%{http_code}\n' https://fapi.binance.com/fapi/v1/ping` — it must print `200`.
2. **DNS.** Point `app.vizhi.me` and `vizhi.me` at the server (other host names:
   `APP_HOST=… SITE_HOST=… bash deploy/install.sh`).
3. **HTTPS.** Put Cloudflare in front or run `sudo certbot --nginx`, then set
   `SESSION_COOKIE_SECURE=1` in `.env` and restart `vizhi-edge-web`.
4. **Server IP.** `bash deploy/set_server_ip.sh <public ip>`. The API guide shows
   it to users, who whitelist it on their exchange key.
5. **`config.yaml` → `dry_run`.** `true` places no real orders anywhere. It ships
   as `false`: real orders are sent for any account switched to real money.
6. **`.env`.** `ADMIN_EMAIL` + `DASHBOARD_PASSWORD` are the first admin login. Left empty,
   install.sh sets the email to sk@vizhi.me, generates a random password and prints it
   once - change it after the first sign-in.
   Telegram and SMTP are optional (`.env.example` explains each).
7. **Hosting line in the Privacy page.** `dashboard/templates/legal.html` names
   the hosting provider and country — update it if the new server differs.
8. **Preflight.** `bash deploy/preflight.sh --tests` — every line must be OK or a WARN you accept.

### After the deploy

- `bash deploy/health.sh` prints `HEALTH: OK`.
- Log in at `https://app.vizhi.me/login` with the admin account.
- Bot & Safety page: leave the account on **paper** first and watch a few cycles.
- Telegram: every account links its own chat (Settings -> Open in Telegram). The
  bot answers with button menus (`/menu`): status, today, open positions,
  yesterday, and Resume after SAFE mode (asks first). Owner alerts:
  `venv/bin/python tools/telegram_owner.py` (or the workflow task `telegram-owner`).
- Scheduled jobs are installed by `install.sh` (crontab, marked `# vizhi-edge`):
  daily database backup to `~/db-backups` (30 days), audit-log purge, and a
  **watchdog every 5 minutes** that messages you on Telegram when a service stops,
  the engine stalls or the dashboard stops answering - and again when it recovers.

- **Back up `.env` and the encryption key** somewhere private. The app reads
  `/etc/tradingbot/encryption.key` if it exists, else `.encryption.key` in the
  app folder (`preflight.sh` prints which one). The key encrypts
  every user's stored API key; without it they must all reconnect.

### Restore a backup

Backups are gzipped `mysqldump` files in `~/db-backups`. Restoring is manual
and destructive, so the tool verifies the dump first and needs `--yes`:

```bash
venv/bin/python tools/restore_db.py ~/db-backups/vizhi_edge-YYYYmmdd-HHMMSS.sql.gz
venv/bin/python tools/restore_db.py <dump> --yes   # after checking the target printed
```

It refuses a truncated dump or one without the `trades` table, prints the
host/database it will overwrite, and reports the trade-row count before and
after. Stop the engine first (`sudo systemctl stop vizhi-edge-engine`) and the
web process, restore, then start both and run `bash deploy/health.sh`. The
restore drill is documented in `docs/recovery/BACKUP_RESTORE.md`.

## Running it

```bash
sudo systemctl status tradingbot vizhi-edge-web
sudo systemctl restart tradingbot vizhi-edge-web     # after changing code or config.yaml
tail -f logs/bot.log                                 # engine log (UTC)
journalctl -u vizhi-edge-web -n 100 --no-pager       # dashboard log
venv/bin/python status.py                            # balances, positions and resting orders per account
venv/bin/python tools/telegram_owner.py              # owner alerts to the admin's Telegram
```

The engine and the dashboard are separate processes; restart both after
changing shared code.

## Rules the code depends on

- **Paper and real money never mix.** A paper runtime gets no credentials; real
  figures and simulated figures are never shown in the same field.
- **Exits run before permission checks.** Stopping a bot must never strand an
  open position without its stop.
- **The trade row is written before the order is sent**, so a fill during a
  restart finds its stop and target on disk.
- **Every live position has an exchange-side stop.** If a stop cannot be placed
  and verified, the position is closed and the account goes to SAFE mode.
  SAFE mode is cleared only by a person (dashboard or Telegram `/resume`).
- **One user's keys, balances and trades never reach another user.**
- **`zone_key` is a string**, never a tuple (it must round-trip through the DB).
- **No secrets in the repo** — not in `config.yaml`, not in docs, not in tests.
