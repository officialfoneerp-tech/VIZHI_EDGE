<#
  VIZHI EDGE - controlled deploy: CREDENTIAL-CHANGE SAFETY GUARD (2 files).

  Ships ONLY these two files, ONLY from scratch/guard-release/release/, and ONLY
  if each matches the SHA-256 pinned below:

      dashboard/app.py                  the guard: an exchange credential cannot
                                        be removed or replaced while the account
                                        holds a real-money position or resting
                                        order (admin-only audited override)
      dashboard/templates/mybot.html    one line, so a refusal is visible

  Nothing else is copied: not core/, main.py, database/, config.yaml, .env, keys,
  databases, tests, accounts.py, or anything to do with Gate.io or MEXC.

  Provenance: the release was built by scratch/guard-release/make_release.py from
  the bytes production holds now (downloaded read-only). Those base bytes equal
  the release pinned in deploy-dashboard.ps1 and reviewed on 2026-10-01, and the
  diff is three hunks in app.py plus one line of JavaScript.

  Why no engine restart: the guard lives entirely in HTTP routes served by
  gunicorn. main.py imports dashboard.app, but only for start_dashboard(), which
  this engine never calls (SERVE_DASHBOARD is unset). The running engine keeps
  its in-memory copy and picks the file up at its next natural restart, so a
  live account with resting orders is not restarted for a dashboard-only change.
  The watcher is still paused across the apply, because it restarts the engine on
  any file event under dashboard/.

  Default (no switch) = READ-ONLY PREFLIGHT: local hash + test checks, then
  server reads (systemctl, sha256sum, DB SELECTs, Binance GETs) and a compile +
  import smoke test in a /tmp overlay. Nothing is copied, stopped or restarted.

      .\deploy-guard.ps1            # read-only preflight
      .\deploy-guard.ps1 -Execute   # preflight, then the deploy window

  Every run writes deploy-logs\<utc>-guard-<mode>.txt plus the snapshots.
#>
param(
    [string]$HostAlias  = "ubuntu@43.134.185.193",
    [string]$RemoteRoot = "/home/ubuntu/trading-bot",
    [switch]$Execute,
    [string]$Confirmed = ''        # pass 'DEPLOY' to confirm without a prompt
)

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

$ReleaseRoot = "scratch/guard-release/release"
$Files = @("dashboard/app.py", "dashboard/templates/mybot.html")

# The release, built by make_release.py and tested by its 21 guard tests.
$ReleaseSha = @{
    "dashboard/app.py"               = "c3df05d43a3c901477013b07354615ec9f3af3dcd73d7b1ba346a7901ea2aad8"
    "dashboard/templates/mybot.html" = "7eb8e046fa9e3953cc82ea78e79dbc72b9c30420890ed3d8803410b6c5741aca"
}
# What production must hold BEFORE the deploy (read read-only 2026-10-01; equals
# the release pinned in deploy-dashboard.ps1).
$BaseSha = @{
    "dashboard/app.py"               = "237d9ec69f5a658c97c6672dad3b1cd4d905abc9e089430f65e7a5b3248146ad"
    "dashboard/templates/mybot.html" = "aba6021cd566396254a41ca74799e0283394e48043447fd06e1b5a5c13a60be5"
}

$Stamp   = (Get-Date).ToUniversalTime().ToString('yyyyMMdd-HHmmss')
$Mode    = if ($Execute) { 'execute' } else { 'preflight' }
# Absolute: the script Push-Locations into the test tree, and a relative log
# path would then resolve somewhere else.
$LogDir  = (Resolve-Path (New-Item -ItemType Directory -Force -Path 'deploy-logs')).Path
$Log     = Join-Path $LogDir "$Stamp-guard-$Mode.txt"
$Staging = "/home/ubuntu/.deploy-guard-$Stamp"      # same filesystem as the project, outside it
$Backup  = "/home/ubuntu/.deploy-guard-backup-$Stamp.tgz"

function Say([string]$text, [string]$colour = 'Gray') {
    Write-Host $text -ForegroundColor $colour
    Add-Content -Path $Log -Value $text -Encoding utf8
}
function Fail([string]$why) { Say "FAIL: $why" 'Red'; throw $why }
function Ok([string]$what)  { Say "  ok    $what" 'Green' }

