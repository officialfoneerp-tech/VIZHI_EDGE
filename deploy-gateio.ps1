<#
  VIZHI EDGE - controlled deploy: GATE.IO LIVE EXECUTION (engine side, 9 files).

  Ships ONLY these 9 files, ONLY from scratch/gateio-release/release/, and ONLY
  if each matches the SHA-256 pinned below.

    NEW       core/gateio_handler.py     the Gate.io USDT-perp adapter: symbols,
                                         contract sizes, isolated one-way mode,
                                         verified leverage, margin snapshot,
                                         limit entry, SL/TP trigger orders,
                                         reduce-only close, account listings
              core/exchange_factory.py   per-user exchange choice + the LIVE gate
              core/exchange_errors.py    Gate error -> internal categories
    MODIFIED  core/exchange_handler.py   client_class injection (default unchanged)
              core/user_runtime.py       per-user adapter + Gate orphan listings
              core/supply_demand.py      passes the venue to the trade cards
              core/notifier.py           exchange-agnostic trade reporting
              core/alerts.py             Exchange / Leverage / Order / Protected / Fee
              main.py                    offers an adapter only pairs it can trade

  NOT in this deploy, by design: anything under dashboard/ (that would drag in
  the unfinished account system), database/ or tests/, and config.yaml, .env,
  keys or secrets. No schema change: production models.py and db_handler.py are
  byte-identical to local, and a Gate trigger id ('trg-' + 19 digits) fits the
  existing String(64) order-id columns.

  GATE.IO LIVE STAYS DISABLED. The engine's gate is
  exchange_factory.live_execution_enabled(), which needs 'gateio' in
  config.yaml's `live_enabled_exchanges` or in LIVE_ENABLED_EXCHANGES. This
  deploy changes neither, and the preflight proves the answer is False on the
  production config both before and after. Activation is a separate, explicit
  one-line change. MEXC has no adapter and stays off.

  Binance: every new branch is gated on exchange_id == 'gateio', and
  client_class / tradable_market default to the old behaviour. The ONE visible
  change is additive: Binance trade cards gain the shared Exchange / Leverage /
  Order / Protected / Fee rows, because supply_demand.py now passes the venue
  and the notifier must ship with it. Delivery, addressing and every existing
  field are untouched.

  Why both services restart: watcher.sh runs `inotifywait -r` over core/,
  database/, main.py and dashboard/ and restarts tradingbot on any event, so the
  watcher is paused for the whole apply. wsgi.py imports core.notifier, so the
  web loads the reporting modules too - it is restarted FIRST as the canary, and
  the engine only after /login answers 200.

  Default (no switch) = READ-ONLY PREFLIGHT: local hash + test checks, then
  server reads (systemctl, sha256sum, DB SELECTs, Binance GETs) and a compile +
  import smoke test in a /tmp overlay. Nothing is copied, stopped or restarted.

      .\deploy-gateio.ps1            # read-only preflight
      .\deploy-gateio.ps1 -Execute   # preflight, then the deploy window

  Every run writes deploy-logs\<utc>-gateio-<mode>.txt plus the snapshots.
#>
param(
    [string]$HostAlias  = "ubuntu@43.134.185.193",
    [string]$RemoteRoot = "/home/ubuntu/trading-bot",
    [switch]$Execute,
    [string]$Confirmed = '',            # pass 'DEPLOY' to confirm without a prompt
    [ValidateRange(0, 40)][int]$IdleWaitMinutes = 12
)

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

$ReleaseRoot = "scratch/gateio-release/release"

# Order matters on apply: the three NEW modules land first, so that the moment
# user_runtime.py can import them, they are already there.
$NewFiles = @(
    "core/gateio_handler.py"
    "core/exchange_factory.py"
    "core/exchange_errors.py"
)
$ModifiedFiles = @(
    "core/exchange_handler.py"
    "core/user_runtime.py"
    "core/supply_demand.py"
    "core/notifier.py"
    "core/alerts.py"
    "main.py"
)
$Files = $NewFiles + $ModifiedFiles

