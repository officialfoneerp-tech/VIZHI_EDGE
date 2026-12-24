# Autonomous Paper Observation Mode — 30 Days

**Mode:** `autonomous_paper_observation` (paper only; never live)
**Observation window (UTC):** `2026-12-24T03:54:35.913231+00:00` to
`2027-01-23T03:54:35.913231+00:00` (30 days)
**Service:** `vizhi-autonomous-research.service` (runner status
`paper_observation`, monitoring-only; no new research experiments)

## Monitored paper books

Research paper books (read/write by their own existing services; this observer
is strictly read-only):
- `c2_original` — C2 trend_pullback frozen, `/home/ubuntu/c2-paper`
- `c2_ft` — C2 + funding-tailwind filter, `/home/ubuntu/c2-ft-paper`
- `c2_short` — C2 + short-only funding-tailwind filter, `/home/ubuntu/c2-short-paper`
- `vol_funding` — VOL expansion 4H + funding-tailwind, `/home/ubuntu/vol-fund-paper`

Staging books in `/home/ubuntu/edge-staging/data/staging.db` are included as
read-only testnet/smoke-test observations only and are **not strategy evidence**.

## Existing services kept running and recoverable

`vizhi-staging-engine`, `vizhi-staging-web`, `vizhi-c2-paper`,
`vizhi-c2-ft-paper`, `vizhi-c2-short-paper`, `vizhi-vol-fund-paper`,
`vizhi-stability-monitor`, `vizhi-collector`, `vizhi-v16-1-report.timer`.

The observer checks all nine every 300 seconds. A unit that is not `active` is
restarted via non-interactive `sudo -n systemctl restart <unit>` (allowlist
only), verified active, and recorded. A live unit whose book `health.json` is
stale beyond 30 minutes is also restarted. Critical failures are recorded and
sent to the owner Telegram channel using the existing owner notifier
credentials (never logged or written to evidence). Repeated unresolved failures
are re-alerted at most every 30 minutes.

## Reports and commits

- **Daily verified report** (`daily/paper_daily_YYYY-MM-DD.json/.md`): first
  observation cycle establishes the baseline; one report per UTC day thereafter.
  Reports are written only after independent verification passes:
  - book state/health readable and fresh;
  - C2/VOL funding unresolved = 0; every closed trade funding complete;
  - every closed trade `net = gross - fees + funding`;
  - cash ledger reconciles to closed net + open-position funding;
  - health equity/counts/maxDD match state;
  - staging SQLite readable with complete funding coverage;
  - checks and source SHA-256 digests are stored in the report JSON.
  Unverified reports are never written into the committed evidence directory;
  a critical failure alert is raised instead and retried next cycle.
- **Weekly performance audit** (`weekly/week_NN_YYYY-MM-DD.json/.md`): generated
  at observation days 7, 14, 21 and 28 with per-book period performance, net
  P&L, funding, fees, closed-trade win/PF/drawdown, trade detail, service
  states, recovery events, alerts and verification checks.
- **Final 30-day audit** (`weekly/final_30d_YYYY-MM-DD.json/.md`): generated at
  window end before leaving observation mode; includes the full observation
  window and completion status.
- Each report generation schedules a commit/push from the runner (throttled to
  6 hours otherwise) on branch `research/v23-autonomous` including
  `PROGRESS_REPORT.md`, `progress.json`, `ALERTS.md` and the observation files.

## Safety / constraints

- No strategy rules, parameters, `config.yaml`, risk limits, paper state or
  live settings are modified. Strategy/paper services are only restarted if
  failed.
- No new strategies, no parameter tuning, no promotion, no live trading, no
  real-money orders.
- FreePI native CLI is not invoked in observation mode; no paid API or credit
  consumption. Reports are deterministic reads of local state/SQLite.
- At window end the final verified audit is written, a completion notice is
  sent, and the runner returns to ordinary monitoring without stopping the
  existing paper services.

## Files

- `daily/` — verified daily JSON/Markdown snapshots.
- `weekly/` — comprehensive weekly audits and the final 30-day audit.
- Runner/state: `/home/ubuntu/vizhi-autonomous/state.json` (`paper_observation`)
  and `/home/ubuntu/edge-v22/tools/vizhi_autonomous_runner.py`.
- Report generator/verifier: `/home/ubuntu/edge-v22/tools/paper_observation_report.py`.
- Tests: `/home/ubuntu/edge-v22/tests/test_paper_observation.py`.
