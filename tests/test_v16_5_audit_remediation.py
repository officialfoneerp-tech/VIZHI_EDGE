"""V16.5 — regressions for the independent V16.4 audit findings.

Each test maps to a finding in `INDEPENDENT_MASTER_AUDIT.md`:

  H1  main.py must build the funding worker with the advertised budget
  M1  an all-failed collector log is never `ok`
  M2  missed-interval accounting counts every skipped slot
  M3  `status.ready` is not vacuously true before a settle
  M4  the supervisor `restarts` counter is written
  M5  boot verification uses the funding model's 26 h coverage age
  M6  a timezone-naive heartbeat fails closed instead of raising
  M7  the recovery units are rendered and validated by the deploy gate
  M8  the collector unit's restart policy is bounded
  L1  verify() has a bounded default collector age
  L3  a verified delivery leaves the evidence tree clean
"""
import json
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))

import importlib.util as _ilu  # noqa: E402

# tests/conftest.py installs a stub `main` module for the dashboard tests, so
# the engine module is loaded from its file under a private name.
_spec = _ilu.spec_from_file_location('vizhi_engine_main', ROOT / 'main.py')
app = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(app)
from core import funding_worker as fw  # noqa: E402
from tools import boot_verify as bv  # noqa: E402
from tools import collector_checkpoint as cc  # noqa: E402
from tools import release_report as rrep  # noqa: E402
from tools import v14_deploy_check as vdc  # noqa: E402

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)


def _log(path, pairs):
    path.write_text('\n'.join(
        f"{at.strftime('%Y-%m-%dT%H:%M:%S+00:00')} rc={rc}"
        for at, rc in pairs) + '\n')


class TestBudgetWiring:
    def test_engine_worker_gets_the_advertised_budget(self, monkeypatch):
        captured = {}

        class FakeWorker:
            def __init__(self, db, service=None, **kw):
                captured.update(kw)
                self.started = False

            def start(self):
                self.started = True

        monkeypatch.setattr(fw, 'FundingWorker', FakeWorker)
        monkeypatch.setitem(app._FUNDING_WORKER, 'instance', None)
        try:
            app.funding_worker(config={}, db=object())
        finally:
            monkeypatch.setitem(app._FUNDING_WORKER, 'instance', None)
        assert captured['budget_s'] == fw.DEFAULT_BUDGET_S == 15.0

    def test_explicit_config_still_wins(self, monkeypatch):
        captured = {}

        class FakeWorker:
            def __init__(self, db, service=None, **kw):
                captured.update(kw)

            def start(self):
                pass

        monkeypatch.setattr(fw, 'FundingWorker', FakeWorker)
        monkeypatch.setitem(app._FUNDING_WORKER, 'instance', None)
        try:
            app.funding_worker(config={'paper': {'funding_budget_s': 22.5}},
                               db=object())
        finally:
            monkeypatch.setitem(app._FUNDING_WORKER, 'instance', None)
        assert captured['budget_s'] == 22.5


class TestCheckpointFindings:
    def test_all_failed_log_is_not_ok(self, tmp_path):
        log = tmp_path / 'collector.log'
        _log(log, [(NOW - timedelta(hours=6), 1), (NOW, 1)])
        out = cc.checkpoint(log, 6 * 3600, max_age_s=7 * 3600, now=NOW)
        assert out['last_ok_run'] is None
        assert out['ok'] is False

    @pytest.mark.parametrize('gap_hours,missed', [
        (6, 0),        # due now, not yet missed
        (7, 1),
        (13, 2),
        (12, 1),
    ])
    def test_missed_slots_are_counted(self, tmp_path, gap_hours, missed):
        log = tmp_path / 'collector.log'
        _log(log, [(NOW - timedelta(hours=gap_hours), 0)])
        out = cc.checkpoint(log, 6 * 3600, now=NOW)
        assert out['missed_intervals'] == missed

    def test_recovery_gap_reports_four_slots(self, tmp_path):
        # The V16.4 evidence gap: 90,688 s over a 6 h interval.
        log = tmp_path / 'collector.log'
        _log(log, [(NOW - timedelta(seconds=90688), 0)])
        out = cc.checkpoint(log, 6 * 3600, now=NOW)
        assert out['gap_s'] == pytest.approx(90688.0)
        assert out['missed_intervals'] == 4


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


class TestSupervisorRestarts:
    def test_restarts_counter_increments(self, tmp_path):
        collector = tmp_path / 'fake_collector.py'
        collector.write_text(FAKE_COLLECTOR)
        outdir = tmp_path / 'reports'
        outdir.mkdir()
        state = tmp_path / 'state.json'
        state.write_text(json.dumps({'schema': 1, 'boot_id': 'old',
                                     'restarts': 2}))
        subprocess.run(
            [sys.executable, str(ROOT / 'tools' / 'collector_supervisor.py'),
             '--collector', str(collector), '--db', 'unused',
             '--outdir', str(outdir), '--state', str(state),
             '--interval', '6', '--days', '0.01', '--poll', '0.1'],
            capture_output=True, text=True, timeout=60, check=False)
        assert json.loads(state.read_text())['restarts'] == 3