# The release, built by scratch/gateio-release/make_release.py (CRLF, as
# production holds) and tested by the focused suites below.
$ReleaseSha = @{
    "core/gateio_handler.py"    = "dc4701f784934f9420689978a7cca61310a98e2eaf67585a56cdc971aa63fef0"
    "core/exchange_factory.py"  = "984b7da1808c26ca6bf3781b3a4cf59b106b5055472c07822fb122b4792cb75f"
    "core/exchange_errors.py"   = "c7ccc41544a5e0b230289f2e87bfcc9001fbf2d29b1088cf0ab247b83238b055"
    "core/exchange_handler.py"  = "8e3733494a1d252dfb0e396764bb5debbddec492a367154f64e68ba9c7b8bad6"
    "core/user_runtime.py"      = "d9793bf1efd78a0af42f3fe6fb792bb1a40c3c25f5e44822e0cf1b289cef8c76"
    "core/supply_demand.py"     = "c8b47d01d839c7ca2ca7c63fe6f3d8b1e9170c508c17b2e69498dc66d8d185d9"
    "core/notifier.py"          = "2bca829454783623868f887b2d505f2ed6b64171d1cacb13b80ea2496fa1f97b"
    "core/alerts.py"            = "56f6faf514d3270f1cd32ebe5c71e148882372c7b96631e301ac351e47dbacb2"
    "main.py"                   = "7ea454fc2b60eca28164a4fb0e9fc6da836a33000e57006c7dca3704e16e9b5d"
}
# What production must hold BEFORE the deploy. MISSING = new file, must not exist.
$BaseSha = @{
    "core/gateio_handler.py"    = "MISSING"
    "core/exchange_factory.py"  = "MISSING"
    "core/exchange_errors.py"   = "MISSING"
    "core/exchange_handler.py"  = "8fa05f01b4bb32a5278bdc49a60cc03ad78644a26bc78fe3daa0ef1d701f5da1"
    "core/user_runtime.py"      = "8897c929b632e196212c2d6cc7d11cbc688c57808f6c00f375ae7385baf4f472"
    "core/supply_demand.py"     = "1f43f307c1b4916834ab28545eee60a38325ec29a78dddc5e70fabb3197ab991"
    "core/notifier.py"          = "4b31221ef444cb4c4f96479006b43a09a0edc770dd1cb30423469b6dfd7190fc"
    "core/alerts.py"            = "0e539a5723ba928e0e76cb877b51b75674ca737bab59a5870d8794c56f724cad"
    "main.py"                   = "a4f5da177811e1c8aa7943dd8c4e98406467d7b744442a9d305598244f2d639b"
}
# Focused suites that must pass before anything is sent.
$Suites = @(
    "tests/test_gateio_adapter.py"
    "tests/test_gateio_lifecycle.py"
    "tests/test_gateio_accounts.py"
    "tests/test_exchange_reporting.py"
    "tests/test_gateio_canary_tool.py"
    "tests/test_live_entry_safety.py"
    "tests/test_incident_bracket_lag.py"
    "tests/test_safe_mode.py"
    "tests/test_hardening.py"
    "tests/test_engine_loop_safety.py"
)

$Stamp   = (Get-Date).ToUniversalTime().ToString('yyyyMMdd-HHmmss')
$Mode    = if ($Execute) { 'execute' } else { 'preflight' }
$LogDir  = (Resolve-Path (New-Item -ItemType Directory -Force -Path 'deploy-logs')).Path
$Log     = Join-Path $LogDir "$Stamp-gateio-$Mode.txt"
$Staging = "/home/ubuntu/.deploy-gateio-$Stamp"          # same filesystem, outside the app tree
$Backup  = "/home/ubuntu/.deploy-gateio-backup-$Stamp.tgz"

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
    $cmd = "T=`$(mktemp /tmp/gateio-XXXXXX); echo $b64 | base64 -d > `$T; " +
           "$interpreter `$T; rc=`$?; rm -f `$T; exit `$rc"
    $result = & ssh -o BatchMode=yes -o ConnectTimeout=25 $HostAlias $cmd 2>&1
    if ($LASTEXITCODE -ne 0) { Fail "remote script failed (exit $LASTEXITCODE): $($result -join ' ')" }
    return $result
}
function Hash([string]$path) { (Get-FileHash -Algorithm SHA256 -LiteralPath $path).Hash.ToLower() }
function BomFreeTemp([string]$name, [string]$text) {
    $p = Join-Path $env:TEMP $name
    [IO.File]::WriteAllText($p, ($text -replace "`r`n", "`n"), (New-Object Text.UTF8Encoding $false))
    return $p
}

