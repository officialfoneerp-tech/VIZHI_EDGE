<#
  VIZHI EDGE - controlled deploy (V2 dashboard release, rebased on production)

  Ships ONLY the 15 files in $Allowlist, and ONLY from the reviewed release
  tree scratch/release-v2/rebased/ - never from the working tree. Every file
  must match the approved hash in scratch/release-v2/APPROVED-RELEASE.sha256,
  so nothing edited after review can be shipped. Nothing else is ever copied:
  not config.yaml, not .env, not keys, not databases, not database/models.py.

  Default is a DRY RUN: local checks, the file plan and a hash manifest, with
  no network access at all. Nothing is copied or restarted without -Execute.

      .\deploy.ps1                       # dry run: verify + plan + manifest
      .\deploy.ps1 -Execute              # pre-flight, backup, upload, restart
      .\deploy.ps1 -Execute -NoRestart   # upload only (see warning below)

  Every run writes deploy-logs\<utc-timestamp>-<mode>.txt with the git HEAD,
  each file's SHA-256 and (on -Execute) what the server did.
#>
param(
    [string]$HostAlias  = "ubuntu@43.134.185.193",
    [string]$RemoteRoot = "/home/ubuntu/trading-bot",
    [switch]$Execute,
    [switch]$NoRestart
)

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

# The reviewed release tree and its approved hashes. Deliberately NOT
# parameters: the source can only change by editing this file.
$SourceRoot       = "scratch/release-v2/rebased"
$ApprovedManifest = "scratch/release-v2/APPROVED-RELEASE.sha256"

# ---------------------------------------------------------------------------
# The ONLY files this script will ever copy (paths inside $SourceRoot).
# ---------------------------------------------------------------------------
$Allowlist = @(
    # Engine: pair snapshot publish + volume_24h fix (on production's main.py,
    # which keeps its per-cycle reconcile_cycle SAFE check)
    "main.py",
    "core/market_snapshot.py",

    # Database: snapshot helpers + per-user signal scoping only
    "database/db_handler.py",

    # Dashboard backend (on production's app.py: production balance and
    # cache behaviour kept; web-process PairManager removed)
    "dashboard/app.py",

    # Dashboard shell + pages
    "dashboard/templates/base.html",
    "dashboard/templates/_nav.html",
    "dashboard/templates/_sidebar.html",
    "dashboard/templates/_ui.html",
    "dashboard/templates/index.html",
    "dashboard/templates/mybot.html",
    "dashboard/templates/monitor.html",
    "dashboard/templates/admin_terminal.html",

    # Dashboard assets (CSS is pre-built from the release tree and hash-pinned)
    "dashboard/static/style-tw.css",
    "dashboard/static/js/ve-core.js",
    "dashboard/static/js/dashboard.js"
)

# Anything matching these is refused even if someone adds it to the list.
$Forbidden = @(
    '(^|/)config\.ya?ml$',
    '(^|/)\.env',
    '\.(key|pem|p12|pfx)$',
    '(^|/)\.?session_key$',
    'encryption\.key$',
    '\.(db|sqlite|sqlite3|db-wal|db-shm)$',
    '(^|/)(tests|node_modules|\.venv|venv|backups|logs|scratch)/',
    '(^|/)database/models\.py$',
    '\*',
    '\.\.'
)

# Columns production must already have: the shipped db_handler.py reads them
# (they belong to the existing signal-dedup work, already live).
$RequiredSignalColumns = @('source_candle_time', 'shadow_quality_score',
                           'shadow_quality_status', 'shadow_reject_reason')

$Mode  = if ($Execute) { 'EXECUTE' } else { 'DRY-RUN' }
$Stamp = (Get-Date).ToUniversalTime().ToString('yyyyMMdd-HHmmss')
New-Item -ItemType Directory -Force -Path "deploy-logs" | Out-Null
$LogPath = Join-Path (Join-Path $PSScriptRoot "deploy-logs") "$Stamp-$($Mode.ToLower()).txt"
$LogEncoding = New-Object System.Text.UTF8Encoding($false)

