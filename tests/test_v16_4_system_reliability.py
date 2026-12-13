"""V16.4 — system-wide reliability simulations.

Covers the durable corrections for the failures seen in V13–V16.3:

* collector continuity: checkpoint parsing, missed-interval accounting and a
  supervised child that survives/records a restart without fabricating runs;
* boot-time recovery verification (services, collector, database, heartbeat,
  funding coverage, report timer) failing closed;
* funding-worker warm-up budget and faster deferred retry;
* report delivery: the verified push is itself committed as `delivery.json`;
* retention plan: protected data is never proposed, caches are only proposed.

All simulations are isolated (tmp paths, fake services/children); no live
service or database is touched.
"""
import json
import os
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from core import funding_worker as fw  # noqa: E402
from tools import boot_verify as bv  # noqa: E402
from tools import collector_checkpoint as cc  # noqa: E402
from tools import release_report as rrep  # noqa: E402
from tools import retention_plan as rp  # noqa: E402

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)


def _log(path, times, rc=0):
    path.write_text('\n'.join(
        f"{t.strftime('%Y-%m-%dT%H:%M:%S+00:00')} rc={rc}" for t in times)
        + '\n')


class TestCollectorCheckpoint:
    def test_fresh_log_and_no_missed_intervals(self, tmp_path):
        log = tmp_path / 'collector.log'
        times = [NOW - timedelta(hours=h) for h in (18, 12, 6)]
        _log(log, times)
        out = cc.checkpoint(log, 6 * 3600, now=NOW, boot_id='b')
        assert out['ok'] is True
        assert out['runs'] == 3
        assert out['missed_intervals'] == 0
        assert out['gap_s'] == 6 * 3600

    def test_stale_log_counts_missed_intervals_without_fabricating(self,
                                                                   tmp_path):
        log = tmp_path / 'collector.log'
        _log(log, [NOW - timedelta(hours=13)])
        out = cc.checkpoint(log, 6 * 3600, now=NOW, boot_id='b')
        assert out['stale'] is False  # no freshness policy requested
        # V16.5 (audit M2): a 13 h gap over a 6 h interval skips the slots at
        # +6 h and +12 h. The old formula reported one.
        assert out['missed_intervals'] == 2
        assert out['runs'] == 1        # nothing invented
        checked = cc.checkpoint(log, 6 * 3600, max_age_s=7 * 3600, now=NOW)
        assert checked['stale'] is True and checked['ok'] is False

    def test_missing_log_is_not_a_pass(self, tmp_path):
        out = cc.checkpoint(tmp_path / 'missing.log', 6 * 3600,
                            max_age_s=3600, now=NOW)
        assert out['ok'] is False and out['readable'] is False

    def test_failed_run_is_recorded_and_last_ok_kept(self, tmp_path):
        log = tmp_path / 'collector.log'
        _log(log, [NOW - timedelta(hours=12)])
        with open(log, 'a') as fh:
            fh.write(f"{(NOW - timedelta(hours=6)).strftime('%Y-%m-%dT%H:%M:%S+00:00')} rc=1\n")
        out = cc.checkpoint(log, 6 * 3600, now=NOW)
        assert out['runs'] == 2 and out['failed_runs'] == 1
        assert out['last_run']['rc'] == 1
        assert out['last_ok_run']['rc'] == 0


FAKE_COLLECTOR = '''\
import argparse, os, sys
from datetime import datetime, timezone
p = argparse.ArgumentParser()
p.add_argument('--db'); p.add_argument('--outdir')
p.add_argument('--interval', type=int); p.add_argument('--days', type=float)
a = p.parse_args()
os.makedirs(a.outdir, exist_ok=True)
with open(os.path.join(a.outdir, 'collector.log'), 'a') as fh:
    fh.write(datetime.now(timezone.utc).isoformat() + ' rc=0\\n')
sys.exit(0)
'''


