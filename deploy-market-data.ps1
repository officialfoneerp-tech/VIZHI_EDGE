<#
  VIZHI EDGE - controlled deploy: PER-EXCHANGE MARKET DATA (engine, 1 file).

  Ships ONLY main.py, and only if it matches the SHA-256 pinned below.

    MODIFIED  main.py   Market data is now sourced from the exchange each USER
                        actually trades on. The platform's own exchange keeps
                        its full universe and its 5 fetch workers, and a user on
                        that exchange receives the SAME dict object as before -
                        the Binance path is preserved by identity, not rewritten.
                        A user on another venue (Gate.io) gets that venue's own
                        candles, capped at NON_PLATFORM_MARKET_PAIR_CAP = 150
                        pairs drawn in platform-ranking order from the
                        intersection with what the venue can trade, fetched with
                        NON_PLATFORM_MARKET_WORKERS = 2 because Gate throttles
                        at 5 (measured: 49 of 150 pairs TOO_MANY_REQUESTS).

  WHY: on 2026-10-03 ONE/USDT traded 0.0027026 on Binance and 0.002294 on Gate -
  18% apart. User 24's Gate position carried Binance-derived entry/stop/target,
  and the dashboard showed the Binance price against a Gate position. Levels
  from one venue's book mean nothing in another's.

  NOT in this deploy, by design: dashboard/app.py (Patch B, the per-venue
  position price, ships separately), config.yaml, .env, any core/ or strategy
  file, and anything about risk, margin or LIVE flags.

  DEAD-MAN LOCK (fixes the overlap bug that aborted the 2026-10-02 deploy):
  attempt #1 died after pausing the watcher and left a 20-minute timer armed;
  attempt #2 then paused the watcher and stalled, and #1's timer resumed the
  watcher inside #2's apply window - so the watcher saw the renames and
  restarted the engine mid-apply. Now:
    * the run claims /home/ubuntu/.deploy-watcher.lock ATOMICALLY (mkdir) and
      writes its own token into it; a second run cannot claim it and aborts;
    * the dead-man timer carries that token and starts the watcher after 20
      minutes ONLY IF the lock still holds ITS token. A superseded timer does
      nothing at all;
    * the run resumes the watcher itself and releases the lock only while it
      still owns it. Fail closed everywhere: no token, no action.

  Default (no switch) = READ-ONLY PREFLIGHT. Nothing is copied, stopped or
  restarted. Add -Execute -Confirmed DEPLOY to apply.

      .\deploy-market-data.ps1
      .\deploy-market-data.ps1 -Execute -Confirmed DEPLOY

  Every run writes deploy-logs\<utc>-market-data-<mode>.txt plus the snapshots.
#>
param(
    [string]$HostAlias  = "ubuntu@43.134.185.193",
    [string]$RemoteRoot = "/home/ubuntu/trading-bot",
    [switch]$Execute,
    [string]$Confirmed = '',
    [switch]$TakeOverStaleLock,                  # explicit operator action only
    [string]$WebUrl = "http://127.0.0.1:5000"
)

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

$Files = @("main.py")
$ReleaseRoot = "scratch/market-data-release/release"

$ReleaseSha = @{ "main.py" = "58861712c431b82920498188a7e21d68b85b4fca1d891ba104dfc1375e858928" }
$BaseSha    = @{ "main.py" = "7ea454fc2b60eca28164a4fb0e9fc6da836a33000e57006c7dca3704e16e9b5d" }

# Files that must NOT move in this deploy.
$MustNotChange = @("dashboard/app.py", "config.yaml", ".env", "core/supply_demand.py",
                   "core/supply_demand_pro.py", "core/gateio_handler.py",
                   "core/exchange_factory.py", "database/models.py")
$MustStayAbsent = @("dashboard/accounts.py")

$Suites = @("tests")                              # the whole main suite: 840 + 1 skipped
$ReleaseTree   = "scratch/market-data-release/test-tree"
$ReleaseSuites = @("tests")                       # 65 against the released dashboard bytes

