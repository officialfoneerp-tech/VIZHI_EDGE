# V16.7 Monitoring Baseline Correction — 2026-12-15

**Purpose:** the active 24-hour release-report timer was still using the V16.3
baseline (`937f4b9`, 2026-12-12) after staging was deployed to V16.7
(`cbf4dee8f5bff83804903d78f7953929930eb3d6` on 2026-12-14T16:21Z). Every daily
report after the deployment therefore failed with service-identity mismatch,
host-reboot mismatch and `running commit differs from the baseline deployment`.
The correction establishes a separate V16.7 monitoring window, baseline and
report config. **No historical baseline or historical report was modified.**

## What changed (active configuration only)

| Item | Previous (historical, untouched) | Corrected active V16.7 |
|---|---|---|
| Monitoring evidence | `/home/ubuntu/edge-staging/evidence/v16-3/stability` | `/home/ubuntu/edge-staging/evidence/v16-7/stability` |
| Baseline | `/home/ubuntu/edge-staging/evidence/v16-3/baseline.json` (`937f4b9`) | `/home/ubuntu/edge-staging/evidence/v16-7/baseline.json` (`cbf4dee`) |
| Report config | `deploy/v16_3_report.json` | `deploy/v16_7_report.json` (release `v16.7`) |
| Report service | `vizhi-v16-1-report.service` pointed at `v16_3_report.json` | points at `v16_7_report.json` |
| Report timer | daily 14:05 UTC (anchored to V16.3 window) | daily 18:05 UTC (anchored to V16.7 window; next valid run 2026-12-16 ~18:09 UTC) |
| Monitor drop-in | `v16-3-window.conf` | new additive `v16-7-window.conf` (V16.2/V16.3 files preserved) |
| Self-check drop-in | `v16-3-window.conf` | new additive `v16-7-window.conf` |

The V16.7 baseline was captured read-only at 2026-12-15T17:57:30Z, after the
new monitor wrote its first sample at `2026-12-15T17:57:25.319926Z`:

- `release_id=v16.7`, `deployed_commit=cbf4dee8f5bff83804903d78f7953929930eb3d6`,
  `checkout=/home/ubuntu/edge`, `accepted=true`;
- services: `vizhi-staging-engine` PID 2915787 invocation
  `a4f4b743…`, `vizhi-staging-web` PID 2915792 `bb4de112…`,
  `vizhi-c2-paper` PID 2649958 `71152c89…`, all active;
- collector running PIDs `[1172088, 1172103]`;
- staging DB integrity ok, 0 FK violations; counts match current state;
- host boot id `a416e46c-3473-4dfc-a8ef-85269045750f`.

The baseline captures current state for a **forward** V16.7 window; it does not
pretend to reconstruct the 2026-12-14 deployment instant (the original V16.7
deployment did not capture a reporting baseline). This limitation is recorded
in the evidence JSON.

## Verification

- `release_baseline.validate(baseline)` → errors `[]`.
- `release_report.validate_config(v16_7_report.json)` → errors `[]`.
- `release_report.resolve_window` at start+24h+10m → window
  `20261215T1757Z-24h` (17:57:25Z → next day 17:57:25Z).
- `vizhi-stability-monitor` restarted once on the new outdir; first sample
  `ok=true`, services active, heartbeat healthy; self-check service passes
  (`{"monitor":"ok","age_s":...,"samples":1,"last_ok":true}`).
- `vizhi-staging-engine`, `vizhi-staging-web`, `vizhi-c2-paper` and
  `vizhi-collector` were **not** restarted; positions, strategies and risk
  limits unchanged.
- Historical preservation witness (30 files under V16.2/V16.3 evidence and
  report trees): **0 changed, 0 missing**. The error-recorded V16.3 baseline
  hash `01461cec…` and latest V16.3 REPORT hash `96115dbe…` are identical
  before and after. Note: the report worktree already had pre-existing
  uncommitted `summary.json` `git` metadata writes from earlier timer runs;
  those files were left untouched and were not staged or committed.
- Config committed to `ops/release-evidence` as
  `a59599ff69e36149406da9c8613e6464e06c523a` and pushed; raw evidence:
  `research/external_tech/evidence/v16_7_monitoring_baseline_correction.json`.

No deployment, strategy change, risk-limit change, order or service restart of
the trading stack occurred.

## Addendum after independent execution audit (2026-12-16)

Execution audit round 1 (ACCEPT) noted as MEDIUM C-2 that the correction
evidence JSON recorded witness counts and two anchor hashes but not per-file
hashes. Addendum evidence
`research/external_tech/evidence/v16_7_historical_witness_sha256.json` lists
the SHA-256 of all 30 historical V16.2/V16.3 files before and now: **30/30
unchanged, 0 changed, 0 missing**. The original evidence JSON was left as
audited; no historical file was modified.