class TestCollectorSupervisor:
    def _run(self, tmp_path, exit_code=0):
        collector = tmp_path / 'fake_collector.py'
        collector.write_text(FAKE_COLLECTOR)
        outdir = tmp_path / 'reports'
        outdir.mkdir()
        state = tmp_path / 'collector_state.json'
        state.write_text(json.dumps({
            'schema': 1, 'boot_id': 'old-boot', 'started_utc':
            (NOW - timedelta(hours=13)).isoformat(),
            'last_run': {'at': (NOW - timedelta(hours=13)).isoformat(),
                         'rc': 0},
            'restarts': 2}))
        proc = subprocess.run(
            [sys.executable, str(ROOT / 'tools' / 'collector_supervisor.py'),
             '--collector', str(collector), '--db', 'unused',
             '--outdir', str(outdir), '--state', str(state),
             '--interval', '6', '--days', '0.01', '--poll', '0.1'],
            capture_output=True, text=True, timeout=60)
        return proc, json.loads(state.read_text()), outdir

    def test_supervisor_runs_child_and_records_state(self, tmp_path):
        proc, state, outdir = self._run(tmp_path)
        assert proc.returncode == 0
        assert state['last_run']['rc'] == 0
        assert state['reboot_detected'] is True
        assert state['startup_missed_intervals'] >= 0
        assert (outdir / 'collector.log').exists()

    def test_child_failure_returns_nonzero_for_systemd_restart(self, tmp_path):
        collector = tmp_path / 'bad_collector.py'
        collector.write_text('import sys; sys.exit(7)\n')
        outdir = tmp_path / 'reports'
        outdir.mkdir()
        state = tmp_path / 'state.json'
        proc = subprocess.run(
            [sys.executable, str(ROOT / 'tools' / 'collector_supervisor.py'),
             '--collector', str(collector), '--db', 'x',
             '--outdir', str(outdir), '--state', str(state),
             '--interval', '6', '--poll', '0.1'],
            capture_output=True, text=True, timeout=60)
        assert proc.returncode == 7
        assert json.loads(state.read_text())['last_exit'] == 7


def _healthy_boot():
    now = NOW
    return {
        'services': {name: {'active': True, 'n_restarts': 0, 'pid': 10}
                     for name in bv.SERVICES},
        'collector': {'readable': True, 'last_ok_run': {
            'at': (now - timedelta(hours=1)).isoformat(), 'rc': 0},
            'stale': False, 'gap_s': 3600},
        'timer': {'enabled': 'enabled', 'active': 'active'},
        'db_state_fn': lambda db: {
            'readable': True, 'integrity': 'ok',
            'foreign_key_violations': 0,
            'last_heartbeat': (now - timedelta(seconds=10)).isoformat(),
            'stale_coverage_rows': 0},
        'now': now,
    }


class TestBootVerify:
    def test_healthy_stack_passes(self):
        out = bv.verify('unused.db', 'unused.log', **_healthy_boot())
        assert out['ok'] is True, out['fails']

    @pytest.mark.parametrize('mutation,needle', [
        (lambda h: h['services'].update(
            {'vizhi-collector': {'active': False, 'pid': 0}}),
         'vizhi-collector'),
        (lambda h: h['collector'].update({'stale': True, 'gap_s': 99999}),
         'collector'),
        (lambda h: h.update({'db_state_fn': lambda db: {
            'readable': True, 'integrity': 'corrupt',
            'foreign_key_violations': 0,
            'last_heartbeat': h['now'].isoformat(),
            'stale_coverage_rows': 0}}), 'integrity'),
        (lambda h: h.update({'db_state_fn': lambda db: {
            'readable': True, 'integrity': 'ok',
            'foreign_key_violations': 0,
            'last_heartbeat': (h['now'] - timedelta(hours=2)).isoformat(),
            'stale_coverage_rows': 0}}), 'heartbeat'),
        (lambda h: h.update({'timer': {'enabled': 'disabled',
                                      'active': 'inactive'}}), 'timer'),
    ])
    def test_each_missing_recovery_fact_fails(self, mutation, needle):
        healthy = _healthy_boot()
        mutation(healthy)
        out = bv.verify('unused.db', 'unused.log', **healthy)
        assert out['ok'] is False
        assert any(needle in fail for fail in out['fails']), out['fails']

    def test_real_stale_collector_log_fails(self, tmp_path):
        log = tmp_path / 'collector.log'
        _log(log, [NOW - timedelta(hours=25)])
        healthy = _healthy_boot()
        healthy.pop('collector')
        out = bv.verify('unused.db', str(log),
                        collector_interval_s=6 * 3600,
                        collector_max_age_s=7 * 3600, **healthy)
        assert out['ok'] is False
        assert any('collector' in fail for fail in out['fails'])

    def test_unreadable_database_fails(self):
        healthy = _healthy_boot()
        healthy['db_state_fn'] = lambda db: {
            'readable': False, 'error': 'database is locked'}
        out = bv.verify('unused.db', 'unused.log', **healthy)
        assert out['ok'] is False
        assert any('unreadable' in fail for fail in out['fails'])


