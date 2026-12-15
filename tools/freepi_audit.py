#!/usr/bin/env python3
"""Run Free Pi (pi CLI + free-pi provider) headless for an independent audit.

Free Pi model policy (locked in this tool)
------------------------------------------
The model list is fetched from the server (`GET /client-version`), which labels
every model with an access class:

* ``free_unlimited`` — the limited-time Free Unlimited access class;
* ``free`` — spends the daily allowance;
* ``premium_only`` — needs purchased credits.

**Strict allowlist:** this runner may register/select only the three
server-verified ``free_unlimited`` models named below, and only when the live
catalog labels that id ``access == "free_unlimited"`` and not unavailable:

1. ``glm-5.3-flash`` (GLM 5.3 Flash)
2. ``deepseek-v4.1-flash`` (DeepSeek V4.1 Flash)
3. ``particle`` (Particle-1)

Every other model id — including any additional ``free_unlimited`` model the
server may list in future, every ``free`` daily-credit model, every
``premium_only`` model and legacy aliases — is ignored/rejected. There is no
automatic paid fallback. Unknown ``--models`` requests are refused before any
request is sent.

A zero credit balance is **not** a reason to refuse a verified allowed model:
they keep working on spare capacity after the daily allowance is spent. The
2026-12-15 credit probe recorded no change in `credit_usd`,
`remaining_credits_today`, `remaining_usd_today` or premium credit fields for
one request per allowed model; the server still meters token usage in
`spent_usd_today` (see `FREEPI_MODEL_USAGE_AUDIT.md`). Server limit
instructions are respected: an account-level/time-based block
(`hourly_ceiling`, `queue_wait`, `concurrent*`, `global_cap`, `rolling_cap`,
`daily_cap`) stops the run immediately with the server's `Retry-After` saved
in the meta file, without sleeping in a retry loop or hammering other models.
Per-model capacity codes may move once to the next allowlisted model. The run
never purchases credits or selects a paid model.

One stable session id (``~/.free-pi/agent/vizhi-audit-session``) is reused by
every attempt: Free Pi counts concurrent sessions per id, and minting a new uuid
per process filled the account's four slots after four runs.

The runner never prints the token and never sends repository content outside
the prompt it is given; the model only sees the worktree through its own tools.

    tools/freepi_audit.py --verify                 # tiny access check only
    tools/freepi_audit.py --worktree DIR --prompt-file P --report R \\
        --outdir D --round round5
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROVIDER = ROOT / 'tools' / 'freepi_provider.mjs'
NPM_ROOT = '/usr/lib/node_modules'
PI_CLI = (Path(NPM_ROOT) / 'free-pi-cli' / 'node_modules' /
          '@earendil-works' / 'pi-coding-agent' / 'dist' / 'bundle' / 'cli.js')
NODE = shutil.which('node') or '/usr/bin/node'
BASE_URL = os.environ.get('FREEPI_BASE_URL', 'https://api.freepi.ai').rstrip('/')
CLIENT_VERSION = os.environ.get('FREEPI_CLIENT_VERSION', '0.6.30')
CREDENTIALS = Path(os.environ.get(
    'FREEPI_CREDENTIALS',
    Path.home() / '.free-pi' / 'agent' / 'credentials.json'))
def _session_file():
    """Read at call time so a test or a caller can redirect it."""
    return Path(os.environ.get(
        'FREEPI_SESSION_FILE',
        Path.home() / '.free-pi' / 'agent' / 'vizhi-audit-session'))

# Ordered strict allowlist. No other id may be registered or called.
PREFERRED = ('glm-5.3-flash', 'deepseek-v4.1-flash', 'particle')
ALLOWED_MODELS = frozenset(PREFERRED)

# Codes that mean "this model is busy, try another free-unlimited model".
MODEL_SWITCH_CODES = {
    'model_at_capacity', 'model_requires_credits', 'upstream_error',
    'context_too_long_for_fallback',
}
# Codes that mean "wait, the server told us when".
WAIT_CODES = {
    'hourly_ceiling', 'global_cap', 'queue_wait', 'rolling_cap', 'daily_cap',
    'concurrent', 'concurrent_session', 'guest_allowance',
}
# Never acceptable: these require purchased credits.
PAID_CODES = {'premium_allowance', 'upgrade_required', 'model_requires_credits'}


def _token():
    return json.loads(CREDENTIALS.read_text())['token']


def stable_session_id():
    """The same id the Node provider uses; never a fresh uuid per process."""
    env = os.environ.get('FREEPI_SESSION_ID')
    if env:
        return env
    path = _session_file()
    try:
        existing = path.read_text().strip()
        if existing:
            return existing
    except OSError:
        pass
    sid = str(uuid.uuid4())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(sid + '\n')
    os.chmod(path, 0o600)
    return sid


def _http_json(url, *, data=None, timeout=30, headers=None):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return res.status, dict(res.headers), json.load(res)


def fetch_catalog():
    """Server model catalog with access classes, or None when unreachable."""
    try:
        _, _, doc = _http_json(
            f'{BASE_URL}/client-version',
            headers={'authorization': f'Bearer {_token()}',
                     'x-client-version': CLIENT_VERSION,
                     'x-freepi-cost-exp': '1'},
            timeout=15)
        return doc
    except (urllib.error.URLError, urllib.error.HTTPError, ValueError) as exc:
        return {'error': f'{type(exc).__name__}: {str(exc)[:160]}', 'models': []}


def free_unlimited_models(doc):
    """Return only allowlisted ids the live catalog marks free_unlimited.

    Additional free_unlimited, free (credit-spending), premium_only and legacy
    ids are deliberately dropped: the allowlist is strict, not a filter class.
    """
    rows = []
    for m in (doc or {}).get('models') or []:
        mid = m.get('id')
        if (mid in ALLOWED_MODELS and m.get('access') == 'free_unlimited'
                and not m.get('unavailable')):
            rows.append({'id': mid,
                         'display': m.get('display_name') or m.get('name')
                         or mid,
                         'access': m.get('access'),
                         'usage_x': m.get('usage_x')})
    rank = {mid: i for i, mid in enumerate(PREFERRED)}
    rows.sort(key=lambda r: rank[r['id']])
    return rows


def _chat(model, text='Reply with exactly: PI_VERIFY_OK', max_tokens=16,
          timeout=90):
    if model not in ALLOWED_MODELS:
        raise ValueError(
            f'refusing non-allowlisted model {model!r}; allowed={list(PREFERRED)}')
    body = json.dumps({'model': model,
                       'messages': [{'role': 'user', 'content': text}],
                       'max_tokens': max_tokens,
                       'stream': False}).encode()
    headers = {'authorization': f'Bearer {_token()}',
               'content-type': 'application/json',
               'x-session-id': stable_session_id(),
               'x-client-version': CLIENT_VERSION,
               'user-agent': f'free-pi/{CLIENT_VERSION}'}
    started = time.monotonic()
    try:
        status, resp_headers, doc = _http_json(
            f'{BASE_URL}/v1/chat/completions', data=body,
            timeout=timeout, headers=headers)
        text_out = ''
        try:
            text_out = doc['choices'][0]['message'].get('content') or ''
        except (KeyError, IndexError, TypeError):
            pass
        return {'ok': True, 'status': status, 'seconds':
                round(time.monotonic() - started, 1),
                'content': text_out.strip()[:80],
                'retry_after': resp_headers.get('Retry-After')}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode('utf-8', 'replace')
        code, message, retry = _envelope(raw)
        return {'ok': False, 'status': exc.code, 'code': code,
                'message': message[:240],
                'retry_after': exc.headers.get('Retry-After') or retry,
                'seconds': round(time.monotonic() - started, 1)}
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        return {'ok': False, 'status': None, 'code': 'network',
                'message': f'{type(exc).__name__}: {str(exc)[:160]}',
                'seconds': round(time.monotonic() - started, 1)}


def _envelope(raw):
    """Pull code/message/retry hint out of a Free Pi error body."""
    try:
        doc = json.loads(raw)
    except ValueError:
        return 'unknown', raw[:240], None
    err = doc.get('error') if isinstance(doc.get('error'), dict) else {}
    code = doc.get('code') or err.get('code') or 'unknown'
    message = doc.get('message') or err.get('message') or raw[:240]
    retry = doc.get('retry_after') or err.get('retry_after')
    return str(code), str(message), retry


def _sleep_for(result, default=60.0, cap=300.0):
    hint = result.get('retry_after')
    try:
        seconds = float(hint)
    except (TypeError, ValueError):
        seconds = default
    return max(5.0, min(cap, seconds))


def discover_and_verify(verbose=True):
    """Catalog + one tiny request per allowlisted model, preferred order.

    If the server returns an account-level wait code, stop immediately and
    record retry_after: do not probe more models or retry in a hot loop.
    """
    doc = fetch_catalog()
    models = free_unlimited_models(doc)
    report = {'catalog_error': (doc or {}).get('error'),
              'catalog_fetched_utc': datetime.now(timezone.utc).isoformat(),
              'free_unlimited': models, 'probes': [],
              'blocked': None}
    for m in models:
        probe = _chat(m['id'])
        report['probes'].append({'model': m['id'], **probe})
        if verbose:
            state = 'OK' if probe.get('ok') else probe.get('code')
            print(f"probe {m['id']:24} {state} "
                  f"{probe.get('seconds')}s {probe.get('message', '')[:80]}",
                  flush=True)
        if not probe.get('ok') and probe.get('code') in WAIT_CODES:
            report['blocked'] = {
                'model': m['id'], 'code': probe.get('code'),
                'message': probe.get('message'),
                'retry_after': probe.get('retry_after'),
                'retried': False,
            }
            break
    return report


def _run(cmd, cwd, timeout, env, log):
    started = time.monotonic()
    proc = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True,
                          text=True, timeout=timeout)
    elapsed = round(time.monotonic() - started, 1)
    log.write(proc.stdout or '')
    if proc.stderr:
        log.write('\n--- stderr ---\n' + proc.stderr)
    return proc, elapsed


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--worktree')
    ap.add_argument('--prompt-file')
    ap.add_argument('--report',
                    help='path (relative to worktree) the agent must write')
    ap.add_argument('--outdir')
    ap.add_argument('--round', default='round')
    ap.add_argument('--models', default=','.join(PREFERRED),
                    help='candidate ids, preferred order')
    ap.add_argument('--timeout', type=int, default=4200)
    ap.add_argument('--max-attempts', type=int, default=8)
    ap.add_argument('--sleep', type=float, default=60.0)
    ap.add_argument('--tools', default='read,bash,grep,find,ls,write,edit')
    ap.add_argument('--thinking', default='medium')
    ap.add_argument('--verify', action='store_true',
                    help='discover models and run a tiny request, then exit')
    args = ap.parse_args(argv)

    if args.verify:
        report = discover_and_verify()
        print(json.dumps(report, indent=2))
        return 0 if any(p.get('ok') for p in report['probes']) else 1

    for required in ('worktree', 'prompt_file', 'report', 'outdir'):
        if not getattr(args, required):
            ap.error(f'--{required.replace("_", "-")} is required')
    worktree = Path(args.worktree).resolve()
    outdir = Path(args.outdir).resolve()
    outdir.mkdir(parents=True, exist_ok=True)
    prompt = Path(args.prompt_file).read_text(encoding='utf-8')
    session_dir = outdir / 'sessions'
    session_dir.mkdir(exist_ok=True)
    report_path = worktree / args.report

    catalog = fetch_catalog()
    available = free_unlimited_models(catalog)
    wanted = [m.strip() for m in args.models.split(',') if m.strip()]
    disallowed = [mid for mid in wanted if mid not in ALLOWED_MODELS]
    candidates = ([] if disallowed else
                  [m for mid in wanted for m in available if m['id'] == mid])

    meta = {'round': args.round,
            'started_utc': datetime.now(timezone.utc).isoformat(),
            'worktree': str(worktree), 'pi_cli': str(PI_CLI),
            'provider': str(PROVIDER),
            'session_id': stable_session_id(),
            'policy': {'strict_allowlist': True,
                       'allowed_models': list(PREFERRED)},
            'catalog': {'error': (catalog or {}).get('error'),
                        'free_unlimited': available},
            'requested_models': wanted,
            'disallowed_models': disallowed,
            'candidates': [m['id'] for m in candidates],
            'attempts': []}
    if not PI_CLI.is_file() or not Path(NODE).exists():
        meta['error'] = f'pi CLI/node missing: {PI_CLI}'
        (outdir / f'{args.round}.meta.json').write_text(
            json.dumps(meta, indent=2) + '\n')
        return 3
    if disallowed:
        meta['error'] = (f'refusing non-allowlisted model(s): {disallowed}; '
                         f'allowed free_unlimited ids are {list(PREFERRED)}')
    elif not candidates:
        meta['error'] = ('no allowlisted free_unlimited model available in the '
                         'server catalog; refusing credit/premium/unknown models')
    if not candidates:
        (outdir / f'{args.round}.meta.json').write_text(
            json.dumps(meta, indent=2) + '\n')
        print(meta['error'], file=sys.stderr)
        return 5

    env = dict(os.environ,
               HOME=os.environ.get('HOME', '/home/ubuntu'),
               FREEPI_HERDR='0', FREEPI_NO_AUTO_UPDATE='1',
               FREEPI_NO_GRAVITY_PIXEL='1',
               FREEPI_SESSION_ID=meta['session_id'],
               FREEPI_CLIENT_VERSION=CLIENT_VERSION)
    ok = False
    attempt_no = 0
    for candidate in candidates:
        if attempt_no >= args.max_attempts:
            break
        attempt_no += 1
        model = candidate['id']
        sid = f'audit-{args.round}-{uuid.uuid4().hex[:6]}'
        cmd = [NODE, str(PI_CLI), '--extension', str(PROVIDER),
               '--provider', 'free-pi', '--model', model,
               '--print', '--approve', '--mode', 'text',
               '--thinking', args.thinking,
               '--session-dir', str(session_dir), '--session-id', sid,
               '--tools', args.tools, '--', prompt]
        log_path = outdir / f'{args.round}.{model}.attempt{attempt_no}.log'
        started = time.monotonic()
        with open(log_path, 'w', encoding='utf-8') as log:
            try:
                proc, elapsed = _run(cmd, str(worktree), args.timeout,
                                     dict(env, FREEPI_MODEL=model), log)
                rc = proc.returncode
            except subprocess.TimeoutExpired as exc:
                log.write(f'\nTIMEOUT after {args.timeout}s\n')
                if exc.stdout:
                    log.write(str(exc.stdout))
                proc, rc, elapsed = None, None, round(
                    time.monotonic() - started, 1)
        produced = report_path.is_file() and report_path.stat().st_size > 0
        tail = (Path(log_path).read_text(encoding='utf-8', errors='replace')
                [-900:])
        code, message, retry = _envelope(tail[tail.find('{'):]) \
            if '{' in tail else (None, '', None)
        if not produced:
            # The subprocess log does not carry response headers. A tiny probe
            # gets the server's own Retry-After (round-5 audit E-1) before we
            # decide to wait or switch model.
            probe = _chat(model)
            if not probe.get('ok'):
                code = probe.get('code') or code
                message = probe.get('message') or message
                retry = probe.get('retry_after') or retry
        meta['attempts'].append({
            'attempt': attempt_no, 'model': model, 'access': candidate['access'],
            'session_id': sid, 'rc': rc, 'elapsed_s': elapsed,
            'report': str(report_path),
            'report_bytes': report_path.stat().st_size
            if report_path.exists() else 0,
            'log': str(log_path), 'produced_report': produced,
            'error_code': code,
            # Only the server's own message; never the agent transcript, which
            # can contain repository content (round-5 audit privacy note).
            'server_message': (message or '')[:240]})
        if rc == 0 and produced:
            ok = True
            meta['model_used'] = model
            break
        # Account-level/time-based server block: record the server's wait
        # instruction and stop. Do not sleep in a retry loop, and do not
        # hammer other models while the account is blocked.
        if code in WAIT_CODES:
            meta['blocked'] = {'model': model, 'code': code,
                               'retry_after': retry, 'retried': False}
            print(f'{model}: {code}; stopping without retry '
                  f'(retry_after={retry})', flush=True)
            break
        if code in PAID_CODES:
            meta['refused_paid_model'] = True
            break
        if code in MODEL_SWITCH_CODES:
            print(f'{model}: rc={rc} code={code}; trying the next '
                  f'allowlisted free-unlimited model', flush=True)
        else:
            print(f'{model}: rc={rc} code={code}; stopping', flush=True)
            break
    meta['ok'] = ok
    meta['finished_utc'] = datetime.now(timezone.utc).isoformat()
    (outdir / f'{args.round}.meta.json').write_text(
        json.dumps(meta, indent=2) + '\n')
    print(json.dumps({'ok': ok, 'round': args.round,
                      'model_used': meta.get('model_used'),
                      'report': str(report_path),
                      'meta': str(outdir / f'{args.round}.meta.json')},
                     indent=2))
    return 0 if ok else 4


if __name__ == '__main__':
    sys.exit(main())
