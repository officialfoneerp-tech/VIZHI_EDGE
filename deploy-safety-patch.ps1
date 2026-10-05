<#
  VIZHI EDGE - controlled deploy: LIVE SAFETY PATCH (margin budget + instant-fill protection)

  Ships ONLY these 3 files, in this order, ONLY from the frozen release tree
  scratch/safety-patch/release/, and ONLY if each file matches the SHA-256
  pinned below:
      core/exchange_handler.py   get_margin_snapshot() - one balance read, fail closed
      core/supply_demand.py      run_live(): margin budget before any entry is sent,
                                 instant fills promoted + protected in the same cycle
      main.py                    passes the 3 margin settings from config['risk']
  Never shipped: config.yaml, .env, keys, databases, deploy.ps1,
  deploy-hardening.ps1, VIZHI_EDGE_AGENT_HANDOFF.md, tests, untracked files.

  Patch provenance (checked locally on every run, no network):
    - scratch/safety-patch/base/ = production base, pinned hashes (the server
      must still have exactly these bytes - checked read-only on the server)
    - the git index (the staged canonical production files) == base, ignoring
      CRLF/LF - so the staged copy really is production
    - the working tree == release, ignoring CRLF/LF - so the release is exactly
      the unstaged safety patch on top of that production base
    - release hashes == pinned hashes

  Default (no switch) = READ-ONLY PREFLIGHT. It runs the local checks and tests, then
  reads the server: systemctl/journalctl/sha256sum, DB SELECTs, Binance GETs (positions,
  open orders, algo orders, account balance), and an in-memory compile check of the
  allowlist + release bytes on the server's interpreter (temp files in /tmp only). It copies, stops,
  starts and restarts nothing, and never places, cancels or changes an order.

      .\deploy-safety-patch.ps1            # read-only preflight
      .\deploy-safety-patch.ps1 -Execute   # preflight, then the deploy window

  -Execute (only after every preflight check passed and DEPLOY was typed):
     1. backup of the 3 live files; upload to a staging dir; staged hashes verified
     2. compile check on the server interpreter: the 22-file production allowlist + the staged
        files must compile; other broken .py files there are non-blocking notes
     3. pre-deploy snapshot (read-only)
     4. pause tradingbot-watcher (20-min dead-man timer re-starts it if this machine disappears)
     5. atomic rename in the fixed order exchange_handler -> supply_demand -> main.py;
        live hashes must equal the uploaded bytes; bytecode pre-warmed while the watcher is paused
     6. ONE tradingbot restart, only while the engine sleeps between cycles
        (signaldeck-web is NOT restarted - the patch does not touch the web app)
     7. wait for >= -Cycles completed engine cycles
     8. resume the watcher; prove it does not restart the engine
     9. post-deploy snapshot + comparison + log checks
  Any failure stops. Recovery (finally block) only starts the watcher again; it never
  restarts tradingbot and never rolls back - rollback steps are printed, not run.

  Every run writes deploy-logs\<utc>-safety-patch-<mode>.txt and the state snapshots
  as deploy-logs\<utc>-safety-patch-state-<label>.json.
#>
param(
    [string]$HostAlias  = "ubuntu@43.134.185.193",
    [string]$RemoteRoot = "/home/ubuntu/trading-bot",
    [ValidateRange(1, 5)][int]$Cycles = 1,
    [switch]$Execute
)

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

# ---------------------------------------------------------------------------
# Pinned inputs - change only by editing this file.
# ---------------------------------------------------------------------------
$ReleaseRoot = "scratch/safety-patch/release"
$BaseRoot    = "scratch/safety-patch/base"

# Copy order is fixed: the new helper first, then its caller, then the code that
# passes the new arguments. (Only matters if something restarts the engine mid-copy,
# which the paused watcher prevents - this is the second line of defence.)
$Files = @(
    "core/exchange_handler.py",
    "core/supply_demand.py",
    "main.py"
)

# The approved safety patch (working tree as reviewed 2026-09-30, LF line endings).
$ReleaseSha = @{
    "core/exchange_handler.py" = "8fa05f01b4bb32a5278bdc49a60cc03ad78644a26bc78fe3daa0ef1d701f5da1"
    "core/supply_demand.py"    = "1f43f307c1b4916834ab28545eee60a38325ec29a78dddc5e70fabb3197ab991"
    "main.py"                  = "a4f5da177811e1c8aa7943dd8c4e98406467d7b744442a9d305598244f2d639b"
}
# Production as deployed by the hardening release (exact server bytes, CRLF).
$BaseSha = @{
    "core/exchange_handler.py" = "af87da478c6aff4790b1ec0e61c8a0c3722551cd700e3fd0f775800f45ab4789"
    "core/supply_demand.py"    = "b16dfe4ea1ceceb6ac5c80943cbc8a43d543d9f0503d159defda53f682742b5a"
    "main.py"                  = "bcba9fe496198208325b4a42e09da5b368fc436c4971f163c6eb9f4a5a996fd1"
}

# Compile allowlist: every Python file on the approved production list
# (scratch/hardening/vps_code_hashes_now.txt), which includes the 3 patch files.
# These must exist and compile on the server's own interpreter, or nothing is
# deployed. Any OTHER .py file under main.py/core/database is only a NOTE (not
# shipped, not imported) - unless an allowlisted file references it by name,
# which makes it blocking again.
$CompileAllowlist = @(
    "main.py", "wsgi.py", "gunicorn.conf.py",
    "core/ai_analyst.py", "core/alerts.py", "core/config_writer.py", "core/exchange_handler.py",
    "core/exchange_rules.py", "core/indicators.py", "core/market_snapshot.py", "core/notifier.py",
    "core/observe_shadows.py", "core/pair_manager.py", "core/quality_gate.py", "core/supply_demand.py",
    "core/supply_demand_pro.py", "core/supply_demand_v2.py", "core/user_runtime.py",
    "dashboard/app.py", "dashboard/auth.py",
    "database/db_handler.py", "database/models.py"
)
foreach ($f in $Files) { if ($CompileAllowlist -notcontains $f) { throw "patch file $f is missing from the compile allowlist" } }

# The watcher as audited read-only on 2026-09-30 (scratch/hardening/WATCHER-DEPLOY-ARCHITECTURE.md).
$WatcherUnitSha   = "c68d90a02386e24c485fc88c96ddcbeb368ac9de6d8068a0f3e4371e4f5e636a"   # /etc/systemd/system/tradingbot-watcher.service
$WatcherScriptSha = "580140187547163957d2172774d7866648834c5cb0fdeac25380e0aa2371e587"   # /home/ubuntu/trading-bot/watcher.sh

$Forbidden = @(
    '(^|/)config[^/]*\.ya?ml$', '(^|/)\.env|\.env$', '\.(key|pem|p12|pfx)$', '(^|/)\.?session_key$',
    'encryption\.key$', '\.(db|sqlite|sqlite3|db-wal|db-shm)$',
    '(^|/)(tests|node_modules|\.venv|venv|backups|logs|scratch|dashboard)/',
    '(^|/)database/', '\.ps1$', '\.md$', '\*', '\.\.'
)

# Strings the release must contain: the patch itself AND the production safety
# code it was built on (proves it is production + patch, not an older tree).
$Fingerprints = @(
    @{ File = 'core/exchange_handler.py'; Must = 'def get_margin_snapshot';            Why = 'patch: margin snapshot read' },
    @{ File = 'core/exchange_handler.py'; Must = 'def ensure_one_way_position_mode';   Why = 'production: hardening P2 kept' },
    @{ File = 'core/exchange_handler.py'; Must = 'def fetch_entry_order';              Why = 'production: entry order state read kept' },
    @{ File = 'core/supply_demand.py';    Must = 'def _margin_budget';                 Why = 'patch: margin budget' },
    @{ File = 'core/supply_demand.py';    Must = 'def _settle_fresh_entry';            Why = 'patch: instant-fill protection' },
    @{ File = 'core/supply_demand.py';    Must = 'max_margin_utilization_pct=50.0, max_margin_per_trade_pct=10.0'; Why = 'patch: approved defaults 50/10' },
    @{ File = 'core/supply_demand.py';    Must = 'margin_reserve_pct=5.0';             Why = 'patch: approved default reserve 5' },
    @{ File = 'core/supply_demand.py';    Must = 'def protect(';                       Why = 'production: stop-or-flatten kept' },
    @{ File = 'core/supply_demand.py';    Must = 'AMBIGUOUS_LOST_ORDER';               Why = 'production: lost-order recovery kept' },
    @{ File = 'main.py';                  Must = "rt.config['risk'].get('max_margin_utilization_pct', 50.0)"; Why = 'patch: setting passed' },
    @{ File = 'main.py';                  Must = "rt.config['risk'].get('max_margin_per_trade_pct', 10.0)";   Why = 'patch: setting passed' },
    @{ File = 'main.py';                  Must = "rt.config['risk'].get('margin_reserve_pct', 5.0)";          Why = 'patch: setting passed' },
    @{ File = 'main.py';                  Must = 'rt.reconcile_cycle(db, notifier=notifier)';                 Why = 'production: per-cycle SAFE check kept' },
    @{ File = 'main.py';                  Must = 'publish_pair_snapshot(db, pair_manager, active_pairs)';     Why = 'production: V2 snapshot publish kept' },
    @{ File = 'main.py';                  Must = 'exchange.ensure_one_way_position_mode()';                   Why = 'production: hardening P2 kept' }
)