$Stamp   = (Get-Date).ToUniversalTime().ToString('yyyyMMdd-HHmmss')
$Mode    = if ($Execute) { 'execute' } else { 'preflight' }
$LogDir  = (Resolve-Path (New-Item -ItemType Directory -Force -Path 'deploy-logs')).Path
$Log     = Join-Path $LogDir "$Stamp-market-data-$Mode.txt"
$Staging = "/home/ubuntu/.deploy-market-data-$Stamp"
$Backup  = "/home/ubuntu/.deploy-market-data-backup-$Stamp.tgz"
$LockDir = "/home/ubuntu/.deploy-watcher.lock"
$Token   = "market-data-$Stamp"
$DeadManSeconds = 1200                            # 20 minutes, as before

function Say([string]$text, [string]$colour = 'Gray') {
    Write-Host $text -ForegroundColor $colour
    # A transient handle clash on the log must never fail a deploy, and must
    # never be mistaken for a deploy failure: retry briefly, then give up on
    # the log line only.
    foreach ($try in 1..5) {
        try { Add-Content -Path $Log -Value $text -Encoding utf8; return }
        catch { Start-Sleep -Milliseconds 120 }
    }
}
function Fail([string]$why) { Say "FAIL: $why" 'Red'; throw $why }
function Ok([string]$what)  { Say "  ok    $what" 'Green' }

function Remote([string]$command) {
    $result = & ssh -o BatchMode=yes -o ConnectTimeout=30 $HostAlias $command 2>&1
    if ($LASTEXITCODE -ne 0) { Fail "ssh failed (exit $LASTEXITCODE): $($result -join ' ')" }
    return $result
}
function RemoteScript([string]$localPath, [string]$interpreter) {
    $b64 = [Convert]::ToBase64String([IO.File]::ReadAllBytes($localPath))
    $cmd = "T=`$(mktemp /tmp/mktdata-XXXXXX); echo $b64 | base64 -d > `$T; " +
           "$interpreter `$T; rc=`$?; rm -f `$T; exit `$rc"
    $result = & ssh -o BatchMode=yes -o ConnectTimeout=30 $HostAlias $cmd 2>&1
    if ($LASTEXITCODE -ne 0) { Fail "remote script failed (exit $LASTEXITCODE): $($result -join ' ')" }
    return $result
}
function Hash([string]$path) { (Get-FileHash -Algorithm SHA256 -LiteralPath $path).Hash.ToLower() }

Say "VIZHI EDGE - per-exchange market data deploy ($Mode)  $Stamp UTC"
Say "  host $HostAlias   root $RemoteRoot"
Say "  file  : main.py"
Say "  token : $Token"
Say ''

# ---------------------------------------------------------------- 1. local
Say '1. local release checks' 'Cyan'
foreach ($f in $Files) {
    $local = Join-Path $ReleaseRoot $f
    if (-not (Test-Path -LiteralPath $local)) { Fail "release file missing: $local" }
    $h = Hash $local
    if ($h -ne $ReleaseSha[$f]) { Fail "$f : release hash $h does not match the pin $($ReleaseSha[$f])" }
    Ok "$f  $h  ($((Get-Item $local).Length) bytes)"
}
$baseLocal = Hash "scratch/market-data-release/base/main.py"
if ($baseLocal -ne $BaseSha['main.py']) { Fail "the release base is not the deployed main.py ($baseLocal)" }
Ok 'release built from the exact production bytes'

Say '   the three knobs this deploy is about' 'Cyan'
$rel = Get-Content (Join-Path $ReleaseRoot 'main.py') -Raw
foreach ($needle in @('NON_PLATFORM_MARKET_PAIR_CAP = 150',
                      'NON_PLATFORM_MARKET_WORKERS = 2',
                      'def build_market(src, pairs, workers=5):',
                      'workers=NON_PLATFORM_MARKET_WORKERS')) {
    if ($rel -notmatch [regex]::Escape($needle)) { Fail "release main.py is missing: $needle" }
    Ok $needle
}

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
Ok "$total tests passed (main suite + the released-bytes tree)"