Say "VIZHI EDGE - Gate.io LIVE execution deploy ($Mode)  $Stamp UTC"
Say "  host $HostAlias   root $RemoteRoot"
Say "  NEW:      $($NewFiles -join ', ')"
Say "  MODIFIED: $($ModifiedFiles -join ', ')"
Say ''

# ---------------------------------------------------------------- 1. local
Say '1. local release checks' 'Cyan'
foreach ($f in $Files) {
    $local = Join-Path $ReleaseRoot $f
    if (-not (Test-Path -LiteralPath $local)) { Fail "release file missing: $local" }
    $h = Hash $local
    if ($h -ne $ReleaseSha[$f]) { Fail "$f : release hash $h does not match the pin $($ReleaseSha[$f])" }
    Ok "$f  $h"
}
Ok "all $($Files.Count) release files match their pinned hashes"

Say '2. focused test suites' 'Cyan'
$total = 0
foreach ($suite in $Suites) {
    $out = & .\.venv\Scripts\python.exe -m pytest $suite -q -p no:cacheprovider 2>&1
    $line = ($out | Select-Object -Last 1)
    if ($LASTEXITCODE -ne 0) { Say ($out | Select-Object -Last 25) 'Red'; Fail "$suite failed" }
    if ($line -match '(\d+) passed') { $total += [int]$matches[1] }
    Say ("  ok    {0,-42} {1}" -f $suite, $line) 'Green'
}
Ok "$total tests passed across $($Suites.Count) suites"

# --------------------------------------------------------------- 3. server
Say '3. server state and target-directory safety (read-only)' 'Cyan'
if ($RemoteRoot -ne '/home/ubuntu/trading-bot') { Fail "unexpected RemoteRoot: $RemoteRoot" }
$probe = (Remote "test -d $RemoteRoot && test -x $RemoteRoot/venv/bin/python && test -f $RemoteRoot/config.yaml && test -d $RemoteRoot/core && echo target_ok") -join ''
if ($probe -ne 'target_ok') { Fail "$RemoteRoot does not look like the production tree" }
Ok "target tree verified: $RemoteRoot (venv, config.yaml, core/ all present)"

foreach ($svc in @('tradingbot', 'tradingbot-watcher', 'signaldeck-web')) {
    $state = (Remote "systemctl is-active $svc") -join ''
    if ($state -ne 'active') { Fail "$svc is $state - expected active" }
    Ok "$svc active"
}
$enginePidBefore = ((Remote "systemctl show -p MainPID --value tradingbot") -join '').Trim()
$webPidBefore    = ((Remote "systemctl show -p MainPID --value signaldeck-web") -join '').Trim()
Ok "engine MainPID $enginePidBefore   web MainPID $webPidBefore"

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

Say '4. pre-deploy snapshot (read-only: DB SELECTs + Binance GETs)' 'Cyan'
$snapBefore = Join-Path $LogDir "$Stamp-gateio-snapshot-before.txt"
$before = RemoteScript 'scratch/guard-release/snapshot.py' "PYTHONDONTWRITEBYTECODE=1 $RemoteRoot/venv/bin/python -B"
$before | Set-Content -LiteralPath $snapBefore -Encoding utf8
Say "  written to $snapBefore"
$before | Where-Object { $_ -match '^(db\.(open_pending_count|api_key_fingerprint|bot_enabled|health_status|paper_mode)|bnc\.(open_order_count|position_count|totalWalletBalance))' } |
    ForEach-Object { Say "    $_" }
