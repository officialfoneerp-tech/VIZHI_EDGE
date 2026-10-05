<#
  VIZHI EDGE - controlled deploy: GATE.IO ONBOARDING IN THE DASHBOARD (4 files).

  Ships ONLY these 4 files, and ONLY if each matches the SHA-256 pinned below.

    NEW       core/exchange_credentials.py   the ONE active exchange connection:
                                             the excred/exkey/exsel registry the
                                             engine reads, and the guards that
                                             decide when a credential may change.
                                             One implementation, shared by the
                                             dashboard and the admin CLI.
    MODIFIED  dashboard/app.py               exchange selector route, Gate.io
                                             verification branch, registry writes,
                                             per-user adapter for the balance, the
                                             "this venue is not switched on" line
              dashboard/templates/mybot.html the Binance / Gate.io picker and the
                                             connected-exchange display
              tools/gateio_admin_connect.py  refactored onto the shared module
                                             (same behaviour; its 39 tests pin it)

  NOT in this deploy, by design: dashboard/accounts.py and the rest of the
  unfinished account system, any payment / email-verification / Live-approval
  UI, database/ (no schema change), config.yaml, .env, keys or secrets, and
  anything under core/ other than the one new file.

  GATE.IO LIVE STAYS DISABLED. The gate is
  exchange_factory.live_execution_enabled(), which needs 'gateio' in
  config.yaml's `live_enabled_exchanges` or in LIVE_ENABLED_EXCHANGES. This
  deploy changes neither, and the preflight proves the answer is False on the
  production config both before and after. A Gate.io user can therefore
  connect and verify a key, and the engine still will not place a Gate order:
  the dashboard now says so instead of implying otherwise, and /api/set_mode
  refuses to put such an account into real money. MEXC is never offered.

  Binance: the connect route resolves the exchange as "this request's, else the
  selector's, else the platform's", so a page that sends no exchange behaves
  exactly as the deployed one does - the Binance probe below it is reused
  verbatim. Connecting still does not stop the bot. The one additive change is
  that a Binance connection now also writes its registry row, which is the
  value the engine already assumed by default.

  WHY NO ENGINE RESTART: main.py imports dashboard.app, so a broken app.py
  would break the ENGINE's next start. The engine does not need any of this
  code, so it is NOT restarted - but the overlay check in step 5 and the live
  import check in step 6f both import dashboard.app from the new bytes, which
  is exactly the import the engine performs. The watcher is paused for the
  whole apply (it watches core/ and dashboard/) and resumed afterwards, with no
  pending event, so nothing restarts the engine either.

  Default (no switch) = READ-ONLY PREFLIGHT: local hash + test checks, then
  server reads (systemctl, sha256sum, DB SELECTs) and a compile + import smoke
  test in a /tmp overlay. Nothing is copied, stopped or restarted.

      .\deploy-gateio-ui.ps1            # read-only preflight
      .\deploy-gateio-ui.ps1 -Execute   # preflight, then the deploy window

  Every run writes deploy-logs\<utc>-gateio-ui-<mode>.txt plus the snapshots.
#>
param(
    [string]$HostAlias  = "ubuntu@43.134.185.193",
    [string]$RemoteRoot = "/home/ubuntu/trading-bot",
    [switch]$Execute,
    [string]$Confirmed = '',            # pass 'DEPLOY' to confirm without a prompt
    [string]$WebUrl = "http://127.0.0.1:5000"   # gunicorn.conf.py: bind = "127.0.0.1:5000"
)

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

# Apply order: the new core module FIRST, so that the moment dashboard/app.py
# can import it, it is already there. tools/ next (nothing imports it), the
# dashboard last.
$NewFiles      = @("core/exchange_credentials.py")
$ModifiedFiles = @("tools/gateio_admin_connect.py",
                   "dashboard/app.py",
                   "dashboard/templates/mybot.html")
$Files = $NewFiles + $ModifiedFiles

# Where each released file comes from. dashboard/* are built from the
# PRODUCTION bytes by scratch/gateio-ui-release/make_release.py; the other two
# are the repo's own files, shipped with the line endings production holds
# (core/ is CRLF, tools/ is LF - that is how each already looks there).
$Source = @{
    "core/exchange_credentials.py"   = @{ path = "core/exchange_credentials.py";                       eol = "crlf" }
    "tools/gateio_admin_connect.py"  = @{ path = "tools/gateio_admin_connect.py";                      eol = "lf"   }
    "dashboard/app.py"               = @{ path = "scratch/gateio-ui-release/release/dashboard/app.py"; eol = "keep" }
    "dashboard/templates/mybot.html" = @{ path = "scratch/gateio-ui-release/release/dashboard/templates/mybot.html"; eol = "keep" }
}