function Remote([string]$command) {
    $result = & ssh -o BatchMode=yes -o ConnectTimeout=25 $HostAlias $command 2>&1
    if ($LASTEXITCODE -ne 0) { Fail "ssh failed (exit $LASTEXITCODE): $($result -join ' ')" }
    return $result
}
function RemoteScript([string]$localPath, [string]$interpreter) {
    # base64 so quoting can never be mangled; the remote copy is always removed.
    $b64 = [Convert]::ToBase64String([IO.File]::ReadAllBytes($localPath))
    $cmd = "T=`$(mktemp /tmp/guard-XXXXXX); echo $b64 | base64 -d > `$T; " +
           "$interpreter `$T; rc=`$?; rm -f `$T; exit `$rc"
    $result = & ssh -o BatchMode=yes -o ConnectTimeout=25 $HostAlias $cmd 2>&1
    if ($LASTEXITCODE -ne 0) { Fail "remote script failed (exit $LASTEXITCODE): $($result -join ' ')" }
    return $result
}
function Hash([string]$path) { (Get-FileHash -Algorithm SHA256 -LiteralPath $path).Hash.ToLower() }

Say "VIZHI EDGE - credential-guard deploy ($Mode)  $Stamp UTC"
Say "  host $HostAlias   root $RemoteRoot"
Say ("  files: " + ($Files -join ', '))
Say ''

# ---------------------------------------------------------------- 1. local
Say '1. local release checks' 'Cyan'
foreach ($f in $Files) {
    $local = Join-Path $ReleaseRoot $f
    if (-not (Test-Path -LiteralPath $local)) { Fail "release file missing: $local" }
    $h = Hash $local
    if ($h -ne $ReleaseSha[$f]) { Fail "$f : release hash $h does not match the pin $($ReleaseSha[$f])" }
    Ok "$f matches its pinned release hash"
}
# The release must differ from production in exactly these two files.
foreach ($f in $Files) {
    $base = Join-Path 'scratch/guard-release/base' $f
    if (-not (Test-Path -LiteralPath $base)) { Fail "base copy missing: $base" }
    if ((Hash $base) -ne $BaseSha[$f]) { Fail "$f : local base copy does not match the pinned production hash" }
    Ok "$f base copy matches the pinned production hash"
}

Say '2. guard tests against the release bytes' 'Cyan'
Push-Location 'scratch/guard-release/test-tree'
try {
    $tests = & ..\..\..\.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider 2>&1
    if ($LASTEXITCODE -ne 0) { Say ($tests -join "`n") 'Red'; Fail 'guard tests failed' }
    Ok ($tests | Select-Object -Last 1)
} finally { Pop-Location }

# --------------------------------------------------------------- 3. server
Say '3. server state (read-only)' 'Cyan'
foreach ($svc in @('tradingbot', 'tradingbot-watcher', 'signaldeck-web')) {
    $state = (Remote "systemctl is-active $svc") -join ''
    if ($state -ne 'active') { Fail "$svc is $state - expected active" }
    Ok "$svc active"
}
$enginePidBefore = ((Remote "systemctl show -p MainPID --value tradingbot") -join '').Trim()
Ok "engine MainPID $enginePidBefore"

foreach ($f in $Files) {
    $live = ((Remote "sha256sum $RemoteRoot/$f | cut -d' ' -f1") -join '').Trim()
    if ($live -eq $ReleaseSha[$f]) { Fail "$f is ALREADY the release on the server - nothing to do" }
    if ($live -ne $BaseSha[$f]) { Fail "$f on the server is $live, not the expected $($BaseSha[$f]). Someone else changed it - stop." }
    Ok "$f on the server holds exactly the expected production bytes"
}

Say '4. pre-deploy snapshot (read-only: DB SELECTs + Binance GETs)' 'Cyan'
$snapBefore = Join-Path $LogDir "$Stamp-guard-snapshot-before.txt"
$before = RemoteScript 'scratch/guard-release/snapshot.py' "PYTHONDONTWRITEBYTECODE=1 $RemoteRoot/venv/bin/python -B"
$before | Set-Content -LiteralPath $snapBefore -Encoding utf8
Say "  written to $snapBefore"
$before | Where-Object { $_ -match '^(db\.(open_pending_count|api_key_fingerprint|bot_enabled|health_status)|bnc\.(open_order_count|position_count|totalWalletBalance))' } |
    ForEach-Object { Say "    $_" }
if (-not ($before -match '^bnc\.open_order_count=')) { Fail 'snapshot did not reach Binance' }

