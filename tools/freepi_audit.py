#!/usr/bin/env python3
"""Run Free Pi (pi CLI + free-pi provider) headless for an independent audit.

Verified invocation (2026-12-13):
  free-pi-cli 0.6.30 bundles @earendil-works/pi-coding-agent 1.2.0.
  The wrapper is a TUI launcher; the underlying pi CLI supports `--print`.
  A provider extension registers the signed-in free-pi provider
  (https://api.freepi.ai/v1, openai-completions) with the token from
  ~/.free-pi/agent/credentials.json.

This runner never prints the token. It records the exact command, duration,
stdout/stderr, exit code and the session transcript directory. It fails loudly
when the agent does not produce the requested report.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROVIDER = ROOT / 'tools' / 'freepi_provider.mjs'
NPM_ROOT = '/usr/lib/node_modules'
PI_CLI = (Path(NPM_ROOT) / 'free-pi-cli' / 'node_modules' /
          '@earendil-works' / 'pi-coding-agent' / 'dist' / 'bundle' / 'cli.js')
NODE = shutil.which('node') or '/usr/bin/node'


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
    ap.add_argument('--worktree', required=True)
    ap.add_argument('--prompt-file', required=True)
    ap.add_argument('--report', required=True,
                    help='path (relative to worktree) the agent must write')
    ap.add_argument('--outdir', required=True)
    ap.add_argument('--round', required=True)
    ap.add_argument('--model', default='deepseek/deepseek-v4-flash')
    ap.add_argument('--timeout', type=int, default=2400)
    ap.add_argument('--retries', type=int, default=1)
    ap.add_argument('--tools', default='read,bash,grep,find,ls,write,edit')
    ap.add_argument('--thinking', default='medium')
    args = ap.parse_args(argv)
    worktree = Path(args.worktree).resolve()
    outdir = Path(args.outdir).resolve()
    outdir.mkdir(parents=True, exist_ok=True)
    prompt = Path(args.prompt_file).read_text(encoding='utf-8')
    session_dir = outdir / 'sessions'
    session_dir.mkdir(exist_ok=True)
    report_path = worktree / args.report
    meta = {'round': args.round, 'model': args.model,
            'worktree': str(worktree), 'started_utc':
            datetime.now(timezone.utc).isoformat(),
            'pi_cli': str(PI_CLI), 'provider': str(PROVIDER),
            'attempts': []}
    if not PI_CLI.is_file():
        meta['error'] = f'pi CLI missing: {PI_CLI}'
        (outdir / f'{args.round}.meta.json').write_text(
            json.dumps(meta, indent=2) + '\n')
        return 3
    env = dict(os.environ, HOME=os.environ.get('HOME', '/home/ubuntu'),
               FREEPI_MODEL=args.model, FREEPI_HERDR='0',
               FREEPI_NO_AUTO_UPDATE='1', FREEPI_NO_GRAVITY_PIXEL='1')
    ok = False
    for attempt in range(1, args.retries + 1):
        sid = f'audit-{args.round}-{uuid.uuid4().hex[:8]}'
        cmd = [NODE, str(PI_CLI), '--extension', str(PROVIDER),
               '--provider', 'free-pi', '--model', args.model,
               '--print', '--approve', '--mode', 'text',
               '--thinking', args.thinking,
               '--session-dir', str(session_dir), '--session-id', sid,
               '--tools', args.tools, '--', prompt]
        log_path = outdir / f'{args.round}.attempt{attempt}.log'
        started = time.monotonic()
        with open(log_path, 'w', encoding='utf-8') as log:
            try:
                proc, elapsed = _run(cmd, str(worktree), args.timeout, env,
                                     log)
                rc = proc.returncode
            except subprocess.TimeoutExpired as exc:
                log.write(f'\nTIMEOUT after {args.timeout}s\n')
                if exc.stdout:
                    log.write(str(exc.stdout))
                proc, rc, elapsed = None, None, round(
                    time.monotonic() - started, 1)
        produced = report_path.is_file() and report_path.stat().st_size > 0
        meta['attempts'].append({
            'attempt': attempt, 'session_id': sid, 'rc': rc,
            'elapsed_s': elapsed, 'report': str(report_path),
            'report_bytes': report_path.stat().st_size
            if report_path.exists() else 0,
            'log': str(log_path), 'produced_report': produced,
            'stdout_tail': (open(log_path, encoding='utf-8', errors='replace')
                            .read()[-800:])})
        if rc == 0 and produced:
            ok = True
            break
        time.sleep(5)
    meta['ok'] = ok
    meta['finished_utc'] = datetime.now(timezone.utc).isoformat()
    (outdir / f'{args.round}.meta.json').write_text(
        json.dumps(meta, indent=2) + '\n')
    print(json.dumps({'ok': ok, 'round': args.round,
                      'report': str(report_path),
                      'meta': str(outdir / f'{args.round}.meta.json')},
                     indent=2))
    return 0 if ok else 4


if __name__ == '__main__':
    sys.exit(main())