# The release. Hashes are of the bytes that will land on the server.
$ReleaseSha = @{
    "core/exchange_credentials.py"   = "1f11f593004a75b4cf668154846efe02af6c14612359db21c40138eb95be2349"
    "tools/gateio_admin_connect.py"  = "2aa985c39334943380088e57cf41763c63346e87fa02736c836939c45642769b"
    "dashboard/app.py"               = "2aaab98f171ad9ade2ead8c024661a355d7443a42193feb6b27595cc011a9138"
    "dashboard/templates/mybot.html" = "bff82fe68f9c3fc888bbfe95266f73ac500c5e4578a7f506c62b159a250ffbea"
}
# What production must hold BEFORE the deploy. MISSING = new file, must not exist.
$BaseSha = @{
    "core/exchange_credentials.py"   = "MISSING"
    "tools/gateio_admin_connect.py"  = "c73c93a2acb18237876f42738c082bc30cf1ded474ddce0da15ddcf66ac4cfb0"
    "dashboard/app.py"               = "c3df05d43a3c901477013b07354615ec9f3af3dcd73d7b1ba346a7901ea2aad8"
    "dashboard/templates/mybot.html" = "7eb8e046fa9e3953cc82ea78e79dbc72b9c30420890ed3d8803410b6c5741aca"
}
# Files that must NOT appear on the server as a side effect of this deploy.
$MustStayAbsent = @("dashboard/accounts.py", "dashboard/billing.py")

# Suites that must pass before anything is sent: the main repo suite, then the
# release tree, which runs the EXACT dashboard bytes being deployed.
$Suites = @(
    "tests/test_exchange_credentials.py"
    "tests/test_gateio_admin_connect.py"
    "tests/test_gateio_accounts.py"
    "tests/test_gateio_adapter.py"
    "tests/test_dashboard.py"
    "tests/test_public_accounts.py"
    "tests/test_security_scoping.py"
)
$ReleaseTree   = "scratch/gateio-ui-release/test-tree"
$ReleaseSuites = @("tests/test_gateio_ui.py", "tests/test_disconnect_guard.py")

$Stamp   = (Get-Date).ToUniversalTime().ToString('yyyyMMdd-HHmmss')
$Mode    = if ($Execute) { 'execute' } else { 'preflight' }
$LogDir  = (Resolve-Path (New-Item -ItemType Directory -Force -Path 'deploy-logs')).Path
$Log     = Join-Path $LogDir "$Stamp-gateio-ui-$Mode.txt"
$Staging = "/home/ubuntu/.deploy-gateio-ui-$Stamp"       # same filesystem, outside the app tree
$Backup  = "/home/ubuntu/.deploy-gateio-ui-backup-$Stamp.tgz"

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
    $b64 = [Convert]::ToBase64String([IO.File]::ReadAllBytes($localPath))
    $cmd = "T=`$(mktemp /tmp/gateui-XXXXXX); echo $b64 | base64 -d > `$T; " +
           "$interpreter `$T; rc=`$?; rm -f `$T; exit `$rc"
    $result = & ssh -o BatchMode=yes -o ConnectTimeout=25 $HostAlias $cmd 2>&1
    if ($LASTEXITCODE -ne 0) { Fail "remote script failed (exit $LASTEXITCODE): $($result -join ' ')" }
    return $result
}
function Hash([string]$path) { (Get-FileHash -Algorithm SHA256 -LiteralPath $path).Hash.ToLower() }

function StageLocal([string]$f) {
    <#  The exact bytes to upload, with this file's line endings, written to a
        temp file. Nothing in the repo is modified.  #>
    $spec = $Source[$f]
    $raw  = [IO.File]::ReadAllBytes($spec.path)
    if ($spec.eol -ne 'keep') {
        $text = [Text.Encoding]::UTF8.GetString($raw) -replace "`r`n", "`n"
        if ($spec.eol -eq 'crlf') { $text = $text -replace "`n", "`r`n" }
        $raw = (New-Object Text.UTF8Encoding $false).GetBytes($text)
    }
    $out = Join-Path $env:TEMP ("gateui-" + ($f -replace '[\\/]', '_'))
    [IO.File]::WriteAllBytes($out, $raw)
    return $out
}

