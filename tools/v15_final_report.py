#!/usr/bin/env python3
"""Historical V15 report entry point (compatibility shim).

V16.1 moved the reusable reporting workflow to `tools/release_report.py`: no
release identity, PID, monitoring date or output filename is compiled into it
any more. This module remains only because the historical systemd unit and the
V16 evidence reference the filename.

Two things are deliberate here:

* it does **not** regenerate `V15_24H_FINAL_REPORT.md`. The committed V15 file
  is the historical `FAIL` record and is never overwritten; the V15 window had
  no captured deployment baseline, so no V16.1 acceptance report can be
  produced for it without inventing one;
* `--self-test` exercises the current workflow in isolation, which is what the
  V16 evidence and tests call.

New releases/windows use `tools/release_report.py --config <release>.json`.
"""
import argparse
import json
import sys
from datetime import date, datetime
from decimal import Decimal  # noqa: F401 - re-exported for callers
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tools import release_git as _git  # noqa: E402
from tools import release_report as _report  # noqa: E402

# The historical artifact name. It is NOT used to route new output.
REPORT_NAME = 'V15_24H_FINAL_REPORT.md'
HISTORICAL_VERDICT = 'FAIL'
HISTORICAL_WINDOW = '2026-12-09T21:57:24Z → 2026-12-10T21:57:24Z'

# Re-export the reusable pieces under their historical names.
json_default = _report.json_default
dump_json = _report.dump_json
ts = _report.ts
load_samples = _report.load_samples
sample_audit = _report.sample_audit
window_performance = _report.window_performance
post_window_snapshot = _report.post_window_snapshot
render_md = _report.render_md


def git_commit_and_push(repo, paths, message, branch='main', retries=3,
                        push=True):
    """Compatibility wrapper over the audited bounded push implementation."""
    out = _git.commit_and_push(repo, paths, message, branch, push=push,
                               retries=retries, verify_path=REPORT_NAME)
    verification = out.get('verification') or {}
    out.setdefault('head_matches_remote',
                   verification.get('head_matches_remote'))
    out.setdefault('remote_sha', verification.get('remote_sha'))
    out.setdefault('report_on_remote', verification.get('content_matches'))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--self-test', action='store_true')
    ap.add_argument('--worktree', default=None,
                    help='accepted for compatibility; unused')
    ap.add_argument('--wait-min', type=int, default=0,
                    help='accepted for compatibility; unused')
    ap.add_argument('--no-push', action='store_true')
    ap.add_argument('--no-commit', action='store_true')
    ap.add_argument('--start', default=None)
    ap.add_argument('--end', default=None)
    args = ap.parse_args(argv)
    if args.self_test:
        report = _report.self_test()
        print(json.dumps(report, indent=2, default=str))
        return 0 if report['ok'] else 1
    print(json.dumps({
        'ok': False,
        'error': 'the V15 window has no captured deployment baseline; its '
                 'committed report is preserved and is not regenerated',
        'historical_verdict': HISTORICAL_VERDICT,
        'historical_window': HISTORICAL_WINDOW,
        'use': 'tools/release_report.py --config <release>.json',
        'preserved_report': str(ROOT / REPORT_NAME),
    }, indent=2))
    return 2


if __name__ == '__main__':
    sys.exit(main())
