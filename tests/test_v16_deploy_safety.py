"""V16 Phase 4 — deployment and rollback safety.

The V15 first deployment failed runtime acceptance and the automatic rollback
then could not move the code back: the running engine had modified the tracked
`data/instrument_metadata.json` cache, so `git checkout <running>` refused
with "local changes would be overwritten". These tests pin the correction:

* runtime caches are not release artifacts (they are untracked/ignored), and a
  checkout restores them instead of being blocked by them;
* a dirty tracked file that is *not* a runtime cache is never discarded — the
  deploy refuses and names it;
* rollback verifies the target SHA and proves the financial row counts did not
  change;
* a corrupted disposable database is recovered from the verified backup with
  identical financial rows and totals.
"""
import json
import os
import subprocess

import pytest

from tools import deploy_rehearsal as dr
from tools import staging_deploy as sd


def git(repo, *args):
    return subprocess.run(['git', '-C', str(repo), *args],
                          capture_output=True, text=True)


@pytest.fixture()
def repo(tmp_path):
    root = tmp_path / 'release'
    root.mkdir()
    (root / 'data').mkdir()
    (root / 'data' / 'instrument_metadata.json').write_text('{"v": 1}\n')
    (root / 'data' / 'funding_schedules.json').write_text('{"v": 1}\n')
    (root / 'README.md').write_text('# release\n')
    (root / '.gitignore').write_text('')
    assert git(root, 'init', '-q', '-b', 'main').returncode == 0
    assert git(root, 'config', 'user.email', 't@example.invalid').returncode == 0
    assert git(root, 'config', 'user.name', 'T').returncode == 0
    assert git(root, 'add', '.').returncode == 0
    assert git(root, 'commit', '-q', '-m', 'first').returncode == 0
    return root


def second_commit(repo):
    (repo / 'README.md').write_text('# release\n\nsecond\n')
    git(repo, 'add', 'README.md')
    git(repo, 'commit', '-q', '-m', 'second')
    return git(repo, 'rev-parse', 'HEAD').stdout.strip()


class TestRuntimeCacheCheckout:
    def test_dirty_runtime_cache_is_preserved_and_does_not_block(self, repo,
                                                                tmp_path):
        first = git(repo, 'rev-parse', 'HEAD').stdout.strip()
        second = second_commit(repo)
        (repo / 'data' / 'instrument_metadata.json').write_text(
            '{"v": 2, "engine": "wrote this"}\n')
        backup = str(tmp_path / 'backup')
        out = sd.checkout_detached(str(repo), first, backup)
        assert out['checked_out'] is True
        assert out['head'] == first
        assert out['preserved'] == ['data/instrument_metadata.json']
        # The runtime copy is kept for audit, and the working tree is clean
        # relative to the commit it is now on.
        kept = os.path.join(backup, 'runtime', 'data',
                            'instrument_metadata.json')
        assert '"engine": "wrote this"' in open(kept).read()
        assert sd.dirty_paths(str(repo)) == []
        # Switching forward again is also possible.
        out = sd.checkout_detached(str(repo), second, backup)
        assert out['checked_out'] is True and out['head'] == second

    def test_foreign_dirty_file_is_refused_and_preserved(self, repo, tmp_path):
        first = git(repo, 'rev-parse', 'HEAD').stdout.strip()
        second_commit(repo)
        (repo / 'README.md').write_text('# release\n\nuncommitted owner edit\n')
        out = sd.checkout_detached(str(repo), first, str(tmp_path / 'b'))
        assert out['checked_out'] is False
        assert out['foreign'] == ['README.md']
        assert 'uncommitted owner edit' in (repo / 'README.md').read_text()
        # The tree did not move.
        assert git(repo, 'rev-parse', 'HEAD').stdout.strip() != first

    def test_untracked_files_do_not_count_as_dirty(self, repo, tmp_path):
        (repo / 'data' / 'instrument_metadata.json').write_text('{"v": 1}\n')
        (repo / 'scratch.tmp').write_text('x')
        assert sd.dirty_paths(str(repo)) == []