Say "VIZHI EDGE - Gate.io dashboard onboarding deploy ($Mode)  $Stamp UTC"
Say "  host $HostAlias   root $RemoteRoot"
Say "  NEW:      $($NewFiles -join ', ')"
Say "  MODIFIED: $($ModifiedFiles -join ', ')"
Say ''

# ---------------------------------------------------------------- 1. local
Say '1. local release checks' 'Cyan'
$LocalCopy = @{}
foreach ($f in $Files) {
    if (-not (Test-Path -LiteralPath $Source[$f].path)) { Fail "source missing: $($Source[$f].path)" }
    $tmp = StageLocal $f
    $LocalCopy[$f] = $tmp
    $h = Hash $tmp
    if ($h -ne $ReleaseSha[$f]) { Fail "$f : built hash $h does not match the pin $($ReleaseSha[$f])" }
    Ok ("{0,-32} {1}  ({2} bytes, {3})" -f $f, $h, (Get-Item $tmp).Length, $Source[$f].eol)
}
Ok "all $($Files.Count) files match their pinned hashes"

Say '   the released dashboard really is production + this change' 'Cyan'
$baseApp = Hash "scratch/gateio-ui-release/base/dashboard/app.py"
if ($baseApp -ne $BaseSha["dashboard/app.py"]) { Fail "the release base is not the deployed app.py ($baseApp)" }
$baseTpl = Hash "scratch/gateio-ui-release/base/dashboard/templates/mybot.html"
if ($baseTpl -ne $BaseSha["dashboard/templates/mybot.html"]) { Fail "the release base is not the deployed mybot.html" }
Ok 'release built from the exact production bytes'

Say '2. test suites' 'Cyan'
$total = 0
foreach ($suite in $Suites) {
    $out = & .\.venv\Scripts\python.exe -m pytest $suite -q -p no:cacheprovider 2>&1
    $line = ($out | Select-Object -Last 1)
    if ($LASTEXITCODE -ne 0) { Say ($out | Select-Object -Last 25) 'Red'; Fail "$suite failed" }
    if ($line -match '(\d+) passed') { $total += [int]$matches[1] }
    Say ("  ok    {0,-44} {1}" -f $suite, $line) 'Green'
}
Push-Location $ReleaseTree
try {
    foreach ($suite in $ReleaseSuites) {
        $out = & ..\..\..\.venv\Scripts\python.exe -m pytest $suite -q -p no:cacheprovider 2>&1
        $line = ($out | Select-Object -Last 1)
        if ($LASTEXITCODE -ne 0) { Say ($out | Select-Object -Last 25) 'Red'; Fail "release tree: $suite failed" }
        if ($line -match '(\d+) passed') { $total += [int]$matches[1] }
        Say ("  ok    {0,-44} {1}" -f "release-tree/$suite", $line) 'Green'
    }
} finally { Pop-Location }
Ok "$total tests passed ($($Suites.Count) repo suites + $($ReleaseSuites.Count) against the released bytes)"

# --------------------------------------------------------------- 3. server
Say '3. server state and target-directory safety (read-only)' 'Cyan'
if ($RemoteRoot -ne '/home/ubuntu/trading-bot') { Fail "unexpected RemoteRoot: $RemoteRoot" }
$probe = (Remote "test -d $RemoteRoot && test -x $RemoteRoot/venv/bin/python && test -f $RemoteRoot/config.yaml && test -d $RemoteRoot/dashboard/templates && echo target_ok || echo target_bad") -join ''
if ($probe -ne 'target_ok') { Fail "$RemoteRoot does not look like the production tree" }
Ok "target tree verified: $RemoteRoot"