# --------------------------------------------------------------- 3. server
Say '3. server state (read-only)' 'Cyan'
if ($RemoteRoot -ne '/home/ubuntu/trading-bot') { Fail "unexpected RemoteRoot: $RemoteRoot" }
$probe = (Remote "test -d $RemoteRoot && test -x $RemoteRoot/venv/bin/python && test -f $RemoteRoot/main.py && echo target_ok || echo target_bad") -join ''
if ($probe -ne 'target_ok') { Fail "$RemoteRoot does not look like the production tree" }
Ok "target tree verified"

foreach ($svc in @('tradingbot', 'tradingbot-watcher', 'signaldeck-web')) {
    $state = (Remote "systemctl is-active $svc || true") -join ''
    if ($state -ne 'active') { Fail "$svc is $state - expected active" }
    Ok "$svc active"
}
$enginePidBefore  = ((Remote "systemctl show -p MainPID --value tradingbot") -join '').Trim()
$watcherPidBefore = ((Remote "systemctl show -p MainPID --value tradingbot-watcher") -join '').Trim()
$webPidBefore     = ((Remote "systemctl show -p MainPID --value signaldeck-web") -join '').Trim()
Ok "engine $enginePidBefore   watcher $watcherPidBefore   web $webPidBefore"

$watchScope = (Remote "cat $RemoteRoot/watcher.sh | tr -d '\n'") -join ''
if ($watchScope -notmatch 'main\.py') { Fail 'watcher.sh no longer watches main.py - re-check the pause plan' }
Ok 'watcher.sh watches main.py: it WILL be paused for the apply'

Say '   production file versions' 'Cyan'
foreach ($f in $Files) {
    $live = ((Remote "sha256sum $RemoteRoot/$f 2>/dev/null | cut -d' ' -f1") -join '').Trim()
    if (-not $live) { Fail "$f is missing on the server" }
    if ($live -eq $ReleaseSha[$f]) { Fail "$f is ALREADY the release - nothing to do" }
    if ($live -ne $BaseSha[$f])   { Fail "$f on the server is $live, not the expected $($BaseSha[$f])" }
    Ok "$f holds exactly the expected production bytes"
}
Say '   files this deploy must NOT touch' 'Cyan'
$frozen = @{}
foreach ($f in $MustNotChange) {
    $h = ((Remote "sha256sum $RemoteRoot/$f 2>/dev/null | cut -d' ' -f1") -join '').Trim()
    if (-not $h) { Fail "$f is missing on the server" }
    $frozen[$f] = $h
    Ok ("{0,-30} {1}" -f $f, $h.Substring(0, 16))
}
foreach ($f in $MustStayAbsent) {
    if (((Remote "test -e $RemoteRoot/$f && echo yes || echo no") -join '') -ne 'no') {
        Fail "$f exists on the server - the unfinished account system must not be there"
    }
    Ok "$f absent"
}

Say '   the deploy lock' 'Cyan'
$lockHolder = ((Remote "cat $LockDir/token 2>/dev/null || true") -join '').Trim()
if ($lockHolder) {
    $lockWhen = ((Remote "stat -c %y $LockDir 2>/dev/null || true") -join '').Trim()
    Say "    lock HELD by '$lockHolder' since $lockWhen" 'Yellow'
    if (-not $TakeOverStaleLock) {
        Fail "another deployment holds the watcher lock ('$lockHolder'). Confirm it is dead, then re-run with -TakeOverStaleLock."
    }
    Say '    -TakeOverStaleLock given: this run will replace that token' 'Yellow'
} else {
    Ok 'no deployment holds the watcher lock'
}
# The [s]leep bracket trick stops the probe matching its own command line -
# pgrep -f 'deploy dead-man' counted the ssh process running the check itself.
$pendingTimers = ((Remote "ps -eo cmd | grep -c '[s]leep 1200' || true") -join '').Trim()
Ok "pending dead-man timers: $pendingTimers (a superseded one cannot act: its token will not match)"

