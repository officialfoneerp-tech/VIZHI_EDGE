#!/usr/bin/env python3
"""Native FreePI CLI driver for VIZHI autonomous research (no FreePI API).

Uses the installed authenticated `/usr/bin/free-pi-cli` interactive CLI in a
dedicated tmux server/session, inside a bubblewrap sandbox that hides
`/home`, `/tmp`, `/mnt`, `/media`, `/opt`, `/srv`, `/var` and exposes only:

* the isolated task workdir (rw);
* an isolated runtime HOME (`<runtime>/.free-pi/agent/credentials.json` copied
  0600 from the native CLI's own sign-in store; the CLI's built-in credential
  guard blocks agent tools from reading it; no secret-vault/other sessions
  copied);
* explicitly allowed public data directories (ro).

No FreePI API/HTTP calls are made by this module; all model traffic happens
inside the native CLI. Only the Free Unlimited models currently labelled in
the native CLI are allowed. The driver captures `/usage` before/after tasks
and fails closed on any credit/bonus change or loss of Free Unlimited label.

Read-only with respect to live paper books/services; never starts/stops them.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

CLI = '/usr/bin/free-pi-cli'
BWRAP = shutil.which('bwrap') or '/usr/bin/bwrap'
TMUX = shutil.which('tmux') or '/usr/bin/tmux'
PRIMARY_MODEL = 'deepseek-v4.1-flash'
REVIEWER_MODEL = 'glm-5.3-flash'
MODEL_DISPLAY = {
    PRIMARY_MODEL: 'DeepSeek V4.1 Flash',
    REVIEWER_MODEL: 'GLM 5.3 Flash',
}
ALLOWED_MODELS = frozenset((PRIMARY_MODEL, REVIEWER_MODEL))
SOURCE_AGENT_DIR = Path('/home/ubuntu/.free-pi/agent')
EMAIL_RE = re.compile(r'[\w.+-]+@[\w.-]+')
ANSI_RE = re.compile(r'\x1b\[[0-9;?]*[a-zA-Z]|\x1b\][^\x07]*\x07')


def now_utc():
    return datetime.now(timezone.utc).isoformat()


def sanitize(text: str) -> str:
    """Remove account emails/PII-like addresses from captured screens/logs."""
    return EMAIL_RE.sub('<redacted-email>', text or '')


def _run(cmd, timeout=20):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def prepare_runtime_home(runtime_home, workdir, model=PRIMARY_MODEL):
    """Create isolated CLI HOME with copied native sign-in (no secret vault)."""
    runtime_home = Path(runtime_home)
    agent_dir = runtime_home / '.free-pi' / 'agent'
    agent_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(runtime_home, 0o700)
    os.chmod(runtime_home / '.free-pi', 0o700)
    os.chmod(agent_dir, 0o700)
    cred_src = SOURCE_AGENT_DIR / 'credentials.json'
    cred_dst = agent_dir / 'credentials.json'
    if not cred_dst.exists():
        if not cred_src.exists():
            raise RuntimeError('native FreePI sign-in credentials not found')
        shutil.copyfile(cred_src, cred_dst)   # never read/print content
        os.chmod(cred_dst, 0o600)
    # non-secret config/consent only; never copy secret-vault or sessions
    cfg = runtime_home / '.free-pi' / 'config.json'
    cfg.write_text(json.dumps({'secretShield': True, 'herdr': False,
                               'autoUpdate': False}))
    os.chmod(cfg, 0o600)
    for name in ('consent.json', 'last-seen-version'):
        src = SOURCE_AGENT_DIR / name
        if src.exists() and not (agent_dir / name).exists():
            shutil.copyfile(src, agent_dir / name)
            os.chmod(agent_dir / name, 0o600)
    (agent_dir / 'source-asked').touch()
    (agent_dir / 'trust.json').write_text(json.dumps({str(workdir): True}))
    os.chmod(agent_dir / 'trust.json', 0o600)
    (agent_dir / 'default-model.json').write_text(json.dumps({
        'provider': 'free-pi', 'model': model, 'thinkingLevel': 'high'}))
    # decline Agent Drive onboarding; no cloud storage/keys copied
    (agent_dir / 'agent-drive-offer.json').write_text(json.dumps({
        'answer': 'no', 'at': now_utc()}))
    os.chmod(agent_dir / 'agent-drive-offer.json', 0o600)
    # copy public fd/rg helper binaries so CLI does not download at startup
    for src_root in (Path('/home/ubuntu/.pi/agent/bin'),
                     Path('/home/ubuntu/.free-pi/agent/bin')):
        if src_root.exists():
            dst_bin = runtime_home / '.pi' / 'agent' / 'bin'
            dst_bin.mkdir(parents=True, exist_ok=True)
            for name in ('fd', 'rg'):
                src = src_root / name
                dst = dst_bin / name
                if src.exists() and not dst.exists():
                    shutil.copyfile(src, dst)
                    os.chmod(dst, 0o755)
            break
    return runtime_home


def build_bwrap_command(workdir, runtime_home, model=PRIMARY_MODEL,
                        data_binds=None, session_id=None):
    """Construct sandboxed native CLI command (no API/provider extension)."""
    if model not in ALLOWED_MODELS:
        raise ValueError(f'model not allowlisted: {model}')
    workdir = str(Path(workdir).resolve())
    runtime_home = str(Path(runtime_home).resolve())
    cmd = [BWRAP,
           '--ro-bind', '/', '/',
           '--tmpfs', '/home', '--tmpfs', '/tmp', '--tmpfs', '/mnt',
           '--tmpfs', '/media', '--tmpfs', '/opt', '--tmpfs', '/srv',
           '--tmpfs', '/run', '--ro-bind', '/run/systemd/resolve',
           '/run/systemd/resolve', '--tmpfs', '/var', '--proc', '/proc',
           '--dev', '/dev',
           '--dir', '/tmp/data',
           '--bind', runtime_home, runtime_home,
           '--bind', workdir, workdir]
    # public research runtime (no user secrets): VIZHI venv + frozen research code
    for public_dir in ('/home/ubuntu/edge/.venv',
                       '/home/ubuntu/edge-research-v4/tools'):
        src = Path(public_dir)
        if src.exists():
            cmd += ['--ro-bind', str(src), str(src)]
    for name, src in sorted((data_binds or {}).items()):
        src = str(Path(src).resolve())
        if not Path(src).exists():
            continue
        cmd += ['--ro-bind', src, f'/tmp/data/{name}']
    cmd += ['--chdir', workdir,
            '--unshare-pid', '--unshare-ipc', '--die-with-parent',
            '--clearenv',
            '--setenv', 'HOME', runtime_home,
            '--setenv', 'TERM', 'xterm-256color',
            '--setenv', 'PATH', '/home/ubuntu/edge/.venv/bin:/usr/local/bin:/usr/bin:/bin',
            '--setenv', 'LANG', 'C.UTF-8',
            '--setenv', 'LC_ALL', 'C.UTF-8',
            '--setenv', 'USER', 'ubuntu',
            '--setenv', 'LOGNAME', 'ubuntu',
            '--setenv', 'COLUMNS', '160',
            '--setenv', 'LINES', '45',
            '--setenv', 'FREEPI_NO_AUTO_UPDATE', '1',
            '--setenv', 'FREEPI_NO_GRAVITY_PIXEL', '1',
            '--setenv', 'FREEPI_HERDR', '0',
            CLI]
    if session_id:
        cmd += ['--session', session_id, '--model', model]
    else:
        cmd += ['--model', model, '--new']
    return cmd


def parse_usage(text: str):
    """Parse native CLI `/usage` output (latest block)."""
    out = {}
    m = re.findall(r'([0-9][0-9,]*)\s*/\s*([0-9][0-9,]*)\s+credits left today',
                   text)
    if m:
        out['free_left_today'] = int(m[-1][0].replace(',', ''))
        out['free_allowance_today'] = int(m[-1][1].replace(',', ''))
    for key in ('credit', 'bonus'):
        mm = re.findall(rf'^\s*{key}:\s*([0-9,]+)\s+credits remaining', text,
                        re.M)
        if mm:
            out[f'{key}_remaining'] = int(mm[-1].replace(',', ''))
    mm = re.findall(r'^\s*tier:\s*(\S+)', text, re.M)
    if mm:
        out['tier'] = mm[-1]
    mm = re.findall(r'^\s*today tokens:\s*(.+)$', text, re.M)
    if mm:
        out['today_tokens'] = mm[-1].strip()
    mm = re.findall(r'^\s*account:\s*(\S+)', text, re.M)
    if mm:
        out['account'] = sanitize(mm[-1])
    return out


def usage_unchanged(before, after):
    """True only if no free/credit/bonus balance changed."""
    keys = ('free_left_today', 'free_allowance_today',
            'credit_remaining', 'bonus_remaining')
    if not before or not after:
        return False
    return all(before.get(k) == after.get(k) for k in keys)


class NativeCliError(RuntimeError):
    pass


class NativeCliSession:
    """One isolated native FreePI CLI TUI session via its own tmux server."""

    def __init__(self, workdir, runtime_home, model=PRIMARY_MODEL,
                 socket_path=None, data_binds=None, session_id=None):
        if model not in ALLOWED_MODELS:
            raise ValueError(f'model not allowlisted: {model}')
        self.workdir = Path(workdir).resolve()
        self.runtime_home = Path(runtime_home).resolve()
        self.model = model
        self.display = MODEL_DISPLAY[model]
        self.data_binds = data_binds or {}
        self.session_id = session_id
        self.name = f'v23-{uuid.uuid4().hex[:12]}'
        self.socket_path = Path(socket_path or
                                (self.runtime_home.parent / 'tmux.sock'))
        self.socket_path.parent.mkdir(parents=True, exist_ok=True)
        self.started_utc = None
        self.closed = False
        self.transcript = []

    def _tmux(self, *args, timeout=20):
        return _run([TMUX, '-S', str(self.socket_path), *args],
                    timeout=timeout)

    def capture(self, history=0):
        args = ['capture-pane', '-t', self.name, '-p']
        if history:
            args += ['-S', f'-{history}']
        p = self._tmux(*args)
        if p.returncode != 0:
            return ''
        return p.stdout

    def send_text(self, text):
        p = self._tmux('send-keys', '-t', self.name, '-l', text)
        if p.returncode != 0:
            raise NativeCliError(f'tmux send-keys failed: {p.stderr[:200]}')

    def send_key(self, key):
        self._tmux('send-keys', '-t', self.name, key)

    def start(self, timeout=45):
        self.workdir.mkdir(parents=True, exist_ok=True)
        prepare_runtime_home(self.runtime_home, self.workdir, self.model)
        cmd = build_bwrap_command(self.workdir, self.runtime_home, self.model,
                                  self.data_binds, self.session_id)
        # shell string for tmux; bwrap args are safe and quoted
        shell_cmd = shlex.join(cmd)
        p = self._tmux('new-session', '-d', '-s', self.name, '-x', '180',
                       '-y', '50', '-c', str(self.workdir), shell_cmd)
        if p.returncode != 0:
            raise NativeCliError(f'tmux new-session failed: {p.stderr[:300]}')
        self.started_utc = now_utc()
        deadline = time.time() + timeout
        last = ''
        dismissed = 0
        saw_label = False
        while time.time() < deadline:
            time.sleep(1.0)
            last = self.capture(0)
            if not last:
                continue
            full = re.sub(r'\s+', ' ', self.capture(250))
            if self.display in full and 'Free Unlimited' in full:
                saw_label = True
            norm = re.sub(r'\s+', ' ', last)
            if ('Keep working on' in norm or
                    ("What's new in Freepi" in norm and
                     ('Update to' in norm or 'update now or keep working' in norm))) and dismissed < 3:
                self.send_key('Enter')
                dismissed += 1
                time.sleep(1.0)
                continue
            if ((saw_label or ('Free Unlimited' in norm)) and
                    'Keep working on' not in norm and
                    self.display in norm and 'free credits' in norm):
                time.sleep(0.8)
                last2 = self.capture(0)
                norm2 = re.sub(r'\s+', ' ', last2)
                if (self.display in norm2 and 'free credits' in norm2 and
                        'Keep working on' not in norm2):
                    return True
            if any(x in norm for x in ('rate limit', 'usage limit',
                                       'hourly_ceiling', 'queue_wait',
                                       'concurrent_session')):
                break
        tail = sanitize(last[-2500:])
        self.transcript.append(tail)
        self.close()
        raise NativeCliError(
            f'native CLI did not show {self.display} Free Unlimited: '
            f'{tail[-500:]}')

    def wait_for_usage(self, timeout=20):
        deadline = time.time() + timeout
        required = ('free_left_today', 'free_allowance_today',
                    'credit_remaining', 'bonus_remaining')
        while time.time() < deadline:
            text = self.capture(0)
            if ('credits left today' in text and
                    'credits remaining' in text and 'bonus:' in text):
                u = parse_usage(text)
                if all(k in u for k in required):
                    return u
            time.sleep(0.8)
        raise NativeCliError('usage screen not captured completely')

    def usage(self):
        # close an already-open usage overlay only if visible; then native /usage
        cur = self.capture(0)
        if 'credits left today' in cur or 'see details at freepi.ai/dashboard' in cur:
            self.send_key('Escape')
            time.sleep(0.4)
        self._tmux('clear-history', '-t', self.name)
        self.send_text('/usage')
        time.sleep(0.25)
        self.send_key('Enter')
        u = self.wait_for_usage()
        self.send_key('Escape')
        # wait until usage overlay is actually dismissed before continuing
        deadline = time.time() + 4.0
        while time.time() < deadline:
            time.sleep(0.3)
            cur = self.capture(0)
            if ('credits left today' not in cur and
                    'see details at freepi.ai/dashboard' not in cur):
                break
        return u

    def prompt(self, text, timeout=1800, report_path=None, idle_quiet=8.0,
               expected_reply=None):
        """Send one task prompt and wait for completion/report."""
        if '\n' in text or text.startswith('/'):
            raise ValueError('prompt must be a single line not starting with /')
        self._tmux('clear-history', '-t', self.name)
        self.send_text(text)
        time.sleep(0.25)
        self.send_key('Enter')
        start = time.time()
        busy_seen = False
        last_change = time.time()
        prev = ''
        rate_terms = ('you\'ve used today\'s free credits', 'spare capacity is busy',
                      'reached your usage limit', 'hourly_ceiling',
                      'concurrent_session', 'queue_wait', 'global_cap',
                      'rolling_cap', 'daily_cap', 'guest_allowance')
        deadline = start + timeout
        while time.time() < deadline:
            time.sleep(2.5)
            text_now = self.capture(0)
            if text_now != prev:
                prev = text_now
                last_change = time.time()
            low = text_now.lower()
            # Native CLI runaway-loop pause prompt: answer with the CLI's own
            # "Continue without pausing this session" option (Down+Enter) so
            # long pre-registered tasks complete; no limit is bypassed.
            if ('freepi paused after' in low and 'continue?' in low) or (
                    'continue without pausing this session' in low):
                self.send_key('Down')
                time.sleep(0.15)
                self.send_key('Enter')
                last_change = time.time()
                prev = text_now
                time.sleep(0.8)
                continue
            busy = any(x in low for x in ('writing response', 'working',
                                           'esc to interrupt'))
            if busy:
                busy_seen = True
            for term in rate_terms:
                if term in low:
                    raise NativeCliError(f'provider limit/block: {term}; '
                                         f'screen tail: {sanitize(text_now[-1200:])}')
            report_ok = False
            if report_path is not None:
                rp = Path(report_path)
                report_ok = rp.exists() and rp.stat().st_size > 120
            idle = (time.time() - last_change) >= idle_quiet
            marker = 'RESEARCH_DONE' in text_now
            reply_ok = False
            if expected_reply:
                reply_ok = bool(re.search(
                    rf'(?m)^\s*{re.escape(expected_reply)}\s*$', text_now))
            if report_path is not None:
                if report_ok and idle and not busy:
                    return {'ok': True, 'seconds': round(time.time() - start, 1),
                            'report_exists': True, 'busy_seen': busy_seen,
                            'marker_seen': marker}
            elif expected_reply:
                if reply_ok and idle and not busy:
                    return {'ok': True, 'seconds': round(time.time() - start, 2),
                            'report_exists': False, 'busy_seen': busy_seen,
                            'expected_reply_seen': True}
            elif marker and idle and not busy:
                return {'ok': True, 'seconds': round(time.time() - start, 2),
                        'report_exists': False, 'busy_seen': busy_seen,
                        'marker_seen': True}
        self.transcript.append(sanitize(self.capture(200)[-3000:]))
        return {'ok': False, 'timeout': True,
                'seconds': round(time.time() - start, 1),
                'busy_seen': busy_seen}

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            self._tmux('send-keys', '-t', self.name, '-l', '/exit')
            time.sleep(0.2)
            self._tmux('send-keys', '-t', self.name, 'Enter')
            time.sleep(0.8)
        except Exception:
            pass
        try:
            self._tmux('kill-session', '-t', self.name)
        except Exception:
            pass


def verify_native(workdir, runtime_root, model=PRIMARY_MODEL,
                  run_probe=False, data_binds=None):
    """Run a native-CLI availability/usage verification (no API calls)."""
    runtime_root = Path(runtime_root)
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    runtime_home = runtime_root / f'verify-{model}' / 'home'
    out = {'generated_utc': now_utc(), 'cli': CLI, 'model': model,
           'display': MODEL_DISPLAY[model], 'interface': 'native free-pi-cli TUI',
           'opencli_api_used': False, 'sandbox': 'bubblewrap', 'ok': False}
    sess = NativeCliSession(workdir, runtime_home, model=model,
                            socket_path=runtime_root / 'tmux.sock',
                            data_binds=data_binds)
    try:
        sess.start()
        out['free_unlimited_label'] = True
        before = sess.usage()
        out['usage_before'] = before
        probe_ok = None
        if run_probe:
            pr = sess.prompt('Reply with exactly: PI_NATIVE_OK',
                             timeout=120, idle_quiet=4.0,
                             expected_reply='PI_NATIVE_OK')
            probe_ok = bool(pr.get('ok'))
        after = sess.usage()
        out['usage_after'] = after
        out['probe_ok'] = probe_ok
        out['credit_fields_unchanged'] = usage_unchanged(before, after)
        out['delta'] = {k: (after.get(k) - before.get(k)
                            if isinstance(before.get(k), int) and
                            isinstance(after.get(k), int) else None)
                        for k in ('free_left_today', 'free_allowance_today',
                                  'credit_remaining', 'bonus_remaining')}
        out['ok'] = bool(out['free_unlimited_label'] and
                         out['credit_fields_unchanged'] and
                         (probe_ok is not False))
        out['cli_version'] = _run([CLI, '--version']).stdout.strip()
        out['session_transcript_excerpt'] = sanitize(
            (sess.capture(200) if not sess.closed else
             '\n'.join(sess.transcript[-2:]))[-4000:])
        return out
    except Exception as exc:                       # noqa: BLE001 - reported
        out['error'] = f'{type(exc).__name__}: {sanitize(str(exc))[:600]}'
        return out
    finally:
        sess.close()


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--verify', action='store_true')
    ap.add_argument('--model', default=PRIMARY_MODEL)
    ap.add_argument('--workdir', default='/tmp/opencode/freepi-verify-work')
    ap.add_argument('--runtime-root', default='/tmp/opencode/freepi-verify')
    ap.add_argument('--probe', action='store_true')
    ap.add_argument('--json', default=None)
    args = ap.parse_args()
    if not args.verify:
        ap.error('use --verify')
    doc = verify_native(args.workdir, args.runtime_root, model=args.model,
                        run_probe=args.probe)
    if args.json:
        Path(args.json).write_text(json.dumps(doc, indent=2) + '\n')
    print(json.dumps({k: v for k, v in doc.items()
                      if k != 'session_transcript_excerpt'}, indent=2))
    raise SystemExit(0 if doc.get('ok') else 1)