foreach ($svc in @('tradingbot', 'tradingbot-watcher', 'signaldeck-web')) {
    # `|| true`: systemctl is-active exits non-zero for a legitimate answer
    # ("inactive"), which would otherwise surface as an opaque ssh failure.
    $state = (Remote "systemctl is-active $svc || true") -join ''
    if ($state -ne 'active') { Fail "$svc is $state - expected active" }
    Ok "$svc active"
}
# No systemd path can restart the engine indirectly: verified, not assumed.
foreach ($rel in @('BindsTo', 'PartOf', 'Requires', 'Wants')) {
    $dep = ((Remote "systemctl show signaldeck-web -p $rel --value || true") -join '').Trim()
    if ($dep -match 'tradingbot') { Fail "signaldeck-web $rel mentions tradingbot - a web restart could restart the engine" }
}
Ok 'signaldeck-web has no systemd relation to tradingbot: restarting it cannot restart the engine'
$webBind = ((Remote "grep -m1 '^bind' $RemoteRoot/gunicorn.conf.py || true") -join '').Trim()
if ($webBind -notmatch [regex]::Escape($WebUrl.Replace('http://', ''))) {
    Fail "gunicorn binds '$webBind' but the canary would call $WebUrl - fix -WebUrl before deploying"
}
Ok "web canary target matches gunicorn's bind ($webBind)"
$enginePidBefore = ((Remote "systemctl show -p MainPID --value tradingbot") -join '').Trim()
$webPidBefore    = ((Remote "systemctl show -p MainPID --value signaldeck-web") -join '').Trim()
Ok "engine MainPID $enginePidBefore   web MainPID $webPidBefore"

$watchScope = (Remote "cat $RemoteRoot/watcher.sh | tr -d '\n'") -join ''
foreach ($dir in @('/core', '/dashboard')) {
    if ($watchScope -notmatch [regex]::Escape($dir)) { Fail "watcher.sh no longer watches $dir - re-check the pause plan" }
}
Ok 'watcher.sh watches core/ and dashboard/: it WILL be paused for the apply'
if ($watchScope -match 'tools') { Fail 'watcher.sh now watches tools/ as well - re-check the plan' }

Say '   production file versions' 'Cyan'
foreach ($f in $Files) {
    $live = ((Remote "sha256sum $RemoteRoot/$f 2>/dev/null | cut -d' ' -f1") -join '').Trim()
    if ($BaseSha[$f] -eq 'MISSING') {
        if ($live) { Fail "$f is supposed to be NEW but already exists on the server ($live)" }
        Ok "$f absent, as expected for a new file"
    } else {
        if (-not $live) { Fail "$f is missing on the server" }
        if ($live -eq $ReleaseSha[$f]) { Fail "$f is ALREADY the release on the server - nothing to do" }
        if ($live -ne $BaseSha[$f]) { Fail "$f on the server is $live, not the expected $($BaseSha[$f]). Someone else changed it - stop." }
        Ok "$f holds exactly the expected production bytes"
    }
}
foreach ($f in $MustStayAbsent) {
    if (((Remote "test -e $RemoteRoot/$f && echo yes || echo no") -join '') -ne 'no') {
        Fail "$f exists on the server - the unfinished account system must not be there"
    }
    Ok "$f absent (and this deploy never ships it)"
}

Say '   Gate.io LIVE must be OFF before and after' 'Cyan'
$liveCfg = ((Remote "grep -c 'live_enabled_exchanges' $RemoteRoot/config.yaml || true") -join '').Trim()
$liveEnv = ((Remote "grep -c 'LIVE_ENABLED_EXCHANGES' $RemoteRoot/.env || true") -join '').Trim()
if ($liveCfg -ne '0' -or $liveEnv -ne '0') { Fail "Gate.io LIVE looks enabled already (config=$liveCfg env=$liveEnv)" }
Ok 'live_enabled_exchanges absent from config.yaml, LIVE_ENABLED_EXCHANGES absent from .env'

Say '4. pre-deploy snapshot (read-only DB SELECTs + Binance GETs)' 'Cyan'
$snapBefore = Join-Path $LogDir "$Stamp-gateio-ui-snapshot-before.txt"
$before = RemoteScript 'scratch/guard-release/snapshot.py' "PYTHONDONTWRITEBYTECODE=1 $RemoteRoot/venv/bin/python -B"
$before | Set-Content -LiteralPath $snapBefore -Encoding utf8
Say "  written to $snapBefore"
$before | Where-Object { $_ -match '^(db\.(open_pending_count|api_key_fingerprint|bot_enabled|health_status|paper_mode)|bnc\.(open_order_count|position_count|totalWalletBalance))' } |
    ForEach-Object { Say "    $_" }