$LocalTests = @('tests/test_live_entry_safety.py', 'tests/test_incident_bracket_lag.py', 'tests/test_safe_mode.py',
                'tests/test_engine_loop_safety.py', 'tests/test_hardening.py')

$Mode  = if ($Execute) { 'EXECUTE' } else { 'PREFLIGHT' }
$Stamp = (Get-Date).ToUniversalTime().ToString('yyyyMMdd-HHmmss')
New-Item -ItemType Directory -Force -Path "deploy-logs" | Out-Null
$LogDir  = Join-Path $PSScriptRoot "deploy-logs"
$LogPath = Join-Path $LogDir "$Stamp-safety-patch-$($Mode.ToLower()).txt"
$LogEncoding = New-Object System.Text.UTF8Encoding($false)

function Write-LogFile([string]$Line) {
    for ($i = 0; $i -lt 30; $i++) {
        try { [IO.File]::AppendAllText($LogPath, $Line + [Environment]::NewLine, $LogEncoding); return }
        catch [System.IO.IOException] { Start-Sleep -Milliseconds 100 }
    }
    throw "could not write deploy log $LogPath"
}
function Log([string]$Line) { Write-Host $Line; Write-LogFile $Line }
function Fail([string]$Why) { Log ""; Log "STOPPED: $Why"; Log "Log: $LogPath"; exit 1 }
function Sha256([string]$Path) { (Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash.ToLower() }

# git blob id of a file with CRLF -> LF (what git stores for a text file).
function Get-LfBlobId([string]$Path) {
    $bytes = [IO.File]::ReadAllBytes((Resolve-Path -LiteralPath $Path).Path)
    $ms = New-Object IO.MemoryStream
    for ($i = 0; $i -lt $bytes.Length; $i++) {
        if ($bytes[$i] -eq 13 -and ($i + 1) -lt $bytes.Length -and $bytes[$i + 1] -eq 10) { continue }
        $ms.WriteByte($bytes[$i])
    }
    $content = $ms.ToArray()
    $header  = [Text.Encoding]::ASCII.GetBytes("blob $($content.Length)" + [char]0)
    $all = New-Object byte[] ($header.Length + $content.Length)
    [Array]::Copy($header, 0, $all, 0, $header.Length)
    [Array]::Copy($content, 0, $all, $header.Length, $content.Length)
    $sha1 = [Security.Cryptography.SHA1]::Create()
    return (($sha1.ComputeHash($all) | ForEach-Object { $_.ToString('x2') }) -join '')
}

Log "VIZHI EDGE deploy - LIVE SAFETY PATCH - $Mode"
Log "utc:      $Stamp"
Log "operator: $env:USERNAME@$env:COMPUTERNAME"
Log "target:   ${HostAlias}:${RemoteRoot}"
Log "git HEAD: $(git rev-parse HEAD)"
Log "release:  $ReleaseRoot"
Log ""

# ===========================================================================
# 1. Local verification - no network
# ===========================================================================
Log "== 1. Local verification (no network)"
$RepoRoot    = (Resolve-Path -LiteralPath $PSScriptRoot).Path.TrimEnd('\')
foreach ($root in @($ReleaseRoot, $BaseRoot)) {
    if (-not (Test-Path -LiteralPath $root -PathType Container)) { Fail "tree not found: $root" }
}
$ReleaseFull = (Resolve-Path -LiteralPath $ReleaseRoot).Path.TrimEnd('\')
if ($ReleaseFull -ine [IO.Path]::GetFullPath((Join-Path $RepoRoot 'scratch\safety-patch\release')).TrimEnd('\')) {
    Fail "release tree is not scratch/safety-patch/release ($ReleaseFull)"
}

$Plan = @()
foreach ($f in $Files) {
    foreach ($pattern in $Forbidden) { if ($f -match $pattern) { Fail "'$f' matches forbidden pattern '$pattern'" } }
    $rel  = Join-Path $ReleaseRoot ($f -replace '/', '\')
    $base = Join-Path $BaseRoot ($f -replace '/', '\')
    $wt   = Join-Path $RepoRoot ($f -replace '/', '\')
    foreach ($p in @($rel, $base, $wt)) { if (-not (Test-Path -LiteralPath $p -PathType Leaf)) { Fail "missing: $p" } }
    if (-not ([IO.Path]::GetFullPath($rel)).StartsWith($ReleaseFull + '\', [StringComparison]::OrdinalIgnoreCase)) { Fail "'$f' resolves outside the release tree" }

    $relHash  = Sha256 $rel
    $baseHash = Sha256 $base
    if ($relHash -ne $ReleaseSha[$f]) { Fail "release $f sha256 $relHash != pinned $($ReleaseSha[$f]) (edited after review?)" }
    if ($baseHash -ne $BaseSha[$f])   { Fail "base $f sha256 $baseHash != pinned production base $($BaseSha[$f])" }
    if ($relHash -eq $baseHash)       { Fail "${f}: release is identical to the base - nothing to ship?" }

    $indexId = (git rev-parse ":$f").Trim()
    if ($LASTEXITCODE -ne 0) { Fail "$f is not in the git index" }
    $baseLf = Get-LfBlobId $base
    if ($indexId -ne $baseLf) { Fail "${f}: staged (index) copy is NOT the production base (index $indexId, base $baseLf) - the canonical staged file changed" }
    $relLf = Get-LfBlobId $rel
    $wtLf  = Get-LfBlobId $wt
    if ($wtLf -ne $relLf) { Fail "${f}: working tree differs from the reviewed release (working $wtLf, release $relLf) - the unstaged patch changed after review" }

    $Plan += [pscustomobject]@{ File = $f; Local = "$ReleaseRoot/$f"; Hash = $relHash; BaseHash = $baseHash }
    Log ("  ok {0,-26} release == pinned; base == pinned; index == base; working tree == release" -f $f)
}

foreach ($fp in $Fingerprints) {
    $path = Join-Path $ReleaseRoot ($fp.File -replace '/', '\')
    if (-not (Select-String -LiteralPath $path -SimpleMatch -Quiet -Pattern $fp.Must)) { Fail "$($fp.File) lacks '$($fp.Must)' ($($fp.Why))" }
}
Log "  ok all $($Fingerprints.Count) fingerprints present (patch + production safety code)"

Log "  the unstaged safety patch (git index = production -> working tree = release):"
git -c core.safecrlf=false diff --stat -- $Files | ForEach-Object { Log "    $_" }
$stagedCount = @(git -c core.safecrlf=false diff --cached --name-only).Count
Log "  staged canonical files in the git index: $stagedCount (not touched by this script)"
if ($stagedCount -ne 48) { Log "  NOTE: expected 48 staged files - the index changed since the review (the 3 patch files were still verified above)" }

Log ""
Log ("  SHA-256 pinned for shipping (copy order):")
Log ("    {0,-26} {1}  {2}" -f 'file', 'release sha256 (shipped)', 'replaces production sha256 (required)')
foreach ($p in $Plan) { Log ("    {0,-26} {1}  {2}" -f $p.File, $p.Hash, $p.BaseHash) }

# ===========================================================================
# 2. Local tests (fake exchange / DB only - no network, no credentials)
# ===========================================================================
Log ""
Log "== 2. Local tests"
$py = Join-Path $RepoRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $py)) { Fail "local venv python not found: $py" }
$env:PYTHONDONTWRITEBYTECODE = '1'
$testOut = @(& $py -m pytest -q -p no:cacheprovider @LocalTests)
$testRc = $LASTEXITCODE
$testOut | Select-Object -Last 3 | ForEach-Object { Log "  $_" }
if ($testRc -ne 0) { $testOut | ForEach-Object { Write-LogFile "  $_" }; Fail "local tests failed (exit $testRc)" }

# ===========================================================================
# Remote steps. Each is a bash script (LF endings) sent base64 over ssh stdin,
# run from /tmp, ending with RESULT=OK / RESULT=FAIL:<reason>. key=value lines
# are evidence for the log.
# ===========================================================================
$Backup   = "/home/ubuntu/deploy-backups/safety-patch-$Stamp.tgz"
$Staging  = "$RemoteRoot/.deploy-staging-safety-$Stamp"
$Deadman  = "vz-watcher-deadman-safety-$Stamp"
$remoteList   = ($Files | ForEach-Object { "'$_'" }) -join ' '
$ReleaseLines = ($Files | ForEach-Object { "$($ReleaseSha[$_])  $_" }) -join "`n"
$BaseLines    = ($Files | ForEach-Object { "$($BaseSha[$_])  $_" }) -join "`n"
$script:PID0 = ''; $script:T0 = ''; $script:NEWPID = ''; $script:RESTART_AT = ''; $script:PRE_B64 = ''

# --- read-only state reader / verifier, run with the production venv from /tmp
# --- (python -B: no bytecode written anywhere; no project module is imported)
$Py = @'
import base64, datetime as dt, hashlib, json, os, re, subprocess, sys

ROOT = os.environ['VZ_ROOT']
FILES = os.environ['VZ_FILES'].split()
DEFAULTS = {'max_margin_utilization_pct': 50.0, 'max_margin_per_trade_pct': 10.0, 'margin_reserve_pct': 5.0}
SERVICES = ('tradingbot', 'signaldeck-web', 'tradingbot-watcher')


def manifest(name):
    m = {}
    for line in os.environ.get(name, '').splitlines():
        parts = line.split()
        if len(parts) == 2:
            m[parts[1]] = parts[0]
    return m


RELEASE, BASE = manifest('VZ_RELEASE'), manifest('VZ_BASE')


def say(s=''):
    print(str(s).encode('ascii', 'replace').decode('ascii'), flush=True)


def sh(*args):
    return subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, universal_newlines=True).stdout


def sha(path):
    try:
        with open(path, 'rb') as fh:
            return hashlib.sha256(fh.read()).hexdigest()
    except FileNotFoundError:
        return 'MISSING'


def svc(name):
    out = sh('systemctl', 'show', name, '-p', 'ActiveState', '-p', 'MainPID', '-p', 'NRestarts', '-p', 'ActiveEnterTimestamp')
    d = dict(l.split('=', 1) for l in out.splitlines() if '=' in l)
    return {'state': d.get('ActiveState'), 'pid': d.get('MainPID'), 'nrestarts': d.get('NRestarts'),
            'since': d.get('ActiveEnterTimestamp')}


def jsonable(x):
    return json.loads(json.dumps(x, default=str, sort_keys=True))


def nsym(p):
    return str(p).split(':')[0].replace('/', '').upper()


def snapshot(problems, signals_after=None):
    s = {'at': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')}
    s['services'] = {n: svc(n) for n in SERVICES}
    s['hashes'] = {f: sha(os.path.join(ROOT, f)) for f in FILES + ['config.yaml', '.env']}
    s['file_state'] = {f: ('BASE' if s['hashes'][f] == BASE.get(f) else
                           'RELEASE' if s['hashes'][f] == RELEASE.get(f) else 'OTHER') for f in FILES}
    # config.yaml: non-secret keys only, never the whole file
    s['config_lines'] = []
    try:
        import yaml
        with open(os.path.join(ROOT, 'config.yaml'), encoding='utf-8') as fh:
            text_cfg = fh.read()
        for i, line in enumerate(text_cfg.splitlines(), 1):
            if re.match(r'\s*(dry_run|use_testnet|max_margin_utilization_pct|max_margin_per_trade_pct|'
                        r'margin_reserve_pct|max_margin_usage_percent|max_open_trades|margin_mode)\s*:', line):
                s['config_lines'].append(f'{i}: {line.strip()}')
        cfg = yaml.safe_load(text_cfg) or {}
        risk = cfg.get('risk') or {}
        s['dry_run'] = cfg.get('dry_run')
        s['margin_settings'] = {k: float(risk.get(k, d)) for k, d in DEFAULTS.items()}
        s['margin_settings_source'] = {k: ('config.yaml' if k in risk else 'code default') for k in DEFAULTS}
    except Exception as e:
        problems.append(f'config.yaml could not be read: {type(e).__name__}: {e}')
        s['margin_settings'] = dict(DEFAULTS)

    from dotenv import load_dotenv
    load_dotenv(os.path.join(ROOT, '.env'))
    from sqlalchemy import create_engine, inspect, text
    eng = create_engine(os.environ['DATABASE_URL'])
    keys = None
    try:
        insp = inspect(eng)
        s['schema'] = {}
        for t, c in (('signal_events', 'rejection_reason'), ('shadow_signals', 'discard_reason')):
            col = {x['name']: x for x in insp.get_columns(t)}.get(c)
            s['schema'][f'{t}.{c}'] = getattr(col['type'], 'length', None) if col else None
        with eng.connect() as c:
            keys = c.execute(text("SELECT api_key_enc, api_secret_enc FROM user_settings WHERE user_id = 1")).first()
            u = c.execute(text("SELECT paper_mode, bot_enabled, health_status, safe_mode_reason "
                               "FROM user_settings WHERE user_id = 1")).mappings().first()
            s['user1'] = ({k: (bool(v) if k in ('paper_mode', 'bot_enabled') and v is not None else v)
                           for k, v in dict(u).items()} if u else None)
            s['db_counts'] = [list(r) for r in c.execute(text(
                "SELECT user_id, COALESCE(is_paper, 0) AS paper, status, COUNT(*) AS n FROM trades "
                "WHERE status IN ('OPEN','PENDING') GROUP BY user_id, COALESCE(is_paper, 0), status "
                "ORDER BY user_id, paper, status"))]
            s['db_live'] = [list(r) for r in c.execute(text(
                "SELECT id, user_id, pair, side, status, amount, entry_order_id, stop_order_id, tp_order_id "
                "FROM trades WHERE status IN ('OPEN','PENDING') AND (is_paper = 0 OR is_paper IS NULL) ORDER BY id"))]
            s['max_trade_id'] = c.execute(text("SELECT MAX(id) FROM trades")).scalar()
            s['max_signal_id'] = c.execute(text("SELECT MAX(id) FROM signal_events")).scalar()
            if signals_after is not None:
                s['signals_after'] = [list(r) for r in c.execute(text(
                    "SELECT id, timestamp, user_id, symbol, side, strategy, signal_status, rejection_reason "
                    "FROM signal_events WHERE id > :i AND user_id = 1 ORDER BY id"), {'i': int(signals_after)})]
    finally:
        eng.dispose()
    if s['user1'] is None:
        problems.append('user 1 not found in user_settings')

    # Binance (user 1's account): GET requests only
    s['positions'] = s['open_orders'] = s['algo_orders'] = None
    if not keys or not keys[0] or not keys[1]:
        problems.append('user 1 has no stored API key - Binance state cannot be read')
        return s
    try:
        from cryptography.fernet import Fernet
        import ccxt
        kp = next(p for p in ('/etc/tradingbot/encryption.key', os.path.join(ROOT, '.encryption.key')) if os.path.exists(p))
        with open(kp, 'rb') as fh:
            fer = Fernet(fh.read().strip())

        def dec(v):
            try:
                return fer.decrypt(v.encode()).decode()
            except Exception:
                return v
        ex = ccxt.binance({'apiKey': dec(keys[0]), 'secret': dec(keys[1]), 'enableRateLimit': True,
                           'options': {'defaultType': 'future'}})
        s['ccxt'] = ccxt.__version__
        s['open_orders'] = sorted([o['symbol'], str(o['orderId']), o['status'], o['type'], o['side'], o['price'],
                                   o['origQty'], o['executedQty'], o.get('reduceOnly')]
                                  for o in ex.fapiPrivateGetOpenOrders())
        s['positions'] = sorted([p['symbol'], p['positionAmt'], p['entryPrice']]
                                for p in ex.fapiPrivateV2GetPositionRisk() if float(p['positionAmt']) != 0)
        raw = ex.fapiPrivateGetOpenAlgoOrders()
        algo = raw.get('orders', raw) if isinstance(raw, dict) else raw
        s['algo_orders'] = sorted([a.get('symbol'), str(a.get('algoId')), a.get('orderType'), a.get('side'),
                                   a.get('quantity'), a.get('triggerPrice'), a.get('reduceOnly'), a.get('algoStatus')]
                                  for a in (algo or []))
    except Exception as e:
        problems.append(f'Binance read failed: {type(e).__name__}: {str(e)[:200]}')
        return s
    # Exactly the read the patch makes (ExchangeHandler.get_margin_snapshot), same ccxt call.
    try:
        info = (ex.fetch_balance() or {}).get('info') or {}
        m = {}
        for key, field in (('wallet', 'totalWalletBalance'), ('available', 'availableBalance'),
                           ('position_margin', 'totalPositionInitialMargin'),
                           ('order_margin', 'totalOpenOrderInitialMargin')):
            v = info.get(field)
            if v in (None, ''):
                raise ValueError(f'{field} missing from the balance reply')
            m[key] = float(v)
        if m['wallet'] <= 0:
            raise ValueError('wallet balance is not positive')
        ms = s['margin_settings']
        w, used = m['wallet'], m['position_margin'] + m['order_margin']
        m.update(used=used, cap_left=w * ms['max_margin_utilization_pct'] / 100.0 - used,
                 spendable=m['available'] - w * ms['margin_reserve_pct'] / 100.0,
                 per_trade=w * ms['max_margin_per_trade_pct'] / 100.0)
        s['margin'] = {k: round(v, 4) for k, v in m.items()}
    except Exception as e:
        s['margin'] = {'error': f'{type(e).__name__}: {str(e)[:150]}'}
        problems.append(f"margin snapshot unreadable ({s['margin']['error']}) - the patch would refuse every live entry")
    return s


def consistency(s, problems, notes):
    """Exchange <-> DB agreement for user 1 (read-only)."""
    for k, need in (('signal_events.rejection_reason', 64), ('shadow_signals.discard_reason', 32)):
        w = (s.get('schema') or {}).get(k)
        if w is not None and w < need:
            problems.append(f'{k} is VARCHAR({w}); the patch writes up to {need} chars')
    if s.get('positions') is None:
        return
    u1 = [r for r in s['db_live'] if r[1] == 1]
    ids = {str(v) for r in u1 for v in r[6:9] if v not in (None, '')}
    oo_ids = {o[1] for o in s['open_orders']}
    algo_ids = {a[1] for a in s['algo_orders']}
    s['untracked'] = sorted(i for i in (oo_ids | algo_ids) if i not in ids)
    if s['untracked']:
        problems.append(f"Binance orders not tracked by any live DB row: {s['untracked']}")
    pos_syms = {p[0] for p in s['positions']}
    open_rows = [r for r in u1 if r[4] == 'OPEN']
    for r in open_rows:
        if nsym(r[2]) not in pos_syms:
            problems.append(f'DB OPEN #{r[0]} {r[2]} has no position on Binance')
        if not r[7] or str(r[7]) not in algo_ids:
            problems.append(f'DB OPEN #{r[0]} {r[2]} has no resting stop on Binance (stop_order_id {r[7]})')
    for sym in sorted(pos_syms - {nsym(r[2]) for r in open_rows}):
        problems.append(f'Binance position {sym} has no DB OPEN row')
    for r in u1:
        if r[4] == 'PENDING' and str(r[6]) not in oo_ids:
            notes.append(f'DB PENDING #{r[0]} {r[2]}: entry order {r[6]} is not open on Binance '
                         f'(filled or gone; the engine settles it next cycle)')
    others = [r[0] for r in s['db_live'] if r[1] != 1]
    if others:
        notes.append(f'live OPEN/PENDING rows of users other than 1 (their exchange state is not read): {others}')


def summary(tag, s):
    say(f'{tag}_at={s.get("at")}')
    for n, v in (s.get('services') or {}).items():
        say(f'{tag}_service={n}: {v["state"]} pid={v["pid"]} nrestarts={v["nrestarts"]} since={v["since"]}')
    for f, h in (s.get('hashes') or {}).items():
        say(f'{tag}_sha256={h}  {f}' + (f'  [{s["file_state"][f]}]' if f in s.get('file_state', {}) else ''))
    say(f'{tag}_config=' + ' | '.join(s.get('config_lines') or []))
    say(f'{tag}_margin_settings={json.dumps(s.get("margin_settings"))} source={json.dumps(s.get("margin_settings_source"))}')
    say(f'{tag}_user1={json.dumps(s.get("user1"))}')
    say(f'{tag}_db_counts(user,paper,status,n)={json.dumps(s.get("db_counts"))}')
    say(f'{tag}_db_live(id,user,pair,side,status,amount,entry,stop,tp)={json.dumps(s.get("db_live"))}')
    say(f'{tag}_max_ids=trades {s.get("max_trade_id")} signal_events {s.get("max_signal_id")}')
    say(f'{tag}_positions={json.dumps(s.get("positions"))}')
    say(f'{tag}_open_orders={json.dumps(s.get("open_orders"))}')
    say(f'{tag}_algo_orders={json.dumps(s.get("algo_orders"))}')
    say(f'{tag}_untracked={json.dumps(s.get("untracked"))}')
    say(f'{tag}_margin={json.dumps(s.get("margin"))}')
    say(f'{tag}_schema={json.dumps(s.get("schema"))} ccxt={s.get("ccxt")}')


def emit_state(s):
    say('STATE_B64=' + base64.b64encode(json.dumps(s, sort_keys=True).encode()).decode())


# ----------------------------------------------------------------- log checks
TS = re.compile(r'^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}[,.]\d+ ')


def sig(line):
    line = TS.sub('', line)
    line = re.sub(r'0x[0-9a-fA-F]+', 'H', line)
    return re.sub(r'\d+(\.\d+)?', 'N', line)[:200]


# [ERROR] lines every engine start logs, so a time-window baseline cannot see
# them when the previous engine ran for longer than the window. Exact substrings,
# matching deploy-hardening.ps1's exclusion. Only [ERROR] lines are exempted -
# the Traceback/TypeError/AttributeError/CRITICAL check never is.
KNOWN_STARTUP_ERRORS = (
    # The platform-level client in main.py has no env API key (keys are per user,
    # in the DB). Logged right after the startup banner, before any user runtime.
    'Failed to authenticate: binance requires "apiKey" credential',
)


def logchecks(add, post):
    pid, t = os.environ['VZ_NEW_PID'], int(os.environ['VZ_RESTART_AT'])
    new = sh('journalctl', f'_PID={pid}', '-o', 'cat', '--no-pager').splitlines()
    base = sh('journalctl', '-u', 'tradingbot', '--since', f'@{t - 21600}', '--until', f'@{t}',
              '-o', 'cat', '--no-pager').splitlines()
    cycles = sum('Cycle finished in' in l for l in new)
    add('PASS' if cycles >= 1 else 'FAIL', 'completed engine cycles since restart', str(cycles))

    fatal = [l for l in new if re.search(r'Traceback|TypeError|AttributeError|\[CRITICAL\]', l)]
    add('PASS' if not fatal else 'FAIL', 'no Traceback / TypeError / AttributeError / CRITICAL',
        f'{len(fatal)} line(s)', fatal[:20])

    known = {sig(l) for l in base if '[ERROR]' in l}
    errs = [l for l in new if '[ERROR]' in l]
    startup = [l for l in errs if any(k in l for k in KNOWN_STARTUP_ERRORS)]
    rest = [l for l in errs if l not in startup]
    unexpected = [l for l in rest if sig(l) not in known]
    add('PASS' if not unexpected else 'FAIL', 'no unexpected ERROR',
        f'{len(errs)} ERROR line(s) since restart; {len(startup)} known startup line(s); '
        f'{len(rest) - len(unexpected)} match an ERROR already logged in the 6 h before the restart; '
        f'{len(unexpected)} new', unexpected[:20])
    if startup:
        add('NOTE', 'known startup ERROR (logged at every engine start, baseline)', f'{len(startup)}', startup[:5])
    if rest and not unexpected:
        add('NOTE', 'ERROR lines that also occurred before the deploy', f'{len(rest)}', rest[:5])

    safety = [l for l in new if re.search(r'orphan|EMERGENCY|flatten|unprotected|SAFE mode|SAFE_MODE|entering safe|SAFE requested', l, re.I)]
    add('PASS' if not safety else 'FAIL', 'no orphan / SAFE / emergency-close lines', f'{len(safety)} line(s)', safety[:20])

    # Margin budget: logged once per run_live() call that has an entry candidate.
    budget = [l for l in new if 'margin budget:' in l]
    unavailable = [l for l in new if 'margin snapshot unavailable' in l]
    placed = [l for l in new if '[SD LIVE] resting ' in l]
    reasons = [l for l in new if re.search(r'MARGIN_SNAPSHOT_UNAVAILABLE|MARGIN_PER_TRADE_CAP|MARGIN_CAP|INSUFFICIENT_AVAILABLE_MARGIN', l)]
    sig_rows = [r for r in (post.get('signals_after') or []) if r[7] and re.match(r'(MARGIN_|INSUFFICIENT_AVAILABLE_MARGIN)', str(r[7]))]
    if unavailable:
        add('FAIL', 'margin snapshot readable in production',
            'the engine could not read the margin snapshot - it sends NO live entries until fixed', unavailable[:10])
    elif placed and not budget:
        add('FAIL', 'margin budget evaluated before every live entry', 'an entry was placed with no margin budget line', placed[:10])
    elif budget:
        add('PASS', 'margin-cap logging when an entry candidate is evaluated', f'{len(budget)} budget line(s)',
            budget[:10] + reasons[:10] + [f'signal_event {r[0]} {r[3]} {r[6]} {r[7]}' for r in sig_rows[:10]])
    else:
        add('NOT_EXERCISED', 'margin-cap logging',
            'no live entry candidate was evaluated since the restart - nothing to log yet (check again later)')

    fills = [(i, l) for i, l in enumerate(new) if 'FILLED ON PLACEMENT' in l]
    for i, l in fills:
        m = re.search(r'\]\s+(\S+)\s+(?:PARTIALLY )?FILLED ON PLACEMENT', l)
        sym = m.group(1) if m else '?'
        protected = any(f'[{sym}] Resting exchange stop placed' in x for x in new[i + 1:i + 60])
        add('PASS' if protected else 'FAIL', f'instant fill {sym} protected in the same cycle', l[:200])
    if not fills:
        add('NOT_EXERCISED', 'instant-fill protection path', 'no entry filled on placement since the restart')
    pend = [l for l in new if 'on placement' in l and 'left PENDING' in l]
    if pend:
        add('NOTE', 'fills on placement left PENDING for the next cycle', f'{len(pend)}', pend[:10])


def verify():
    pre = json.loads(base64.b64decode(os.environ['VZ_PRE_B64']).decode())
    problems, notes = [], []
    post = jsonable(snapshot(problems, signals_after=pre.get('max_signal_id') or 0))
    consistency(post, problems, notes)
    res = []

    def add(status, name, detail='', evidence=()):
        res.append((status, name, detail, list(evidence)))

    for n in SERVICES:
        st = post['services'][n]['state']
        add('PASS' if st == 'active' else 'FAIL', f'{n} active', st)
    p0, p1, want = pre['services']['tradingbot']['pid'], post['services']['tradingbot']['pid'], os.environ['VZ_NEW_PID']
    add('PASS' if p1 == want and p1 != p0 else 'FAIL', 'tradingbot is the engine this deploy started', f'pid {p0} -> {p1} (expected {want})')
    w0, w1 = pre['services']['signaldeck-web']['pid'], post['services']['signaldeck-web']['pid']
    add('PASS' if w0 == w1 else 'NOTE', 'signaldeck-web not restarted', f'pid {w0} -> {w1}')
    for f in FILES:
        add('PASS' if post['hashes'][f] == RELEASE.get(f) else 'FAIL', f'live {f} == shipped bytes', post['hashes'][f])
    for f in ('config.yaml', '.env'):
        add('PASS' if post['hashes'][f] == pre['hashes'][f] else 'FAIL', f'{f} unchanged',
            f"{pre['hashes'][f][:16]} -> {post['hashes'][f][:16]}")
    add('PASS' if post.get('dry_run') == pre.get('dry_run') else 'FAIL', 'dry_run unchanged', f"{pre.get('dry_run')} -> {post.get('dry_run')}")
    add('PASS' if post.get('margin_settings') == pre.get('margin_settings') else 'FAIL', 'margin settings unchanged',
        json.dumps(post.get('margin_settings')))
    add('PASS' if post.get('user1') == pre.get('user1') else 'FAIL', 'user 1 paper_mode/bot_enabled/health_status/safe_mode_reason unchanged',
        f"{json.dumps(pre.get('user1'))} -> {json.dumps(post.get('user1'))}")

    if post.get('positions') is not None:
        pre_live = {r[0]: r for r in pre['db_live']}
        post_live = {r[0]: r for r in post['db_live']}
        pre_pos = {p[0]: p for p in pre['positions']}
        post_pos = {p[0]: p for p in post['positions']}
        pre_oo, post_oo = {o[1] for o in pre['open_orders']}, {o[1] for o in post['open_orders']}
        pre_algo, post_algo = {a[1] for a in pre['algo_orders']}, {a[1] for a in post['algo_orders']}

        def filled_now(rid):
            """A live row that was PENDING before (or is new) and is now OPEN with position + stop."""
            q = post_live.get(rid)
            return bool(q and q[4] == 'OPEN' and (rid not in pre_live or pre_live[rid][4] == 'PENDING')
                        and nsym(q[2]) in post_pos and q[7] and str(q[7]) in post_algo)

        bad, expl = [], []
        for sym, p in pre_pos.items():
            if post_pos.get(sym) != p:
                bad.append(f'position {sym}: {p} -> {post_pos.get(sym)}')
        for sym in sorted(post_pos.keys() - pre_pos.keys()):
            rows = [r[0] for r in post_live.values() if r[1] == 1 and nsym(r[2]) == sym and filled_now(r[0])]
            (expl if rows else bad).append(f'new position {post_pos[sym]}' + (f' = engine fill of DB #{rows[0]}, stop resting' if rows else ' - no matching filled DB row'))
        add('PASS' if not bad else 'FAIL', 'existing Binance positions unchanged', f'{len(pre_pos)} before, {len(post_pos)} after', bad + expl)

        bad, expl = [], []
        for oid in sorted(pre_oo - post_oo):
            row = next((r for r in pre_live.values() if str(r[6]) == oid), None)
            if row and filled_now(row[0]):
                expl.append(f'entry order {oid} ({row[2]}) filled -> DB #{row[0]} OPEN with a resting stop')
            else:
                bad.append(f'open order {oid} disappeared ({next((o for o in pre["open_orders"] if o[1] == oid), None)})')
        for oid in sorted(post_oo - pre_oo):
            row = next((r for r in post_live.values() if str(r[6]) == oid), None)
            if row and row[4] == 'PENDING' and row[0] not in pre_live:
                expl.append(f'new resting entry {oid} ({row[2]}) = DB #{row[0]} PENDING')
            else:
                bad.append(f'new open order {oid} not explained by a new DB PENDING row')
        add('PASS' if not bad else 'FAIL', 'existing open orders preserved', f'{len(pre_oo)} before, {len(post_oo)} after', bad + expl)

        bad, expl = [], []
        for aid in sorted(pre_algo - post_algo):
            bad.append(f'algo order {aid} disappeared ({next((a for a in pre["algo_orders"] if a[1] == aid), None)})')
        for aid in sorted(post_algo - pre_algo):
            row = next((r for r in post_live.values() if aid in (str(r[7]), str(r[8]))), None)
            if row and filled_now(row[0]):
                expl.append(f'new bracket order {aid} for the fill of DB #{row[0]} {row[2]}')
            elif row and row[0] in pre_live and pre_live[row[0]][4] == 'OPEN' and str(row[8]) == aid and not pre_live[row[0]][8]:
                expl.append(f'take-profit {aid} re-placed for DB #{row[0]} {row[2]} (the TP retry path)')
            else:
                bad.append(f'new algo order {aid} not explained by a DB row')
        add('PASS' if not bad else 'FAIL', 'existing algo (stop / take-profit) orders preserved', f'{len(pre_algo)} before, {len(post_algo)} after', bad + expl)

        bad, expl = [], []
        for rid, r in pre_live.items():
            q = post_live.get(rid)
            if q == r:
                continue
            if r[4] == 'PENDING' and filled_now(rid):
                expl.append(f'DB #{rid} {r[2]} PENDING -> OPEN (fill, protected)')
            elif q and q[4] == r[4] == 'OPEN' and q[:8] == r[:8] and not r[8] and q[8]:
                expl.append(f'DB #{rid} {r[2]} take-profit id set ({q[8]})')
            else:
                bad.append(f'DB #{rid}: {r} -> {q}')
        for rid in sorted(post_live.keys() - pre_live.keys()):
            q = post_live[rid]
            if q[1] == 1 and ((q[4] == 'PENDING' and str(q[6]) in post_oo) or filled_now(rid)):
                expl.append(f'new DB #{rid} {q[2]} {q[4]} (engine entry, matching Binance order/position)')
            else:
                bad.append(f'new live DB row {q} not matched on Binance')
        add('PASS' if not bad else 'FAIL', 'no unexpected live DB OPEN/PENDING changes', f'{len(pre_live)} before, {len(post_live)} after', bad + expl)
    else:
        add('FAIL', 'Binance state readable after the deploy', 'could not read positions/orders')

    pc0 = {(r[0], r[2]): r[3] for r in pre['db_counts'] if not r[1]}
    pc1 = {(r[0], r[2]): r[3] for r in post['db_counts'] if not r[1]}
    lc0 = [r for r in pre['db_counts'] if r[1]]
    lc1 = [r for r in post['db_counts'] if r[1]]
    add('PASS' if pc0 == pc1 else 'NOTE', 'live OPEN/PENDING counts', f'{pc0} -> {pc1}')
    if lc0 != lc1:
        add('NOTE', 'paper OPEN/PENDING counts changed (normal paper-engine activity)', f'{lc0} -> {lc1}')
    for p in problems:
        add('FAIL', 'exchange <-> DB consistency after the deploy', p)
    for n in notes:
        add('NOTE', 'after the deploy', n)

    logchecks(add, post)

    for status, name, detail, ev in res:
        say(f'check={status} | {name} | {detail}')
        for e in ev:
            say(f'    evidence: {str(e)[:230]}')
    fails = [r for r in res if r[0] == 'FAIL']
    say('')
    summary('pre', pre)
    summary('post', post)
    emit_state(post)
    say(f'checks_failed={len(fails)}')
    say(f'checks_not_exercised={sum(r[0] == "NOT_EXERCISED" for r in res)}')
    return 1 if fails else 0


def main():
    mode = sys.argv[1]
    if mode == 'snapshot':
        tag, expect = sys.argv[2], sys.argv[3]
        problems, notes = [], []
        s = jsonable(snapshot(problems))
        consistency(s, problems, notes)
        summary(tag, s)
        for n in notes:
            say(f'note={n}')
        states = set(s['file_state'].values())
        if states == {'RELEASE'} and expect == 'BASE':
            emit_state(s)
            say('file_states=ALL_RELEASE')
            return 3
        if states != {expect}:
            problems.append(f'server files are not all {expect}: {s["file_state"]}')
        for p in problems:
            say(f'problem={p}')
        emit_state(s)
        return 2 if problems else 0
    if mode == 'verify':
        return verify()
    say(f'unknown mode {mode}')
    return 2


sys.exit(main())
'@

# --- compile check on the SERVER's interpreter, in memory only (compile(), python -B:
# --- no bytecode, nothing written). argv[1] = bundle:<json file> (preflight: the
# --- release bytes travel inside the step script) or dir:<staging dir> (-Execute).
$CompilePy = @'
import base64, hashlib, json, os, re, sys

ROOT = os.environ['VZ_ROOT']
ALLOW = os.environ['VZ_ALLOW'].split()
PATCH = os.environ['VZ_FILES'].split()
RELEASE = {}
for line in os.environ.get('VZ_RELEASE', '').splitlines():
    parts = line.split()
    if len(parts) == 2:
        RELEASE[parts[1]] = parts[0]
src = sys.argv[1]
if src.startswith('bundle:'):
    with open(src[7:], encoding='ascii') as fh:
        bundle = {k: base64.b64decode(v) for k, v in json.load(fh).items()}
    patch_bytes = lambda f: bundle[f]
elif src.startswith('dir:'):
    def patch_bytes(f):
        with open(os.path.join(src[4:], f), 'rb') as fh:
            return fh.read()
else:
    sys.exit(f'bad source {src}')

print(f'python={sys.version.split()[0]}')
blocking, notes, texts = [], [], {}
for f in PATCH:
    if f not in ALLOW:
        blocking.append(f'patch file {f} is not in the compile allowlist')
for f in ALLOW:
    try:
        if f in PATCH:
            data = patch_bytes(f)
            h = hashlib.sha256(data).hexdigest()
            if h != RELEASE.get(f):
                blocking.append(f'{f}: release bytes sha256 {h} != pinned {RELEASE.get(f)}')
            origin = 'release'
        else:
            with open(os.path.join(ROOT, f), 'rb') as fh:
                data = fh.read()
            origin = 'production'
    except (OSError, KeyError) as e:
        blocking.append(f'{f}: missing ({type(e).__name__}: {e})')
        continue
    texts[f] = data.decode('utf-8', 'replace')
    try:
        compile(data, f, 'exec')
        print(f'compile_ok={f} ({origin})')
    except (SyntaxError, ValueError) as e:
        blocking.append(f'{f} ({origin}) does not compile: {e}')

# Everything else is not shipped and not on the approved list: informational,
# unless an allowlisted file mentions the module by name.
others = []
for top in ('main.py', 'core', 'database'):
    base = os.path.join(ROOT, top)
    if os.path.isfile(base):
        cands = [top]
    else:
        cands = [os.path.relpath(os.path.join(d, n), ROOT)
                 for d, ds, ns in os.walk(base) if '__pycache__' not in d for n in ns if n.endswith('.py')]
    others += [c.replace(os.sep, '/') for c in cands if c.replace(os.sep, '/') not in ALLOW]
print(f'unlisted_py_files={len(others)}')
for f in sorted(others):
    try:
        with open(os.path.join(ROOT, f), 'rb') as fh:
            compile(fh.read(), f, 'exec')
    except (SyntaxError, ValueError) as e:
        stem = os.path.splitext(os.path.basename(f))[0]
        users = [a for a, t in texts.items() if re.search(r'\b' + re.escape(stem) + r'\b', t)]
        if users:
            blocking.append(f'{f} does not compile AND is referenced by {users}: {e}')
        else:
            notes.append(f'{f} does not compile ({e}) - not on the allowlist, not shipped, not referenced by any allowlisted file: non-blocking')
    except OSError as e:
        notes.append(f'{f} unreadable: {e}')

print(f'compile_checked={len(texts)} of {len(ALLOW)} allowlisted')
for n in notes:
    print(f'note={n}')
for b in blocking:
    print(f'compile_blocking={b}')
print(f'compile_blocking_count={len(blocking)}')
sys.exit(1 if blocking else 0)
'@

function Get-RemotePrelude {
    return (@(
        'set -u'
        "ROOT='$RemoteRoot'"
        "STAGING='$Staging'"
        "FILES='$($Files -join ' ')'"
        "RELEASE_LINES='$ReleaseLines'"
        "BASE_LINES='$BaseLines'"
        "WATCHER_UNIT_SHA='$WatcherUnitSha'"
        "WATCHER_SCRIPT_SHA='$WatcherScriptSha'"
        "PID0='$($script:PID0)'"
        "T0='$($script:T0)'"
        "NEW_PID='$($script:NEWPID)'"
        "RESTART_AT='$($script:RESTART_AT)'"
        "CYCLES='$Cycles'"
        "DEADMAN='$Deadman'"
        "PRE_B64='$($script:PRE_B64)'"
        "ALLOW='$($CompileAllowlist -join ' ')'"
        'PYF="/tmp/vz-safety-$$.py"'
        'CHK="/tmp/vz-safety-$$-compile.py"'
        'BUNDLE="/tmp/vz-safety-$$-bundle.json"'
        'export VZ_ROOT="$ROOT" VZ_FILES="$FILES" VZ_RELEASE="$RELEASE_LINES" VZ_BASE="$BASE_LINES" VZ_PRE_B64="$PRE_B64" VZ_NEW_PID="$NEW_PID" VZ_RESTART_AT="$RESTART_AT" VZ_ALLOW="$ALLOW"'
        'fail() { rm -f "$PYF" "$CHK" "$BUNDLE"; echo "RESULT=FAIL:$*"; exit 1; }'
        'engine_pid() { systemctl show tradingbot -p MainPID --value; }'
        'starts_since_t0() { journalctl -u tradingbot --since "@$T0" --no-pager -o cat 2>/dev/null | grep -c "Started Crypto Trading Bot"; }'
    ) -join "`n")
}

$Steps = [ordered]@{}

$Steps['preflight'] = @'
# STEP preflight (READ-ONLY: systemctl/journalctl/sha256sum reads, DB SELECTs, Binance GETs)
echo "server_epoch=$(date +%s)"
for s in tradingbot signaldeck-web tradingbot-watcher; do echo "service: $s $(systemctl is-active $s) pid=$(systemctl show $s -p MainPID --value)"; done
w=$(systemctl is-active tradingbot-watcher); echo "watcher_state=$w"
[ "$w" = active ] || fail "tradingbot-watcher is '$w' (expected active) - unknown state, not deploying"
[ -z "$(systemctl show tradingbot-watcher -p DropInPaths --value)" ] || fail "tradingbot-watcher has drop-in overrides - not the audited unit"
u=$(sha256sum /etc/systemd/system/tradingbot-watcher.service | cut -d' ' -f1); echo "watcher_unit_sha=$u"
s=$(sha256sum "$ROOT/watcher.sh" | cut -d' ' -f1); echo "watcher_script_sha=$s"
[ "$u" = "$WATCHER_UNIT_SHA" ] || fail "tradingbot-watcher.service changed since the 2026-09-30 audit"
[ "$s" = "$WATCHER_SCRIPT_SHA" ] || fail "watcher.sh changed since the 2026-09-30 audit"
sudo -n true 2>/dev/null || fail "passwordless sudo is not available"
command -v systemd-run >/dev/null || fail "systemd-run not found - the dead-man timer cannot be armed"
e=$(systemctl is-active tradingbot); p=$(engine_pid)
echo "engine_state=$e"; echo "engine_pid=$p"; echo "engine_nrestarts=$(systemctl show tradingbot -p NRestarts --value)"
[ "$e" = active ] && [ "$p" != 0 ] || fail "tradingbot is not active"
[ "$(systemctl is-active signaldeck-web)" = active ] || fail "signaldeck-web is not active"
d=$(stat -c %d "$ROOT"); [ "$(stat -c %d "$ROOT/core")" = "$d" ] || fail "core/ is on another filesystem - rename would not be atomic"
ls -d "$ROOT"/.deploy-staging-* 2>/dev/null | sed 's/^/note=leftover staging dir: /'
journalctl _PID="$p" -o short-iso --no-pager -n 3000 2>/dev/null | grep 'Cycle finished in' | tail -3 | sed 's/^/recent_cycle: /'
# Compile check (read-only, in memory): allowlisted production files + the release
# bytes (carried in this script, written only to /tmp) on the server's interpreter.
cat > "$CHK" <<'CHKEOF'
__CHECK__
CHKEOF
cat > "$BUNDLE" <<'BUNDLEEOF'
__BUNDLE__
BUNDLEEOF
"$ROOT/venv/bin/python" -B "$CHK" "bundle:$BUNDLE"; rc=$?
rm -f "$CHK" "$BUNDLE"
[ "$rc" = 0 ] || fail "compile check of the allowlist + release files failed (see compile_blocking= lines)"
cat > "$PYF" <<'PYEOF'
__PY__
PYEOF
"$ROOT/venv/bin/python" -B "$PYF" snapshot preflight BASE; rc=$?
rm -f "$PYF"
[ "$rc" = 3 ] && { echo "RESULT=ALREADY_DEPLOYED"; exit 0; }
[ "$rc" = 0 ] || fail "read-only state checks found problems (see problem= lines)"
echo RESULT=OK
'@

$Steps['snapshot-pre'] = @'
# STEP snapshot-pre (READ-ONLY, taken right before the deploy window)
p=$(engine_pid); echo "engine_pid=$p"
[ "$p" = "$PID0" ] || fail "engine PID changed since the preflight ($PID0 -> $p) - not deploying"
cat > "$PYF" <<'PYEOF'
__PY__
PYEOF
"$ROOT/venv/bin/python" -B "$PYF" snapshot pre BASE; rc=$?
rm -f "$PYF"
[ "$rc" = 0 ] || fail "pre-deploy state check found problems (see problem= lines) - nothing changed"
echo RESULT=OK
'@

$Steps['validate'] = @'
# STEP validate (read-only on live files; reads the staged files; compiles in memory)
( cd "$STAGING" && printf '%s\n' "$RELEASE_LINES" | sha256sum -c --quiet - ) || fail "staged files do not match the pinned hashes"
cat > "$CHK" <<'CHKEOF'
__CHECK__
CHKEOF
"$ROOT/venv/bin/python" -B "$CHK" "dir:$STAGING"; rc=$?
rm -f "$CHK"
[ "$rc" = 0 ] || fail "compile check of the allowlist + staged files failed (see compile_blocking= lines)"
echo RESULT=OK
'@

$Steps['pause-watcher'] = @'
# STEP pause-watcher
p=$(engine_pid); [ "$p" = "$PID0" ] || fail "engine PID changed before the pause ($PID0 -> $p) - not deploying"
sudo -n systemd-run --unit="$DEADMAN" --description="VIZHI deploy dead-man: start tradingbot-watcher" --on-active=20min "$(command -v systemctl)" start tradingbot-watcher >/dev/null 2>&1 || fail "could not arm the dead-man timer (watcher not stopped)"
t=$(systemctl is-active "$DEADMAN.timer"); echo "deadman_timer=$t"
[ "$t" = active ] || fail "dead-man timer is '$t' (watcher not stopped)"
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

$Steps['apply'] = @'
# STEP apply (atomic rename in the fixed order; only with the watcher stopped)
[ "$(systemctl is-active tradingbot-watcher)" = inactive ] || fail "watcher is not stopped - refusing to touch live files (nothing applied)"
p=$(engine_pid); [ "$p" = "$PID0" ] || fail "engine PID changed before apply (nothing applied)"
( cd "$ROOT" && printf '%s\n' "$BASE_LINES" | sha256sum -c --quiet - ) || fail "live files are no longer the production base (nothing applied)"
( cd "$STAGING" && printf '%s\n' "$RELEASE_LINES" | sha256sum -c --quiet - ) || fail "staged files do not match the pinned hashes (nothing applied)"
for f in $FILES; do chmod --reference="$ROOT/$f" -- "$STAGING/$f" || fail "chmod of staged $f failed (nothing applied)"; done
PREV="$STAGING/_previous"
for f in $FILES; do mkdir -p -- "$(dirname "$PREV/$f")" && ln -f -- "$ROOT/$f" "$PREV/$f" || fail "cannot keep a link to live $f (nothing applied)"; done
renamed=""
undo() {
  for g in $renamed; do mv -f -- "$PREV/$g" "$ROOT/$g" && echo "rolled_back=$g"; done
  ( cd "$ROOT" && sha256sum $FILES ) | sed 's/^/after_undo: /'
}
for f in $FILES; do
  if mv -f -- "$STAGING/$f" "$ROOT/$f"; then renamed="$renamed $f"; echo "renamed=$f"
  else echo "rename failed at $f - undoing"; undo; fail "rename failed at $f; files already renamed were renamed back - live tree is the pre-deploy version"; fi
done
( cd "$ROOT" && sha256sum $FILES ) | sed 's/^/live_sha256: /'
if ! ( cd "$ROOT" && printf '%s\n' "$RELEASE_LINES" | sha256sum -c --quiet - ); then
  undo; fail "live hashes do not match the uploaded bytes; all files renamed back - live tree is the pre-deploy version"
fi
echo "live_hashes=match the uploaded bytes"
# Bytecode written now, while the watcher is paused - so the restarted engine writes none.
( cd "$ROOT" && "$ROOT/venv/bin/python" -m py_compile core/exchange_handler.py core/supply_demand.py ) && echo "bytecode_prewarmed=core/exchange_handler.py core/supply_demand.py" || echo "bytecode_prewarm=failed (the engine compiles at start instead)"
p=$(engine_pid); echo "engine_pid=$p"
[ "$p" = "$PID0" ] || fail "engine PID changed during apply (new files are in place)"
echo "engine_starts_since_t0=$(starts_since_t0)"
rm -rf -- "$STAGING" && echo "staging_removed=yes"
echo RESULT=OK
'@

$Steps['idle-restart'] = @'
# STEP idle-restart (the ONE intentional tradingbot restart, only between cycles; web NOT restarted)
[ "$(systemctl is-active tradingbot-watcher)" = inactive ] || fail "watcher is running - refusing to restart (engine NOT restarted)"
p=$(engine_pid); [ "$p" = "$PID0" ] || fail "engine PID changed before the idle restart (engine NOT restarted by this script)"
( cd "$ROOT" && printf '%s\n' "$RELEASE_LINES" | sha256sum -c --quiet - ) || fail "live files are not all the release (engine NOT restarted)"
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
# STEP wait-cycle (read-only: completed cycles of the new engine)
q=$NEW_PID; e=unknown
deadline=$(( $(date +%s) + 240 * CYCLES ))
while :; do
  e=$(systemctl is-active tradingbot); q2=$(engine_pid)
  [ "$q2" = "$q" ] || fail "engine PID changed while waiting for cycles ($q -> $q2) - it restarted again"
  c=$(journalctl _PID="$q" -o cat --no-pager 2>/dev/null | grep -c 'Cycle finished in')
  [ "$c" -ge "$CYCLES" ] && break
  [ "$(date +%s)" -lt "$deadline" ] || fail "only $c of $CYCLES completed cycle(s) within $((240 * CYCLES))s (state=$e pid=$q)"
  sleep 2
done
echo "engine_pid=$q"; echo "engine_state=$e"; echo "completed_cycles=$c"
journalctl _PID="$q" -o cat --no-pager | grep 'Cycle finished in' | head -"$CYCLES" | sed 's/^/cycle: /'
n=$(starts_since_t0); echo "engine_starts_since_t0=$n"
[ "$n" = 1 ] || fail "tradingbot started $n times since the deploy began (expected exactly 1)"
echo RESULT=OK
'@

$Steps['resume-watcher'] = @'
# STEP resume-watcher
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

$Steps['verify'] = @'
# STEP verify (READ-ONLY: post-deploy snapshot, comparison with the pre-deploy snapshot, log checks)
cat > "$PYF" <<'PYEOF'
__PY__
PYEOF
"$ROOT/venv/bin/python" -B "$PYF" verify; rc=$?
rm -f "$PYF"
[ "$rc" = 0 ] || fail "post-deploy verification failed (see check=FAIL lines)"
echo RESULT=OK
'@

# The release bytes, base64 per file, for the read-only preflight compile check.
$BundleMap = [ordered]@{}
foreach ($p in $Plan) { $BundleMap[$p.File] = [Convert]::ToBase64String([IO.File]::ReadAllBytes((Resolve-Path -LiteralPath $p.Local).Path)) }
$BundleJson = ($BundleMap.Keys | ForEach-Object { '"' + $_ + '": "' + $BundleMap[$_] + '"' }) -join ",`n"
$BundleJson = "{`n" + $BundleJson + "`n}"

function Get-StepScript([string]$Name) {
    $body = $Steps[$Name].Replace('__PY__', $Py).Replace('__CHECK__', $CompilePy).Replace('__BUNDLE__', $BundleJson)
    return ((Get-RemotePrelude) + "`n" + $body) -replace "`r`n", "`n"
}

function Save-State([string]$Label, [string]$B64) {
    if (-not $B64) { return }
    $path = Join-Path $LogDir "$Stamp-safety-patch-state-$Label.json"
    [IO.File]::WriteAllText($path, [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($B64)), $LogEncoding)
    Log "  state saved: $path"
}

function Invoke-RemoteStep([string]$Name) {
    $script = Get-StepScript $Name
    $bytes  = [Text.Encoding]::UTF8.GetBytes($script)
    $b64    = [Convert]::ToBase64String($bytes)
    $sha    = (Get-FileHash -InputStream ([IO.MemoryStream]::new($bytes)) -Algorithm SHA256).Hash.ToLower().Substring(0, 16)
    $tmp    = "/tmp/vz-safety-$Stamp-$Name.sh"
    Log "[$Name] running on server (script sha256 $sha)"
    $out = @($b64 | ssh -o BatchMode=yes $HostAlias "base64 -di > $tmp && bash $tmp 2>&1; rc=`$?; rm -f $tmp; exit `$rc")
    $rc = $LASTEXITCODE
    $values = @{}; $result = $null
    foreach ($line in $out) {
        if ($line -match '^STATE_B64=(.*)$') { $values['STATE_B64'] = $Matches[1]; Write-LogFile "  STATE_B64=<$($Matches[1].Length) chars, saved as json>"; continue }
        Log "  $line"
        if ($line -match '^RESULT=(.*)$') { $result = $Matches[1] }
        elseif ($line -match '^([A-Za-z_0-9]+)=(.*)$') { $values[$Matches[1]] = $Matches[2] }
    }
    $ok = (($result -eq 'OK' -or $result -eq 'ALREADY_DEPLOYED') -and $rc -eq 0)
    $reason = if ($ok) { '' } elseif ($result -like 'FAIL:*') { $result.Substring(5) } else { "no result from the server (ssh exit $rc)" }
    return [pscustomobject]@{ Ok = $ok; Result = $result; Reason = $reason; Values = $values; Lines = $out }
}

$RollbackText = @(
    "ROLLBACK PROCEDURE (NOT executed - only if explicitly instructed). Same deploy-window rules:"
    "  1. ssh $HostAlias `"sudo systemctl stop tradingbot-watcher; systemctl is-active tradingbot-watcher`"   # must print inactive"
    "  2. ssh $HostAlias `"mkdir -p $RemoteRoot/.rollback-$Stamp && tar xzf $Backup -C $RemoteRoot/.rollback-$Stamp && cd $RemoteRoot/.rollback-$Stamp && sha256sum $($Files -join ' ')`"   # must equal the production base hashes above"
    "  3. ssh $HostAlias `"cd $RemoteRoot && for f in $($Files -join ' '); do chmod --reference=`$f .rollback-$Stamp/`$f && mv -f .rollback-$Stamp/`$f `$f; done && sha256sum $($Files -join ' ') && rm -rf .rollback-$Stamp`""
    "  4. ONE restart while the engine sleeps between cycles: sudo systemctl restart tradingbot"
    "  5. verify one completed cycle, positions/orders/DB; only then: sudo systemctl start tradingbot-watcher"
)

function Stop-Safely([string]$Why, [string]$State) {
    Log ""
    Log "STOPPED: $Why"
    Log "STATE: $State"
    Log "No rollback was attempted. tradingbot is not restarted again by this script."
    $RollbackText | ForEach-Object { Log $_ }
    Log "Log: $LogPath"
    exit 1
}

# ===========================================================================
# 3. Remote read-only preflight
# ===========================================================================
Log ""
Log "== 3. Remote preflight (READ-ONLY: no copy, no stop/start/restart, no order actions)"
$pre = Invoke-RemoteStep 'preflight'
Save-State 'preflight' $pre.Values['STATE_B64']
if ($pre.Result -eq 'ALREADY_DEPLOYED') {
    Log ""
    Log "RESULT: ALREADY_DEPLOYED - all 3 server files already match the release. Nothing to do; nothing changed."
    Log "Log: $LogPath"
    exit 0
}
if (-not $pre.Ok) { Fail "preflight: $($pre.Reason). Nothing was copied, stopped or restarted." }
$script:PID0 = $pre.Values['engine_pid']
$script:T0   = $pre.Values['server_epoch']

Log ""
Log "Deploy plan for -Execute (each step stops the deploy on failure):"
Log "  1. confirm (type DEPLOY)        2. backup $Backup"
Log "  3. upload to $Staging; staged sha256 == pinned"
Log "  4. validate: compile the 22-file allowlist + staged files on the server (unrelated broken .py = note)"
Log "  5. snapshot-pre (read-only)     6. pause-watcher (+ 20-min dead-man timer $Deadman)"
Log "  7. apply: rename $($Files -join ' -> '); live sha256 == uploaded bytes"
Log "  8. idle-restart: ONE tradingbot restart between cycles (signaldeck-web is not restarted)"
Log "  9. wait-cycle: >= $Cycles completed cycle(s), exactly 1 engine start"
Log " 10. resume-watcher: watcher active, no second engine restart within 20s"
Log " 11. verify: post snapshot vs pre, log checks (Traceback/TypeError/AttributeError/CRITICAL, new ERRORs, SAFE/orphan,"
Log "     margin budget lines, instant-fill protection)"
Log "Remote step scripts (exact code) are in the log file."
foreach ($name in $Steps.Keys) {
    Write-LogFile "----- $name -----"
    (Get-StepScript $name) -split "`n" | ForEach-Object { Write-LogFile "  | $_" }
}

if (-not $Execute) {
    Log ""
    Log "PREFLIGHT PASSED. Read-only: nothing copied, stopped, started or restarted; no order placed, cancelled or changed."
    Log "Log: $LogPath"
    exit 0
}

# ===========================================================================
# 4. EXECUTE
# ===========================================================================
Log ""
Write-Host "This deploys the 3 files above to $HostAlias inside a deploy window:" -ForegroundColor Yellow
Write-Host "tradingbot-watcher is paused, the files are renamed into place, tradingbot is restarted ONCE," -ForegroundColor Yellow
Write-Host "and the watcher is started again. signaldeck-web is not restarted." -ForegroundColor Yellow
$answer = Read-Host "Type DEPLOY to continue"
if ($answer -ne 'DEPLOY') { Fail "not confirmed - nothing was changed" }
Log "confirmed by operator"

function Invoke-Ssh([string]$Command) {
    ssh -o BatchMode=yes $HostAlias $Command
    if ($LASTEXITCODE -ne 0) { Fail "remote command failed ($LASTEXITCODE): $Command" }
}

Log "Backing up the live files -> $Backup"
Invoke-Ssh "mkdir -p /home/ubuntu/deploy-backups && cd $RemoteRoot && tar czf $Backup $remoteList && tar tzf $Backup"
Invoke-Ssh "mkdir -p '$Staging/core'"
Log "Uploading to staging (not watched; no live file touched)..."
foreach ($p in $Plan) {
    scp -o BatchMode=yes $p.Local "${HostAlias}:${Staging}/$($p.File)"
    if ($LASTEXITCODE -ne 0) { Invoke-Ssh "rm -rf '$Staging'"; Fail "upload failed for $($p.File); staging removed, live files untouched" }
    Log "  staged $($p.File)"
}
$staged = @(ssh -o BatchMode=yes $HostAlias "cd '$Staging' && sha256sum $remoteList")
$verified = 0
foreach ($line in $staged) {
    if ($line -match '^([0-9a-f]{64})\s+(\S+)$') {
        Log "  staged sha256 $($Matches[1])  $($Matches[2])"
        if ($ReleaseSha[$Matches[2]] -ne $Matches[1]) { Invoke-Ssh "rm -rf '$Staging'"; Fail "staged $($Matches[2]) does not match the pinned hash; staging removed" }
        $verified++
    }
}
if ($verified -ne $Files.Count) { Invoke-Ssh "rm -rf '$Staging'"; Fail "only $verified of $($Files.Count) staged files verified; staging removed" }

$r = Invoke-RemoteStep 'validate'
if (-not $r.Ok) { Invoke-Ssh "rm -rf '$Staging'"; Fail "validate: $($r.Reason). Staging removed; nothing live changed." }

$r = Invoke-RemoteStep 'snapshot-pre'
Save-State 'pre' $r.Values['STATE_B64']
if (-not $r.Ok) { Invoke-Ssh "rm -rf '$Staging'"; Fail "snapshot-pre: $($r.Reason). Staging removed; nothing live changed." }
$script:PRE_B64 = $r.Values['STATE_B64']

$script:WatcherTouched = $false
$script:WatcherBack    = $false
try {
    $script:WatcherTouched = $true
    $r = Invoke-RemoteStep 'pause-watcher'
    if (-not $r.Ok) { Stop-Safely "pause-watcher: $($r.Reason)" "no live file changed; staging left at $Staging" }

    $r = Invoke-RemoteStep 'apply'
    if (-not $r.Ok) { Stop-Safely "apply: $($r.Reason)" "apply is all-or-nothing - the lines above show whether the live tree is the base or the release; tradingbot NOT restarted" }

    $r = Invoke-RemoteStep 'idle-restart'
    if (-not $r.Ok) { Stop-Safely "idle-restart: $($r.Reason)" "release files are live; see the lines above for whether the engine was restarted" }
    $script:NEWPID     = $r.Values['engine_pid_new']
    $script:RESTART_AT = $r.Values['restart_at']
    Log "tradingbot restarted once at an idle point: PID $script:PID0 -> $script:NEWPID"

    $r = Invoke-RemoteStep 'wait-cycle'
    if (-not $r.Ok) { Stop-Safely "wait-cycle: $($r.Reason)" "release files are live; engine restarted once (PID $script:NEWPID)" }

    $r = Invoke-RemoteStep 'resume-watcher'
    if (-not $r.Ok) { Stop-Safely "resume-watcher: $($r.Reason)" "release files are live; engine restarted once (PID $script:NEWPID)" }
    $script:WatcherBack = $true
} finally {
    if ($script:WatcherTouched -and -not $script:WatcherBack) {
        Log ""
        Log "RECOVERY: starting tradingbot-watcher again (tradingbot is NOT restarted, nothing is rolled back)..."
        $rec = Invoke-RemoteStep 'restore-watcher'
        if ($rec.Ok) { Log "RECOVERY OK: watcher active, dead-man timer cancelled, tradingbot PID unchanged by the recovery." }
        else { Log "RECOVERY FAILED: $($rec.Reason). The dead-man timer $Deadman starts the watcher within 20 minutes of the pause - check it." }
        Log "Log: $LogPath"
    }
}

Log ""
Log "== Post-deploy verification (read-only)"
$v = Invoke-RemoteStep 'verify'
Save-State 'post' $v.Values['STATE_B64']
if (-not $v.Ok) {
    Stop-Safely "post-deploy verification: $($v.Reason)" "release files live; tradingbot restarted once (PID $script:PID0 -> $script:NEWPID); watcher active. Exact before/after state is above and in the saved pre/post json."
}
$notExercised = @($v.Lines | Where-Object { $_ -like 'check=NOT_EXERCISED*' })
Log ""
Log "DEPLOYED AND VERIFIED: 3 files live, tradingbot restarted exactly once (PID $script:PID0 -> $script:NEWPID), watcher active, all checks passed."
if ($notExercised.Count) {
    Log "Not exercised yet (no live entry candidate since the restart) - check later, read-only:"
    $notExercised | ForEach-Object { Log "  $_" }
    Log "  ssh $HostAlias `"journalctl -u tradingbot --since @$script:RESTART_AT -o cat | grep -E 'margin budget:|margin snapshot unavailable|MARGIN_|INSUFFICIENT_AVAILABLE_MARGIN|FILLED ON PLACEMENT|Resting exchange stop placed'`""
}
Log "Backup: $Backup"
$RollbackText | ForEach-Object { Log $_ }
Log "Log: $LogPath"