class TestFundingWorkerWarmup:
    def test_first_pass_uses_warmup_budget_then_normal(self, monkeypatch):
        budgets = []

        def fake_settle(db, uid, strategy, **kwargs):
            budgets.append(kwargs.get('budget_s'))
            return {'ok': True, 'coverage': 'complete', 'deferred': []}

        monkeypatch.setattr('core.paper_funding.settle_book', fake_settle)
        worker = fw.FundingWorker(db=object(), service=object(),
                                  instrument_lookup=lambda e, p: {},
                                  budget_s=15.0, warmup_budget_s=30.0)
        state = {}
        worker._settle_one(1, 'adaptive', state=state)
        state['warmed'] = True
        worker._settle_one(1, 'adaptive', state=state)
        assert budgets == [30.0, 15.0]

    def test_deferred_retry_is_faster_than_the_sample_gap(self):
        worker = fw.FundingWorker(db=object(), service=object(),
                                  instrument_lookup=lambda e, p: {})
        assert worker.retry_interval_s <= 60.0
        assert worker.budget_s >= 15.0


class TestReportDeliveryRecord:
    def test_verified_push_is_committed_as_delivery_json(self, tmp_path):
        from test_v16_1_audit_remediation import (_release_fixture,
                                                  _ok_verify, _services)
        f = _release_fixture(tmp_path)
        bare = tmp_path / 'remote.git'
        subprocess.run(['git', 'init', '--bare', '-q', str(bare)], check=True)
        repo = f['repo']
        subprocess.run(['git', '-C', str(repo), 'remote', 'add', 'origin',
                        str(bare)], check=True)
        subprocess.run(['git', '-C', str(repo), 'push', '-q', '-u', 'origin',
                        'main'], check=True)
        f['config']['branch'] = 'main'
        summary = rrep.generate(
            f['config'], verify_fn=_ok_verify,
            identities_fn=lambda: _services(),
            collector_fn=lambda: {'pids': [777], 'running': True},
            boot_id='boot-x', git_commit=True, git_push=True)
        assert summary['verdict'] in ('PASS', 'FAIL')
        delivery = summary.get('delivery') or {}
        assert delivery.get('record', {}).get('verified') is True
        assert (delivery.get('git') or {}).get('verified') is True
        outdir = Path(summary['paths']['dir'])
        assert (outdir / 'delivery.json').is_file()
        remote = subprocess.run(
            ['git', '-C', str(repo), 'ls-remote', 'origin', 'main'],
            capture_output=True, text=True).stdout.split()[0]
        assert remote == (delivery.get('git') or {}).get('head')
        rel_delivery = str((outdir / 'delivery.json').relative_to(repo))
        blob = subprocess.run(
            ['git', '-C', str(repo), 'cat-file', 'blob',
             f'origin/main:{rel_delivery}'],
            capture_output=True, text=True)
        assert blob.returncode == 0


class TestRetentionPlan:
    def test_protected_data_is_never_a_cache_candidate(self, tmp_path):
        protected = tmp_path / 'edge-staging' / 'backups'
        protected.mkdir(parents=True)
        (protected / 'staging.db').write_bytes(b'x' * (60 * 1024 * 1024))
        evidence = tmp_path / 'research' / 'external_tech' / 'evidence'
        evidence.mkdir(parents=True)
        (evidence / 'monitor.jsonl').write_bytes(b'y' * (60 * 1024 * 1024))
        cache = tmp_path / '.npm' / '_cacache'
        cache.mkdir(parents=True)
        (cache / 'blob').write_bytes(b'z' * (60 * 1024 * 1024))
        plan = rp.plan([str(tmp_path)], min_age_days=0, min_size_mb=1,
                       now=time.time() + 100 * 86400)
        kinds = {Path(i['path']).name: i['kind'] for i in plan['items']}
        assert kinds['staging.db'] == 'protected'
        assert kinds['monitor.jsonl'] == 'protected'
        assert kinds['blob'] == 'cache_candidate'
        assert plan['dry_run'] is True and plan['apply_permitted'] is False
        assert rp.main(['--root', str(tmp_path), '--apply']) == 2