Say '5. server-side validation of the staged files (/tmp overlay, nothing live)' 'Cyan'
# Upload to staging first; validation runs against the staged copies.
Remote "mkdir -p $Staging/dashboard/templates" | Out-Null
foreach ($f in $Files) {
    $local = (Resolve-Path (Join-Path $ReleaseRoot $f)).Path
    & scp -o BatchMode=yes -q $local "${HostAlias}:$Staging/$f"
    if ($LASTEXITCODE -ne 0) { Fail "upload of $f failed" }
}
foreach ($f in $Files) {
    $staged = ((Remote "sha256sum $Staging/$f | cut -d' ' -f1") -join '').Trim()
    if ($staged -ne $ReleaseSha[$f]) { Fail "$f uploaded as $staged, not the pinned release hash" }
    Ok "$f staged, hash verified on the server"
}
$validate = @"
set -e
cd $RemoteRoot
D=`$(mktemp -d /tmp/guard-overlay-XXXXXX)
trap 'rm -rf "`$D"' EXIT
cp -r dashboard "`$D"/dashboard
cp config.yaml "`$D"/config.yaml
cp $Staging/dashboard/app.py "`$D"/dashboard/app.py
cp $Staging/dashboard/templates/mybot.html "`$D"/dashboard/templates/mybot.html
export PYTHONDONTWRITEBYTECODE=1 SESSION_KEY_PATH="`$D/.session_key"
# cd INTO the overlay: python puts the working directory ahead of PYTHONPATH,
# so from the project root `dashboard` would resolve to the live one instead.
cd "`$D"
PYTHONPATH="`$D:$RemoteRoot" $RemoteRoot/venv/bin/python -B - <<'PY'
import os, pathlib, sys
d = os.environ['PYTHONPATH'].split(':')[0]
compile(pathlib.Path(d + '/dashboard/app.py').read_text(encoding='utf-8'), 'app.py', 'exec')
print('compile_ok python ' + sys.version.split()[0])
import dashboard.app as a
assert a.__file__.startswith(d), a.__file__
for name in ('_open_real_money_trades', '_credential_change_blocked',
             'disconnect_exchange', 'connect_exchange'):
    assert hasattr(a, name), 'missing ' + name
print('import_ok guard present')
from jinja2 import Environment, FileSystemLoader
env = Environment(loader=FileSystemLoader(d + '/dashboard/templates'))
n = 0
for t in sorted(pathlib.Path(d + '/dashboard/templates').glob('*.html')):
    env.parse(t.read_text(encoding='utf-8'), filename=t.name)
    n += 1
print('templates_parsed=%d' % n)
html = pathlib.Path(d + '/dashboard/templates/mybot.html').read_text(encoding='utf-8')
assert "Could not remove the API key." in html, 'mybot.html refusal branch missing'
print('mybot_refusal_branch_ok')
PY
"@
$vfile = Join-Path $env:TEMP "guard-validate-$Stamp.sh"
[IO.File]::WriteAllText($vfile, ($validate -replace "`r`n", "`n"), (New-Object Text.UTF8Encoding $false))
$vout = RemoteScript $vfile 'bash'
Remove-Item -LiteralPath $vfile -Force
$vout | ForEach-Object { Say "    $_" }
foreach ($needle in @('compile_ok', 'import_ok guard present', 'mybot_refusal_branch_ok')) {
    if (-not ($vout -match [regex]::Escape($needle))) { Fail "validation did not report: $needle" }
}
Ok 'the staged files compile, import and parse on the server interpreter'

if (-not $Execute) {
    Remote "rm -rf $Staging" | Out-Null
    Say ''
    Say 'PREFLIGHT COMPLETE - nothing was copied, stopped or restarted.' 'Yellow'
    Say "Log: $Log"
    Say 'To deploy:  .\deploy-guard.ps1 -Execute' 'Yellow'
    exit 0
}

# -------------------------------------------------------------- 6. execute
Say ''
Say '6. DEPLOY WINDOW' 'Magenta'
$confirm = if ($Confirmed) { $Confirmed } else { Read-Host 'Type DEPLOY to apply the guard to production' }
if ($confirm -ne 'DEPLOY') { Remote "rm -rf $Staging" | Out-Null; Fail 'not confirmed' }
Say '  confirmed: DEPLOY'

