# V22 P0-4 — Monitor False-Alert Fix Deployment Record

Date: 2026-12-21 (UTC). Authority: owner decision D-V22-02 and
`V20_MONITOR_FIX_STAGING_PROPOSAL.md`. Scope: monitoring only; no strategy,
risk, config, paper state or trading service was changed.

## Deployment facts

- Checkout `/home/ubuntu/edge` HEAD moved to
  `217609c89213b613a447c8b2ef3288ca46e57294` (detached).
- Only `vizhi-stability-monitor` was restarted: PID 1861416 → 1944684,
  `NRestarts=0`, `ActiveState=active`, `ActiveEnterTimestamp=Mon 2026-12-21
  06:10:53 UTC`.
- All trading/collector service PIDs are unchanged from 2026-12-17:
  `vizhi-staging-engine` 1861414, `vizhi-staging-web` 1861331,
  `vizhi-c2-paper` 1861292, `vizhi-c2-ft-paper` 1861268,
  `vizhi-c2-short-paper` 1861277, `vizhi-vol-fund-paper` 1861273,
  `vizhi-collector` 1861415. `vizhi-v16-1-report.timer` remains active.

## Pre-deploy state

- Evidence copied read-only: `p0_4_pre_deploy_heartbeat.json` (last heartbeat
  2026-12-21T06:04:27.260167+00:00, `ok:true`, `samples:530`, `pid:1861416`,
  `restart_detected:false`) and pre-deploy monitor log snapshot in `/tmp`
  (530 samples, last sample `06:04:27Z` ok true, no critical).
- The V16.7 `20261219T1019Z-24h` FAIL (triggered by `age_s=0.0` being treated
  as missing in `staging_verify.py`) remains historical and is not relabelled.

## Post-deploy verification

- `tools/staging_verify.py --since "2026-12-21T06:00:00Z"` at
  `06:11:07Z`: `ok:true`, `critical:[]`, heartbeat `age_s` 1.3 ok true,
  customer heartbeat ok, errors 0. Full JSON saved as
  `p0_4_post_deploy_verify.json`.

## Expected restart sample and recovery

- `06:10:58.513490Z` sample (immediately after deploy): `ok:false`,
  `samples:531`, `critical:["monitor_restart"]`, `gap_s:386.4`,
  `missed_samples:0`, `pid:1944684`, `restart_detected:true`,
  `service_restarts:[]`. This is the expected one-sample restart alert from
  restarting the monitor inside its own interval; no trading service restart
  was reported.
- Next scheduled sample `06:25:54.805988Z`: `ok:true`, `samples:532`,
  `interval_s:900`, `critical:[]`, `gap_s:895.1`, `missed_samples:0`,
  `pid:1944684`, same `run_id`, `restart_detected:false`,
  `service_restarts:[]`. **Recovery confirmed.**
- Compact extraction of pre/restart/recovery samples and deployment facts:
  `p0_4_monitor_fix_deployment.json`.

## Known consequence

The restart at 06:10:53Z occurred inside the current V16.7 24h report window.
The next `vizhi-v16-1-report.timer` fire (2026-12-21 18:09:54 UTC) may
therefore contain one expected `monitor_restart` sample. This is documented,
not hidden; historical FAILs stay unchanged.

## Rollback path

Per `V20_MONITOR_FIX_STAGING_PROPOSAL.md`: restore `/home/ubuntu/edge` to the
prior commit and restart only `vizhi-stability-monitor`; no data migration or
state change is involved.

**Verdict: PASS** — fix deployed and verified; expected restart sample
followed by clean recovery (`ok:true`, `restart_detected:false`); trading
services untouched.