class TestRollbackVerification:
    def test_rollback_reaches_the_running_commit_and_keeps_counts(
            self, repo, tmp_path, monkeypatch):
        running = git(repo, 'rev-parse', 'HEAD').stdout.strip()
        second_commit(repo)
        (repo / 'data' / 'instrument_metadata.json').write_text('{"v": 3}\n')
        monkeypatch.setattr(sd, 'active', lambda name: True)
        monkeypatch.setattr(sd, 'wait_active',
                            lambda names, want=True, timeout=60:
                            {n: want for n in names})
        monkeypatch.setattr(sd, 'sudo', lambda *a: None)
        monkeypatch.setattr(sd, 'time', type('T', (), {'sleep':
                                                       staticmethod(lambda s: None)}))
        monkeypatch.setattr(sd.sv, 'verify', lambda *a, **k: {
            'ok': True, 'critical': [],
            'checks': {'heartbeat': {'age_s': 1}}})
        monkeypatch.setattr(sd, '_funding_kwargs', lambda: {})
        monkeypatch.setattr(sd.sv, 'env_file', lambda: {})
        counts = {'trades': 4, 'paper_funding': 21}
        fingerprint = {'trades_rows': 4, 'paper_funding_total': 1.0}
        monkeypatch.setattr(sd.dp, 'counts', lambda db: dict(counts))
        monkeypatch.setattr(sd.dp, 'live_writers', lambda db: [])
        monkeypatch.setattr(sd.dp, 'financial_fingerprint',
                            lambda db: dict(fingerprint))
        rep = {'steps': {'counts': dict(counts),
                         'financial_fingerprint': dict(fingerprint)}}
        args = type('A', (), {'checkout': str(repo),
                              'staging_db': 'unused.db',
                              'backup_root': str(tmp_path / 'bk')})()
        out = sd.rollback(args, running, ('vizhi-staging-engine',), sd.sudo,
                          rep)
        assert out['checkout']['ok'] is True
        assert out['checkout']['head'] == running
        assert out['financial_records_unchanged'] is True
        assert out['services_started'] is True
        assert out['alerts'] == []

    def test_rollback_reports_changed_financial_counts(
            self, repo, tmp_path, monkeypatch):
        running = git(repo, 'rev-parse', 'HEAD').stdout.strip()
        monkeypatch.setattr(sd, 'active', lambda name: True)
        monkeypatch.setattr(sd, 'wait_active',
                            lambda names, want=True, timeout=60:
                            {n: want for n in names})
        monkeypatch.setattr(sd, 'sudo', lambda *a: None)
        monkeypatch.setattr(sd, 'time', type('T', (), {'sleep':
                                                       staticmethod(lambda s: None)}))
        monkeypatch.setattr(sd.sv, 'verify', lambda *a, **k: {
            'ok': True, 'critical': [], 'checks': {'heartbeat': {}}})
        monkeypatch.setattr(sd, '_funding_kwargs', lambda: {})
        monkeypatch.setattr(sd.sv, 'env_file', lambda: {})
        monkeypatch.setattr(sd.dp, 'counts',
                            lambda db: {'trades': 3, 'paper_funding': 21})
        monkeypatch.setattr(sd.dp, 'live_writers', lambda db: [])
        monkeypatch.setattr(sd.dp, 'financial_fingerprint',
                            lambda db: {'trades_rows': 3,
                                        'paper_funding_total': 0.5})
        rep = {'steps': {'counts': {'trades': 4, 'paper_funding': 21},
                         'financial_fingerprint': {'trades_rows': 4,
                                                   'paper_funding_total': 1.0}}}
        args = type('A', (), {'checkout': str(repo),
                              'staging_db': 'unused.db',
                              'backup_root': str(tmp_path / 'bk')})()
        out = sd.rollback(args, running, ('vizhi-staging-engine',), sd.sudo,
                          rep)
        assert out['financial_records_unchanged'] is False
        assert any('financial integrity' in a for a in out['alerts'])


class TestDatabaseRecovery:
    def test_corrupted_copy_is_recovered_from_the_backup(self, tmp_path):
        from database.db_handler import DBHandler
        live = tmp_path / 'live.db'
        db = DBHandler(f'sqlite:///{live.as_posix()}')
        uid = db.create_user('recover@test.local', 'password-a1', 'R')['user_id']
        db.log_trade({'user_id': uid, 'pair': 'BTC/USDT', 'side': 'SHORT',
                      'entry_price': 1.0, 'amount': 1.0, 'stop_loss': 0.9,
                      'take_profit': 2.0, 'strategy': 'adaptive',
                      'is_paper': True, 'status': 'OPEN',
                      'exchange': 'binance'})
        db.Session.remove()
        backup = tmp_path / 'backup.db'
        from tools import deploy_preflight as dp
        dp.backup(str(live), str(backup))
        out = dr.database_recovery_drill(str(backup), str(tmp_path / 'work'))
        assert out['ok'] is True
        assert out['damaged_fingerprint']['paper_funding_rows'] is None
        assert out['recovered_fingerprint'] == out['backup_fingerprint']
        assert out['verification']['integrity_check'] == 'ok'


class TestRollbackDrill:
    def test_disposable_worktree_rollback_and_foreign_refusal(self, repo,
                                                              tmp_path):
        commit = git(repo, 'rev-parse', 'HEAD').stdout.strip()
        out = dr.rollback_drill(str(repo), commit, str(tmp_path / 'drill'))
        assert out['ok'] is True, json.dumps(out, indent=2)
        assert out['steps']['rollback_with_dirty_cache']['ok'] is True
        assert out['steps']['foreign_change_is_refused']['ok'] is True
        assert out['steps']['foreign_change_is_refused']['preserved'] is True


class TestLegacyStoreToleratesMissingCapture:
    def test_missing_schedule_capture_is_unresolved_not_a_crash(self, tmp_path):
        from core.funding_schedule import FundingScheduleStore
        store = FundingScheduleStore(path=str(tmp_path / 'missing.json'))
        assert store.schedules == {}
        assert store.resolve('binance-usdm', 'BTC/USDT', 0) is None
