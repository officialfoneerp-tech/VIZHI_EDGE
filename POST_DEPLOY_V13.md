# Stability release v13 — staging deployment record

Deployed commit: `1d073705e89c7b401133c4ee1056832411530163`
Release branch: `release/24h-stability`
Deployed at: 2026-12-08 08:30:45 UTC (engine and dashboard); C2 not touched by
this deployment.
Backup: `/home/ubuntu/edge-staging/backups/20261208T083034Z` (verified
integrity, WAL-free, SHA-256, state archive, row-count snapshot).
Evidence: `deployment_v13.json`, `post_deploy_v13.json`,
`start_stop_fresh_v13.json`, `sd_activation_v13.json`,
`stability_v13/`, `reports7d/`.

## Acceptance

| Criterion | Result |
|---|---|
| Preflight (quiesce, WAL, migration, restore, metadata coverage, runbook) | PASS (`ok:true`) |
| Rehearsal on disposable copies | PASS |
| Deployed runtime acceptance | PASS (`ok:true`, no critical) |
| WIF position preserved | PASS — id 3, SHORT 0.1243, qty 283.5487, entry 2026-12-07 16:01:24 unchanged; still OPEN |
| Counts preserved | PASS — users 5→5, trades 3→3, settings 5→5, funding 0→0 |
| Position recovery | PASS — `position_recovery.open=1`, runtime started after restart, status `open_trades=1` |
| Paper-only | PASS — 5/5 accounts paper, 0 stored keys, 0 live trades |
| Funding coverage by venue metadata | PASS — AVAX (8h), WIF (4h), 币安人生 (4h) resolved from public funding history; metadata from ccxt markets, not spelling |
| CL/USDT repeated errors | PASS — two one-time learning lines at 08:31:47/49 (one per gold/oil account), **0 since 08:32** |
| Genuine API failures not suppressed | PASS — `raise_errors` regression proves the exception still surfaces to the caller and guard; only the unsupported-symbol classification skips retries |
| Authenticated Start/Stop | PASS — Stop froze engine heartbeat, Start produced a fresh heartbeat and 500 evaluations; operator account with yearly subscription, no fallback |
| S&D account | PREPARED, NOT ACTIVATED — user 5 paper, disabled, no legal acceptance; activation checker refuses until terms + plan exist |
| Fresh 24h monitor | STARTED 08:31:27 UTC (`stability_v13/`); samples 1–2 flag pre-deploy/one-time startup CL lines, **sample 3 (09:01:30) PASS with zero errors**, clean windows continue |
| 7-day performance | STARTED 08:31 UTC (`reports7d/`, every 6 h for 7 days) |

## Notes

- C2's `ExecMainStartTimestamp` is 06:30:02 UTC, before this deployment; this
  deployment did not stop, restart or modify C2. Its open positions, equity and
  state are intact.
- The first monitor sample is red because its initial 15-minute window still
  contains pre-deployment CL errors. That is evidence working as intended, not
  an engine failure.
- Historical missing funding settlements (if any) are reported separately from
  integrity violations; deployment acceptance requires integrity + resolved
  coverage, not fabricated settlement rows.

## Rollback

Automatic rollback target captured at deployment: `318ea4d2…` (running commit).
If any critical runtime check fails, `tools/staging_deploy.py` stops both
staging services, checks out the captured commit, restarts and verifies.