Say '5. stage and validate on the server (/tmp overlay, nothing live)' 'Cyan'
# A run that fails mid-stage leaves its staging directory behind (Fail throws
# past the cleanup), so sweep any earlier one away first rather than letting
# them accumulate in /home/ubuntu. They only ever hold release copies.
$left = ((Remote "ls -d /home/ubuntu/.deploy-gateio-ui-2* 2>/dev/null | wc -l") -join '').Trim()
if ($left -ne '0') {
    Remote "rm -rf /home/ubuntu/.deploy-gateio-ui-2*" | Out-Null
    Say "    cleaned $left leftover staging directory(ies) from an earlier run"
}
Remote "mkdir -p $Staging/core $Staging/tools $Staging/dashboard/templates" | Out-Null
foreach ($f in $Files) {
    # The index must be resolved into a variable first: in argument mode
    # PowerShell does not expand $LocalCopy[$f], and scp is handed a literal
    # that it rejects with a usage error.
    $src = $LocalCopy[$f]
    if (-not (Test-Path -LiteralPath $src)) { Fail "staged copy of $f is missing: $src" }
    & scp -o BatchMode=yes -q "$src" "${HostAlias}:$Staging/$f"
    if ($LASTEXITCODE -ne 0) { Fail "upload of $f failed" }
    # NOT named $staged: PowerShell variable names are case-insensitive, so
    # that would overwrite the $LocalCopy/$Staging neighbours on iteration one.
    $remoteHash = ((Remote "sha256sum $Staging/$f | cut -d' ' -f1") -join '').Trim()
    if ($remoteHash -ne $ReleaseSha[$f]) { Fail "$f uploaded as $remoteHash, not the pinned release hash" }
}
Ok "all $($Files.Count) files staged in $Staging, hashes verified on the server"

# The overlay check that matters: main.py imports dashboard.app, so this is the
# import the ENGINE will perform on its next start.
$validate = @"
set -e
cd $RemoteRoot
D=`$(mktemp -d /tmp/gateui-overlay-XXXXXX)
trap 'rm -rf "`$D"' EXIT
cp -r core database dashboard "`$D"/
cp main.py wsgi.py config.yaml "`$D"/
for f in $($Files -join ' '); do mkdir -p "`$D/`$(dirname `$f)"; cp "$Staging/`$f" "`$D/`$f"; done
export PYTHONDONTWRITEBYTECODE=1 SESSION_KEY_PATH="`$D/.k"
cd "`$D"
PYTHONPATH="`$D" $RemoteRoot/venv/bin/python -B - <<'PY'
import pathlib, sys, importlib
files = '''$($Files -join ' ')'''.split()
for f in files:
    if f.endswith('.py'):
        compile(pathlib.Path(f).read_text(encoding='utf-8'), f, 'exec')
print('compile_ok=%s files on python %s' % (len(files), sys.version.split()[0]))
xc = importlib.import_module('core.exchange_credentials')
print('selectable=%s' % (xc.SELECTABLE,))
assert xc.SELECTABLE == ('binance', 'gateio'), xc.SELECTABLE
app = importlib.import_module('dashboard.app')      # the import main.py performs
print('dashboard_app_imported=%s' % bool(app.app))
routes = sorted(r.rule for r in app.app.url_map.iter_rules())
for needed in ('/api/exchange_select', '/api/connect_exchange', '/api/disconnect_exchange'):
    assert needed in routes, needed
print('routes_ok=%s (%d total)' % (True, len(routes)))
assert not pathlib.Path('dashboard/accounts.py').exists(), 'account system leaked in'
cfg = __import__('yaml').safe_load(open('config.yaml'))
from core.exchange_factory import live_execution_enabled
print('gate_live_enabled=%s' % live_execution_enabled('gateio', cfg))
print('binance_live_enabled=%s' % live_execution_enabled('binance', cfg))
assert live_execution_enabled('gateio', cfg) is False, 'Gate LIVE is enabled - stop'
tpl = pathlib.Path('dashboard/templates/mybot.html').read_text(encoding='utf-8')
assert 'exchangeChoices' in tpl and 'renderExchanges' in tpl, 'selector missing from the template'
print('template_ok=True')
PY
"@
$vp = Join-Path $env:TEMP "gateui-validate-$Stamp.sh"
[IO.File]::WriteAllText($vp, ($validate -replace "`r`n", "`n"), (New-Object Text.UTF8Encoding $false))
$checks = RemoteScript $vp 'bash'
$checks | ForEach-Object { Say "    $_" }
foreach ($need in @('compile_ok=', 'dashboard_app_imported=True', 'routes_ok=True',
                    'gate_live_enabled=False', 'binance_live_enabled=True', 'template_ok=True')) {
    if (-not ($checks -match [regex]::Escape($need))) { Fail "overlay check missing: $need" }
}
Ok 'the new bytes compile and import on the production interpreter, with Gate LIVE off'

