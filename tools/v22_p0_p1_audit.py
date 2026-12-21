#!/usr/bin/env python3
"""V22 P0/P1 independent audit script (read-only).

Programmatic audit pass separate from implementation:
- no frozen strategy, config, risk, paper-state or historical-evidence change
  relative to base commit a9acef2;
- evidence JSON claims are consistent with the numbers cited in the V22
  implementation report;
- trial governance checker passes;
- deployed monitor fix commit/state and expected restart/recovery evidence;
- historical V16.7 FAIL and binding rejections preserved.

Writes research/external_tech/evidence/v22/INDEPENDENT_AUDIT_V22_P0P1.json/.md
only; never changes strategy, config, paper state or services.
"""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVID = ROOT / 'research/external_tech/evidence/v22'
BASE = 'a9acef2'
DEPLOY = Path('/home/ubuntu/edge')
MONITOR_HEARTBEAT = Path('/home/ubuntu/edge-staging/evidence/v16-7/stability/monitor_heartbeat.json')

FROZEN = ['core/supply_demand.py', 'core/supply_demand_short.py',
          'core/supply_demand_v2.py', 'core/adaptive_strategy.py',
          'config.yaml']
TRADING_SERVICES = {
    'vizhi-staging-engine': 1861414, 'vizhi-staging-web': 1861331,
    'vizhi-c2-paper': 1861292, 'vizhi-c2-ft-paper': 1861268,
    'vizhi-c2-short-paper': 1861277, 'vizhi-vol-fund-paper': 1861273,
    'vizhi-collector': 1861415,
}


def _git(*args):
    p = subprocess.run(['git', *args], cwd=str(ROOT), capture_output=True,
                       text=True)
    return p.returncode, p.stdout.strip(), p.stderr.strip()


def _load(name):
    return json.loads((EVID / name).read_text())


def _active(unit):
    return subprocess.run(['systemctl', 'is-active', unit], capture_output=True,
                          text=True).stdout.strip()


def _pid(unit):
    out = subprocess.run(['systemctl', 'show', unit, '-p', 'MainPID'],
                         capture_output=True, text=True).stdout.strip()
    return int(out.split('=', 1)[1]) if out.startswith('MainPID=') else None


