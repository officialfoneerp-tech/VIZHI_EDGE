<#
  VIZHI EDGE - controlled deploy: PRODUCTION HARDENING release
  (Phase A deploy window - see scratch/hardening/WATCHER-DEPLOY-ARCHITECTURE.md)

  Ships ONLY the 4 files in $Allowlist, ONLY from the reviewed release tree
  scratch/hardening/rebased/ (current production + the hardening fixes), and
  ONLY if every file matches scratch/hardening/APPROVED-HARDENING.sha256.

  Never shipped by this script: V2 UI files (anything under dashboard/),
  tests, the manual index migration (database/migrate_signal_candle_index.py),
  config.yaml, .env, keys, databases.

  Refuses to overwrite a server file that is not the version this release was
  built on (scratch/hardening/PRODUCTION-BASE.sha256) - so a change made on
  the server after the audit can never be silently replaced.

  -Execute first reads the server hashes (read-only). If all files already
  match the approved manifest it reports ALREADY_DEPLOYED and exits 0 without
  asking for confirmation or changing anything; if they are a mix of base,
  approved or unknown versions it aborts before changing anything.

  Deploy window (Phase A): tradingbot-watcher.service restarts the engine on
  ANY file event in core/, database/, main.py, dashboard/. So -Execute:
    - validates (compiles) the staged code on the server before anything live changes
    - stops the watcher and proves it is stopped before touching live files
    - applies by atomic rename, all-or-nothing: if any rename fails, the files
      already renamed are renamed back, so the live tree is always either the
      complete old version or the complete new version
    - restarts tradingbot EXACTLY ONCE, only while the engine sleeps between cycles
    - waits for a completed healthy cycle, re-checks state, hashes, positions, orders
    - starts the watcher again only after all of that passed, and proves that
      starting it does not restart the engine
  Recovery: once the watcher may have been stopped, a try/finally block starts
  it again on EVERY exit path (failure, error, Ctrl+C) and never restarts
  tradingbot. A server-side one-shot timer (systemd-run, 20 min) starts the
  watcher even if this machine loses the connection mid-deploy; it is
  cancelled as soon as the watcher is confirmed running again.

  Default is a DRY RUN: local checks, the plan, the exact remote step scripts,
  and a hash manifest, with no network access at all.

      .\deploy-hardening.ps1            # dry run
      .\deploy-hardening.ps1 -Execute   # the deploy window described above

  Every run writes deploy-logs\<utc-timestamp>-hardening-<mode>.txt.
#>
param(
    [string]$HostAlias  = "ubuntu@43.134.185.193",
    [string]$RemoteRoot = "/home/ubuntu/trading-bot",
    [switch]$Execute
)

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

# Fixed on purpose - the source can only change by editing this file.
$SourceRoot       = "scratch/hardening/rebased"
$ApprovedManifest = "scratch/hardening/APPROVED-HARDENING.sha256"
$BaseManifest     = "scratch/hardening/PRODUCTION-BASE.sha256"

# The watcher as audited read-only on 2026-09-30. If either file changed, the
# assumptions of the deploy window no longer hold and nothing is deployed.
$WatcherUnitSha   = "c68d90a02386e24c485fc88c96ddcbeb368ac9de6d8068a0f3e4371e4f5e636a"   # /etc/systemd/system/tradingbot-watcher.service
$WatcherScriptSha = "580140187547163957d2172774d7866648834c5cb0fdeac25380e0aa2371e587"   # /home/ubuntu/trading-bot/watcher.sh

# ---------------------------------------------------------------------------
# The ONLY files this script will ever copy (paths inside $SourceRoot).
# ---------------------------------------------------------------------------
$Allowlist = @(
    "core/user_runtime.py",      # P1: orphan detection reads regular FUTURES orders
    "database/db_handler.py",    # P2: exit_reason clipped to its column
    "core/exchange_handler.py",  # P2: set_position_mode out of the constructor
    "main.py"                    # P2: explicit engine-side ensure_one_way_position_mode()
)

# Refused even if someone adds them to the list.
$Forbidden = @(
    '(^|/)config[^/]*\.ya?ml$',                  # config.yaml, config.example.yaml, ...
    '(^|/)\.env|\.env$',                         # .env, .env.*, prod.env
    '\.(key|pem|p12|pfx)$',
    '(^|/)\.?session_key$',
    'encryption\.key$',
    '\.(db|sqlite|sqlite3|db-wal|db-shm)$',
    '(^|/)(tests|node_modules|\.venv|venv|backups|logs|scratch)/',
    '(^|/)dashboard/',                           # V2 UI: not part of this release
    '(^|/)database/models\.py$',
    '(^|/)database/migrate_',                    # the index migration is a MANUAL command
    '\*',
    '\.\.'
)

# Columns production must already have: the shipped db_handler.py reads them
# (already live since the V2 release - checked, never created, here).
$RequiredSignalColumns = @('source_candle_time', 'shadow_quality_score',
                           'shadow_quality_status', 'shadow_reject_reason')

$Mode  = if ($Execute) { 'EXECUTE' } else { 'DRY-RUN' }
$Stamp = (Get-Date).ToUniversalTime().ToString('yyyyMMdd-HHmmss')
New-Item -ItemType Directory -Force -Path "deploy-logs" | Out-Null
$LogPath = Join-Path (Join-Path $PSScriptRoot "deploy-logs") "$Stamp-hardening-$($Mode.ToLower()).txt"
$LogEncoding = New-Object System.Text.UTF8Encoding($false)

