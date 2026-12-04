---
name: vizhi-paper-forward
description: Start, continue or audit a VIZHI EDGE persistent paper forward run, including heartbeat freshness, cycle counts, guard holds and honest reporting. Use for forward testing and paper-only strategy evidence.
---

# VIZHI paper forward

Read `docs/recovery/FORWARD_TEST_REPORT.md` and `core/runtime_status.py`.
Paper only: no API keys, no real orders, no live promotion.

## Run
```bash
STAGING_DATABASE_URL=... PYTHONPATH=.:tests .venv/bin/python tools/paper_forward.py \
  --minutes 240 --interval 60 --json /tmp/ve/forward.json
```
Use a real isolated DB. Keep the process reusable across sessions; resume from
its JSON/log rather than starting a duplicate process.

## Verify every report
- Cycle count, wall-clock duration, entries, equity, heartbeat age and
  `can_enter` reason.
- Missing/stale/future heartbeat must be `HEARTBEAT_MISSING`/`STALE`, not
  `RUNNING`; entries must be blocked.
- Missing/stale `entry_risk:*` must be `BLOCKED_RISK`; never assume zero risk.
- Existing positions are still managed while paused/suspended; only new entries
  are blocked.
- Zero trades is an honest result, not proof of profitability. State it.

Append the run to `FORWARD_TEST_REPORT.md` and `WORK_PROGRESS.md` with exact
cycles, duration, entries and blocker codes. A paper run is not a live record.
