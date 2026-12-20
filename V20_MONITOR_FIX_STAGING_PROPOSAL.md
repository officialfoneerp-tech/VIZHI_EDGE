# V20 monitor heartbeat fix — staging deployment proposal (owner approval required)

**Date:** 2026-12-20 (UTC) · **Status:** verified on branch, **NOT DEPLOYED**
**Fix branch:** `fix/v20-monitor-heartbeat-zero` @ `217609c`
(`/home/ubuntu/edge-v20-monitor-fix`, parent `cbf4dee`)
**Deployed staging checkout:** `/home/ubuntu/edge` @ `cbf4dee` (unchanged)
**Scope:** staging stability monitor only. No strategy, risk limit, `config.yaml`,
paper book, database migration, engine/web restart or real-money action.

## 1. Defect being fixed

On `2026-12-19T16:49:26Z` the stability monitor wrote one alert:

```
2026-12-19T16:49:26.674492+00:00 ALERT critical=['customer_heartbeat'] error=None heartbeat=0.0 gap_s=898.5 missed=0 restarts=[]
```

Root cause: `tools/staging_verify.py` evaluated the customer status-document
freshness as `(d['age_s'] or 1e9) <= 180`. A same-tick write has `age_s == 0.0`,
which is falsy, so it was replaced by `1e9` and treated as missing. The next
sample (`age_s=79.0`) passed; no service restarted and no trade/state was
affected. The same falsy pattern existed in the top-level heartbeat check.

This one-sample false alert is also the sole reason the historical V16.7 window
`20261219T1019Z-24h` reported **FAIL** (`ec1983b` on `ops/release-evidence`);
that FAIL is preserved as history and is not re-labelled.

## 2. Change on the branch

`git diff cbf4dee..217609c` touches only two files (+33/−2):

- `tools/staging_verify.py`: adds

  ```python
  def age_within(age, limit=180):
      """Freshness test that keeps a 0.0-second age (same-tick write) fresh."""
      return age is not None and age <= limit
  ```

  and uses it for both the top-level heartbeat and each customer status
  document. `None` (missing) still fails; `> 180` still fails; `0.0` and the
  exact boundary `180.0` pass.
- `tests/test_v20_monitor_heartbeat_zero.py` (new): 3 regression tests covering
  zero age, boundary/stale/missing, and slight negative clock skew.

## 3. Verification already completed (on the fix branch, not deployed)

```bash
cd /home/ubuntu/edge-v20-monitor-fix
/home/ubuntu/edge/.venv/bin/python -m pytest \
  tests/test_v20_monitor_heartbeat_zero.py \
  tests/test_v16_3_settlement_sync.py \
  tests/test_v16_2_missing_evidence.py -q
# 57 passed, 2 warnings
```

`git diff cbf4dee..217609c --stat`:

```
 tests/test_v20_monitor_heartbeat_zero.py | 26 ++++++++++++++++++++++++++
 tools/staging_verify.py                  |  9 +++++++--
 2 files changed, 33 insertions(+), 2 deletions(-)
```

## 4. Deployment impact and risks

- **Restart required:** the running monitor process (`vizhi-stability-monitor`,
  PID `1861416`) imported `tools/staging_verify.py` at start, so it must be
  restarted to load the fix. Restarting the monitor itself is detected by
  design: the first sample after restart records `monitor_restart`, sets
  `ok=false`, and appends one `monitor_restart` line to `ALERTS.log`
  (`restart_findings()` compares previous PID/run id). No tracked trading
  service is restarted and no `service_restart` entry should appear.
- **V16.7 window interaction:** a monitor restart inside a V16.7 24h report
  window creates one critical sample and can make that window report FAIL.
  Schedule the restart outside an accepted window (or explicitly accept that
  the containing window will report the known `monitor_restart` sample). The
  current timer fires daily around 18:09Z; check the active window before
  acting.
- **No data migration / no financial write:** the change is pure Python
  freshness logic; it writes no database rows and changes no trading state.
- **Risk level:** low, bounded to the monitoring verifier. Rollback is one
  checkout + monitor restart.

## 5. Proposed deployment steps (only after owner approval)

```bash
# 1. Record pre-state (read-only)
git -C /home/ubuntu/edge rev-parse HEAD                 # expect cbf4dee...
systemctl show vizhi-c2-paper -p MainPID,NRestarts,ActiveState
systemctl show vizhi-staging-engine -p MainPID,NRestarts,ActiveState
systemctl show vizhi-staging-web -p MainPID,NRestarts,ActiveState
systemctl show vizhi-vol-fund-paper -p MainPID,NRestarts,ActiveState

# 2. Fetch and check out the verified fix in the staging checkout
git -C /home/ubuntu/edge fetch origin fix/v20-monitor-heartbeat-zero
git -C /home/ubuntu/edge checkout --detach 217609c89213b613a447c8b2ef3288ca46e57294
test "$(git -C /home/ubuntu/edge rev-parse HEAD)" = \
  "217609c89213b613a447c8b2ef3288ca46e57294" || exit 1

# 3. Restart only the stability monitor
sudo -n systemctl restart vizhi-stability-monitor.service
systemctl is-active vizhi-stability-monitor.service

# 4. Verify (read-only)
/home/ubuntu/edge/.venv/bin/python \
  /home/ubuntu/edge/tools/staging_verify.py \
  --staging-db /home/ubuntu/edge-staging/data/staging.db \
  --since "10 minutes ago" --json /tmp/verify_v20_monitor_fix.json
# expect ok: true, heartbeat.ok, customer_heartbeat.ok

# 5. Wait for the next monitor sample (~15 min) and check
cat /home/ubuntu/edge-staging/evidence/v16-7/stability/monitor_heartbeat.json
# expect ok: true, critical: [], restart_detected: true once (expected),
# next sample restart_detected: false
journalctl -u vizhi-stability-monitor -n 5 --no-pager -o cat

# 6. Confirm trading services were not restarted
# PIDs/NRestarts unchanged vs step 1; paper book cycles keep advancing.
```

## 6. Rollback steps

```bash
git -C /home/ubuntu/edge checkout --detach cbf4dee8f5bff83804903d78f7953929930eb3d6
sudo -n systemctl restart vizhi-stability-monitor.service
systemctl is-active vizhi-stability-monitor.service
/home/ubuntu/edge/.venv/bin/python \
  /home/ubuntu/edge/tools/staging_verify.py \
  --staging-db /home/ubuntu/edge-staging/data/staging.db \
  --since "10 minutes ago" --json /tmp/verify_v20_monitor_rollback.json
```

## 7. Decision requested

Approve or decline deployment of `217609c` to the staging checkout and the
single `vizhi-stability-monitor` restart. No deployment, checkout change,
service restart or database write has been performed in V21.