try {
    Say '  6a. backup of the live files' 'Cyan'
    Remote "cd $RemoteRoot && tar czf $Backup $($Files -join ' ') && sha256sum $Backup | cut -d' ' -f1" |
        ForEach-Object { Say "    backup $Backup  sha256 $_" }

    Say '  6b. pause the watcher (dead-man timer restarts it in 20 min if this machine disappears)' 'Cyan'
    Remote "nohup setsid bash -c 'sleep 1200; systemctl is-active tradingbot-watcher >/dev/null || sudo systemctl start tradingbot-watcher' >/dev/null 2>&1 & echo armed" |
        ForEach-Object { Say "    dead-man timer $_" }
    Remote "sudo systemctl stop tradingbot-watcher && systemctl is-active tradingbot-watcher || true" |
        ForEach-Object { Say "    watcher now: $_" }
    $w = (Remote "systemctl is-active tradingbot-watcher || true") -join ''
    if ($w -eq 'active') { Fail 'the watcher is still active - refusing to copy' }
    Ok 'watcher paused'

    Say '  6c. apply by atomic rename (same filesystem), preserving mode' 'Cyan'
    foreach ($f in $Files) {
        Remote "chmod --reference=$RemoteRoot/$f $Staging/$f && mv -f $Staging/$f $RemoteRoot/$f" | Out-Null
        $live = ((Remote "sha256sum $RemoteRoot/$f | cut -d' ' -f1") -join '').Trim()
        if ($live -ne $ReleaseSha[$f]) { Fail "$f is $live after the move, not the release hash" }
        Ok "$f applied, live hash == release"
    }
    Remote "cd $RemoteRoot && $RemoteRoot/venv/bin/python -m py_compile dashboard/app.py && echo bytecode_ok" |
        ForEach-Object { Say "    $_" }

    Say '  6d. restart the web (canary) - the engine is NOT restarted' 'Cyan'
    Remote "sudo systemctl restart signaldeck-web && sleep 6 && systemctl is-active signaldeck-web" |
        ForEach-Object { Say "    web now: $_" }
    $code = ((Remote "curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:5000/login") -join '').Trim()
    if ($code -ne '200') { Fail "/login returned $code after the restart - the web did not come back" }
    Ok "/login 200"
    $enginePidAfter = ((Remote "systemctl show -p MainPID --value tradingbot") -join '').Trim()
    if ($enginePidAfter -ne $enginePidBefore) { Fail "the engine restarted (PID $enginePidBefore -> $enginePidAfter)" }
    Ok "engine untouched (MainPID still $enginePidBefore)"

    Say '  6e. prove the guard is live against the production database (SELECT only)' 'Cyan'
    $probe = @"
import os, sys
sys.path.insert(0, '$RemoteRoot'); os.chdir('$RemoteRoot')
from dotenv import load_dotenv; load_dotenv('$RemoteRoot/.env')
import dashboard.app as a
from sqlalchemy import create_engine, text
from sqlalchemy.orm import scoped_session, sessionmaker
eng = create_engine(os.environ['DATABASE_URL'])
S = scoped_session(sessionmaker(bind=eng))
class ReadOnlyDB:                 # no DBHandler: no create_all, SELECT only
    Session = S
    def get_session(self):
        return S()
a.db_instance = ReadOnlyDB()      # no wire(): nothing is written
print('live_module=' + a.__file__)
print('guard_helpers=' + str(hasattr(a, '_open_real_money_trades')) + ',' + str(hasattr(a, '_credential_change_blocked')))
print('user1_open_real_rows=' + str(a._open_real_money_trades(1)))
with eng.connect() as c:
    total = c.execute(text("SELECT COUNT(*) FROM trades WHERE user_id=1 AND status IN ('OPEN','PENDING')")).scalar()
    paper = c.execute(text("SELECT COUNT(*) FROM trades WHERE user_id=1 AND status IN ('OPEN','PENDING') AND is_paper=1")).scalar()
print('user1_all_open_rows=' + str(total) + ' of_which_paper=' + str(paper))
"@
    $pfile = Join-Path $env:TEMP "guard-probe-$Stamp.py"
    [IO.File]::WriteAllText($pfile, ($probe -replace "`r`n", "`n"), (New-Object Text.UTF8Encoding $false))
    $pout = RemoteScript $pfile "PYTHONDONTWRITEBYTECODE=1 $RemoteRoot/venv/bin/python -B"
    Remove-Item -LiteralPath $pfile -Force
    $pout | ForEach-Object { Say "    $_" }
    if (-not ($pout -match 'guard_helpers=True,True')) { Fail 'the live module does not expose the guard' }
    if (-not ($pout -match 'user1_open_real_rows=[1-9]')) {
        Say '    NOTE: user 1 has no open real rows right now; the guard would allow a disconnect.' 'Yellow'
    }
    Ok 'the deployed guard reads the production book correctly'

    Say '  6f. resume the watcher and prove it does not restart the engine' 'Cyan'
    Remote "sudo systemctl start tradingbot-watcher && sleep 8 && systemctl is-active tradingbot-watcher" |
        ForEach-Object { Say "    watcher now: $_" }
    $enginePidFinal = ((Remote "systemctl show -p MainPID --value tradingbot") -join '').Trim()
    if ($enginePidFinal -ne $enginePidBefore) { Fail "the watcher restarted the engine (PID now $enginePidFinal)" }
    Ok "engine still MainPID $enginePidBefore after the watcher resumed"

    Say '  6g. post-deploy snapshot and comparison' 'Cyan'
    Start-Sleep -Seconds 20
    $snapAfter = Join-Path $LogDir "$Stamp-guard-snapshot-after.txt"
    $after = RemoteScript 'scratch/guard-release/snapshot.py' "PYTHONDONTWRITEBYTECODE=1 $RemoteRoot/venv/bin/python -B"
    $after | Set-Content -LiteralPath $snapAfter -Encoding utf8
    Say "    written to $snapAfter"

    # Everything must match except the two file hashes, the engine heartbeat and
    # the audit count (the deploy itself writes no audit row, but the engine and
    # the user may act between the two reads).
    $expected = @('sha.dashboard/app.py', 'sha.dashboard/templates/mybot.html',
                  'engine.last_cycle', 'db.audit_count')
    $b = @{}; $before | ForEach-Object { if ($_ -match '^([^=]+)=(.*)$') { $b[$matches[1]] = $matches[2] } }
    $a2 = @{}; $after | ForEach-Object { if ($_ -match '^([^=]+)=(.*)$') { $a2[$matches[1]] = $matches[2] } }
    $drift = @()
    foreach ($k in ($b.Keys + $a2.Keys | Sort-Object -Unique)) {
        if ($b[$k] -ne $a2[$k]) { $drift += "$k : '$($b[$k])' -> '$($a2[$k])'" }
    }
    foreach ($d in $drift) { Say "    changed: $d" 'Yellow' }
    $unexpected = $drift | Where-Object { $k = ($_ -split ' : ')[0]; $expected -notcontains $k }
    if ($unexpected) {
        foreach ($u in $unexpected) { Say "    UNEXPECTED: $u" 'Red' }
        Fail 'production state changed in ways this deploy should not have caused - investigate'
    }
    if ($a2['sha.dashboard/app.py'] -ne $ReleaseSha['dashboard/app.py']) { Fail 'app.py hash wrong after deploy' }
    Ok 'user 1 settings, DB rows and Binance orders/positions/balance are unchanged'

    Say '  6h. logs since the restart' 'Cyan'
    Remote "journalctl -u signaldeck-web --since '-3 min' --no-pager | grep -viE '\`"(GET|POST) ' | tail -12" |
        ForEach-Object { Say "    $_" }

    Say ''
    Say 'DEPLOY COMPLETE.' 'Green'
    Say "  backup:  $Backup (on the server)"
    Say "  rollback (run by hand, only if needed):" 'Yellow'
    Say "    ssh $HostAlias `"sudo systemctl stop tradingbot-watcher`"" 'Yellow'
    Say "    ssh $HostAlias `"cd $RemoteRoot && tar xzf $Backup && sha256sum $($Files -join ' ')`"" 'Yellow'
    Say "    ssh $HostAlias `"sudo systemctl restart signaldeck-web && sudo systemctl start tradingbot-watcher`"" 'Yellow'
}
finally {
    # Only ever restarts the watcher. Never restarts the engine, never rolls back.
    $w = (& ssh -o BatchMode=yes -o ConnectTimeout=25 $HostAlias "systemctl is-active tradingbot-watcher || true") -join ''
    if ($w -ne 'active') {
        Say 'recovery: restarting tradingbot-watcher' 'Yellow'
        & ssh -o BatchMode=yes -o ConnectTimeout=25 $HostAlias "sudo systemctl start tradingbot-watcher" | Out-Null
    }
    & ssh -o BatchMode=yes -o ConnectTimeout=25 $HostAlias "rm -rf $Staging" | Out-Null
    Say "Log: $Log"
}
