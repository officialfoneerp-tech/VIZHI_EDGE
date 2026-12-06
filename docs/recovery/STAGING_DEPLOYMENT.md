# VIZHI EDGE staging deployment (current VPS)

## Access

- URL: https://staging-edge.140-245-240-222.sslip.io/login
- Admin email: `staging@vizhi.me`
- Password: stored only in `/home/ubuntu/edge-staging/ADMIN_LOGIN.txt` (mode 600).
  View it with `sudo cat /home/ubuntu/edge-staging/ADMIN_LOGIN.txt`.
- Public sign-ups are closed; the account is a staging admin, paper mode ON.

## Isolation

- Staging database: `/home/ubuntu/edge-staging/data/staging.db` (SQLite, 600).
- Staging environment: `/home/ubuntu/edge-staging/staging.env` (600).
- Session key: `/home/ubuntu/edge-staging/data/session.key`.
- Paper state/logs: `/home/ubuntu/edge-staging/paper/`.
- `vizhi-staging-engine.service` runs the production multi-user engine
  (`main.py`) with staged `dry_run: true` and `use_testnet: true`. It creates
  one runtime per customer from their own `user_settings` (strategy, paper
  mode, risk %, max-open, daily-loss, start/stop) and the SAME staging
  database as the dashboard.
- The old research runner `vizhi-staging-paper.service` is disabled.
- Each account publishes its own `entry_risk:<uid>`, `last_scan:<uid>` and
  heartbeat; signals and trades are stored per `user_id`.
- No production credentials, no production `.env`, no Gate.io execution, no
  Telegram/SMTP configured.

## Services

| Unit | Purpose |
|---|---|
| `vizhi-staging-web.service` | gunicorn on 127.0.0.1:8500 |
| `vizhi-staging-paper.service` | paper-forward, 8 pairs, no orders |
| `vizhi-demo-funding.timer` | one-shot Demo funding probe at 15:55 UTC, 2026-12-06 |

All are enabled at boot. Caddy serves HTTPS with a real Let's Encrypt
certificate for the sslip.io hostname and proxies to 8500.

## Checks performed

- `/health`: 200 `status=ok`
- Admin login: 302 → dashboard; `/api/status` shows `paper_mode=true`
- `/mybot` runtime: `PAPER RUNNING — WAITING FOR A VALID SIGNAL`, 0 blockers,
  `entry_risk` fresh; qualification badges show real lifecycle states
- Pages: `/`, `/mybot`, `/billing`, `/reports`, `/admin`, `/settings`, `/lab`
  → 200 under a real 390×844 mobile Playwright browser
- 0 console errors, 0 page errors, 0 failed API calls
- Mobile screenshots: `docs/recovery/screenshots/staging-mobile/`
- HSTS, CSP, X-Frame-Options, nosniff present
- `.env` and database paths return 404 through the public host
- SQLite backup/restore: users/trades counts matched
- Other Caddy sites remain active; no production VPS accessed

## Backup

Backups are under `/home/ubuntu/edge-staging/backups/` (mode 600). Restore is a
SQLite file copy while the web service is stopped, or a `.backup()` snapshot
into a new file. Never point staging at the production database.
