#!/usr/bin/env python3
"""Run a bounded native free-pi-cli stage with Free Unlimited + credit guard.

Research-only orchestration helper for V25. No API/keys, no server tools: refuses
any session that invokes web_search/docs_lookup/image/subagent/credit tools.
Records sanitized usage and tool counts for evidence.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
from tools import freepi_native as native  # noqa: E402

SERVER_TOOLS = {
    'web_search', 'docs_lookup', 'look_at_image', 'generate_image',
    'generate_video', 'svg', 'tweet', 'subagent', 'send_message',
    'submit_plan', 'fusion_plan', 'free_pi_usage', 'free_pi_buy_credits',
    'free_pi_stack', 'freepi_stack', 'create_website', 'manage_websites',
    'artifact', 'preview_3d', 'mobile_device', 'screenshot', 'look_at_audio',
    'analyze_video', 'free_pi_docs', 'free_pi_usage',
}


def find_session(runtime_home: Path, since: float) -> Path | None:
    base = runtime_home / '.free-pi/agent/sessions'
    if not base.exists():
        return None
    files = [p for p in base.rglob('*.jsonl') if p.stat().st_mtime >= since - 5]
    return max(files, key=lambda p: p.stat().st_mtime) if files else None


def scan_session(path: Path | None) -> dict:
    out = {'session_file': str(path) if path else None, 'tool_calls': {},
           'server_tool_calls': [], 'models': {}, 'assistant_turns': 0,
           'session_start_utc': None, 'session_end_utc': None}
    if not path or not path.exists():
        return out
    tools = Counter()
    models = Counter()
    for line in path.read_text(errors='replace').splitlines():
        try:
            o = json.loads(line)
        except Exception:
            continue
        ts = o.get('timestamp')
        if ts:
            if out['session_start_utc'] is None:
                out['session_start_utc'] = ts
            out['session_end_utc'] = ts
        if o.get('type') != 'message':
            continue
        m = o.get('message') or {}
        if m.get('role') != 'assistant':
            continue
        out['assistant_turns'] += 1
        if m.get('model'):
            models[m['model']] += 1
        c = m.get('content') or []
        if isinstance(c, list):
            for x in c:
                if isinstance(x, dict) and x.get('type') == 'toolCall':
                    name = str(x.get('name'))
                    tools[name] += 1
                    if name in SERVER_TOOLS:
                        out['server_tool_calls'].append({
                            'ts': ts, 'name': name, 'id': x.get('id')})
    out['tool_calls'] = dict(tools)
    out['models'] = dict(models)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--workdir', required=True)
    ap.add_argument('--runtime-home', required=True)
    ap.add_argument('--socket', required=True)
    ap.add_argument('--model', default=native.PRIMARY_MODEL)
    ap.add_argument('--label', required=True)
    ap.add_argument('--timeout', type=int, default=600)
    ap.add_argument('--expected-reply', default='V25_RESEARCH_DONE')
    ap.add_argument('--evidence-out', required=True)
    ap.add_argument('--prompt-file', default=None)
    args = ap.parse_args(argv)

    workdir = Path(args.workdir).resolve()
    runtime_home = Path(args.runtime_home).resolve()
    prompt = (Path(args.prompt_file).read_text()
              if args.prompt_file else
              "Read TASK.md in this directory and execute it fully. Write all "
              "required files. When finished reply with the exact completion line "
              "specified in TASK.md.")
    started = time.time()
    started_utc = datetime.now(timezone.utc).isoformat()
    out = {
        'label': args.label, 'model': args.model, 'started_utc': started_utc,
        'workdir': str(workdir), 'runtime_home': str(runtime_home),
        'timeout_s': args.timeout, 'native_cli': native.CLI,
        'api_or_opencode_used': False, 'free_unlimited_label': False,
        'credit_fields_unchanged': False, 'server_tools_used': False,
        'ok': False, 'error': None,
    }
    sess = native.NativeCliSession(workdir, runtime_home, model=args.model,
                                   socket_path=Path(args.socket))
    try:
        sess.start(timeout=60)
        out['free_unlimited_label'] = True
        before = sess.usage()
        out['usage_before'] = before
        pr = sess.prompt(prompt, timeout=args.timeout, report_path=None,
                         idle_quiet=10.0, expected_reply=args.expected_reply)
        out['prompt_result'] = pr
        after = sess.usage()
        out['usage_after'] = after
        out['credit_fields_unchanged'] = native.usage_unchanged(before, after)
        out['delta'] = {
            k: (after.get(k) - before.get(k)
                if isinstance(before.get(k), int) and isinstance(after.get(k), int)
                else None)
            for k in ('free_left_today', 'free_allowance_today',
                      'credit_remaining', 'bonus_remaining')}
        out['cli_version'] = native._run([native.CLI, '--version']).stdout.strip()
        sess.close()
        scan = scan_session(find_session(runtime_home, started))
        out['session'] = scan
        out['server_tools_used'] = bool(scan.get('server_tool_calls'))
        out['ok'] = bool(pr.get('ok') and out['credit_fields_unchanged'] and
                         not out['server_tools_used'])
        if not pr.get('ok'):
            out['error'] = f"prompt incomplete/timeout: {pr}"
        elif not out['credit_fields_unchanged']:
            out['error'] = f"credit/bonus changed: before={before} after={after}"
        elif out['server_tools_used']:
            out['error'] = f"forbidden server tools used: {scan['server_tool_calls']}"
        return out
    except Exception as exc:  # noqa: BLE001
        out['error'] = native.sanitize(f'{type(exc).__name__}: {str(exc)[:1000]}')
        try:
            out['usage_after'] = sess.usage()
        except Exception:
            pass
        return out
    finally:
        try:
            sess.close()
        except Exception:
            pass
        out['finished_utc'] = datetime.now(timezone.utc).isoformat()
        Path(args.evidence_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.evidence_out).write_text(json.dumps(out, indent=2, default=str) + '\n')
        print(json.dumps({
            'label': out['label'], 'ok': out['ok'],
            'free_unlimited_label': out['free_unlimited_label'],
            'credit_fields_unchanged': out['credit_fields_unchanged'],
            'server_tools_used': out['server_tools_used'],
            'usage_before': out.get('usage_before'),
            'usage_after': out.get('usage_after'),
            'error': out['error'],
            'session': out.get('session', {}),
        }, indent=2, default=str))


if __name__ == '__main__':
    raise SystemExit(0 if main() else 0)
