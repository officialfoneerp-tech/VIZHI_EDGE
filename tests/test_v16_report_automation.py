"""V16 Phase 3 — report automation reliability.

The V15 automatic report job died with
``TypeError: Object of type datetime is not JSON serializable`` while writing
evidence, and the recovery only worked because a human knew to read
``monitor.jsonl.1``. These tests pin the corrected workflow:

* every payload serializes (datetime/date/Path/set/Decimal);
* all rotations and the date-partitioned day files are read, and duplicate
  records are reported rather than dropped;
* window performance is computed from in-window rows and is kept separate
  from the post-window cumulative snapshot;
* commit + push + remote-SHA/file verification works end to end;
* the packaged `--self-test` passes in isolation.
"""
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tools import v15_final_report as rep  # noqa: E402
from database.db_handler import DBHandler  # noqa: E402
from database.models import Trade  # noqa: E402

T0 = datetime(2026, 12, 9, 21, 57, 24, tzinfo=timezone.utc)


def _git(path, *args):
    return subprocess.run(['git', '-C', str(path), *args],
                          capture_output=True, text=True)


class TestSerialization:
    def test_every_python_object_used_in_evidence_serializes(self, tmp_path):
        payload = {'when': datetime.now(timezone.utc),
                   'day': datetime.now(timezone.utc).date(),
                   'path': tmp_path, 'tags': {'b', 'a'},
                   'amount': rep.Decimal('1.25')}
        rep.dump_json(tmp_path / 'p.json', payload)
        back = json.loads((tmp_path / 'p.json').read_text())
        assert isinstance(back['when'], str)
        assert back['tags'] == ['a', 'b']
        assert back['amount'] == 1.25

    def test_a_datetime_in_a_sample_does_not_kill_the_run(self, tmp_path):
        (tmp_path / 'monitor.jsonl').write_text(json.dumps({
            'ts': T0.isoformat(), 'ok': True,
            'extra': datetime.now(timezone.utc).isoformat()}) + '\n')
        rows = rep.load_samples(tmp_path, T0 - timedelta(hours=1),
                                T0 + timedelta(hours=1))
        assert len(rows) == 1
        rep.dump_json(tmp_path / 'out.json', rows)
        assert json.loads((tmp_path / 'out.json').read_text())


class TestRotationAndDuplicates:
    def _write(self, path, records):
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, 'w', encoding='utf-8') as fh:
            for record in records:
                fh.write(json.dumps(record) + '\n')

    def test_rotated_and_daily_files_are_both_read(self, tmp_path):
        base = T0
        self._write(tmp_path / 'monitor.jsonl.1', [
            {'ts': (base + timedelta(seconds=900 * i)).isoformat(),
             'ok': True} for i in range(2)])
        self._write(tmp_path / 'monitor.jsonl', [
            {'ts': (base + timedelta(seconds=900 * i)).isoformat(),
             'ok': True} for i in (2, 3)])
        self._write(tmp_path / 'samples' / 'monitor-2026-12-09.jsonl', [
            {'ts': (base + timedelta(seconds=900 * 3)).isoformat(),
             'ok': True},
            {'ts': (base + timedelta(seconds=900 * 4)).isoformat(),
             'ok': False, 'critical': ['funding_observability']}])
        rows = rep.load_samples(tmp_path, base,
                                base + timedelta(seconds=900 * 4))
        audit = rep.sample_audit(rows, base, base + timedelta(seconds=900 * 4))
        assert audit['collected'] == 5      # exact duplicate collapsed
        assert audit['matched'] == 5
        assert audit['missing'] == []
        assert len(audit['failed']) == 1

    def test_two_distinct_records_in_one_slot_are_preserved(self, tmp_path):
        base = T0
        self._write(tmp_path / 'monitor.jsonl', [
            {'ts': base.isoformat(), 'ok': True, 'sample_no': 1,
             'monitor': {'pid': 1}},
            {'ts': base.isoformat(), 'ok': False, 'sample_no': 2,
             'monitor': {'pid': 2},
             'critical': ['monitor_restart']}])
        rows = rep.load_samples(tmp_path, base - timedelta(hours=1),
                                base + timedelta(hours=1))
        audit = rep.sample_audit(rows, base - timedelta(hours=1),
                                 base + timedelta(hours=1))
        assert audit['collected'] == 2
        assert audit['duplicate_records'] == 1
        assert len(audit['failed']) == 1

    def test_date_partitioned_dir_makes_rotation_harmless(self, tmp_path):
        # The day file is the durable copy: even with no live file at all the
        # audit still sees every sample.
        self._write(tmp_path / 'samples' / 'monitor-2026-12-09.jsonl', [
            {'ts': (T0 + timedelta(seconds=900 * i)).isoformat(),
             'ok': True} for i in range(3)])
        rows = rep.load_samples(tmp_path, T0,
                                T0 + timedelta(seconds=900 * 2))
        assert len(rows) == 3