def audit():
    checks = []

    def add(area, name, ok, detail=''):
        checks.append({'area': area, 'check': name, 'ok': bool(ok),
                       'detail': str(detail)})

    # 1. Frozen files unchanged vs base
    for f in FROZEN:
        if (ROOT / f).exists():
            rc, _, _ = _git('diff', '--quiet', BASE, '--', f)
            add('safety', f'frozen unchanged: {f}', rc == 0,
                'matches base' if rc == 0 else 'MODIFIED vs base')
        else:
            exists_base = subprocess.run(
                ['git', 'cat-file', '-e', f'{BASE}:{f}'], cwd=str(ROOT),
                capture_output=True).returncode == 0
            add('safety', f'frozen unchanged: {f}', not exists_base,
                'not in base worktree')
    # 2. Historical V16.7 evidence untouched
    rc, _, _ = _git('diff', '--quiet', BASE, '--',
                    'research/external_tech/evidence/v16-7')
    add('safety', 'historical V16.7 evidence unchanged', rc == 0, rc)
    # 3. No tracked runtime/paper state changes
    rc, out, _ = _git('diff', '--name-only')
    changed = [x for x in out.splitlines() if x]
    bad_state = [f for f in changed
                 if f.startswith('data/') or f.endswith('.db')
                 or f.startswith('/home/')]
    add('safety', 'no paper state/database/runtime cache changed',
        not bad_state, bad_state)
    untracked = _git('ls-files', '--others', '--exclude-standard')[1].splitlines()
    bad_untracked = [f for f in untracked
                     if f.startswith('data/') or f.endswith('.db')]
    add('safety', 'no untracked runtime cache/db staged candidates',
        not bad_untracked, bad_untracked)
    # 4. All changed/untracked files are expected categories
    def allowed(f):
        return (f.startswith(('tools/', 'tests/', 'docs/recovery/',
                              'research/external_tech/evidence/v19/',
                              'research/external_tech/evidence/v22/',
                              'research/external_tech/evidence/p23/'))
                or f in ('core/funding_summary.py', 'tools/daily_paper_report.py',
                         'tools/paper_report_collector.py', 'WORK_PROGRESS.md',
                         'FINAL_OWNER_HANDOFF.md', 'FORWARD_PAPER_TRADING_STATUS.md',
                         'RESEARCH_DEFECT_LEDGER.md',
                         'V22_P0_P1_IMPLEMENTATION_REPORT.md'))
    unexpected = sorted({f for f in changed + untracked if not allowed(f)})
    add('safety', 'all changed/new paths within approved V22 scope',
        not unexpected, unexpected)

    # 5. Evidence-claim consistency
    dq = _load('data_quality_gate.json')['totals']
    expect_dq = {
        'pairs': 19, 'files_checked': 104, 'rows_checked': 223263,
        'missing_bars': 0, 'duplicates': 0, 'misaligned': 0,
        'ohlc_violations': 0, 'nan_rows': 0, 'nonpositive_prices': 0,
        'hash_mismatches': 0, 'funding_events': 3979,
        'funding_misaligned': 0, 'funding_nonfinite': 0}
    for k, v in expect_dq.items():
        add('evidence', f'data_quality_gate.{k}', dq.get(k) == v,
            f'{dq.get(k)} vs {v}')
    dqdoc = _load('data_quality_gate.json')
    add('evidence', 'data_quality_gate ok and 25 warnings',
        dqdoc.get('ok') is True and len(dqdoc.get('warnings') or []) == 25,
        f"ok={dqdoc.get('ok')} warnings={len(dqdoc.get('warnings') or [])}")

    sa = _load('staging_all_books_audit.json')['summary']
    add('evidence', 'staging books=5, closed=11, classified=11, open=2',
        sa.get('books') == 5 and sa.get('closed_trades_total') == 11
        and sa.get('closed_trades_classified') == 11
        and sa.get('closed_trades_unclassified') == 0
        and sa.get('open_positions_total') == 2,
        json.dumps({k: sa.get(k) for k in (
            'books', 'closed_trades_total', 'closed_trades_classified',
            'closed_trades_unclassified', 'open_positions_total')}))

    fr = _load('forward_refresh_status.json')
    add('evidence', 'forward_refresh ok/0 failed/37 closed/0 open/funding 0',
        fr.get('ok') is True and not fr.get('failed_commands')
        and sum(b['closed_trades'] for b in fr['books'].values()) == 37
        and all(b['open_positions'] == 0 for b in fr['books'].values())
        and all((b['funding_unresolved'] or 0) == 0
                for b in fr['books'].values()),
        f"ok={fr.get('ok')} failed={len(fr.get('failed_commands') or [])}")
    add('evidence', 'forward refresh parity/replay 37/37',
        all(b['closed_with_parity_evidence'] == b['closed_trades']
            and b['closed_with_replay_evidence'] == b['closed_trades']
            for b in fr['books'].values()), '')
    snap = _load('forward_paper_snapshot.json')
    add('evidence', 'snapshot closed=37, 0 positions, all health ok',
        sum(len(v['closed']) for v in snap.values()) == 37
        and all(not (v.get('state') or {}).get('positions')
                for v in snap.values())
        and all((v.get('health') or {}).get('status') == 'ok'
                for v in snap.values()), '')

    ob = _load('observability_check.json')
    add('evidence', 'observability pass: 0 critical/warnings, 37/37 coverage',
        ob.get('ok') is True and not ob.get('critical') and not ob.get('warnings')
        and sum(b['parity_covered'] for b in ob['books'].values()) == 37
        and sum(b['replay_covered'] for b in ob['books'].values()) == 37, '')
    ex = ob.get('execution_replay_summary') or {}
    add('evidence', 'execution replay 48, 0 errors/ambiguous/gap-through',
        ex.get('trades_replayed') == 48 and ex.get('errors') == 0
        and ex.get('ambiguous_1m_bars') == 0
        and ex.get('gap_through_stop') == 0, json.dumps(ex))
    add('evidence', 'staging label ops/testnet-only and mark unavailable',
        (ob.get('info') or {}).get('staging_label') == 'staging_ops_testnet_only'
        and (ob.get('staging') or {}).get('mark_status') == 'unavailable',
        '')
    add('evidence', 'all services active',
        all(v == 'active' for v in (ob.get('services') or {}).values()),
        json.dumps(ob.get('services')))

    ms = _load('market_condition_study.json')
    add('evidence', 'descriptive market study n=37 (causal bar alignment); high-vol 22/22 losses; '
        'low-vol 15 +2.5669 R; BTC rose 29/37 holds',
        ms.get('n_trades') == 37
        and ms['buckets']['btc_high_vol']['n'] == 22
        and ms['buckets']['btc_high_vol']['win_pct'] == 0.0
        and ms['buckets']['btc_low_vol']['n'] == 15
        and ms['buckets']['btc_low_vol']['total_r'] == 2.5669
        and ms['buckets']['btc_rose_over_hold']['n'] == 29,
        json.dumps({k: ms['buckets'][k] for k in (
            'btc_high_vol', 'btc_low_vol', 'btc_rose_over_hold')}))

    # 6. Trial governance checker
    sys.path.insert(0, str(ROOT))
    from tools import v22_trial_register_check as trc
    gov = trc.check()
    add('governance', 'trial register check ok: template, 103 entries, '
        '13 families, binding IDs present',
        gov.get('ok') is True and gov.get('entry_count') == 103
        and gov.get('family_count') == 13
        and not gov.get('problems'), json.dumps(gov.get('problems')))

    # 7. Historical binding rejection IDs remain in ledger/register
    ledger = (ROOT / 'docs/recovery/STRATEGY_TRIAL_LEDGER.md').read_text()
    missing = [i for i in trc.BINDING_IDS
               if i not in ledger and i not in
               {str(e.get('id')) for e in
                (_load('audit_register.json').get('entries') or [])}]
    add('governance', 'all 24 binding rejection IDs preserved', not missing,
        missing)
    add('governance', 'historical V16.7 FAIL still recorded',
        '20261219T1019Z-24h' in ledger
        or '20261219T1019Z-24h' in
        (ROOT / 'FORWARD_PAPER_TRADING_STATUS.md').read_text(), '')

    # 8. Deployment evidence + live state
    p4 = _load('p0_4_monitor_fix_deployment.json')
    rec = p4.get('recovery_sample_062554Z') or {}
    add('deployment', 'monitor recovery sample ok, restart_detected false',
        rec.get('ok') is True and rec.get('restart_detected') is False
        and not rec.get('critical') and rec.get('pid') == 1944684, json.dumps(rec))
    if DEPLOY.exists():
        head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=str(DEPLOY),
                              capture_output=True, text=True).stdout.strip()
        add('deployment', 'deployed staging HEAD is 217609c',
            head == '217609c89213b613a447c8b2ef3288ca46e57294', head)
    add('deployment', 'monitor service active',
        _active('vizhi-stability-monitor') == 'active', '')
    for unit, pid in TRADING_SERVICES.items():
        add('deployment', f'{unit} PID unchanged ({pid}) and active',
            _active(unit) == 'active' and _pid(unit) == pid, _pid(unit))
    hb = (json.loads(MONITOR_HEARTBEAT.read_text())
          if MONITOR_HEARTBEAT.exists() else {})
    add('deployment', 'current monitor heartbeat ok and restart_detected false',
        hb.get('ok') is True and hb.get('restart_detected') is False
        and not hb.get('critical'), json.dumps({
            k: hb.get(k) for k in ('ts', 'ok', 'samples', 'pid',
                                   'restart_detected', 'critical')}))

    failed = [c for c in checks if not c['ok']]
    out = {
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'read_only': True,
        'base_commit': BASE,
        'audit_pass': 'independent programmatic verification',
        'ok': not failed,
        'total_checks': len(checks),
        'failed_checks': failed,
        'checks': checks,
        'notes': [
            'This is a separate read-only verification pass over the '
            'implementation evidence, git diff, governance checker and live '
            'service state; it does not modify code, state or services.',
            'Minor non-blocking code observation: data_quality_gate '
            'validate_ohlcv nan_rows sums timestamp-NaN rows and OHLC-NaN rows, '
            'so a row with both would be counted twice; on the audited 223,263 '
            'rows both counts are 0, so reported totals are unaffected.',
        ],
    }
    return out


