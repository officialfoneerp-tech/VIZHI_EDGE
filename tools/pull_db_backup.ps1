<#
  VIZHI EDGE - pull the newest database backup from the VPS to this PC.

  The VPS writes one dump a day to /home/ubuntu/db-backups (tools/backup_db.py,
  03:30 server time). That copy sits on the same disk as the database, so a
  lost server would take the backups with it. This keeps a second copy here.

  * downloads the newest dump if it is not here yet, and checks its size
    against the server's;
  * deletes copies older than 30 days (the published retention);
  * appends one line per run to pull.log.

  Run by the "VIZHI EDGE DB backup pull" scheduled task; safe to run by hand.
#>
$ErrorActionPreference = 'Stop'
$HostAlias = 'ubuntu@43.134.185.193'
$Remote    = '/home/ubuntu/db-backups'
$Dest      = 'D:\VIZHI EDGE\offsite-db-backups'
$Keep      = 30
$Ssh = "$env:WINDIR\System32\OpenSSH\ssh.exe"
$Scp = "$env:WINDIR\System32\OpenSSH\scp.exe"

New-Item -ItemType Directory -Force -Path $Dest | Out-Null
$Log = Join-Path $Dest 'pull.log'
function Say([string]$t) { Add-Content -Path $Log -Value ("{0:u}  {1}" -f (Get-Date).ToUniversalTime(), $t) -Encoding utf8 }

try {
    $latest = (& $Ssh -o BatchMode=yes -o ConnectTimeout=30 $HostAlias "ls -t $Remote/*.sql.gz | head -1").Trim()
    if ($LASTEXITCODE -ne 0 -or -not $latest) { throw "could not list $Remote (exit $LASTEXITCODE)" }
    $name  = Split-Path $latest -Leaf
    $local = Join-Path $Dest $name
    $size  = [int64]((& $Ssh -o BatchMode=yes $HostAlias "stat -c %s '$latest'").Trim())
    if ((Test-Path $local) -and (Get-Item $local).Length -eq $size) {
        Say "up to date: $name"
    } else {
        & $Scp -o BatchMode=yes -q "${HostAlias}:$latest" "$local.part"
        if ($LASTEXITCODE -ne 0) { throw "download failed (exit $LASTEXITCODE)" }
        if ((Get-Item "$local.part").Length -ne $size) { Remove-Item "$local.part"; throw "size mismatch for $name" }
        Move-Item -Force "$local.part" $local
        Say "downloaded $name ($size bytes)"
    }
    Get-ChildItem $Dest -Filter '*.sql.gz' | Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-$Keep) } |
        ForEach-Object { Remove-Item $_.FullName; Say "deleted $($_.Name) (older than $Keep days)" }
} catch {
    Say "FAILED: $($_.Exception.Message)"
    exit 1
}