function Log([string]$Line) {
    Write-Host $Line
    # Retry: a file watcher or antivirus can hold a just-created file for a
    # moment, and a lost audit line must not abort (or silently skip) a run.
    for ($i = 0; $i -lt 30; $i++) {
        try { [IO.File]::AppendAllText($LogPath, $Line + [Environment]::NewLine, $LogEncoding); return }
        catch [System.IO.IOException] { Start-Sleep -Milliseconds 100 }
    }
    throw "could not write deploy log $LogPath"
}
function Fail([string]$Why) {
    Log "ABORTED: $Why"
    exit 1
}
function Invoke-Remote([string]$Command) {
    ssh $HostAlias $Command
    if ($LASTEXITCODE -ne 0) { Fail "remote command failed ($LASTEXITCODE): $Command" }
}
function Sha256([string]$Path) {
    (Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash.ToLower()
}

Log "VIZHI EDGE deploy - $Mode"
Log "utc:      $Stamp"
Log "operator: $env:USERNAME@$env:COMPUTERNAME"
Log "target:   ${HostAlias}:${RemoteRoot}"
Log "git HEAD: $(git rev-parse HEAD)"
Log "source:   $SourceRoot"
Log ""

# ---------------------------------------------------------------------------
# 1. Source verification - no network
# ---------------------------------------------------------------------------
$RepoRoot   = (Resolve-Path -LiteralPath $PSScriptRoot).Path.TrimEnd('\')
if (-not (Test-Path -LiteralPath $SourceRoot -PathType Container)) { Fail "release tree not found: $SourceRoot" }
$SourceFull = (Resolve-Path -LiteralPath $SourceRoot).Path.TrimEnd('\')
$Expected   = [IO.Path]::GetFullPath((Join-Path $RepoRoot 'scratch\release-v2\rebased')).TrimEnd('\')
if ($SourceFull -ieq $RepoRoot)  { Fail "source resolves to the working tree ($RepoRoot)" }
if ($SourceFull -ine $Expected)  { Fail "source is not scratch/release-v2/rebased ($SourceFull)" }
Log "Source check: release tree = $SourceFull"
Log "              working tree = $RepoRoot (never read for shipping)"

if (-not (Test-Path -LiteralPath $ApprovedManifest -PathType Leaf)) { Fail "approved manifest not found: $ApprovedManifest" }
$Approved = @{}
foreach ($line in Get-Content -LiteralPath $ApprovedManifest) {
    if ($line -match '^([0-9a-f]{64})\s+\*?(\S+)$') { $Approved[$Matches[2]] = $Matches[1] }
}
$missingFromManifest = @($Allowlist | Where-Object { -not $Approved.ContainsKey($_) })
$extraInManifest     = @($Approved.Keys | Where-Object { $Allowlist -notcontains $_ })
if ($missingFromManifest.Count -or $extraInManifest.Count) {
    Fail "allowlist and approved manifest disagree (missing: $($missingFromManifest -join ', '); extra: $($extraInManifest -join ', '))"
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
    if ($hash -ne $Approved[$f]) { Fail "'$f' does not match the approved release hash (edited after review?)" }
    $wt = Join-Path $RepoRoot ($f -replace '/', '\')
    $vsWorking = 'new'
    if (Test-Path -LiteralPath $wt -PathType Leaf) {
        $vsWorking = if ((Sha256 $wt) -eq $hash) { 'same' } else { 'differs' }
    }
    $Plan += [pscustomobject]@{ File = $f; Local = "$SourceRoot/$f"; Hash = $hash; VsWorking = $vsWorking }
}

# Content fingerprints that only the rebased release has - proof the files are
# production+V2, not the working tree (which lacks production's changes).
$Fingerprints = @(
    @{ File = 'main.py';          Must = 'rt.reconcile_cycle(db, notifier=notifier)'; Why = 'production per-cycle SAFE check' },
    @{ File = 'main.py';          Must = 'publish_pair_snapshot(db, pair_manager, active_pairs)'; Why = 'V2 snapshot publish' },
    @{ File = 'dashboard/app.py'; Must = 'get_actual_wallet_balance()'; Why = 'production wallet/balance behaviour' },
    @{ File = 'dashboard/app.py'; Must = 'read_pair_snapshot'; Why = 'V2 ticker/pairs from engine snapshot' },
    @{ File = 'dashboard/app.py'; MustNot = '_dashboard_pair_manager'; Why = 'rejected web-process PairManager absent' }
)
foreach ($fp in $Fingerprints) {
    $path = Join-Path $SourceFull ($fp.File -replace '/', '\')
    if ($fp.Must) {
        if (-not (Select-String -LiteralPath $path -SimpleMatch -Quiet -Pattern $fp.Must)) { Fail "$($fp.File) lacks '$($fp.Must)' ($($fp.Why))" }
        Log "Fingerprint ok: $($fp.File) has $($fp.Why)"
    } else {
        if (Select-String -LiteralPath $path -SimpleMatch -Quiet -Pattern $fp.MustNot) { Fail "$($fp.File) still contains '$($fp.MustNot)'" }
        Log "Fingerprint ok: $($fp.File) - $($fp.Why)"
    }
}

Log ""
Log ("Files to ship ({0}), all verified against {1}:" -f $Plan.Count, $ApprovedManifest)
Log ("  {0,-42} {1,-9} {2}" -f 'path', 'vs-work', 'sha256')
foreach ($p in $Plan) { Log ("  {0,-42} {1,-9} {2}" -f $p.File, $p.VsWorking, $p.Hash) }

$dirs = $Allowlist | Where-Object { $_ -match '/' } | ForEach-Object { $_ -replace '/[^/]+$', '' } | Sort-Object -Unique
Log ""
Log "Destination directories created (mkdir -p) before upload: $($dirs -join ', ')"

if (-not $Execute) {
    Log ""
    Log "Dry run complete. No network access, nothing copied, nothing restarted. Manifest: $LogPath"
    exit 0
}

# ---------------------------------------------------------------------------
# 2. Confirmation
# ---------------------------------------------------------------------------
Log ""
Write-Host "This uploads the $($Plan.Count) files above to $HostAlias" -ForegroundColor Yellow
if (-not $NoRestart) {
    Write-Host "and restarts signaldeck-web AND tradingbot (the trading engine)." -ForegroundColor Yellow
}
$answer = Read-Host "Type DEPLOY to continue"
if ($answer -ne 'DEPLOY') { Fail "not confirmed" }
Log "confirmed by operator"

# ---------------------------------------------------------------------------
# 3. Remote pre-flight (read-only)
# ---------------------------------------------------------------------------
Log "Pre-flight: production signal_events schema..."
$columnsCsv = $RequiredSignalColumns -join ','
$schemaCheck = @"
import os
from dotenv import load_dotenv
load_dotenv('$RemoteRoot/.env')
from sqlalchemy import create_engine, inspect
engine = create_engine(os.environ.get('DATABASE_URL', 'sqlite:///database/tradingbot.db'))
have = {c['name'] for c in inspect(engine).get_columns('signal_events')}
missing = sorted(set('$columnsCsv'.split(',')) - have)
print('MISSING:' + ','.join(missing) if missing else 'SCHEMA_OK')
"@
$schemaResult = ($schemaCheck | ssh $HostAlias "cd $RemoteRoot && venv/bin/python -" | Out-String).Trim()
Log "  $schemaResult"
if ($schemaResult -ne 'SCHEMA_OK') {
    Fail "production signal_events is missing columns the shipped db_handler.py reads. Nothing was changed."
}

Log "Pre-flight: current server copies (sha256)..."
$remoteList = ($Allowlist | ForEach-Object { "'$_'" }) -join ' '
ssh $HostAlias "cd $RemoteRoot && sha256sum $remoteList 2>&1 || true" | ForEach-Object { Log "  server: $_" }

# ---------------------------------------------------------------------------
# 4. Backup, staged upload, apply
# ---------------------------------------------------------------------------
$Backup  = "/home/ubuntu/deploy-backups/v2-$Stamp.tgz"
$Staging = "$RemoteRoot/.deploy-staging-$Stamp"

Log "Backing up current server copies -> $Backup"
Invoke-Remote "mkdir -p /home/ubuntu/deploy-backups && cd $RemoteRoot && tar czf $Backup --ignore-failed-read $remoteList"

# Every destination directory exists (live and staging) before any upload.
$stagingDirs = ($dirs | ForEach-Object { "'$Staging/$_'" }) -join ' '
$liveDirs    = ($dirs | ForEach-Object { "'$RemoteRoot/$_'" }) -join ' '
Invoke-Remote "mkdir -p '$Staging' $stagingDirs $liveDirs"

# Upload everything to staging first; only if every copy succeeds are the
# files moved into place, so a failed upload changes nothing live.
Log "Uploading release files to staging..."
foreach ($p in $Plan) {
    scp $p.Local "${HostAlias}:${Staging}/$($p.File)"
    if ($LASTEXITCODE -ne 0) {
        Invoke-Remote "rm -rf '$Staging'"
        Fail "upload failed for $($p.File); staging removed, live files untouched"
    }
    Log "  staged $($p.File)"
}

# Verify what arrived is byte-identical to the approved release before applying.
$stagedHashes = ssh $HostAlias "cd '$Staging' && sha256sum $remoteList"
foreach ($line in $stagedHashes) {
    if ($line -match '^([0-9a-f]{64})\s+(\S+)$' -and $Approved[$Matches[2]] -ne $Matches[1]) {
        Invoke-Remote "rm -rf '$Staging'"
        Fail "staged copy of $($Matches[2]) does not match the approved hash; staging removed"
    }
}
Log "Staged copies verified against the approved hashes."

Log "Applying staged files..."
Invoke-Remote "cp -a '$Staging/.' '$RemoteRoot/' && rm -rf '$Staging'"
Log "Applied. Rollback: ssh $HostAlias `"cd $RemoteRoot && tar xzf $Backup && sudo systemctl restart signaldeck-web tradingbot`""

# ---------------------------------------------------------------------------
# 5. Restart + health check
# ---------------------------------------------------------------------------
if ($NoRestart) {
    Log "WARNING: services NOT restarted. The web app keeps serving cached templates"
    Log "and old code until restarted; restart both together:"
    Log "  ssh $HostAlias `"sudo systemctl restart signaldeck-web tradingbot`""
} else {
    Log "Restarting signaldeck-web and tradingbot..."
    Invoke-Remote "sudo systemctl restart signaldeck-web tradingbot"
    Start-Sleep -Seconds 5
    $web    = (ssh $HostAlias "systemctl is-active signaldeck-web" | Out-String).Trim()
    $engine = (ssh $HostAlias "systemctl is-active tradingbot" | Out-String).Trim()
    $login  = (ssh $HostAlias "curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:5000/login" | Out-String).Trim()
    Log "  signaldeck-web: $web   tradingbot: $engine   GET /login: $login"
    if ($web -ne 'active' -or $engine -ne 'active' -or $login -ne '200') {
        Log "HEALTH CHECK FAILED - consider the rollback command above."
        exit 1
    }
}

Log "Done. Manifest: $LogPath"