class TestWindowVersusCumulative:
    def _book(self, tmp_path):
        db = DBHandler(f"sqlite:///{(tmp_path / 'p.db').as_posix()}")
        uid = db.create_user('win@test.local', 'password-a1', 'W')['user_id']
        # An earlier trade, closed before the window opens.
        early = db.log_trade({
            'user_id': uid, 'pair': 'BTC/USDT', 'side': 'SHORT',
            'entry_price': 1.0, 'amount': 1.0, 'stop_loss': 0.9,
            'take_profit': 2.0, 'strategy': 'adaptive', 'is_paper': True,
            'status': 'CLOSED', 'exchange': 'binance'})['id']
        inside = db.log_trade({
            'user_id': uid, 'pair': 'BTC/USDT', 'side': 'SHORT',
            'entry_price': 1.0, 'amount': 1.0, 'stop_loss': 0.9,
            'take_profit': 2.0, 'strategy': 'adaptive', 'is_paper': True,
            'status': 'CLOSED', 'exchange': 'binance'})['id']
        session = db.get_session()
        try:
            t = session.query(Trade).filter_by(id=early).one()
            t.entry_time = (T0 - timedelta(days=2)).replace(tzinfo=None)
            t.exit_time = (T0 - timedelta(days=1)).replace(tzinfo=None)
            t.pnl = 5.0
            t.fees = 0.5
            t.status = 'CLOSED'
            t2 = session.query(Trade).filter_by(id=inside).one()
            t2.entry_time = (T0 + timedelta(hours=1)).replace(tzinfo=None)
            t2.exit_time = (T0 + timedelta(hours=2)).replace(tzinfo=None)
            t2.pnl = -3.0
            t2.fees = 0.2
            t2.status = 'CLOSED'
            session.commit()
        finally:
            session.close()
        db.Session.remove()
        return tmp_path / 'p.db'

    def test_window_metrics_exclude_out_of_window_trades(self, tmp_path):
        db = self._book(tmp_path)
        out = rep.window_performance(str(db), T0, T0 + timedelta(hours=24),
                                     ROOT)
        book = out['staging_books'][0]
        assert book['closed_trades_in_window'] == 1
        assert book['realised_pnl_in_window'] == -3.0
        post = rep.post_window_snapshot(str(db), ROOT, 'now')
        cumulative = post['staging_books'][0]
        assert cumulative['closed_trades_cumulative'] == 2
        assert cumulative['realised_pnl_cumulative'] == pytest.approx(2.0)
        # The two views are consistent but distinct: the window closes at the
        # cumulative equity (no funding), while it opened 3.0 higher because
        # the earlier +5.0 trade had not yet been followed by the -3.0 one.
        assert book['equity_at_window_close'] == pytest.approx(
            cumulative['equity_cumulative'])
        assert book['equity_at_window_open'] == pytest.approx(
            cumulative['equity_cumulative'] + 3.0)
        assert 'not the window' in post['note']

    def test_report_labels_both_performance_sections(self, tmp_path):
        db = self._book(tmp_path)
        out = rep.window_performance(str(db), T0, T0 + timedelta(hours=24),
                                     ROOT)
        assert out['window']['start'] == T0.isoformat()
        assert 'window' in out['source']