Say '4. User 24 / User 1 / LIVE flags (read-only)' 'Cyan'
$state = RemoteScript 'scratch/market-data-release/preflight_state.py' "cd $RemoteRoot && PYTHONDONTWRITEBYTECODE=1 $RemoteRoot/venv/bin/python -B"
$state | ForEach-Object { Say "    $_" }
foreach ($need in @('u24.paper_mode=0', 'u24.bot_enabled=1', 'u24.strategy=supply_demand_pro',
                    'u24.exchange=gateio', 'u24.open_rows=0', 'gate.flat=True',
                    'live.gateio=True', 'live.binance=True', 'live.mexc=False',
                    'u1.health=READY')) {
    if (-not ($state -match [regex]::Escape($need))) { Fail "preflight state check missing or wrong: $need" }
}
Ok 'user 24 Gate+pro+REAL+running and flat; user 1 READY; LIVE flags as required'

Say '5. pre-deploy snapshot (read-only DB SELECTs + Binance GETs)' 'Cyan'
$snapBefore = Join-Path $LogDir "$Stamp-market-data-snapshot-before.txt"
$before = RemoteScript 'scratch/guard-release/snapshot.py' "PYTHONDONTWRITEBYTECODE=1 $RemoteRoot/venv/bin/python -B"
$before | Set-Content -LiteralPath $snapBefore -Encoding utf8
$before | Where-Object { $_ -match '^(db\.(api_key_fingerprint|paper_mode|bot_enabled|health_status|open_pending_count)|bnc\.(canTrade|open_order_count|position_count|totalWalletBalance))' } |
    ForEach-Object { Say "    $_" }
Say "  written to $snapBefore"

Say '6. stage and validate on the server (/tmp overlay, nothing live)' 'Cyan'
$left = ((Remote "ls -d /home/ubuntu/.deploy-market-data-2* 2>/dev/null | wc -l") -join '').Trim()
if ($left -ne '0') { Remote "rm -rf /home/ubuntu/.deploy-market-data-2*" | Out-Null; Say "    cleaned $left leftover staging dir(s)" }
Remote "mkdir -p $Staging" | Out-Null
foreach ($f in $Files) {
    $src = (Resolve-Path (Join-Path $ReleaseRoot $f)).Path
    & scp -o BatchMode=yes -q "$src" "${HostAlias}:$Staging/$f"
    if ($LASTEXITCODE -ne 0) { Fail "upload of $f failed" }
    $remoteHash = ((Remote "sha256sum $Staging/$f | cut -d' ' -f1") -join '').Trim()
    if ($remoteHash -ne $ReleaseSha[$f]) { Fail "$f uploaded as $remoteHash, not the pin" }
}
Ok "staged in $Staging, hash verified on the server"