class TestFundingStatus:
    def test_ready_is_false_before_any_settle(self):
        worker = fw.FundingWorker(db=object(), service=object(),
                                  instrument_lookup=lambda e, p: {})
        assert worker.status()['ready'] is False
        worker.stats['settled'] = 1
        assert worker.status()['ready'] is True


class TestBootVerifyFindings:
    def _healthy(self):
        return {
            'services': {name: {'active': True, 'pid': 10}
                         for name in bv.SERVICES},
            'collector': {'readable': True, 'last_ok_run': {
                'at': (NOW - timedelta(hours=1)).isoformat(), 'rc': 0},
                'stale': False, 'gap_s': 3600},
            'timer': {'enabled': 'enabled', 'active': 'active'},
            'db_state_fn': lambda db: {
                'readable': True, 'integrity': 'ok',
                'foreign_key_violations': 0,
                'last_heartbeat': (NOW - timedelta(seconds=5)).isoformat(),
                'stale_coverage_rows': 0},
            'now': NOW,
        }

    def test_naive_heartbeat_fails_closed_without_raising(self):
        healthy = self._healthy()
        healthy['db_state_fn'] = lambda db: {
            'readable': True, 'integrity': 'ok',
            'foreign_key_violations': 0,
            'last_heartbeat': NOW.replace(tzinfo=None).isoformat(),
            'stale_coverage_rows': 0}
        out = bv.verify('unused.db', 'unused.log', **healthy)
        assert out['ok'] is True  # naive but recent: normalised to UTC

    def test_naive_old_heartbeat_is_reported_as_stale(self):
        healthy = self._healthy()
        healthy['db_state_fn'] = lambda db: {
            'readable': True, 'integrity': 'ok',
            'foreign_key_violations': 0,
            'last_heartbeat': (NOW - timedelta(hours=3)).replace(
                tzinfo=None).isoformat(),
            'stale_coverage_rows': 0}
        out = bv.verify('unused.db', 'unused.log', **healthy)
        assert out['ok'] is False
        assert any('heartbeat' in fail for fail in out['fails']), out['fails']

    def test_garbage_heartbeat_is_a_failure_not_a_crash(self):
        healthy = self._healthy()
        healthy['db_state_fn'] = lambda db: {
            'readable': True, 'integrity': 'ok',
            'foreign_key_violations': 0,
            'last_heartbeat': 12345,
            'stale_coverage_rows': 0}
        out = bv.verify('unused.db', 'unused.log', **healthy)
        assert out['ok'] is False
        assert any('heartbeat' in fail for fail in out['fails'])

    def test_coverage_age_uses_the_funding_model(self, tmp_path):
        db = tmp_path / 'boot.db'
        con = sqlite3.connect(db)
        con.execute('CREATE TABLE bot_state (key TEXT PRIMARY KEY, value TEXT)')
        con.execute('CREATE TABLE funding_coverage (checked_ms INTEGER)')
        con.execute("INSERT INTO bot_state VALUES ('last_heartbeat', ?)",
                    (NOW.isoformat(),))
        now_ms = int(NOW.timestamp() * 1000)
        con.execute('INSERT INTO funding_coverage VALUES (?)',
                    (now_ms - 3 * 3600 * 1000,))
        con.commit()
        con.close()
        state = bv.db_state(str(db))
        assert state['stale_coverage_rows'] == 0   # 3 h < 26 h model age
        con = sqlite3.connect(db)
        con.execute('INSERT INTO funding_coverage VALUES (?)',
                    (now_ms - 27 * 3600 * 1000,))
        con.commit()
        con.close()
        assert bv.db_state(str(db))['stale_coverage_rows'] == 1

    def test_default_collector_age_is_bounded(self):
        import inspect
        sig = inspect.signature(bv.verify)
        assert sig.parameters['collector_max_age_s'].default is not None


class TestUnitsUnderTheGate:
    def test_recovery_units_render_without_placeholders(self):
        units = vdc.render_units(app_dir=str(ROOT))
        for name in ('vizhi-collector.service',
                     'vizhi-boot-verify.service'):
            assert name in units
            text = units[name]
            for placeholder in vdc.PLACEHOLDERS:
                assert placeholder not in text
            directives = [line.strip() for line in text.splitlines()
                          if line.strip() and not line.strip().startswith('#')]
            assert 'StartLimitIntervalSec=0' not in directives

    def test_collector_restart_is_bounded(self):
        units = vdc.render_units(app_dir=str(ROOT))
        text = units['vizhi-collector.service']
        assert 'Restart=always' in text
        assert 'StartLimitBurst=' in text
        assert 'StartLimitIntervalSec=' in text


class TestDeliveryTreeClean:
    def test_verified_push_leaves_no_dirty_summary(self, tmp_path):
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
            boot_id='boot-y', git_commit=True, git_push=True)
        status = subprocess.run(['git', '-C', str(repo), 'status',
                                 '--porcelain'], capture_output=True,
                                text=True).stdout.strip()
        assert status == '', status
        committed = subprocess.run(
            ['git', '-C', str(repo), 'show', 'HEAD:'
             f"{Path(summary['paths']['summary']).relative_to(repo)}"],
            capture_output=True, text=True).stdout
        payload = json.loads(committed)
        assert payload['delivery']['record']['verified'] is True
