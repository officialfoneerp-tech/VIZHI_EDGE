# UI TEST REPORT — rendered pages, desktop and mobile

Tool: `tools/ui_audit.py`. It starts the **real Flask app** on a throwaway
SQLite database (admin + two subscribers + seeded open/resting/closed paper
trades and signals), signs in through the **real login form**, and captures
each page with Playwright/Chromium at 1440×900 and 390×844.

Run:
```
PYTHONPATH=.venv/lib/python3.12/site-packages .venv/bin/python tools/ui_audit.py
```
Output: `docs/recovery/screenshots/` (PNG per page/viewport) and `ui_audit.json`.

## 1. What was rendered
13 routes × 2 viewports = **26 screenshots** (the first audit also probed a
non-existent `/admin/users`; that 404 was a mistake in the audit script, not
an app defect — the route is `/admin` → Users & Billing).

- `/` dashboard (equity, today P&L, open book, resting orders, chart, signals)
- `/mybot` Bot & Safety (status, strategy, risk, kill switch, market pulse)
- `/settings`, `/billing`, `/reports`, `/welcome`
- `/terms`, `/privacy`, `/risk` (legal pages)
- `/admin`, `/admin/accounts`, `/monitor`, `/lab` (admin only)

## 2. Automated results
- **Horizontal overflow: 0 pages** — `document.scrollWidth ≤ window.innerWidth`
  at both widths.
- **Placeholder leakage: 0** — no `NEW_VPS_IP`, `CHANGE_ME`, `None`,
  `undefined` or `NaN` in rendered text.
- **Auth redirects: 0 unexpected** — every protected page rendered as the
  signed-in account; legal pages are public as designed.
- **Console errors: 2**, both on `/mybot`:
  `GET /api/ohlc/BTC%2FUSDT?tf=15m → 503 SERVICE UNAVAILABLE`.
  Expected in this isolated workspace: the seeded account has no exchange
  connection, so the public quote fetch cannot answer. The page renders its
  “Live price unavailable” state rather than breaking. The production path
  with a connected key is covered by the adapter tests, not by this run.
- Dashboard DOM contains the real figures seeded in the database:
  equity $283.50, +13.40 %, 2/3 open, 60 % win rate, $33.50 today, risk 2.0 %,
  max open 3, daily limit 10 %, and the stale-engine banner driven by the
  seeded stale heartbeat. This is the financial-consistency check: the page
  reads the same numbers the test DB holds, not hard-coded values.

## 3. Manual visual inspection — limitation
`look_at_image` returned **HTTP 403** for every screenshot, so no independent
vision pass was possible in this session. The verdict is therefore based on
DOM geometry, rendered text, titles and console/HTTP results — **not** a pair
of human eyes on the pixels. This is stated rather than hidden.

## 4. Findings
| ID | Finding | Severity | Status |
|---|---|---|---|
| U1 | Quote feed 503 on `/mybot` when no exchange is connected | Low (isolated dev environment; page degrades cleanly) | expected; visible state is honest |
| U2 | No pixel-level visual inspection possible (vision API 403) | Evidence gap | **PARTIAL** |
| U3 | First audit probed `/admin/users`, which does not exist | Audit-script error only | removed from the audit |

## 5. Verdict
UI **functional** rendering: **PASS** (no overflow, no placeholder leakage,
real numbers, all routes reachable). UI **visual** review: **PARTIAL** because
the screenshots could not be inspected by a vision model. A human should open
`docs/recovery/screenshots/desktop-mybot.png` and
`docs/recovery/screenshots/mobile-dashboard.png` once before release.