if (-not ($before -match '^bnc\.open_order_count=')) { Fail 'the snapshot did not reach Binance' }

Say '5. stage the release and validate it on the server (/tmp overlay, nothing live)' 'Cyan'
Remote "mkdir -p $Staging/core" | Out-Null
foreach ($f in $Files) {
    $local = (Resolve-Path (Join-Path $ReleaseRoot $f)).Path
    & scp -o BatchMode=yes -q $local "${HostAlias}:$Staging/$f"
    if ($LASTEXITCODE -ne 0) { Fail "upload of $f failed" }
}
foreach ($f in $Files) {
    $staged = ((Remote "sha256sum $Staging/$f | cut -d' ' -f1") -join '').Trim()
    if ($staged -ne $ReleaseSha[$f]) { Fail "$f uploaded as $staged, not the pinned release hash" }
}
Ok "all $($Files.Count) files staged in $Staging, hashes verified on the server"

$validate = @"
set -e
cd $RemoteRoot
D=`$(mktemp -d /tmp/gateio-overlay-XXXXXX)
trap 'rm -rf "`$D"' EXIT
cp -r core "`$D"/core
cp -r database "`$D"/database
cp main.py config.yaml "`$D"/
for f in $($Files -join ' '); do cp "$Staging/`$f" "`$D/`$f"; done
export PYTHONDONTWRITEBYTECODE=1 SESSION_KEY_PATH="`$D/.k"
cd "`$D"
PYTHONPATH="`$D:$RemoteRoot" $RemoteRoot/venv/bin/python -B - <<'PY'
import importlib, pathlib, sys
files = '''$($Files -join ' ')'''.split()
for f in files:
    compile(pathlib.Path(f).read_text(encoding='utf-8'), f, 'exec')
print('compile_ok=%d files on python %s' % (len(files), sys.version.split()[0]))
d = str(pathlib.Path('.').resolve())
for m in ('core.exchange_errors', 'core.exchange_factory', 'core.gateio_handler',
          'core.exchange_handler', 'core.user_runtime', 'core.alerts', 'core.notifier'):
    mod = importlib.import_module(m)
    assert mod.__file__.startswith(d), (m, mod.__file__)
    print('import_ok=' + m)
import ccxt, yaml
print('ccxt=' + ccxt.__version__)
from core.gateio_handler import GateioHandler, gate_client_class
from core.exchange_factory import live_execution_enabled
cfg = yaml.safe_load(open('config.yaml', encoding='utf-8'))
print('gate_client_class=' + gate_client_class().__name__)
print('GATE_LIVE_ENABLED=%s' % live_execution_enabled('gateio', cfg))
print('BINANCE_LIVE_ENABLED=%s' % live_execution_enabled('binance', cfg))
print('MEXC_LIVE_ENABLED=%s' % live_execution_enabled('mexc', cfg))
from core.alerts import trade_open
card = trade_open({'pair': 'BTC/USDT', 'side': 'LONG', 'amount': 1, 'entry_price': 100.0,
                   'stop_loss': 95.0, 'take_profit': 110.0, 'strategy': 'supply_demand'},
                  'LIVE', exchange='Binance', leverage=10, order_id='1', protection='ok')
print('binance_card_says_binance=%s' % ('Binance' in card and 'Gate' not in card))
PY
"@
$vfile = BomFreeTemp "gateio-validate-$Stamp.sh" $validate
$vout = RemoteScript $vfile 'bash'
Remove-Item -LiteralPath $vfile -Force
$vout | ForEach-Object { Say "    $_" }
foreach ($needle in @('compile_ok', 'import_ok=core.gateio_handler', 'import_ok=core.user_runtime',
                      'GATE_LIVE_ENABLED=False', 'BINANCE_LIVE_ENABLED=True',
                      'MEXC_LIVE_ENABLED=False', 'binance_card_says_binance=True')) {
    if (-not ($vout -match [regex]::Escape($needle))) { Fail "validation did not report: $needle" }
}
Ok 'the staged release compiles and imports on the server interpreter'
Ok 'Gate.io LIVE is DISABLED under the production config; Binance unaffected; MEXC off'

