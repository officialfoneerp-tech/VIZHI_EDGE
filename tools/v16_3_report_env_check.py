#!/usr/bin/env python3
"""V16.3 — verify the report service environment and preserve V16.2 evidence.

Read-only with respect to the running services. It reproduces the actual
systemd service environment (PATH/HOME/GIT_TERMINAL_PROMPT/PYTHONPATH), then:

* reads the remote evidence branch (credential helper invoked with the service
  PATH), and performs an authenticated no-op push (up-to-date) — a write-path
  authentication check that changes nothing;
* runs the packaged report self-test under that environment;
* records the V16.2 report's remote blob and content hash so the historical
  FAIL report can be proven unchanged.

Usage:
  tools/v16_3_report_env_check.py --out research/external_tech/evidence/v16_3/
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORKTREE = Path('/home/ubuntu/edge-report-v16-1')
BRANCH = 'ops/release-evidence'
REPORT = ('research/external_tech/evidence/releases/v16.2/'
          '20261211T0945Z-24h/REPORT.md')


def _env():
    return {
        'HOME': '/home/ubuntu',
        'PATH': '/home/ubuntu/.local/bin:/usr/local/bin:/usr/bin:/bin',
        'GIT_TERMINAL_PROMPT': '0',
        'PYTHONPATH': str(WORKTREE),
        'LANG': 'C.UTF-8',
    }


def _run(cmd, cwd=None, timeout=120):
    proc = subprocess.run(cmd, cwd=cwd, env=_env(), capture_output=True,
                          text=True, timeout=timeout)
    return {'cmd': cmd, 'rc': proc.returncode,
            'stdout': proc.stdout[-800:], 'stderr': proc.stderr[-800:]}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--worktree', default=str(WORKTREE))
    args = ap.parse_args(argv)
    worktree = Path(args.worktree)
    out = {'generated_utc': datetime.now(timezone.utc).isoformat(),
           'service_env': _env(), 'steps': {}}
    out['steps']['worktree'] = {
        'path': str(worktree), 'exists': worktree.is_dir(),
        'head': _run(['git', '-C', str(worktree), 'rev-parse', 'HEAD'])}
    out['steps']['ls_remote'] = _run(
        ['git', '-C', str(worktree), 'ls-remote', 'origin',
         f'refs/heads/{BRANCH}'])
    # Authenticated write path: an up-to-date push still authenticates.
    out['steps']['authenticated_noop_push'] = _run(
        ['git', '-C', str(worktree), 'push', 'origin', BRANCH])
    out['steps']['self_test'] = _run(
        [sys.executable, str(worktree / 'tools' / 'v15_final_report.py'),
         '--self-test'], cwd=str(worktree))
    # Historical V16.2 FAIL report: remote blob and exact content.
    blob = _run(['git', '-C', str(worktree), 'rev-parse',
                 f'origin/{BRANCH}:{REPORT}'])
    raw = subprocess.run(['git', '-C', str(worktree), 'cat-file', 'blob',
                          f'origin/{BRANCH}:{REPORT}'],
                         env=_env(), capture_output=True).stdout
    text = raw.decode('utf-8', 'replace')
    out['steps']['v16_2_report'] = {
        'path': REPORT, 'blob_rc': blob['rc'],
        'blob': blob['stdout'].strip(),
        'sha256': hashlib.sha256(raw).hexdigest(),
        'verdict_line': next((line for line in text.splitlines()
                              if line.startswith('| Verdict |')), None)}
    out['ok'] = bool(
        out['steps']['worktree']['exists']
        and out['steps']['ls_remote']['rc'] == 0
        and out['steps']['authenticated_noop_push']['rc'] == 0
        and out['steps']['self_test']['rc'] == 0
        and out['steps']['v16_2_report']['blob_rc'] == 0
        and out['steps']['v16_2_report']['verdict_line']
        and 'FAIL' in out['steps']['v16_2_report']['verdict_line'])
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, indent=2) + '\n')
    print(json.dumps({'ok': out['ok'],
                      'ls_remote_rc': out['steps']['ls_remote']['rc'],
                      'push_rc': out['steps']['authenticated_noop_push']['rc'],
                      'self_test_rc': out['steps']['self_test']['rc'],
                      'v16_2_report': out['steps']['v16_2_report']},
                     indent=2))
    return 0 if out['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