$validate = @"
set -e
cd $RemoteRoot
D=`$(mktemp -d /tmp/mktdata-overlay-XXXXXX)
trap 'rm -rf "`$D"' EXIT
cp -r core database dashboard "`$D"/
cp wsgi.py config.yaml "`$D"/
cp $Staging/main.py "`$D"/main.py
export PYTHONDONTWRITEBYTECODE=1 SESSION_KEY_PATH="`$D/.k"
cd "`$D"
PYTHONPATH="`$D" $RemoteRoot/venv/bin/python -B - <<'PY'
import importlib.util, pathlib, sys
compile(pathlib.Path('main.py').read_text(encoding='utf-8'), 'main.py', 'exec')
print('compile_ok=1 on python %s' % sys.version.split()[0])
spec = importlib.util.spec_from_file_location('m', 'main.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
print('cap=%s' % m.NON_PLATFORM_MARKET_PAIR_CAP)
print('workers=%s' % m.NON_PLATFORM_MARKET_WORKERS)
assert m.NON_PLATFORM_MARKET_PAIR_CAP == 150, m.NON_PLATFORM_MARKET_PAIR_CAP
assert m.NON_PLATFORM_MARKET_WORKERS == 2, m.NON_PLATFORM_MARKET_WORKERS
assert callable(m.trading_loop) and callable(m.load_config)
import inspect
src = inspect.getsource(m.trading_loop)
assert 'def build_market(src, pairs, workers=5):' in src, 'platform worker default changed'
assert 'market = build_market(exchange, trading_pairs)' in src, 'platform build changed'
assert 'workers=NON_PLATFORM_MARKET_WORKERS' in src
print('engine_imports=True')
PY
"@
$vp = Join-Path $env:TEMP "mktdata-validate-$Stamp.sh"
[IO.File]::WriteAllText($vp, ($validate -replace "`r`n", "`n"), (New-Object Text.UTF8Encoding $false))
$checks = RemoteScript $vp 'bash'
$checks | ForEach-Object { Say "    $_" }
foreach ($need in @('compile_ok=1', 'cap=150', 'workers=2', 'engine_imports=True')) {
    if (-not ($checks -match [regex]::Escape($need))) { Fail "overlay check missing: $need" }
}
Ok 'the new main.py compiles and imports on the production interpreter'

if (-not $Execute) {
    Remote "rm -rf $Staging" | Out-Null
    Say ''
    Say 'PREFLIGHT PASSED - nothing was copied, stopped or restarted.' 'Green'
    Say 'To deploy:  .\deploy-market-data.ps1 -Execute -Confirmed DEPLOY' 'Yellow'
    Say "log: $Log"
    return
}

# -------------------------------------------------------------- 7. execute
Say ''
Say '7. DEPLOY WINDOW' 'Yellow'
Say '  claim lock -> pause watcher (tokenised dead-man) -> apply main.py ->'
Say '  ONE tradingbot restart at an idle point -> resume watcher -> release lock.'
Say '  The web is NOT restarted: wsgi.py does not import main.py.'
if ($Confirmed -ne 'DEPLOY') {
    $answer = Read-Host "  type DEPLOY to proceed"
    if ($answer -ne 'DEPLOY') { Say 'aborted by operator' 'Yellow'; Remote "rm -rf $Staging" | Out-Null; return }
}

$lockOwned = $false
try {
    Say '  7a. claim the deploy lock (atomic)' 'Cyan'
    # Windows PowerShell 5.1 has no if-expression: assign in two steps.
    $takeover = '0'
    if ($TakeOverStaleLock) { $takeover = '1' }
    $claim = (RemoteScript 'scratch/market-data-release/lock_claim.sh' "TOKEN=$Token LOCKDIR=$LockDir TAKEOVER=$takeover bash") -join ' '
    Say "    $claim"
    if ($claim -notmatch 'lock=claimed') { Fail "could not claim the watcher lock: $claim" }
    $lockOwned = $true
    $held = ((Remote "cat $LockDir/token") -join '').Trim()
    if ($held -ne $Token) { Fail "lock token mismatch after claim: '$held'" }
    Ok "lock held with token $Token"

    Say '  7b. backup main.py' 'Cyan'
    Remote "cd $RemoteRoot && tar czf $Backup main.py && sha256sum $Backup | cut -d' ' -f1" |
        ForEach-Object { Say "    backup $Backup  sha256 $_" }
    if (((Remote "tar tzf $Backup | tr -d '\n'") -join '').Trim() -ne 'main.py') { Fail 'backup does not contain main.py' }
    Ok 'backup verified'

    Say '  7c. pause the watcher and arm the TOKENISED dead-man' 'Cyan'
    $pause = RemoteScript 'scratch/market-data-release/watcher_pause.sh' "TOKEN=$Token LOCKDIR=$LockDir DEADMAN=$DeadManSeconds bash"
    $pause | ForEach-Object { Say "    $_" }
    if (-not ($pause -match 'deadman_armed')) { Fail 'the dead-man timer was not armed' }
    if (((Remote "systemctl is-active tradingbot-watcher || true") -join '') -eq 'active') {
        Fail 'the watcher is still active - refusing to copy'
    }
    Ok 'watcher paused'

    Say '  7d. apply main.py by atomic rename' 'Cyan'
    Remote "chmod 644 $Staging/main.py && mv -f $Staging/main.py $RemoteRoot/main.py" | Out-Null
    $live = ((Remote "sha256sum $RemoteRoot/main.py | cut -d' ' -f1") -join '').Trim()
    if ($live -ne $ReleaseSha['main.py']) { Fail "main.py landed as $live, not $($ReleaseSha['main.py'])" }
    Ok "main.py  $live"
    $midPid = ((Remote "systemctl show -p MainPID --value tradingbot") -join '').Trim()
    if ($midPid -ne $enginePidBefore) { Fail "the engine restarted during the apply ($enginePidBefore -> $midPid)" }
    Ok "engine untouched during the apply (MainPID $midPid)"
    foreach ($f in $MustNotChange) {
        $h = ((Remote "sha256sum $RemoteRoot/$f | cut -d' ' -f1") -join '').Trim()
        if ($h -ne $frozen[$f]) { Fail "$f changed during the apply" }
    }
    Ok "all $($MustNotChange.Count) frozen files unchanged"

    Say '  7e. ONE restart at an idle point' 'Cyan'
    $idle = $null
    foreach ($try in 1..24) {
        $line = ((Remote "sudo journalctl -u tradingbot -n 1 --no-pager | tail -1") -join '')
        if ($line -match 'Sleeping for') { $idle = $line; break }
        Remote "sleep 5" | Out-Null
    }
    if (-not $idle) { Fail 'no idle point seen in ~2 minutes - nothing restarted' }
    Say "    IDLE: $idle"
    $mark = ((Remote "date '+%Y-%m-%d %H:%M:%S'") -join '').Trim()
    Remote "sudo systemctl restart tradingbot" | Out-Null
    $state2 = ''
    foreach ($try in 1..8) {
        Remote "sleep 5" | Out-Null
        $state2 = ((Remote "systemctl is-active tradingbot || true") -join '').Trim()
        if ($state2 -eq 'active') { break }
    }
    if ($state2 -ne 'active') { Fail "tradingbot is '$state2' after the restart" }
    $enginePidAfter = ((Remote "systemctl show -p MainPID --value tradingbot") -join '').Trim()
    Ok "engine MainPID $enginePidBefore -> $enginePidAfter   Result=$((Remote "systemctl show -p Result --value tradingbot") -join '')"
    $starts = ((Remote "sudo journalctl -u tradingbot --since '$mark' --no-pager | grep -c 'Started Crypto Trading Bot' || true") -join '').Trim()
    if ($starts -ne '1') { Fail "expected exactly 1 engine start since the mark, saw $starts" }
    Ok 'exactly one restart'

    Say '  7f. startup health' 'Cyan'
    $boot = Remote "sudo journalctl -u tradingbot --since '$mark' --no-pager | tail -40"
    $boot | ForEach-Object { Say "    $_" }
    if ($boot -match 'Traceback') { Fail 'traceback during startup' }
    if ($boot -match 'SAFE MODE|safe_mode_trigger') { Fail 'a SAFE latch appeared at startup' }
    Ok 'no traceback, no SAFE latch'

    Say '  7g. resume the watcher and release the lock' 'Cyan'
    $resume = RemoteScript 'scratch/market-data-release/watcher_resume.sh' "TOKEN=$Token LOCKDIR=$LockDir bash"
    $resume | ForEach-Object { Say "    $_" }
    if (-not ($resume -match 'watcher_state=active')) {
        Fail 'the watcher did not come back - start it by hand before leaving'
    }
    if (-not ($resume -match 'lock=released')) { Fail "the lock was not released: $resume" }
    $lockOwned = $false
    $pidNow = ((Remote "systemctl show -p MainPID --value tradingbot") -join '').Trim()
    if ($pidNow -ne $enginePidAfter) { Fail "the engine restarted again ($enginePidAfter -> $pidNow)" }
    Ok "engine still $pidNow after the watcher resumed - no second restart"

    Say '  7h. post-deploy verification' 'Cyan'
    $after = RemoteScript 'scratch/market-data-release/preflight_state.py' "cd $RemoteRoot && PYTHONDONTWRITEBYTECODE=1 $RemoteRoot/venv/bin/python -B"
    $after | ForEach-Object { Say "    $_" }
    foreach ($need in @('u24.paper_mode=0', 'u24.bot_enabled=1', 'u24.strategy=supply_demand_pro',
                        'u24.exchange=gateio', 'live.gateio=True', 'live.binance=True',
                        'live.mexc=False', 'u1.health=READY')) {
        if (-not ($after -match [regex]::Escape($need))) { Fail "post-deploy state check failed: $need" }
    }
    Say '    waiting for the first Gate market build to appear in the log...'
    $gateLine = $null
    foreach ($try in 1..30) {
        $hit = Remote "sudo journalctl -u tradingbot --since '$mark' --no-pager | grep 'Market data for gateio' | tail -1 || true"
        if ($hit -and ($hit -join '').Trim()) { $gateLine = ($hit -join '').Trim(); break }
        Remote "sleep 10" | Out-Null
    }
    if ($gateLine) { Ok "Gate market build: $gateLine" }
    else { Say '    WARNING: no "Market data for gateio" line yet - check manually' 'Yellow' }

    $snapAfter = Join-Path $LogDir "$Stamp-market-data-snapshot-after.txt"
    (RemoteScript 'scratch/guard-release/snapshot.py' "PYTHONDONTWRITEBYTECODE=1 $RemoteRoot/venv/bin/python -B") |
        Set-Content -LiteralPath $snapAfter -Encoding utf8
    Say "    after-snapshot written to $snapAfter"

    Remote "rm -rf $Staging" | Out-Null
    Say ''
    Say 'DEPLOY COMPLETE' 'Green'
    Say "  main.py   : $($ReleaseSha['main.py'])"
    Say "  engine    : $enginePidBefore -> $enginePidAfter (one restart)"
    Say "  watcher   : $watcherPidBefore -> $((Remote "systemctl show -p MainPID --value tradingbot-watcher") -join '')"
    Say "  web       : $webPidBefore (not restarted)"
    Say "  backup    : $Backup"
    Say "  log       : $Log"
}
catch {
    Say ''
    Say "DEPLOY FAILED: $($_.Exception.Message)" 'Red'
    Say '  ROLLBACK (restores the previous main.py):' 'Yellow'
    Say "    ssh $HostAlias `"sudo systemctl stop tradingbot-watcher`"" 'Yellow'
    Say "    ssh $HostAlias `"cd $RemoteRoot && tar xzf $Backup && sha256sum main.py`"" 'Yellow'
    Say "    ssh $HostAlias `"sudo systemctl restart tradingbot && sudo systemctl start tradingbot-watcher`"" 'Yellow'
    Say "    ssh $HostAlias `"rm -rf $LockDir`"   # release the deploy lock" 'Yellow'
    Say '  The engine is NOT restarted by this handler, and nothing is rolled back automatically.' 'Yellow'
    if ($lockOwned) {
        Say 'recovery: resuming the watcher if it is down, and releasing our lock' 'Yellow'
        try {
            (RemoteScript 'scratch/market-data-release/lock_release.sh' "TOKEN=$Token LOCKDIR=$LockDir bash") |
                ForEach-Object { Say "    $_" 'Yellow' }
        } catch { Say "    recovery itself failed: $($_.Exception.Message)" 'Red' }
    }
    throw
}
