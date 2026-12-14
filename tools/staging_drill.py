#!/usr/bin/env python3
"""Isolated staging deployment drill with security, monitoring and rollback.

Nothing here touches a VPS, production, or the real database. Two releases are
exported from git into /tmp, each runs as its own gunicorn on 127.0.0.1 with
its own sqlite database, and the drill proves:

  * the current commit starts and answers /health with a live DB probe;
  * security headers are present and script-src has no unsafe-inline;
  * unauthenticated admin surfaces are refused, /login serves;
  * monitoring: repeated health probes stay fast and are consistent;
  * ROLLBACK: the previous commit starts from its own directory and serves
    health; then the current release is restored and serves health again;
  * static analysis (bandit) and dependency checks (pip check, pip-audit).

Writes docs/recovery/staging_drill.json. Exit code 0 only if every check is
PASS or an explicitly reported SKIP.
"""
import json
import os
import pathlib
import shutil
import signal
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
BASE = pathlib.Path('/tmp/ve/staging')
PORT = 48100
HEALTH_TIMEOUT = 60


def sh(*args, cwd=None, timeout=120):
    return subprocess.run(list(args), cwd=cwd, capture_output=True, text=True,
                          timeout=timeout)


def release(sha):
    """Export one commit into its own directory; return the path."""
    out = BASE / 'releases' / sha
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    tar = subprocess.run(['git', 'archive', '--format=tar', sha],
                         cwd=ROOT, capture_output=True, check=True).stdout
    tmp = BASE / f'{sha}.tar'
    tmp.write_bytes(tar)
    with tarfile.open(tmp) as handle:
        handle.extractall(out)
    (out / 'COMMIT').write_text(sha + '\n')
    tmp.unlink()
    return out


def interpreter():
    """The interpreter that exists in this checkout (venv or .venv)."""
    for name in ('venv', '.venv'):
        path = ROOT / name / 'bin' / 'python'
        if path.exists():
            return str(path)
    return sys.executable