def markdown(out):
    lines = [
        '# V22 P0/P1 Independent Audit', '',
        f"Generated: {out['generated_utc']}", '',
        f"- **Verdict:** {'PASS' if out['ok'] else 'FAIL'}",
        f"- Checks: {out['total_checks']} total; "
        f"{len(out['failed_checks'])} failed",
        f"- Base commit: `{out['base_commit']}`", '',
        '## Checks by area', '',
        '| Area | Check | Result | Detail |',
        '|---|---|---|---|',
    ]
    for c in out['checks']:
        lines.append(
            f"| {c['area']} | {c['check']} | "
            f"{'PASS' if c['ok'] else 'FAIL'} | {str(c['detail'])[:160]} |")
    lines += ['', '## Notes', ''] + [f'- {n}' for n in out['notes']]
    return '\n'.join(lines) + '\n'


def main():
    out = audit()
    (EVID / 'INDEPENDENT_AUDIT_V22_P0P1.json').write_text(
        json.dumps(out, indent=2, default=str) + '\n')
    (EVID / 'INDEPENDENT_AUDIT_V22_P0P1.md').write_text(markdown(out))
    print(json.dumps({'ok': out['ok'], 'total_checks': out['total_checks'],
                      'failed': out['failed_checks']}, indent=2))
    return 0 if out['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