class TestPushVerification:
    def test_commit_push_and_remote_verification(self, tmp_path):
        bare = tmp_path / 'remote.git'
        work = tmp_path / 'work'
        work.mkdir()
        assert subprocess.run(['git', 'init', '--bare', '-q', str(bare)]).returncode == 0
        assert _git(work, 'init', '-q', '-b', 'main').returncode == 0
        _git(work, 'config', 'user.email', 't@example.invalid')
        _git(work, 'config', 'user.name', 'T')
        (work / rep.REPORT_NAME).write_text('# report\n')
        _git(work, 'add', '.')
        _git(work, 'commit', '-q', '-m', 'report')
        _git(work, 'remote', 'add', 'origin', str(bare))
        out = rep.git_commit_and_push(
            work, [rep.REPORT_NAME], 'update',
            branch='release/v14-financial-integrity', retries=2)
        assert out['pushed'] is True
        assert out['head_matches_remote'] is True
        assert out['report_on_remote'] is True
        assert out['verified'] is True
        assert out['attempts'][0]['rc'] == 0

    def test_verification_fails_when_the_remote_does_not_have_the_commit(
            self, tmp_path):
        work = tmp_path / 'work'
        work.mkdir()
        _git(work, 'init', '-q', '-b', 'main')
        _git(work, 'config', 'user.email', 't@example.invalid')
        _git(work, 'config', 'user.name', 'T')
        (work / rep.REPORT_NAME).write_text('# report\n')
        _git(work, 'add', '.')
        _git(work, 'commit', '-q', '-m', 'report')
        out = rep.git_commit_and_push(work, [rep.REPORT_NAME], 'x',
                                      branch='nope', retries=1)
        assert out['pushed'] is False
        assert out['verified'] is False


class TestPackagedSelfTest:
    def test_report_tool_self_test_passes(self):
        proc = subprocess.run(
            [sys.executable, str(ROOT / 'tools' / 'v15_final_report.py'),
             '--self-test'], capture_output=True, text=True, timeout=180)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        report = json.loads(proc.stdout)
        assert report['ok'] is True
        assert report['steps']['synthetic_window']['ok'] is True
        assert report['steps']['no_overwrite']['ok'] is True
        assert report['steps']['baseline_validation']['ok'] is True


def test_a_failed_git_add_is_reported_and_not_pushed(tmp_path):
    """V16.1: every git return code is checked; a bad add stops the job."""
    from tools import release_git
    bare = tmp_path / 'remote.git'
    work = tmp_path / 'work'
    work.mkdir()
    subprocess.run(['git', 'init', '--bare', '-q', str(bare)], check=True)
    subprocess.run(['git', 'init', '-q', '-b', 'main', str(work)], check=True)
    subprocess.run(['git', '-C', str(work), 'config', 'user.email',
                    't@example.invalid'], check=True)
    subprocess.run(['git', '-C', str(work), 'config', 'user.name', 'T'],
                   check=True)
    (work / 'README.md').write_text('x\n')
    subprocess.run(['git', '-C', str(work), 'add', '.'], check=True)
    subprocess.run(['git', '-C', str(work), 'commit', '-q', '-m', 'x'],
                   check=True)
    subprocess.run(['git', '-C', str(work), 'remote', 'add', 'origin',
                    str(bare)], check=True)
    out = release_git.commit_and_push(
        work, ['no-such-file.txt'], 'bad add', 'main',
        network_timeout=30, verify_path='README.md', sleep=lambda s: None)
    assert out['add_rc'] != 0
    assert out['commit'] == 'not-attempted'
    assert out['pushed'] is False
    assert out['verified'] is False
    assert out['errors']