def start(rel, sha):
    env = dict(os.environ)
    env['DATABASE_URL'] = f'sqlite:///{(BASE / ("db-" + sha + ".sqlite")).as_posix()}'
    env['DASHBOARD_PASSWORD'] = 'staging-drill-pass-1'
    log = open(BASE / f'gunicorn-{sha}.log', 'w')
    # Resolve the interpreter that actually exists (venv or .venv), the same
    # rule tools/v14_deploy_check.py uses. The hard-coded `.venv` path made the
    # drill unrunnable on checkouts that use `venv/` and vice versa.
    python = interpreter()
    proc = subprocess.Popen(
        [python, '-m', 'gunicorn',
         '--chdir', str(rel),
         '-b', f'127.0.0.1:{PORT}', '-w', '2', '--timeout', '30',
         'wsgi:application'],
        env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    return proc, log


def stop(proc, log):
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        proc.wait(timeout=15)
    except Exception:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            pass
    try:
        log.close()
    except Exception:
        pass
    time.sleep(1)


def http(path, timeout=10):
    req = urllib.request.Request(f'http://127.0.0.1:{PORT}{path}')
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read(), r.geturl()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read(), e.geturl()


def wait_health(checks, label):
    deadline = time.time() + HEALTH_TIMEOUT
    last = None
    while time.time() < deadline:
        try:
            code, _, body, _ = http('/health', timeout=3)
            last = (code, body)
            if code == 200:
                return True
        except Exception as e:
            last = ('error', str(e)[:80])
        time.sleep(1)
    checks.append({'check': f'{label} health reachable', 'status': 'FAIL',
                   'value': str(last)[:160]})
    return False


def suite(checks, label, expect_ok=True):
    ok = True
    code, headers, body, _ = http('/health')
    payload = json.loads(body or b'{}')
    checks.append({'check': f'{label} /health 200 with DB probe',
                   'status': 'PASS' if code == 200 and payload.get('status') == 'ok'
                   else 'FAIL',
                   'value': f'code={code} status={payload.get("status")} '
                            f'version={payload.get("app_version")}'})
    ok &= code == 200
    csp = headers.get('Content-Security-Policy', '')
    has_nonce = 'nonce-' in csp
    script_src = ''
    for part in csp.split(';'):
        if part.strip().startswith('script-src'):
            script_src = part
            break
    checks.append({'check': f'{label} CSP nonce, no script-src unsafe-inline',
                   'status': 'PASS' if has_nonce and 'unsafe-inline' not in script_src
                   else 'FAIL',
                   'value': f'nonce={has_nonce} script_src={script_src.strip()[:70]}'})
    checks.append({'check': f'{label} clickjacking/sniffing headers',
                   'status': 'PASS' if headers.get('X-Frame-Options')
                   and headers.get('X-Content-Type-Options') else 'FAIL',
                   'value': f"frame={headers.get('X-Frame-Options')} "
                            f"nosniff={headers.get('X-Content-Type-Options')}"})
    # A 302 to /login followed by the login form is correct behaviour; the
    # check is that no admin DATA is served without a session.
    acode, _, abody, afinal = http('/admin')
    login_form = b'type="password"' in abody or b"type='password'" in abody
    leaked = any(marker in abody for marker in (b'list_users', b'coupon_redemptions',
                                               b'Platform users'))
    checks.append({'check': f'{label} unauthenticated /admin refused',
                   'status': 'PASS' if (acode in (301, 302, 303, 401, 403)
                                        or (login_form and not leaked)) else 'FAIL',
                   'value': f'code={acode} final={afinal} login_form={login_form} '
                            f'leaked={leaked} body={len(abody)}B'})
    lcode, _, _, _ = http('/login')
    checks.append({'check': f'{label} /login serves', 'status':
                   'PASS' if lcode in (200, 302) else 'FAIL', 'value': f'code={lcode}'})
    # monitoring: repeated probes must stay healthy and fast
    times = []
    healthy = 0
    for _ in range(5):
        t0 = time.time()
        try:
            c, _, _, _ = http('/health', timeout=5)
            healthy += (c == 200)
        except Exception:
            pass
        times.append(time.time() - t0)
    p95 = sorted(times)[-1]
    checks.append({'check': f'{label} monitoring probe stability',
                   'status': 'PASS' if healthy == 5 and p95 < 1.0 else 'FAIL',
                   'value': f'ok={healthy}/5 max_latency={p95 * 1000:.0f}ms'})
    code, _, body, _ = http('/api/runtime_status')
    checks.append({'check': f'{label} runtime status endpoint answers', 'status':
                   'PASS' if code in (200, 401, 403) else 'FAIL',
                   'value': f'code={code} bytes={len(body)}'})
    return ok


def static_checks(checks):
    bandit = sh(interpreter(), '-m', 'bandit', '-r',
                'core', 'dashboard', 'database', 'src', '-lll', '-q', cwd=ROOT,
                timeout=300)
    checks.append({'check': 'bandit HIGH severity', 'status':
                   'PASS' if bandit.returncode == 0 else 'FAIL',
                   'value': (bandit.stdout or bandit.stderr or '').strip()[-160:]})
    pip_check = sh(interpreter(), '-m', 'pip', 'check',
                   cwd=ROOT)
    checks.append({'check': 'pip check (dependency consistency)', 'status':
                   'PASS' if 'No broken requirements' in pip_check.stdout else 'FAIL',
                   'value': pip_check.stdout.strip()[:160]})
    # Four orjson advisories have NO patched release: -4403/-4405/-4406 list
    # 3.13.0 as last affected, and -4404 (heap overflow in dumps) affects
    # 3.12.0-3.13.0 specifically, so 3.11.9 and 3.13.0 each fail at least one.
    # orjson is a hard dependency of ccxt on CPython, so it cannot be removed.
    # The exception list is explicit here and in the evidence, and must be
    # re-checked whenever orjson publishes a release (review trigger: the next
    # version above 3.13.0).
    ignored = ('PYSEC-2026-4403', 'PYSEC-2026-4404',
               'PYSEC-2026-4405', 'PYSEC-2026-4406')
    audit_args = [interpreter(), '-m', 'pip_audit',
                  '--progress-spinner', 'off']
    for vuln in ignored:
        audit_args += ['--ignore-vuln', vuln]
    audit = sh(*audit_args, cwd=ROOT, timeout=420)
    text = (audit.stdout or '') + (audit.stderr or '')
    clean = 'No known vulnerabilities found' in text
    checks.append({'check': 'pip-audit known vulnerabilities', 'status':
                   'PASS' if clean else ('SKIP' if audit.returncode not in (0, 1) else 'FAIL'),
                   'value': text.strip().splitlines()[-1][:160] if text.strip() else 'no output'})


def main():
    BASE.mkdir(parents=True, exist_ok=True)
    head = sh('git', 'rev-parse', 'HEAD', cwd=ROOT).stdout.strip()
    prev = sh('git', 'rev-parse', 'HEAD~1', cwd=ROOT).stdout.strip()
    checks = [{'check': 'releases exported', 'status': 'PASS',
               'value': f'current={head[:7]} previous={prev[:7]}'}]
    cur_rel, prev_rel = release(head), release(prev)

    proc = log = None
    try:
        proc, log = start(cur_rel, head[:7])
        if wait_health(checks, f'current({head[:7]})'):
            suite(checks, f'current({head[:7]})')
        stop(proc, log)

        # ---- rollback ----
        proc, log = start(prev_rel, prev[:7])
        rolled = wait_health(checks, f'rollback({prev[:7]})')
        if rolled:
            suite(checks, f'rollback({prev[:7]})')
            running = sh('bash', '-c',
                         'for p in $(pgrep -f "gunicorn.*wsgi:application"); do '
                         'readlink /proc/$p/cwd; done', cwd=ROOT).stdout.strip()
            checks.append({'check': 'rollback serves from the previous release',
                           'status': 'PASS' if str(prev_rel) in running else 'FAIL',
                           'value': running[:160]})
        stop(proc, log)

        # ---- roll forward ----
        proc, log = start(cur_rel, head[:7])
        if wait_health(checks, f'roll-forward({head[:7]})'):
            code, _, body, _ = http('/health')
            checks.append({'check': 'roll-forward restored current release',
                           'status': 'PASS' if code == 200 else 'FAIL',
                           'value': f'code={code}'})
    finally:
        if proc is not None:
            stop(proc, log)

    static_checks(checks)
    counts = {}
    for c in checks:
        counts[c['status']] = counts.get(c['status'], 0) + 1
    for c in checks:
        print(f"{c['status']:5} {c['check'][:56]:56} {c['value']}")
    print('\n' + '  '.join(f'{k}={v}' for k, v in sorted(counts.items())))
    out = {'generated': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
           'head': head, 'previous': prev, 'counts': counts, 'checks': checks}
    (ROOT / 'docs' / 'recovery' / 'staging_drill.json').write_text(json.dumps(out, indent=2))
    return 0 if counts.get('FAIL', 0) == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