if (-not $Execute) {
    Remote "rm -rf $Staging" | Out-Null
    Say ''
    Say 'PREFLIGHT COMPLETE - nothing was copied, stopped or restarted.' 'Yellow'
    Say "  backup would be:  $Backup"
    Say "  restart sequence: pause watcher -> apply -> signaldeck-web (canary, /login 200)"
    Say "                    -> ONE tradingbot restart at an idle point -> resume watcher"
    Say "  rollback:         restore the 6 modified files from the backup, DELETE the 3 new"
    Say "                    files, restart signaldeck-web and tradingbot"
    Say "Log: $Log"
    Say 'To deploy:  .\deploy-gateio.ps1 -Execute' 'Yellow'
    exit 0
}

# -------------------------------------------------------------- 6. execute
Say ''
Say '6. DEPLOY WINDOW' 'Magenta'
$confirm = if ($Confirmed) { $Confirmed } else { Read-Host 'Type DEPLOY to apply Gate.io live execution' }
if ($confirm -ne 'DEPLOY') { Remote "rm -rf $Staging" | Out-Null; Fail 'not confirmed' }
Say '  confirmed: DEPLOY'

try {
    Say '  6a. backup of the 6 modified files (the 3 new ones are absent by design)' 'Cyan'
    Remote "cd $RemoteRoot && tar czf $Backup $($ModifiedFiles -join ' ') && sha256sum $Backup | cut -d' ' -f1" |
        ForEach-Object { Say "    backup $Backup  sha256 $_" }
    $inBackup = ((Remote "tar tzf $Backup | sort | tr '\n' ' '") -join '').Trim()
    Say "    contains: $inBackup"
    foreach ($f in $ModifiedFiles) {
        if ($inBackup -notlike "*$f*") { Fail "the backup does not contain $f" }
    }
    Ok 'backup verified'

    Say '  6b. pause the watcher (dead-man timer restarts it in 20 min if this machine disappears)' 'Cyan'
    Remote "nohup setsid bash -c 'sleep 1200; systemctl is-active tradingbot-watcher >/dev/null || sudo systemctl start tradingbot-watcher' >/dev/null 2>&1 & echo armed" |
        ForEach-Object { Say "    dead-man timer $_" }
    Remote "sudo systemctl stop tradingbot-watcher; systemctl is-active tradingbot-watcher || true" |
        ForEach-Object { Say "    watcher now: $_" }
    if (((Remote "systemctl is-active tradingbot-watcher || true") -join '') -eq 'active') {
        Fail 'the watcher is still active - refusing to copy'
    }
    Ok 'watcher paused - no file event can restart the engine during the apply'

    Say '  6c. apply by atomic rename (new modules first), preserving mode' 'Cyan'
    foreach ($f in $Files) {
        if ($BaseSha[$f] -eq 'MISSING') {
            Remote "chmod --reference=$RemoteRoot/core/exchange_rules.py $Staging/$f && mv -f $Staging/$f $RemoteRoot/$f" | Out-Null
        } else {
            Remote "chmod --reference=$RemoteRoot/$f $Staging/$f && mv -f $Staging/$f $RemoteRoot/$f" | Out-Null
        }
        $live = ((Remote "sha256sum $RemoteRoot/$f | cut -d' ' -f1") -join '').Trim()
        if ($live -ne $ReleaseSha[$f]) { Fail "$f is $live after the move, not the release hash" }
        Ok "$f applied, live hash == release"
    }
    Remote "cd $RemoteRoot && $RemoteRoot/venv/bin/python -m py_compile $($Files -join ' ') && echo bytecode_ok" |
        ForEach-Object { Say "    $_" }

    Say '  6d. restart the WEB first (canary) - the engine is still on its old code' 'Cyan'
    Remote "sudo systemctl restart signaldeck-web && sleep 6 && systemctl is-active signaldeck-web" |
        ForEach-Object { Say "    web now: $_" }
    $code = ((Remote "curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:5000/login") -join '').Trim()
    if ($code -ne '200') { Fail "/login returned $code after the web restart - STOPPING, the engine is untouched" }
    Ok "/login 200 - the new reporting modules import cleanly in a live process"
    $webPidAfter = ((Remote "systemctl show -p MainPID --value signaldeck-web") -join '').Trim()
    Ok "web restarted (MainPID $webPidBefore -> $webPidAfter)"
    if (((Remote "systemctl show -p MainPID --value tradingbot") -join '').Trim() -ne $enginePidBefore) {
        Fail 'the engine restarted unexpectedly during the web canary'
    }
    Ok "engine still on its old code (MainPID $enginePidBefore)"

    Say "  6e. wait for an idle point, then ONE tradingbot restart (up to $IdleWaitMinutes min)" 'Cyan'
    $deadline = (Get-Date).AddMinutes($IdleWaitMinutes)
    $idle = $false
    while ((Get-Date) -lt $deadline) {
        $tail = (Remote "journalctl -u tradingbot --no-pager -n 3 --since '-70 sec' | tail -3") -join "`n"
        if ($tail -match 'Sleeping for ([0-9.]+)s') {
            $secs = [double]$matches[1]
            if ($secs -ge 8) { Say "    engine is sleeping for ${secs}s - restarting now"; $idle = $true; break }
        }
        Start-Sleep -Seconds 5
    }
    if (-not $idle) {
        Say '    no idle window found in time. The files are applied and the web is on the new' 'Yellow'
        Say '    code; the engine still runs the old code until it is restarted. Re-run with' 'Yellow'
        Say '    -Execute later, or restart it by hand at an idle point:' 'Yellow'
        Say "      ssh $HostAlias `"sudo systemctl restart tradingbot`"" 'Yellow'
        Fail 'no idle window for the engine restart'
    }
    Remote "sudo systemctl restart tradingbot && sleep 10 && systemctl is-active tradingbot" |
        ForEach-Object { Say "    engine now: $_" }
    $enginePidAfter = ((Remote "systemctl show -p MainPID --value tradingbot") -join '').Trim()
    if ($enginePidAfter -eq $enginePidBefore) { Fail 'the engine did not actually restart' }
    Ok "engine restarted (MainPID $enginePidBefore -> $enginePidAfter)"

    Say '  6f. prove the engine is cycling on the new code' 'Cyan'
    $cycled = $false
    for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep -Seconds 10
        $tail = (Remote "journalctl -u tradingbot --no-pager -n 40 --since '-4 min' | tail -40") -join "`n"
        if ($tail -match 'Cycle finished in') { $cycled = $true; break }
    }
    if (-not $cycled) { Fail 'the engine did not complete a cycle after the restart' }
    Ok 'a full cycle completed after the restart'
    $errs = (Remote "journalctl -u tradingbot --no-pager --since '-4 min' | grep -ciE 'traceback|ERROR' || true") -join ''
    Say "    error/traceback lines since the restart: $errs"
    Remote "journalctl -u tradingbot --no-pager --since '-4 min' | grep -iE 'gateio|SAFE|no usable API key|Traceback' | tail -8 || true" |
        ForEach-Object { Say "    $_" }

    Say '  6g. resume the watcher and prove it does not restart the engine' 'Cyan'
    Remote "sudo systemctl start tradingbot-watcher && sleep 8 && systemctl is-active tradingbot-watcher" |
        ForEach-Object { Say "    watcher now: $_" }
    if (((Remote "systemctl show -p MainPID --value tradingbot") -join '').Trim() -ne $enginePidAfter) {
        Fail 'the watcher restarted the engine again'
    }
    Ok "engine still MainPID $enginePidAfter after the watcher resumed"

    Say '  6h. post-deploy snapshot, comparison, and the LIVE gate' 'Cyan'
    Start-Sleep -Seconds 20
    $snapAfter = Join-Path $LogDir "$Stamp-gateio-snapshot-after.txt"
    $after = RemoteScript 'scratch/guard-release/snapshot.py' "PYTHONDONTWRITEBYTECODE=1 $RemoteRoot/venv/bin/python -B"
    $after | Set-Content -LiteralPath $snapAfter -Encoding utf8
    Say "    written to $snapAfter"
    $expected = @('engine.last_cycle', 'db.audit_count')
    $b = @{}; $before | ForEach-Object { if ($_ -match '^([^=]+)=(.*)$') { $b[$matches[1]] = $matches[2] } }
    $a2 = @{}; $after | ForEach-Object { if ($_ -match '^([^=]+)=(.*)$') { $a2[$matches[1]] = $matches[2] } }
    $drift = @()
    foreach ($k in ($b.Keys + $a2.Keys | Sort-Object -Unique)) {
        if ($b[$k] -ne $a2[$k]) { $drift += "$k : '$($b[$k])' -> '$($a2[$k])'" }
    }
    foreach ($d in $drift) { Say "    changed: $d" 'Yellow' }
    $unexpected = $drift | Where-Object {
        $k = ($_ -split ' : ')[0]
        ($expected -notcontains $k) -and ($k -notmatch '^(db\.row\.|bnc\.(order|position)\.)')
    }
    if ($unexpected) {
        foreach ($u in $unexpected) { Say "    REVIEW: $u" 'Yellow' }
        Say '    NOTE: the engine trades while this runs, so rows/orders/positions may move.' 'Yellow'
        Say '    Credential, mode and health fields must NOT move - checked below.' 'Yellow'
    }
    foreach ($k in @('db.api_key_fingerprint', 'db.api_secret_fingerprint', 'db.api_verified',
                     'db.paper_mode', 'db.bot_enabled', 'db.health_status')) {
        if ($b[$k] -ne $a2[$k]) { Fail "Binance user 1 changed: $k '$($b[$k])' -> '$($a2[$k])'" }
        Ok "user 1 $k unchanged ($($a2[$k]))"
    }

    $gate = @"
import os, sys, yaml
sys.path.insert(0, '$RemoteRoot'); os.chdir('$RemoteRoot')
from core.exchange_factory import live_execution_enabled
cfg = yaml.safe_load(open('config.yaml', encoding='utf-8'))
print('GATE_LIVE_ENABLED=%s' % live_execution_enabled('gateio', cfg))
print('BINANCE_LIVE_ENABLED=%s' % live_execution_enabled('binance', cfg))
print('MEXC_LIVE_ENABLED=%s' % live_execution_enabled('mexc', cfg))
print('live_enabled_exchanges_in_config=%r' % cfg.get('live_enabled_exchanges'))
print('LIVE_ENABLED_EXCHANGES_env=%r' % os.environ.get('LIVE_ENABLED_EXCHANGES'))
"@
    $gfile = BomFreeTemp "gateio-gate-$Stamp.py" $gate
    $gout = RemoteScript $gfile "PYTHONDONTWRITEBYTECODE=1 $RemoteRoot/venv/bin/python -B"
    Remove-Item -LiteralPath $gfile -Force
    $gout | ForEach-Object { Say "    $_" }
    if (-not ($gout -match 'GATE_LIVE_ENABLED=False')) { Fail 'Gate.io LIVE is not disabled after the deploy' }
    Ok 'Gate.io LIVE remains DISABLED (activation is a separate, explicit config change)'

    Say ''
    Say 'DEPLOY COMPLETE.' 'Green'
    Say "  backup:  $Backup (on the server)"
    Say '  rollback (run by hand, only if needed):' 'Yellow'
    Say "    ssh $HostAlias `"sudo systemctl stop tradingbot-watcher`"" 'Yellow'
    Say "    ssh $HostAlias `"cd $RemoteRoot && tar xzf $Backup && rm -f $($NewFiles -join ' ') && sha256sum $($ModifiedFiles -join ' ')`"" 'Yellow'
    Say "    ssh $HostAlias `"sudo systemctl restart signaldeck-web && sudo systemctl restart tradingbot && sudo systemctl start tradingbot-watcher`"" 'Yellow'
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