if (-not $Execute) {
    Remote "rm -rf $Staging" | Out-Null
    Say ''
    Say 'PREFLIGHT PASSED - nothing was copied, stopped or restarted.' 'Green'
    Say 'To deploy:  .\deploy-gateio-ui.ps1 -Execute -Confirmed DEPLOY' 'Yellow'
    Say "log: $Log"
    return
}

# -------------------------------------------------------------- 6. execute
Say ''
Say '6. DEPLOY WINDOW' 'Yellow'
Say "  apply order: $($Files -join ' -> ')"
Say '  sequence: backup -> pause watcher -> apply -> signaldeck-web restart (canary,'
Say '            /login 200) -> live import check -> resume watcher. The ENGINE is'
Say '            NOT restarted and its PID must not change.'
if ($Confirmed -ne 'DEPLOY') {
    $answer = Read-Host "  type DEPLOY to proceed"
    if ($answer -ne 'DEPLOY') { Say 'aborted by operator' 'Yellow'; Remote "rm -rf $Staging" | Out-Null; return }
}

try {
    Say '  6a. backup the files being replaced' 'Cyan'
    Remote "cd $RemoteRoot && tar czf $Backup $($ModifiedFiles -join ' ') && sha256sum $Backup | cut -d' ' -f1" |
        ForEach-Object { Say "    backup $Backup  sha256 $_" }
    $inTar = ((Remote "tar tzf $Backup | wc -l") -join '').Trim()
    if ([int]$inTar -ne $ModifiedFiles.Count) { Fail "backup holds $inTar files, expected $($ModifiedFiles.Count)" }
    Ok "backup verified: all $($ModifiedFiles.Count) modified files"

    Say '  6b. pause the watcher (dead-man timer restarts it in 20 min if this machine disappears)' 'Cyan'
    Remote "nohup setsid bash -c 'sleep 1200; systemctl is-active tradingbot-watcher >/dev/null || sudo systemctl start tradingbot-watcher' >/dev/null 2>&1 & echo armed" |
        ForEach-Object { Say "    dead-man timer $_" }
    Remote "sudo systemctl stop tradingbot-watcher; systemctl is-active tradingbot-watcher || true" |
        ForEach-Object { Say "    watcher now: $_" }
    if (((Remote "systemctl is-active tradingbot-watcher || true") -join '') -eq 'active') {
        Fail 'the watcher is still active - refusing to copy'
    }
    Ok 'watcher paused - no file event can restart the engine during the apply'

    Say '  6c. apply by atomic rename, verifying each file as it lands' 'Cyan'
    foreach ($f in $Files) {
        Remote "chmod 644 $Staging/$f && mv -f $Staging/$f $RemoteRoot/$f" | Out-Null
        $live = ((Remote "sha256sum $RemoteRoot/$f | cut -d' ' -f1") -join '').Trim()
        if ($live -ne $ReleaseSha[$f]) { Fail "$f landed as $live, not $($ReleaseSha[$f])" }
        Ok "$f  $live"
    }
    $enginePidMid = ((Remote "systemctl show -p MainPID --value tradingbot") -join '').Trim()
    if ($enginePidMid -ne $enginePidBefore) { Fail "the engine restarted during the apply ($enginePidBefore -> $enginePidMid)" }
    Ok "engine untouched during the apply (MainPID $enginePidMid)"

    Say '  6d. restart the web as the canary' 'Cyan'
    # `|| true` on is-active: "activating" is a legitimate answer for a
    # gunicorn still warming up, and must not look like a failed deploy.
    Remote "sudo systemctl restart signaldeck-web && sleep 8 && (systemctl is-active signaldeck-web || true)" |
        ForEach-Object { Say "    web now: $_" }
    $webState = ''
    foreach ($try in 1..6) {
        $webState = ((Remote "systemctl is-active signaldeck-web || true") -join '').Trim()
        if ($webState -eq 'active') { break }
        Remote "sleep 5" | Out-Null
    }
    if ($webState -ne 'active') { Fail "signaldeck-web is '$webState' after the restart" }
    $webPidAfter = ((Remote "systemctl show -p MainPID --value signaldeck-web") -join '').Trim()
    if (-not $webPidAfter -or $webPidAfter -eq '0') { Fail 'the web service has no MainPID after the restart' }
    Ok "web MainPID $webPidBefore -> $webPidAfter"

    Say '  6e. the page answers' 'Cyan'
    foreach ($path in @('/login', '/')) {
        # `|| echo 000` so a refused connection or a timeout cannot exit
        # non-zero and be reported as an ssh failure of a deploy that worked.
        $code = ((Remote "curl -s -o /dev/null -w '%{http_code}' -m 25 $WebUrl$path || echo 000") -join '').Trim()
        Say "    GET $path -> $code"
        if ($path -eq '/login' -and $code -ne '200') { Fail "/login answered $code, expected 200" }
    }
    Ok '/login answers 200 on the new bytes'

    Say '  6f. the import the ENGINE performs, against the LIVE tree' 'Cyan'
    $liveCheck = @"
cd $RemoteRoot
export PYTHONDONTWRITEBYTECODE=1 SESSION_KEY_PATH=/tmp/gateui-live.k
$RemoteRoot/venv/bin/python -B - <<'PY'
import importlib, pathlib, yaml
app = importlib.import_module('dashboard.app')          # main.py line 20 does this
print('engine_can_import_dashboard=%s' % bool(app.app))
import core.exchange_credentials as xc
print('selectable=%s' % (xc.SELECTABLE,))
from core.exchange_factory import live_execution_enabled
cfg = yaml.safe_load(open('config.yaml'))
print('gate_live_enabled=%s' % live_execution_enabled('gateio', cfg))
print('accounts_py_present=%s' % pathlib.Path('dashboard/accounts.py').exists())
PY
"@
    $lp = Join-Path $env:TEMP "gateui-live-$Stamp.sh"
    [IO.File]::WriteAllText($lp, ($liveCheck -replace "`r`n", "`n"), (New-Object Text.UTF8Encoding $false))
    $liveOut = RemoteScript $lp 'bash'
    $liveOut | ForEach-Object { Say "    $_" }
    foreach ($need in @('engine_can_import_dashboard=True', 'gate_live_enabled=False',
                        'accounts_py_present=False')) {
        if (-not ($liveOut -match [regex]::Escape($need))) { Fail "live check missing: $need" }
    }
    Ok 'the engine will still import the dashboard, and Gate LIVE is still off'

    Say '  6g. resume the watcher and prove nothing restarts' 'Cyan'
    Remote "sudo systemctl start tradingbot-watcher && sleep 10 && (systemctl is-active tradingbot-watcher || true)" |
        ForEach-Object { Say "    watcher now: $_" }
    if (((Remote "systemctl is-active tradingbot-watcher || true") -join '').Trim() -ne 'active') {
        Fail 'the watcher did not come back - start it by hand before leaving'
    }
    $enginePidAfter = ((Remote "systemctl show -p MainPID --value tradingbot") -join '').Trim()
    if ($enginePidAfter -ne $enginePidBefore) { Fail "the engine restarted ($enginePidBefore -> $enginePidAfter)" }
    Ok "engine still MainPID $enginePidAfter - never restarted, as planned"

    Say '  6h. post-deploy snapshot and User 1 invariants' 'Cyan'
    $snapAfter = Join-Path $LogDir "$Stamp-gateio-ui-snapshot-after.txt"
    $after = RemoteScript 'scratch/guard-release/snapshot.py' "PYTHONDONTWRITEBYTECODE=1 $RemoteRoot/venv/bin/python -B"
    $after | Set-Content -LiteralPath $snapAfter -Encoding utf8
    $b = @{}; $before | ForEach-Object { if ($_ -match '^([^=]+)=(.*)$') { $b[$matches[1]] = $matches[2] } }
    $a = @{}; $after  | ForEach-Object { if ($_ -match '^([^=]+)=(.*)$') { $a[$matches[1]] = $matches[2] } }

    # The two dashboard file hashes MUST change - they are what we deployed.
    foreach ($f in @('dashboard/app.py', 'dashboard/templates/mybot.html')) {
        if ($a["sha.$f"] -ne $ReleaseSha[$f]) { Fail "sha.$f is $($a["sha.$f"]), not the release" }
        Ok "sha.$f is now the release"
    }

    # INVARIANTS: User 1's credentials, flags and account state. If these move,
    # this deploy touched something it must not.
    $invariant = @('db.api_key_present', 'db.api_secret_present', 'db.api_key_fingerprint',
                   'db.api_secret_fingerprint', 'db.api_verified', 'db.paper_mode',
                   'db.bot_enabled', 'db.health_status', 'db.safe_mode_reason',
                   'db.strategy_mode', 'db.risk_per_trade_percent', 'db.max_open_trades',
                   'bnc.canTrade')
    $moved = @()
    foreach ($k in $invariant) {
        if (-not $b.ContainsKey($k)) { Fail "the snapshot did not report $k" }
        if ($a[$k] -ne $b[$k]) { $moved += "$k : $($b[$k]) -> $($a[$k])" }
    }
    if ($moved.Count) {
        $moved | ForEach-Object { Say "    CHANGED $_" 'Red' }
        Fail 'a Binance User 1 invariant moved during the deploy - investigate before continuing'
    }
    Ok "all $($invariant.Count) User 1 invariants unchanged"

    # VOLATILE: wallet balances follow the mark price and the engine keeps
    # trading through this window, so these are REPORTED, never failed on.
    # Treating a moving balance as a deploy failure would condemn a good
    # deploy and push the operator into an unnecessary rollback.
    $volatile = @($b.Keys | Where-Object { $invariant -notcontains $_ -and $_ -notlike 'sha.*' } | Sort-Object)
    $changed = @($volatile | Where-Object { $a.ContainsKey($_) -and $a[$_] -ne $b[$_] })
    $gone    = @($b.Keys   | Where-Object { -not $a.ContainsKey($_) })
    $new     = @($a.Keys   | Where-Object { -not $b.ContainsKey($_) })
    Say "    volatile keys that moved: $($changed.Count) of $($volatile.Count) (expected: balances, cycle, counts)"
    $changed | ForEach-Object { Say "      $_ : $($b[$_]) -> $($a[$_])" }
    if ($gone.Count -or $new.Count) {
        ($gone + $new) | ForEach-Object { Say "      key appeared/disappeared: $_" 'Yellow' }
        Say '      ^ a position or order list changed shape during the window. That is the' 'Yellow'
        Say '        engine trading, not this deploy - confirm it against the trade log.' 'Yellow'
    }

    Say '  6i. cleanup' 'Cyan'
    Remote "rm -rf $Staging; ls -d /home/ubuntu/.deploy-gateio-ui-2* 2>/dev/null | wc -l" |
        ForEach-Object { Say "    staging dirs left: $_" }
    Say ''
    Say 'DEPLOY COMPLETE' 'Green'
    Say "  files      : $($Files.Count) ($($NewFiles.Count) new, $($ModifiedFiles.Count) modified)"
    Say "  web        : $webPidBefore -> $webPidAfter"
    Say "  engine     : $enginePidBefore (unchanged, never restarted)"
    Say "  Gate LIVE  : disabled"
    Say "  backup     : $Backup"
    Say "  log        : $Log"
}
catch {
    Say ''
    Say "DEPLOY FAILED: $($_.Exception.Message)" 'Red'
    Say '  ROLLBACK (restores the 3 modified files and removes the new one):' 'Yellow'
    Say "    ssh $HostAlias `"sudo systemctl stop tradingbot-watcher`"" 'Yellow'
    Say "    ssh $HostAlias `"cd $RemoteRoot && tar xzf $Backup && rm -f core/exchange_credentials.py && sha256sum $($ModifiedFiles -join ' ')`"" 'Yellow'
    Say "    ssh $HostAlias `"sudo systemctl restart signaldeck-web && sudo systemctl start tradingbot-watcher`"" 'Yellow'
    Say '  The engine was never restarted, so it is still running the code it started with.' 'Yellow'
    # Only ever restarts the watcher. Never restarts the engine, never rolls back by itself.
    $w = (& ssh -o BatchMode=yes -o ConnectTimeout=25 $HostAlias "systemctl is-active tradingbot-watcher || true") -join ''
    if ($w -ne 'active') {
        Say 'recovery: restarting tradingbot-watcher' 'Yellow'
        & ssh -o BatchMode=yes -o ConnectTimeout=25 $HostAlias "sudo systemctl start tradingbot-watcher" | Out-Null
    }
    throw
}