function Log([string]$Line) {
    Write-Host $Line
    for ($i = 0; $i -lt 30; $i++) {
        try { [IO.File]::AppendAllText($LogPath, $Line + [Environment]::NewLine, $LogEncoding); return }
        catch [System.IO.IOException] { Start-Sleep -Milliseconds 100 }
    }
    throw "could not write deploy log $LogPath"
}
function Fail([string]$Why) { Log "ABORTED: $Why"; exit 1 }
function Invoke-Remote([string]$Command) {
    ssh $HostAlias $Command
    if ($LASTEXITCODE -ne 0) { Fail "remote command failed ($LASTEXITCODE): $Command" }
}
function Sha256([string]$Path) { (Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash.ToLower() }
function Read-Manifest([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { Fail "manifest not found: $Path" }
    $m = @{}
    foreach ($line in Get-Content -LiteralPath $Path) {
        if ($line -match '^([0-9a-f]{64})\s+\*?(\S+)$') { $m[$Matches[2]] = $Matches[1] }
    }
    return $m
}

Log "VIZHI EDGE deploy - HARDENING - $Mode"
Log "utc:      $Stamp"
Log "operator: $env:USERNAME@$env:COMPUTERNAME"
Log "target:   ${HostAlias}:${RemoteRoot}"
Log "git HEAD: $(git rev-parse HEAD)"
Log "source:   $SourceRoot"
Log "base:     $BaseManifest"
Log ""

# ---------------------------------------------------------------------------
# 1. Source verification - no network
# ---------------------------------------------------------------------------
$RepoRoot = (Resolve-Path -LiteralPath $PSScriptRoot).Path.TrimEnd('\')
if (-not (Test-Path -LiteralPath $SourceRoot -PathType Container)) { Fail "release tree not found: $SourceRoot" }
$SourceFull = (Resolve-Path -LiteralPath $SourceRoot).Path.TrimEnd('\')
$Expected   = [IO.Path]::GetFullPath((Join-Path $RepoRoot 'scratch\hardening\rebased')).TrimEnd('\')
if ($SourceFull -ieq $RepoRoot) { Fail "source resolves to the working tree ($RepoRoot)" }
if ($SourceFull -ine $Expected) { Fail "source is not scratch/hardening/rebased ($SourceFull)" }
Log "Source check: release tree = $SourceFull"
Log "              working tree = $RepoRoot (never read for shipping)"

$Approved = Read-Manifest $ApprovedManifest
$Base     = Read-Manifest $BaseManifest
foreach ($name in @(@{ M = $Approved; N = 'approved' }, @{ M = $Base; N = 'production-base' })) {
    $missing = @($Allowlist | Where-Object { -not $name.M.ContainsKey($_) })
    $extra   = @($name.M.Keys | Where-Object { $Allowlist -notcontains $_ })
    if ($missing.Count -or $extra.Count) {
        Fail "allowlist and $($name.N) manifest disagree (missing: $($missing -join ', '); extra: $($extra -join ', '))"
    }
}

$Plan = @()
foreach ($f in $Allowlist) {
    foreach ($pattern in $Forbidden) {
        if ($f -match $pattern) { Fail "'$f' matches forbidden pattern '$pattern'" }
    }
    $full = [IO.Path]::GetFullPath((Join-Path $SourceFull ($f -replace '/', '\')))
    if (-not $full.StartsWith($SourceFull + '\', [StringComparison]::OrdinalIgnoreCase)) { Fail "'$f' resolves outside the release tree" }
    if (-not (Test-Path -LiteralPath $full -PathType Leaf)) { Fail "missing in release tree: $f" }
    $hash = Sha256 $full
    if ($hash -ne $Approved[$f]) { Fail "'$f' does not match the approved hardening hash (edited after review?)" }
    if ($hash -eq $Base[$f])    { Fail "'$f' is identical to the production base - nothing to ship?" }
    $Plan += [pscustomobject]@{ File = $f; Local = "$SourceRoot/$f"; Hash = $hash; BaseHash = $Base[$f] }
}

# Fingerprints: the fixes are present AND production's safety code / the
# live V2 engine pieces are still there (this is production + hardening,
# not local HEAD).
$Fingerprints = @(
    @{ File = 'core/user_runtime.py';     Must = 'def _fetch_open_regular_orders';               Why = 'P1 futures regular-order read' },
    @{ File = 'core/user_runtime.py';     Must = 'fapiPrivateGetOpenOrders';                     Why = 'P1 uses the futures endpoint' },
    @{ File = 'core/user_runtime.py';     Must = 'def reconcile_cycle';                          Why = 'production per-cycle reconcile kept' },
    @{ File = 'core/user_runtime.py';     Must = 'self.exchange.ensure_one_way_position_mode()'; Why = 'engine runtimes still set one-way mode' },
    @{ File = 'main.py';                  Must = 'rt.reconcile_cycle(db, notifier=notifier)';    Why = 'production per-cycle SAFE check kept' },
    @{ File = 'main.py';                  Must = 'publish_pair_snapshot(db, pair_manager, active_pairs)'; Why = 'live V2 snapshot publish kept' },
    @{ File = 'main.py';                  Must = 'exchange.ensure_one_way_position_mode()';      Why = 'engine platform client still sets one-way mode' },
    @{ File = 'core/exchange_handler.py'; Must = 'def ensure_one_way_position_mode';             Why = 'P2 explicit position-mode method' },
    @{ File = 'core/exchange_handler.py'; Must = 'def get_actual_wallet_balance';                Why = 'production balance methods kept' },
    @{ File = 'database/db_handler.py';   Must = 'def _fit_exit_reason';                         Why = 'P2 exit_reason clipping' },
    @{ File = 'database/db_handler.py';   Must = 'def set_meta_many';                            Why = 'live V2 snapshot helpers kept' },
    @{ File = 'database/db_handler.py';   Must = 'def has_signal_for_candle';                    Why = 'production signal dedup kept' }
)
foreach ($fp in $Fingerprints) {
    $path = Join-Path $SourceFull ($fp.File -replace '/', '\')
    if (-not (Select-String -LiteralPath $path -SimpleMatch -Quiet -Pattern $fp.Must)) { Fail "$($fp.File) lacks '$($fp.Must)' ($($fp.Why))" }
    Log "Fingerprint ok: $($fp.File) - $($fp.Why)"
}

Log ""
Log ("Files to ship ({0}), verified against {1}:" -f $Plan.Count, $ApprovedManifest)
Log ("  {0,-28} {1,-64}  {2}" -f 'path', 'release sha256', 'replaces server sha256 (required)')
foreach ($p in $Plan) { Log ("  {0,-28} {1}  {2}" -f $p.File, $p.Hash, $p.BaseHash) }

$dirs = $Allowlist | Where-Object { $_ -match '/' } | ForEach-Object { $_ -replace '/[^/]+$', '' } | Sort-Object -Unique
Log ""
Log "Staging directories: $($dirs -join ', ') (live directories are only created inside the deploy window)"
Log "Not shipped: tests/test_hardening.py (verification only); database/migrate_signal_candle_index.py (manual command)."

# ---------------------------------------------------------------------------
# Phase A remote steps. Each is a bash script sent base64-encoded (exact
# bytes, LF endings), run from /tmp, and ends with RESULT=OK or
# RESULT=FAIL:<reason>. key=value lines are evidence for the log.
# ---------------------------------------------------------------------------
$remoteList = ($Allowlist | ForEach-Object { "'$_'" }) -join ' '
$Backup  = "/home/ubuntu/deploy-backups/hardening-$Stamp.tgz"
$Staging = "$RemoteRoot/.deploy-staging-hardening-$Stamp"
$ApprovedLines = ($Allowlist | ForEach-Object { "$($Approved[$_])  $_" }) -join "`n"
$Deadman = "vz-watcher-deadman-$Stamp"   # transient systemd-run timer, see pause-watcher
$script:PID0 = ''
$script:T0   = ''

function Get-RemotePrelude {
    return (@(
        'set -u'
        "ROOT='$RemoteRoot'"
        "STAGING='$Staging'"
        "FILES='$($Allowlist -join ' ')'"
        "APPROVED='$ApprovedLines'"
        "WATCHER_UNIT_SHA='$WatcherUnitSha'"
        "WATCHER_SCRIPT_SHA='$WatcherScriptSha'"
        "PID0='$($script:PID0)'"
        "T0='$($script:T0)'"
        "DEADMAN='$Deadman'"
        'fail() { echo "RESULT=FAIL:$*"; exit 1; }'
        'engine_pid() { systemctl show tradingbot -p MainPID --value; }'
        'starts_since_t0() { journalctl -u tradingbot --since "@$T0" --no-pager -o cat 2>/dev/null | grep -c "Started Crypto Trading Bot"; }'
    ) -join "`n")
}

$Steps = [ordered]@{}

$Steps['watcher-preflight'] = @'
# STEP watcher-preflight (read-only)
echo "server_epoch=$(date +%s)"
w=$(systemctl is-active tradingbot-watcher); echo "watcher_state=$w"
[ "$w" = active ] || fail "tradingbot-watcher is '$w' (expected active) - unknown state, not deploying"
[ -z "$(systemctl show tradingbot-watcher -p DropInPaths --value)" ] || fail "tradingbot-watcher has drop-in overrides - not the audited unit"
u=$(sha256sum /etc/systemd/system/tradingbot-watcher.service | cut -d' ' -f1); echo "watcher_unit_sha=$u"
s=$(sha256sum "$ROOT/watcher.sh" | cut -d' ' -f1); echo "watcher_script_sha=$s"
[ "$u" = "$WATCHER_UNIT_SHA" ] || fail "tradingbot-watcher.service changed since the 2026-09-30 audit"
[ "$s" = "$WATCHER_SCRIPT_SHA" ] || fail "watcher.sh changed since the 2026-09-30 audit"
sudo -n true 2>/dev/null || fail "passwordless sudo is not available"
e=$(systemctl is-active tradingbot); p=$(engine_pid)
echo "engine_state=$e"; echo "engine_pid=$p"; echo "engine_nrestarts=$(systemctl show tradingbot -p NRestarts --value)"
[ "$e" = active ] && [ "$p" != 0 ] || fail "tradingbot is not active"
echo "web_state=$(systemctl is-active signaldeck-web)"; echo "web_pid=$(systemctl show signaldeck-web -p MainPID --value)"
echo "shadow_pid=$(systemctl show shadow-batch -p MainPID --value)"
d=$(stat -c %d "$ROOT")
for x in core database; do [ "$(stat -c %d "$ROOT/$x")" = "$d" ] || fail "$x is on another filesystem - rename would not be atomic"; done
echo RESULT=OK
'@

$Steps['validate'] = @'
# STEP validate (writes only inside the staging directory; nothing live)
V="$STAGING/_validate"
rm -rf -- "$V"; mkdir -p -- "$V" || fail "cannot create $V"
( cd "$ROOT" && find main.py core database -name '*.py' -not -path '*/__pycache__/*' -print0 | tar --null -cf - -T - ) | tar -xf - -C "$V" || fail "overlay copy failed"
for f in $FILES; do mkdir -p -- "$(dirname "$V/$f")" && cp -f -- "$STAGING/$f" "$V/$f" || fail "overlay of $f failed"; done
( cd "$V" && printf '%s\n' "$APPROVED" | sha256sum -c --quiet - ) || fail "overlay files do not match the approved hashes"
( cd "$V" && "$ROOT/venv/bin/python" -B - <<'PY'
import pathlib, sys
bad, n = [], 0
for p in sorted(pathlib.Path('.').rglob('*.py')):
    n += 1
    try:
        compile(p.read_bytes(), str(p), 'exec')
    except (SyntaxError, ValueError) as e:
        bad.append(f'{p}: {e}')
print(f'compiled_files={n}')
print(f'compile_errors={len(bad)}')
for b in bad:
    print('  ' + b)
sys.exit(1 if bad else 0)
PY
) || fail "compile check of the overlay tree failed"
rm -rf -- "$V"
echo RESULT=OK
'@

$Steps['pause-watcher'] = @'
# STEP pause-watcher
p=$(engine_pid); [ "$p" = "$PID0" ] || fail "engine PID changed before the pause ($PID0 -> $p) - not deploying"
# Dead-man: if this deploy never gets to start the watcher again (lost
# connection, crash), systemd starts it by itself in 20 minutes.
command -v systemd-run >/dev/null || fail "systemd-run not found - cannot arm the dead-man timer (watcher not stopped)"
sudo -n systemd-run --unit="$DEADMAN" --description="VIZHI deploy dead-man: start tradingbot-watcher" --on-active=20min "$(command -v systemctl)" start tradingbot-watcher >/dev/null 2>&1 || fail "could not arm the dead-man timer (watcher not stopped)"
t=$(systemctl is-active "$DEADMAN.timer"); echo "deadman_timer=$t"
[ "$t" = active ] || fail "dead-man timer is '$t' (watcher not stopped)"
# --on-active timers are monotonic, so NextElapseUSecRealtime is empty for them;
# list-timers shows the absolute next elapse. Fallback: computed from now.
fires=$(systemctl list-timers --all --no-legend "$DEADMAN.timer" 2>/dev/null | awk 'NF >= 4 && $1 != "n/a" { print $1, $2, $3, $4; exit }')
[ -n "$fires" ] || fires="$(date -d '+20 min' '+%a %Y-%m-%d %H:%M:%S %Z') (computed)"
echo "deadman_fires_at=$fires"
sudo -n systemctl stop tradingbot-watcher || fail "systemctl stop tradingbot-watcher failed"
s=unknown
for i in 1 2 3 4 5 6 7 8 9 10; do s=$(systemctl is-active tradingbot-watcher); [ "$s" = inactive ] && break; sleep 1; done
echo "watcher_state=$s"
[ "$s" = inactive ] || fail "watcher is still '$s' after stop"
pgrep -f 'inotifywait .*/home/ubuntu/trading-bot' >/dev/null && fail "an inotifywait on the app tree is still running"
pgrep -f "$ROOT/watcher.sh" >/dev/null && fail "watcher.sh is still running"
sleep 3
p=$(engine_pid); echo "engine_pid=$p"
[ "$p" = "$PID0" ] || fail "engine PID changed while the watcher was being stopped ($PID0 -> $p)"
echo "engine_starts_since_t0=$(starts_since_t0)"
echo RESULT=OK
'@

$Steps['restore-watcher'] = @'
# STEP restore-watcher (recovery from the finally block: start the watcher again; never restarts tradingbot)
q=$(engine_pid); before=$(systemctl is-active tradingbot-watcher); rs=$(date +%s)
echo "watcher_state_before=$before"
if [ "$before" != active ]; then
  sudo -n systemctl start tradingbot-watcher || fail "systemctl start tradingbot-watcher failed - dead-man timer $DEADMAN is still armed"
  ok=""
  for i in $(seq 1 30); do
    if journalctl -u tradingbot-watcher --since "@$rs" -o cat --no-pager 2>/dev/null | grep -q 'Watches established'; then ok=1; break; fi
    sleep 1
  done
  [ -n "$ok" ] || echo "note=watcher did not log 'Watches established' within 30s"
fi
w=$(systemctl is-active tradingbot-watcher); echo "watcher_state=$w"
[ "$w" = active ] || fail "watcher is '$w' after start - dead-man timer $DEADMAN is still armed"
sudo -n systemctl stop "$DEADMAN.timer" >/dev/null 2>&1
echo "deadman_timer=$(systemctl is-active "$DEADMAN.timer" 2>/dev/null)"
sleep 20
q2=$(engine_pid)
echo "engine_pid_before_restore=$q"; echo "engine_pid_after_20s=$q2"; echo "engine_starts_since_t0=$(starts_since_t0)"
[ "$q2" = "$q" ] || fail "tradingbot PID changed after the watcher came back ($q -> $q2)"
echo RESULT=OK
'@

$Steps['apply'] = @'
# STEP apply (atomic rename; only with the watcher stopped)
[ "$(systemctl is-active tradingbot-watcher)" = inactive ] || fail "watcher is not stopped - refusing to touch live files (nothing applied)"
p=$(engine_pid); [ "$p" = "$PID0" ] || fail "engine PID changed before apply (nothing applied)"
( cd "$STAGING" && printf '%s\n' "$APPROVED" | sha256sum -c --quiet - ) || fail "staged files do not match the approved hashes (nothing applied)"
for f in $FILES; do
  mkdir -p -- "$(dirname "$ROOT/$f")" || fail "cannot create live directory for $f (nothing applied)"
  if [ -f "$ROOT/$f" ]; then chmod --reference="$ROOT/$f" -- "$STAGING/$f" || fail "chmod of staged $f failed (nothing applied)"; fi
done
# Keep the current live files reachable (hard links: same inode, no copy), so
# a failed rename can be undone by renaming them straight back.
PREV="$STAGING/_previous"
for f in $FILES; do
  if [ -e "$ROOT/$f" ]; then
    mkdir -p -- "$(dirname "$PREV/$f")" && ln -f -- "$ROOT/$f" "$PREV/$f" || fail "cannot keep a link to live $f (nothing applied)"
  fi
done
renamed=""
undo() {
  for g in $renamed; do
    if [ -e "$PREV/$g" ]; then mv -f -- "$PREV/$g" "$ROOT/$g" && echo "rolled_back=$g"; else rm -f -- "$ROOT/$g" && echo "removed_new=$g"; fi
  done
  ( cd "$ROOT" && sha256sum $FILES ) | sed 's/^/after_undo: /'
}
for f in $FILES; do
  if mv -f -- "$STAGING/$f" "$ROOT/$f"; then renamed="$renamed $f"; echo "renamed $f"
  else echo "rename failed at $f - undoing"; undo; fail "rename failed at $f; files already renamed were renamed back - live tree is the pre-deploy version"; fi
done
if ! ( cd "$ROOT" && printf '%s\n' "$APPROVED" | sha256sum -c - ); then
  undo; fail "live hashes did not match the approved manifest after the rename; all files renamed back - live tree is the pre-deploy version"
fi
mods=""; for f in $FILES; do [ "$f" = main.py ] || mods="$mods $f"; done
if [ -n "$mods" ]; then
  ( cd "$ROOT" && "$ROOT/venv/bin/python" -m py_compile $mods ) && echo "bytecode_prewarmed=$mods" || echo "bytecode_prewarm=failed (the engine compiles at start instead)"
fi
p=$(engine_pid); echo "engine_pid=$p"
[ "$p" = "$PID0" ] || fail "engine PID changed during apply"
echo "engine_starts_since_t0=$(starts_since_t0)"
rm -rf -- "$STAGING" && echo "staging_removed=yes"
echo RESULT=OK
'@

$Steps['snapshot'] = @'
# STEP snapshot (read-only: DB SELECTs + Binance futures GETs)
cd "$ROOT" || fail "cannot cd to $ROOT"
"$ROOT/venv/bin/python" - <<'PY'
import os, json
from dotenv import load_dotenv
load_dotenv('/home/ubuntu/trading-bot/.env')
import ccxt
from sqlalchemy import create_engine, text
from cryptography.fernet import Fernet
eng = create_engine(os.environ['DATABASE_URL'])
with eng.connect() as c:
    k = c.execute(text("SELECT api_key_enc, api_secret_enc FROM user_settings WHERE user_id = 1")).first()
    st = dict(c.execute(text("SELECT paper_mode, bot_enabled, health_status, safe_mode_reason FROM user_settings WHERE user_id = 1")).mappings().first())
    max_u1 = c.execute(text("SELECT MAX(id) FROM trades WHERE user_id = 1")).scalar()
    live = [[r['id'], r['pair'], r['side'], r['status'], r['amount'], r['entry_order_id'], r['stop_order_id'], r['tp_order_id']]
            for r in c.execute(text("SELECT id, pair, side, status, amount, entry_order_id, stop_order_id, tp_order_id FROM trades "
                                    "WHERE user_id = 1 AND status IN ('OPEN','PENDING') AND (is_paper = 0 OR is_paper IS NULL) ORDER BY id")).mappings()]
eng.dispose()
f = Fernet(open(next(p for p in ('/etc/tradingbot/encryption.key', '.encryption.key') if os.path.exists(p)), 'rb').read().strip())
def dec(v):
    try:
        return f.decrypt(v.encode()).decode()
    except Exception:
        return v
ex = ccxt.binance({'apiKey': dec(k[0]), 'secret': dec(k[1]), 'enableRateLimit': True, 'options': {'defaultType': 'future'}})
oo = sorted([o['symbol'], str(o['orderId']), o['status'], o['type'], o['side'], o['price'], o['origQty'], o['executedQty']] for o in ex.fapiPrivateGetOpenOrders())
pos = sorted([p['symbol'], p['positionAmt'], p['entryPrice']] for p in ex.fapiPrivateV2GetPositionRisk() if float(p['positionAmt']) != 0)
raw = ex.fapiPrivateGetOpenAlgoOrders()
algo = raw.get('orders', raw) if isinstance(raw, dict) else raw
algo = sorted([a.get('symbol'), str(a.get('algoId')), a.get('orderType'), a.get('side'), a.get('quantity'), a.get('triggerPrice'), a.get('reduceOnly'), a.get('algoStatus')] for a in (algo or []))
known = {str(v) for r in live for v in r[5:8] if v}
ids = [o[1] for o in oo] + [a[1] for a in algo]
out = {'user1': {k2: (bool(v) if k2 in ('paper_mode', 'bot_enabled') else v) for k2, v in st.items()},
       'user1_max_trade_id': max_u1, 'db_live': live, 'positions': pos, 'open_orders': oo, 'algo_orders': algo,
       'untracked': [i for i in ids if i not in known]}
for key in ('user1', 'user1_max_trade_id', 'db_live', 'positions', 'open_orders', 'algo_orders', 'untracked'):
    print(f'STATE_{key}=' + json.dumps(out[key], default=str, sort_keys=True))
PY
[ $? -eq 0 ] || fail "state snapshot failed"
echo RESULT=OK
'@

$Steps['idle-restart'] = @'
# STEP idle-restart (the ONE intentional tradingbot restart, only between cycles)
[ "$(systemctl is-active tradingbot-watcher)" = inactive ] || fail "watcher is running - refusing to restart (engine NOT restarted)"
p=$(engine_pid); [ "$p" = "$PID0" ] || fail "engine PID changed before the idle restart (engine NOT restarted by this script)"
deadline=$(( $(date +%s) + 180 ))
while :; do
  now=$(date +%s)
  [ "$now" -lt "$deadline" ] || fail "no idle window with >= 8s of sleep left within 180s - engine NOT restarted"
  line=$(journalctl _PID="$p" -o short-unix --no-pager -n 400 2>/dev/null | grep 'Cycle finished in' | tail -1)
  if [ -n "$line" ]; then
    ts=${line%%.*}
    sl=$(printf '%s\n' "$line" | sed -nE 's/.*Sleeping for ([0-9]+(\.[0-9]+)?)s\..*/\1/p')
    if [ -n "$sl" ]; then
      left=$(awk -v t="$ts" -v s="$sl" -v n="$now" 'BEGIN { printf "%d", t + s - n }')
      if [ "$left" -ge 8 ] && [ "$left" -le 61 ]; then
        echo "idle_point=cycle finished at epoch $ts, sleeping ${sl}s, ${left}s of sleep left"
        echo "restart_at=$(date +%s)"
        sudo -n systemctl restart tradingbot || fail "systemctl restart tradingbot returned an error"
        q=$(engine_pid); echo "engine_pid_new=$q"
        [ "$q" != "$p" ] && [ "$q" != 0 ] || fail "engine PID did not change after the restart"
        sudo -n systemctl restart signaldeck-web || fail "engine restarted, but the signaldeck-web restart failed"
        echo "web_pid_new=$(systemctl show signaldeck-web -p MainPID --value)"
        echo "engine_starts_since_t0=$(starts_since_t0)"
        echo RESULT=OK
        exit 0
      fi
    fi
  fi
  sleep 1
done
'@

$Steps['wait-cycle'] = @'
# STEP wait-cycle (read-only health: first completed cycle of the new engine)
q=$(engine_pid); e=unknown
deadline=$(( $(date +%s) + 240 ))
while :; do
  e=$(systemctl is-active tradingbot); q2=$(engine_pid)
  [ "$q2" = "$q" ] || fail "engine PID changed while waiting for the first cycle ($q -> $q2) - it restarted again"
  c=$(journalctl _PID="$q" -o cat --no-pager 2>/dev/null | grep -c 'Cycle finished in')
  [ "$c" -ge 1 ] && break
  [ "$(date +%s)" -lt "$deadline" ] || fail "no completed cycle within 240s (state=$e pid=$q)"
  sleep 2
done
echo "engine_pid=$q"; echo "engine_state=$e"
echo "first_cycle=$(journalctl _PID="$q" -o cat --no-pager | grep 'Cycle finished in' | head -1)"
bad=$(journalctl _PID="$q" -o cat --no-pager | grep -E 'Traceback|\[CRITICAL\]|\[ERROR\]' | grep -v 'Failed to authenticate: binance requires "apiKey" credential')
if [ -n "$bad" ]; then printf '%s\n' "$bad" | head -20 | cut -c1-220 | sed 's/^/engine_error: /'; fail "the new engine logged errors"; fi
journalctl _PID="$q" -o cat --no-pager | grep '\[WARNING\]' | head -10 | cut -c1-220 | sed 's/^/engine_warning: /'
safe=$(journalctl _PID="$q" -o cat --no-pager | grep -iE 'orphan|EMERGENCY|flatten|unprotected|SAFE mode|SAFE_MODE|entering safe')
if [ -n "$safe" ]; then printf '%s\n' "$safe" | head -10 | cut -c1-220 | sed 's/^/engine_safety: /'; fail "orphan/SAFE/emergency lines after the restart"; fi
w=$(systemctl is-active signaldeck-web)
login=$(curl -s -o /dev/null -w '%{http_code}' --max-time 15 http://127.0.0.1:5000/login)
tick=$(curl -s -o /dev/null -w '%{http_code}' --max-time 15 http://127.0.0.1:5000/api/ticker)
echo "web_state=$w"; echo "web_login=$login"; echo "web_api_ticker=$tick"
[ "$w" = active ] && [ "$login" = 200 ] || fail "web health failed (state=$w login=$login)"
( cd "$ROOT" && printf '%s\n' "$APPROVED" | sha256sum -c - ) || fail "live hashes changed"
n=$(starts_since_t0); echo "engine_starts_since_t0=$n"
[ "$n" = 1 ] || fail "tradingbot started $n times since the deploy began (expected exactly 1)"
echo "engine_nrestarts=$(systemctl show tradingbot -p NRestarts --value)"
echo "shadow_pid=$(systemctl show shadow-batch -p MainPID --value)"
echo RESULT=OK
'@

$Steps['resume-watcher'] = @'
# STEP resume-watcher (only after everything above passed)
q=$(engine_pid); n0=$(starts_since_t0); rs=$(date +%s)
sudo -n systemctl start tradingbot-watcher || fail "systemctl start tradingbot-watcher failed"
ok=""
for i in $(seq 1 30); do
  if journalctl -u tradingbot-watcher --since "@$rs" -o cat --no-pager 2>/dev/null | grep -q 'Watches established'; then ok=1; break; fi
  sleep 1
done
w=$(systemctl is-active tradingbot-watcher); echo "watcher_state=$w"
[ "$w" = active ] || fail "watcher did not start (state=$w)"
[ -n "$ok" ] || fail "watcher started but did not log 'Watches established' within 30s"
sudo -n systemctl stop "$DEADMAN.timer" >/dev/null 2>&1
echo "deadman_timer=$(systemctl is-active "$DEADMAN.timer" 2>/dev/null)"
sleep 20
q2=$(engine_pid); n1=$(starts_since_t0)
echo "engine_pid_before_resume=$q"; echo "engine_pid_after_20s=$q2"; echo "engine_starts_since_t0=$n1"
journalctl -u tradingbot-watcher --since "@$rs" -o cat --no-pager 2>/dev/null | cut -c1-200 | sed 's/^/watcher_log: /'
[ "$q2" = "$q" ] && [ "$n1" = "$n0" ] || fail "tradingbot restarted after the watcher resumed"
echo RESULT=OK
'@

function Get-StepScript([string]$Name) {
    return ((Get-RemotePrelude) + "`n" + $Steps[$Name]) -replace "`r`n", "`n"
}

function Invoke-RemoteStep([string]$Name) {
    $script = Get-StepScript $Name
    $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($script))
    $tmp = "/tmp/vz-deploy-$Stamp-$Name.sh"
    Log "[$Name] running on server (script sha256 $((Get-FileHash -InputStream ([IO.MemoryStream]::new([Text.Encoding]::UTF8.GetBytes($script))) -Algorithm SHA256).Hash.ToLower().Substring(0, 16)))"
    $out = @(ssh $HostAlias "echo $b64 | base64 -d > $tmp && bash $tmp 2>&1; rc=`$?; rm -f $tmp; exit `$rc")
    $rc = $LASTEXITCODE
    $values = @{}; $result = $null
    foreach ($line in $out) {
        Log "  $line"
        if ($line -match '^RESULT=(.*)$') { $result = $Matches[1] }
        elseif ($line -match '^([A-Za-z_0-9]+)=(.*)$') { $values[$Matches[1]] = $Matches[2] }
    }
    $ok = ($result -eq 'OK' -and $rc -eq 0)
    $reason = if ($ok) { '' } elseif ($result -like 'FAIL:*') { $result.Substring(5) } else { "no result from the server (ssh exit $rc)" }
    return [pscustomobject]@{ Ok = $ok; Reason = $reason; Values = $values }
}

$RollbackText = @(
    "ROLLBACK PROCEDURE (NOT executed automatically - only if required or explicitly approved). Same deploy-window rules:"
    "  1. ssh $HostAlias `"sudo systemctl stop tradingbot-watcher; systemctl is-active tradingbot-watcher`"   # must print inactive"
    "  2. ssh $HostAlias `"mkdir -p $RemoteRoot/.rollback-$Stamp && tar xzf $Backup -C $RemoteRoot/.rollback-$Stamp && cd $RemoteRoot/.rollback-$Stamp && sha256sum $($Allowlist -join ' ')`"   # must equal the pre-deploy server hashes logged above"
    "  3. ssh $HostAlias `"cd $RemoteRoot && for f in $($Allowlist -join ' '); do chmod --reference=`$f .rollback-$Stamp/`$f && mv -f .rollback-$Stamp/`$f `$f; done && sha256sum $($Allowlist -join ' ') && rm -rf .rollback-$Stamp`""
    "  4. ONE restart while the engine sleeps between cycles: sudo systemctl restart tradingbot, then sudo systemctl restart signaldeck-web"
    "  5. verify one completed cycle, positions/orders/DB; only then: sudo systemctl start tradingbot-watcher"
)

function Stop-Safely([string]$Why, [string]$State) {
    Log ""
    Log "FAILED: $Why"
    Log "STATE: $State"
    Log "tradingbot is not restarted again. The recovery block starts the watcher again."
    $RollbackText | ForEach-Object { Log $_ }
    exit 1
}

Log ""
Log "Deploy window sequence (-Execute):"
Log "  0. server state (read-only): all 4 already APPROVED -> ALREADY_DEPLOYED, exit 0, nothing asked or changed;"
Log "     all 4 BASE -> continue; anything else (mixed/unknown/missing) -> abort, nothing changed"
Log "  1. confirm (DEPLOY)          2. pre-flight: schema/ccxt, server hashes re-check, watcher audit (read-only)"
Log "  3. backup + staged upload + staged hash check (no live file touched)"
Log "  4. validate: compile the staged overlay tree on the server"
Log "  5. pause-watcher: arm the 20-min dead-man timer, stop tradingbot-watcher, prove it is stopped, engine PID unchanged"
Log "  6. apply: all-or-nothing atomic rename of the $($Allowlist.Count) files, verify live hashes"
Log "  7. snapshot: positions / orders / DB (read-only)"
Log "  8. idle-restart: ONE tradingbot restart while it sleeps between cycles; then signaldeck-web"
Log "  9. wait-cycle: first completed cycle, no new errors/orphans/SAFE, web 200, hashes, exactly 1 start"
Log " 10. snapshot again and compare     11. resume-watcher, cancel the dead-man timer, prove no second restart within 20s"
Log "Recovery (finally): on ANY failure once step 5 has started, restore-watcher starts the watcher again, cancels"
Log "  the dead-man timer and proves tradingbot was not restarted by it. Recovery never restarts tradingbot."

if (-not $Execute) {
    Log ""
    Log "Remote step scripts (exact code run by -Execute; PID0/T0 are filled in at run time):"
    foreach ($name in $Steps.Keys) {
        Log "----- $name -----"
        (Get-StepScript $name) -split "`n" | ForEach-Object { Log "  | $_" }
    }
    Log ""
    $RollbackText | ForEach-Object { Log $_ }
    Log ""
    Log "Dry run complete. No network access, nothing copied, nothing restarted. Manifest: $LogPath"
    exit 0
}

# ---------------------------------------------------------------------------
# 2. Server state (read-only): is there anything to deploy?
# ---------------------------------------------------------------------------
Log ""
Log "Server state (read-only): comparing the $($Allowlist.Count) server files with both manifests..."
$serverNow = ssh $HostAlias "cd $RemoteRoot && sha256sum $remoteList"
if ($LASTEXITCODE -ne 0) { Fail "could not read server hashes. Nothing was changed." }
$now = @{}
foreach ($line in $serverNow) { if ($line -match '^([0-9a-f]{64})\s+(\S+)$') { $now[$Matches[2]] = $Matches[1] } }
$fileState = @{}
foreach ($f in $Allowlist) {
    $h = $now[$f]
    $fileState[$f] = if (-not $h) { 'MISSING' } elseif ($h -eq $Approved[$f]) { 'APPROVED' } elseif ($h -eq $Base[$f]) { 'BASE' } else { 'UNKNOWN' }
    Log ("  {0,-28} {1}  {2}" -f $f, $(if ($h) { $h } else { '-' }), $fileState[$f])
}
$distinct = @($fileState.Values | Sort-Object -Unique)
if ($distinct.Count -eq 1 -and $distinct[0] -eq 'APPROVED') {
    Log ""
    Log "RESULT: ALREADY_DEPLOYED - all $($Allowlist.Count) server files already match $ApprovedManifest."
    Log "Nothing to deploy: no confirmation asked; nothing copied, stopped or restarted. Manifest: $LogPath"
    exit 0
}
if (-not ($distinct.Count -eq 1 -and $distinct[0] -eq 'BASE')) {
    Fail "server files are neither all the production base nor all the approved release ($(($Allowlist | ForEach-Object { "$_=$($fileState[$_])" }) -join ', ')). Nothing was changed - investigate before deploying."
}
Log "  all $($Allowlist.Count) server files are the production base - this release can be deployed."

# ---------------------------------------------------------------------------
# 3. Confirmation
# ---------------------------------------------------------------------------
Log ""
Write-Host "This deploys the $($Plan.Count) files above to $HostAlias inside a deploy window:" -ForegroundColor Yellow
Write-Host "tradingbot-watcher is stopped, tradingbot (the trading engine) is restarted ONCE," -ForegroundColor Yellow
Write-Host "signaldeck-web is restarted, and the watcher is started again only if every check passes." -ForegroundColor Yellow
$answer = Read-Host "Type DEPLOY to continue"
if ($answer -ne 'DEPLOY') { Fail "not confirmed" }
Log "confirmed by operator"

# ---------------------------------------------------------------------------
# 4. Remote pre-flight (read-only)
# ---------------------------------------------------------------------------
# Read-only: schema inspection (no writes) plus an offline ccxt capability
# check (constructing ccxt.binance() without keys makes no network call).
Log "Pre-flight: production schema and ccxt build..."
$preflight = @"
import os
from dotenv import load_dotenv
load_dotenv('$RemoteRoot/.env')
from sqlalchemy import create_engine, inspect
import ccxt
from database.models import Trade
engine = create_engine(os.environ.get('DATABASE_URL', 'sqlite:///database/tradingbot.db'))
insp = inspect(engine)
problems = []
have = {c['name'] for c in insp.get_columns('signal_events')}
missing = sorted(set('$($RequiredSignalColumns -join ',')'.split(',')) - have)
if missing: problems.append('signal_events missing ' + ','.join(missing))
col = {c['name']: c for c in insp.get_columns('trades')}.get('exit_reason')
db_w = getattr(col['type'], 'length', None) if col else None
model_w = getattr(Trade.__table__.c.exit_reason.type, 'length', None)
if col is None: problems.append('trades.exit_reason missing')
elif db_w is not None and model_w is not None and db_w < model_w: problems.append(f'trades.exit_reason width {db_w} < model {model_w}')
b = ccxt.binance()
if not hasattr(b, 'fapiPrivateGetOpenOrders') or not hasattr(b, 'parse_orders'): problems.append('ccxt ' + ccxt.__version__ + ' lacks fapiPrivateGetOpenOrders/parse_orders')
engine.dispose()
print(f'ccxt={ccxt.__version__} exit_reason db={db_w} model={model_w}')
print('PREFLIGHT_PROBLEMS:' + '; '.join(problems) if problems else 'PREFLIGHT_OK')
"@
$preflightOut = @($preflight | ssh $HostAlias "cd $RemoteRoot && venv/bin/python -")
$preflightOut | ForEach-Object { Log "  $_" }
if (($preflightOut | Select-Object -Last 1) -ne 'PREFLIGHT_OK') { Fail "remote pre-flight did not pass. Nothing was changed." }

Log "Pre-flight: re-check that the server copies are still the required base ($BaseManifest)..."
$serverHashes = ssh $HostAlias "cd $RemoteRoot && sha256sum $remoteList"
if ($LASTEXITCODE -ne 0) { Fail "could not read server hashes" }
$seen = @{}
foreach ($line in $serverHashes) {
    if ($line -match '^([0-9a-f]{64})\s+(\S+)$') {
        $seen[$Matches[2]] = $Matches[1]
        Log "  server: $($Matches[1])  $($Matches[2])"
    }
}
foreach ($f in $Allowlist) {
    if ($seen[$f] -ne $Base[$f]) {
        Fail "server $f is not the required base (changed after the audit?) - nothing was changed"
    }
}
Log "  all $($Allowlist.Count) server files match the required base."

Log "Pre-flight: watcher and services (read-only)..."
$pre = Invoke-RemoteStep 'watcher-preflight'
if (-not $pre.Ok) { Fail "watcher pre-flight: $($pre.Reason). Nothing was changed." }
$script:PID0 = $pre.Values['engine_pid']
$script:T0   = $pre.Values['server_epoch']
Log "  watcher: $($pre.Values['watcher_state'])   engine pid: $script:PID0   web pid: $($pre.Values['web_pid'])   shadow-batch pid: $($pre.Values['shadow_pid'])"

# ---------------------------------------------------------------------------
# 5. Backup, staged upload, staged hash check (no live file touched)
# ---------------------------------------------------------------------------
Log "Backing up current server copies -> $Backup"
Invoke-Remote "mkdir -p /home/ubuntu/deploy-backups && cd $RemoteRoot && tar czf $Backup $remoteList"

# Staging only - live directories are created inside the deploy window
# (creating one is itself a watcher event).
$stagingDirs = ($dirs | ForEach-Object { "'$Staging/$_'" }) -join ' '
Invoke-Remote "mkdir -p '$Staging' $stagingDirs"

Log "Uploading release files to staging..."
foreach ($p in $Plan) {
    scp $p.Local "${HostAlias}:${Staging}/$($p.File)"
    if ($LASTEXITCODE -ne 0) {
        Invoke-Remote "rm -rf '$Staging'"
        Fail "upload failed for $($p.File); staging removed, live files untouched"
    }
    Log "  staged $($p.File)"
}

$stagedHashes = ssh $HostAlias "cd '$Staging' && sha256sum $remoteList"
$verified = 0
foreach ($line in $stagedHashes) {
    if ($line -match '^([0-9a-f]{64})\s+(\S+)$') {
        if ($Approved[$Matches[2]] -ne $Matches[1]) {
            Invoke-Remote "rm -rf '$Staging'"
            Fail "staged copy of $($Matches[2]) does not match the approved hash; staging removed"
        }
        $verified++
    }
}
if ($verified -ne $Allowlist.Count) {
    Invoke-Remote "rm -rf '$Staging'"
    Fail "only $verified of $($Allowlist.Count) staged files could be verified; staging removed"
}
Log "Staged copies verified against the approved hashes ($verified/$($Allowlist.Count))."

# ---------------------------------------------------------------------------
# 6. Deploy window
# ---------------------------------------------------------------------------
$r = Invoke-RemoteStep 'validate'
if (-not $r.Ok) {
    Invoke-Remote "rm -rf '$Staging'"
    Fail "validation: $($r.Reason). Staging removed; nothing live changed; watcher untouched."
}

$script:WatcherTouched = $false   # true from the moment pause-watcher starts
$script:WatcherBack    = $false   # true once resume-watcher confirmed it running
try {
$script:WatcherTouched = $true
$r = Invoke-RemoteStep 'pause-watcher'
if (-not $r.Ok) { Stop-Safely "pause-watcher: $($r.Reason)" "no live file changed; staging left at $Staging" }
Log "Watcher stopped; engine PID $script:PID0 unchanged; dead-man timer $Deadman armed."

$r = Invoke-RemoteStep 'apply'
if (-not $r.Ok) { Stop-Safely "apply: $($r.Reason)" "apply is all-or-nothing: the live tree is EITHER the complete pre-deploy version OR the complete new version - the lines above show which (no lines = unknown, check the hashes); tradingbot NOT restarted by this script" }
Log "Applied by atomic rename; live hashes match the approved manifest."

$before = Invoke-RemoteStep 'snapshot'
if (-not $before.Ok) { Stop-Safely "pre-restart snapshot: $($before.Reason)" "NEW files on disk, engine NOT restarted (PID $script:PID0 still runs the old code) - decide: restart later or roll back" }

$r = Invoke-RemoteStep 'idle-restart'
if (-not $r.Ok) { Stop-Safely "idle-restart: $($r.Reason)" "NEW files on disk; see the lines above for whether the engine was restarted" }
$NewPid = $r.Values['engine_pid_new']
Log "tradingbot restarted once at an idle point: PID $script:PID0 -> $NewPid"

$r = Invoke-RemoteStep 'wait-cycle'
if (-not $r.Ok) { Stop-Safely "post-restart health: $($r.Reason)" "files applied; engine restarted once (PID $NewPid)" }

$after = Invoke-RemoteStep 'snapshot'
if (-not $after.Ok) { Stop-Safely "post-restart snapshot: $($after.Reason)" "files applied; engine restarted once (PID $NewPid)" }
$diffs = @()
foreach ($k in 'user1', 'user1_max_trade_id', 'db_live', 'positions', 'open_orders', 'algo_orders') {
    $b = $before.Values["STATE_$k"]; $a = $after.Values["STATE_$k"]
    if ($null -eq $a -or $a -ne $b) { $diffs += $k }
    Log ("  {0,-20} {1}" -f $k, $(if ($a -eq $b) { 'unchanged' } else { 'CHANGED' }))
}
if ($after.Values['STATE_untracked'] -ne '[]') { $diffs += "untracked exchange ids $($after.Values['STATE_untracked'])" }
Log "  untracked exchange order ids: $($after.Values['STATE_untracked'])"
if ($diffs.Count) { Stop-Safely "state changed across the restart: $($diffs -join ', ')" "files applied; engine restarted once (PID $NewPid) - investigate the change" }

$r = Invoke-RemoteStep 'resume-watcher'
if (-not $r.Ok) { Stop-Safely "resume-watcher: $($r.Reason)" "files applied; engine restarted once (PID $NewPid)" }
$script:WatcherBack = $true
} finally {
    if ($script:WatcherTouched -and -not $script:WatcherBack) {
        Log ""
        Log "RECOVERY: starting tradingbot-watcher again (tradingbot is NOT restarted)..."
        $rec = Invoke-RemoteStep 'restore-watcher'
        if ($rec.Ok) { Log "RECOVERY OK: watcher active, dead-man timer cancelled, tradingbot PID unchanged by the recovery." }
        else { Log "RECOVERY FAILED: $($rec.Reason). The server-side dead-man timer $Deadman starts the watcher within 20 minutes of the pause - check it." }
        Log "Manifest: $LogPath"
    }
}

Log ""
Log "Deploy window closed: files applied, tradingbot restarted exactly once (PID $script:PID0 -> $NewPid), watcher active, no second restart."
Log "Backup: $Backup"
$RollbackText | ForEach-Object { Log $_ }
Log "Done. Manifest: $LogPath"
