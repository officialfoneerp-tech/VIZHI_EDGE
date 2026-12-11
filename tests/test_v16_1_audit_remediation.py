"""V16.1 audit remediation — regression tests that FAIL on b40e628.

Each class reproduces one finding from the independent source-code audit before
the correction is applied:

1. funding completeness: a settled window whose schedule cannot be established
   was called `complete`; off-boundary settlements and failed coverage writes
   were not detected; a cadence change inside the window was applied
   backwards;
2. rollback safety: services were started after a failed checkout, writers
   were not confirmed stopped, and financial integrity was reduced to row
   counts;
3. release reporting: V15 PIDs/dates/filenames were baked into the reusable
   workflow, and output could overwrite historical evidence;
4. push reliability: HEAD was not recalculated after a rebase, rebase/fetch
   failures were ignored, and remote *content* was never verified.
"""
import json
import os
import subprocess
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import funding_schedule as fs  # noqa: E402
from core.funding_provider import FundingEvidenceError, Settlement  # noqa: E402
from core.paper_funding import settle_book  # noqa: E402
from database.db_handler import DBHandler  # noqa: E402
from database.models import Trade  # noqa: E402
from tools import staging_deploy as sd  # noqa: E402

H = 3600 * 1000
T0 = int(datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp() * 1000)


class FakeProvider:
    """Venue double whose schedule capability can be withheld (the defect)."""

    def __init__(self, settlements=None, next_boundary_ms=None,
                 interval_ms=4 * H, interval_updated_ms=None,
                 schedule_supported=True):
        self.rows = settlements or {}
        self.next_boundary_ms = next_boundary_ms
        self.interval_ms = interval_ms
        self.interval_updated_ms = interval_updated_ms
        self.schedule_supported = schedule_supported
        self.schedule_calls = 0

    def settlements(self, symbol, since_ms, until_ms):
        rows = self.rows.get(symbol.upper(), [])
        return [Settlement(ms, rate, mark) for ms, rate, mark in rows
                if int(since_ms) <= int(ms) <= int(until_ms)]

    def schedule(self, symbol):
        self.schedule_calls += 1
        if not self.schedule_supported:
            raise FundingEvidenceError('schedule endpoint unavailable')
        return {'next_boundary_ms': self.next_boundary_ms,
                'interval_ms': self.interval_ms,
                'interval_updated_ms': self.interval_updated_ms,
                'source': 'fake venue schedule', 'fetched_at': 0.0}

    def mark_close(self, symbol, settlement_ms):
        return None


def _service(provider, now_ms, **kw):
    kw.setdefault('persist', False)
    return fs.FundingScheduleService(
        provider_factory=lambda venue: provider,
        clock=lambda: now_ms / 1000.0,
        schedule_ttl_s=0, retry_base_s=0, **kw)


def _lookup():
    def lookup(exchange, pair):
        return {'kind': 'swap', 'settle': 'USDT', 'symbol': pair, 'id': pair,
                'listed_ms': None}
    return lookup


@pytest.fixture()
def dbf(tmp_path):
    return DBHandler(f"sqlite:///{(tmp_path / 'v161.db').as_posix()}")


def _user(dbf):
    r = dbf.create_user(f'v161-{threading.get_ident()}@test.local',
                        'password-a1', 'V161')
    assert r['ok']
    return r['user_id']


def _trade(dbf, uid, entry, pair='TUT/USDT', strategy='adaptive'):
    row = dbf.log_trade({'user_id': uid, 'pair': pair, 'side': 'SHORT',
                         'entry_price': 1.0, 'amount': 100.0,
                         'stop_loss': 0.9, 'take_profit': 1.2,
                         'strategy': strategy, 'is_paper': True,
                         'status': 'OPEN', 'exchange': 'binance'})
    session = dbf.get_session()
    try:
        t = session.query(Trade).filter_by(id=int(row['id'])).one()
        t.entry_time = datetime.fromtimestamp(entry / 1000, tz=timezone.utc)
        t.status = 'OPEN'
        session.commit()
    finally:
        session.close()
    dbf.Session.remove()
    return int(row['id'])


class TestFundingCompleteness:
    def test_settled_without_a_schedule_is_not_complete(self, dbf):
        """A settled list with no provable cadence is partial, not complete."""
        uid = _user(dbf)
        entry = T0 - 4 * H
        _trade(dbf, uid, entry)
        now = T0 + H
        p = FakeProvider(settlements={'TUT/USDT': [(T0, 0.0001, 1.0)]},
                         schedule_supported=False)
        svc = _service(p, now_ms=now)
        res = settle_book(dbf, uid, 'adaptive', now_ms=now, service=svc,
                          instrument_lookup=_lookup())
        row = dbf.funding_coverage_rows(uid, 'adaptive')[0]
        assert res['coverage'] != 'complete', res
        assert row['status'] != 'complete'
        assert row['status'] == 'partial'
        assert 'schedule' in (row['reason'] or '')

    def test_off_boundary_settlement_is_detected(self, dbf):
        """A published settlement that is not on the declared grid is an
        anomaly, not a clean complete period."""
        uid = _user(dbf)
        entry = T0
        _trade(dbf, uid, entry)
        now = T0 + 2 * H
        off_grid = T0 + H                     # grid is every 4 h from T0+4h
        p = FakeProvider(settlements={'TUT/USDT': [(off_grid, 0.0001, 1.0)]},
                         next_boundary_ms=T0 + 4 * H, interval_ms=4 * H)
        svc = _service(p, now_ms=now)
        res = settle_book(dbf, uid, 'adaptive', now_ms=now, service=svc,
                          instrument_lookup=_lookup())
        row = dbf.funding_coverage_rows(uid, 'adaptive')[0]
        assert res['coverage'] != 'complete', res
        assert row['status'] == 'partial'
        assert any(word in (row['reason'] or '').lower()
                   for word in ('grid', 'boundary'))

    def test_coverage_write_failure_is_never_complete(self, dbf, monkeypatch):
        """A silent False from the ledger writer must not look like success."""
        uid = _user(dbf)
        _trade(dbf, uid, T0 - 4 * H)
        now = T0 + H
        p = FakeProvider(settlements={'TUT/USDT': [(T0, 0.0001, 1.0)]},
                         next_boundary_ms=T0 + 4 * H, interval_ms=4 * H)
        svc = _service(p, now_ms=now)
        monkeypatch.setattr(dbf, 'upsert_funding_coverage', lambda row: False)
        res = settle_book(dbf, uid, 'adaptive', now_ms=now, service=svc,
                          instrument_lookup=_lookup())
        assert res['coverage'] != 'complete', res
        assert any('coverage ledger write' in e for e in res['errors']), res[
            'errors']

    def test_cadence_change_inside_the_window_fails_closed(self, dbf):
        """Today's 4 h grid cannot prove boundaries before an in-window change."""
        uid = _user(dbf)
        entry = T0
        _trade(dbf, uid, entry)
        now = T0 + 5 * H
        p = FakeProvider(settlements={'TUT/USDT': [(T0 + 4 * H, 0.0001, 1.0)]},
                         next_boundary_ms=T0 + 8 * H, interval_ms=4 * H,
                         interval_updated_ms=T0 + 3 * H)
        svc = _service(p, now_ms=now)
        res = settle_book(dbf, uid, 'adaptive', now_ms=now, service=svc,
                          instrument_lookup=_lookup())
        row = dbf.funding_coverage_rows(uid, 'adaptive')[0]
        assert res['coverage'] != 'complete', res
        assert 'changed' in (row['reason'] or '').lower()

    def test_verified_zero_is_preserved(self, dbf):
        uid = _user(dbf)
        _trade(dbf, uid, T0)
        now = T0 + 12 * 60 * 1000
        p = FakeProvider(settlements={}, next_boundary_ms=T0 + 2 * H,
                         interval_ms=4 * H,
                         interval_updated_ms=T0 - 30 * 24 * H)
        svc = _service(p, now_ms=now)
        res = settle_book(dbf, uid, 'adaptive', now_ms=now, service=svc,
                          instrument_lookup=_lookup())
        row = dbf.funding_coverage_rows(uid, 'adaptive')[0]
        assert res['coverage'] == 'complete'
        assert row['status'] == 'no_settlement'
        assert row['verified_zero'] is True

    def test_gate_settled_without_schedule_is_not_complete(self, dbf):
        uid = _user(dbf)
        _trade(dbf, uid, T0 - 4 * H, pair='BTC/USDT')
        now = T0 + H
        p = FakeProvider(settlements={'BTC/USDT': [(T0, 0.0002, 1.0)]},
                         schedule_supported=False)
        svc = _service(p, now_ms=now)
        res = settle_book(dbf, uid, 'adaptive', now_ms=now, service=svc,
                          instrument_lookup=_lookup())
        assert res['coverage'] != 'complete', res


# ---------------------------------------------------------------- rollback ---
def git(repo, *args):
    return subprocess.run(['git', '-C', str(repo), *args],
                          capture_output=True, text=True)


@pytest.fixture()
def repo(tmp_path):
    root = tmp_path / 'release'
    root.mkdir()
    (root / 'data').mkdir()
    (root / 'data' / 'instrument_metadata.json').write_text('{"v": 1}\n')
    (root / 'README.md').write_text('# release\n')
    git(root, 'init', '-q', '-b', 'main')
    git(root, 'config', 'user.email', 't@example.invalid')
    git(root, 'config', 'user.name', 'T')
    git(root, 'add', '.')
    git(root, 'commit', '-q', '-m', 'first')
    return root


def _args(repo, tmp_path):
    return type('A', (), {'checkout': str(repo), 'staging_db': 'unused.db',
                          'backup_root': str(tmp_path / 'bk')})()


def _quiet(monkeypatch, active=True, writers=()):
    events = {'started': 0, 'stopped': 0}

    def fake_sudo(verb, unit=''):
        if verb == 'start':
            events['started'] += 1
        if verb == 'stop':
            events['stopped'] += 1

    monkeypatch.setattr(sd, 'sudo', fake_sudo)
    monkeypatch.setattr(sd, 'active', lambda name: active)
    monkeypatch.setattr(sd, 'wait_active',
                        lambda names, want=True, timeout=60:
                        {n: want for n in names})
    monkeypatch.setattr(sd.time, 'sleep', lambda s: None)
    monkeypatch.setattr(sd, 'dp', type('DP', (), {
        'counts': staticmethod(lambda db: {'trades': 4}),
        'live_writers': staticmethod(lambda db: list(writers)),
        'financial_fingerprint': staticmethod(lambda db: {
            'trades_rows': 4, 'paper_funding_total': 1.0}),
        'running_commit': staticmethod(
            lambda ck: git(ck, 'rev-parse', 'HEAD').stdout.strip())})())
    monkeypatch.setattr(sd.sv, 'verify', lambda *a, **k: {
        'ok': True, 'critical': [], 'checks': {'heartbeat': {}}})
    monkeypatch.setattr(sd.sv, 'env_file', lambda: {})
    monkeypatch.setattr(sd, '_funding_kwargs', lambda: {})
    return events


class TestRollbackSafety:
    def test_failed_checkout_never_starts_services(self, repo, tmp_path,
                                                   monkeypatch):
        running = git(repo, 'rev-parse', 'HEAD').stdout.strip()
        (repo / 'README.md').write_text('# release\n\nowner edit\n')
        events = _quiet(monkeypatch)
        rep = {'steps': {'counts': {'trades': 4}}}
        out = sd.rollback(_args(repo, tmp_path), running,
                          ('vizhi-staging-engine',), sd.sudo, rep)
        assert out['checkout']['ok'] is False
        assert out['services_started'] is False
        assert events['started'] == 0
        assert any('unverified' in a or 'stopped' in a for a in out['alerts'])

    def test_writers_still_active_blocks_checkout_and_restart(
            self, repo, tmp_path, monkeypatch):
        running = git(repo, 'rev-parse', 'HEAD').stdout.strip()
        events = _quiet(monkeypatch, writers=[('sqlite', '/tmp/x.db')])
        rep = {'steps': {'counts': {'trades': 4}}}
        out = sd.rollback(_args(repo, tmp_path), running,
                          ('vizhi-staging-engine',), sd.sudo, rep)
        assert out['writers_stopped'] is False
        assert out['checkout'].get('attempted') is False
        assert out['services_started'] is False
        assert events['started'] == 0

    def test_financial_integrity_uses_more_than_row_counts(
            self, repo, tmp_path, monkeypatch):
        running = git(repo, 'rev-parse', 'HEAD').stdout.strip()
        events = _quiet(monkeypatch)
        monkeypatch.setattr(sd.dp, 'financial_fingerprint',
                            staticmethod(lambda db: {
                                'trades_rows': 4,
                                'paper_funding_total': 0.5}))
        rep = {'steps': {'counts': {'trades': 4},
                         'financial_fingerprint': {
                             'trades_rows': 4, 'paper_funding_total': 1.0}}}
        out = sd.rollback(_args(repo, tmp_path), running,
                          ('vizhi-staging-engine',), sd.sudo, rep)
        assert out['financial_records_unchanged'] is False
        assert any('financial' in a for a in out['alerts'])

    def test_restart_failure_is_reported(self, repo, tmp_path, monkeypatch):
        running = git(repo, 'rev-parse', 'HEAD').stdout.strip()
        events = _quiet(monkeypatch)
        monkeypatch.setattr(sd, 'wait_active',
                            lambda names, want=True, timeout=60:
                            {n: False for n in names})
        monkeypatch.setattr(sd, 'active', lambda name: False)
        rep = {'steps': {'counts': {'trades': 4}}}
        out = sd.rollback(_args(repo, tmp_path), running,
                          ('vizhi-staging-engine',), sd.sudo, rep)
        assert out['services_started'] is True
        assert out['services_active'] is False
        assert any('not active' in a for a in out['alerts'])

    def test_successful_rollback_reaches_the_exact_sha(self, repo, tmp_path,
                                                       monkeypatch):
        running = git(repo, 'rev-parse', 'HEAD').stdout.strip()
        (repo / 'README.md').write_text('# release\n\nsecond\n')
        git(repo, 'add', 'README.md')
        git(repo, 'commit', '-q', '-m', 'second')
        (repo / 'data' / 'instrument_metadata.json').write_text('{"v": 2}\n')
        events = _quiet(monkeypatch)
        rep = {'steps': {'counts': {'trades': 4},
                         'financial_fingerprint': {
                             'trades_rows': 4, 'paper_funding_total': 1.0}}}
        out = sd.rollback(_args(repo, tmp_path), running,
                          ('vizhi-staging-engine',), sd.sudo, rep)
        assert out['checkout']['ok'] is True
        assert out['checkout']['head'] == running
        assert out['services_started'] is True
        assert out['services_active'] is True
        assert out['financial_records_unchanged'] is True


# ------------------------------------------------------------- push safety ---
from tools import release_git  # noqa: E402


def _clone_bare(tmp_path):
    bare = tmp_path / 'remote.git'
    seed = tmp_path / 'seed'
    seed.mkdir()
    subprocess.run(['git', 'init', '--bare', '-q', str(bare)], check=True)
    git(seed, 'init', '-q', '-b', 'main')
    git(seed, 'config', 'user.email', 't@example.invalid')
    git(seed, 'config', 'user.name', 'T')
    (seed / 'report.md').write_text('base\n')
    git(seed, 'add', '.')
    git(seed, 'commit', '-q', '-m', 'base')
    git(seed, 'remote', 'add', 'origin', str(bare))
    git(seed, 'push', '-q', '-u', 'origin', 'main')
    work = tmp_path / 'work'
    subprocess.run(['git', 'clone', '-q', str(bare), str(work)], check=True)
    git(work, 'config', 'user.email', 't@example.invalid')
    git(work, 'config', 'user.name', 'T')
    return bare, work


def _commit_file(repo, name, text, message):
    path = Path(repo) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    git(repo, 'add', name)
    git(repo, 'commit', '-q', '-m', message)


class TestPushReliability:
    def test_rejected_push_recovers_and_recalculates_head(self, tmp_path):
        bare, work = _clone_bare(tmp_path)
        concurrent = tmp_path / 'concurrent'
        subprocess.run(['git', 'clone', '-q', str(bare), str(concurrent)],
                       check=True)
        git(concurrent, 'config', 'user.email', 't@example.invalid')
        git(concurrent, 'config', 'user.name', 'T')
        _commit_file(concurrent, 'other.md', 'remote work\n', 'remote')
        git(concurrent, 'push', '-q', 'origin', 'main')
        _commit_file(work, 'report.md', 'local report\n', 'local')
        original = git(work, 'rev-parse', 'HEAD').stdout.strip()
        out = release_git.commit_and_push(
            work, ['report.md'], 'report', 'main', retries=3,
            network_timeout=60, verify_path='report.md',
            sleep=lambda s: None)
        assert out['pushed'] is True, out
        assert out['verified'] is True, out
        # The rebase rewrote HEAD: the recorded SHA must be the rebased one,
        # not the pre-rebase commit.
        assert out['head'] != original
        assert out['verification']['head_matches_remote'] is True
        assert out['verification']['content_matches'] is True
        assert out['verification']['remote_sha256'] == \
            out['verification']['local_sha256']

    def test_rebase_conflict_is_aborted_and_not_pushed(self, tmp_path):
        bare, work = _clone_bare(tmp_path)
        concurrent = tmp_path / 'concurrent'
        subprocess.run(['git', 'clone', '-q', str(bare), str(concurrent)],
                       check=True)
        git(concurrent, 'config', 'user.email', 't@example.invalid')
        git(concurrent, 'config', 'user.name', 'T')
        (concurrent / 'report.md').write_text('remote version\n')
        git(concurrent, 'add', 'report.md')
        git(concurrent, 'commit', '-q', '-m', 'remote edit')
        git(concurrent, 'push', '-q', 'origin', 'main')
        remote_before = git(concurrent, 'rev-parse', 'HEAD').stdout.strip()
        (work / 'report.md').write_text('local version\n')
        git(work, 'add', 'report.md')
        git(work, 'commit', '-q', '-m', 'local edit')
        local_before = git(work, 'rev-parse', 'HEAD').stdout.strip()
        out = release_git.commit_and_push(
            work, ['report.md'], 'report', 'main', retries=3,
            network_timeout=60, verify_path='report.md',
            sleep=lambda s: None)
        assert out['rebase_conflict'] is True, out
        assert out['pushed'] is False
        assert out['verified'] is False
        # The conflicted rebase was aborted: no rebase in progress, local HEAD
        # unchanged, remote unchanged.
        assert git(work, 'rev-parse', '--abbrev-ref', 'HEAD').stdout.strip() \
            == 'main'
        assert git(work, 'rev-parse', 'HEAD').stdout.strip() == local_before
        assert git(work, 'status', '--porcelain').stdout.strip() == ''
        assert git(concurrent, 'rev-parse', 'HEAD').stdout.strip() == \
            remote_before
        assert out['verification']['remote_sha'] == remote_before

    def test_authentication_failure_is_bounded(self, tmp_path):
        work = tmp_path / 'work'
        work.mkdir()
        git(work, 'init', '-q', '-b', 'main')
        git(work, 'config', 'user.email', 't@example.invalid')
        git(work, 'config', 'user.name', 'T')
        (work / 'report.md').write_text('x\n')
        git(work, 'add', '.')
        git(work, 'commit', '-q', '-m', 'x')
        git(work, 'remote', 'add', 'origin',
            str(tmp_path / 'does-not-exist.git'))
        started = datetime.now(timezone.utc)
        out = release_git.commit_and_push(
            work, ['report.md'], 'x', 'main', retries=2,
            network_timeout=15, verify_path='report.md',
            sleep=lambda s: None)
        elapsed = (datetime.now(timezone.utc) - started).total_seconds()
        assert out['pushed'] is False
        assert out['verified'] is False
        assert len(out['attempts']) == 2
        assert elapsed < 30
        assert out['errors']

    def test_remote_content_mismatch_is_detected(self, tmp_path):
        bare, work = _clone_bare(tmp_path)
        _commit_file(work, 'report.md', 'the real report\n', 'report')
        head = git(work, 'rev-parse', 'HEAD').stdout.strip()
        git(work, 'push', '-q', 'origin', 'main')
        ok = release_git.verify_remote(work, 'main', head, path='report.md')
        assert ok['verified'] is True
        # Same commit, but the file on disk no longer matches what was pushed
        # (a truncated write, a late edit): content verification must fail.
        (work / 'report.md').write_text('truncated\n')
        mismatch = release_git.verify_remote(
            work, 'main', head, path='report.md')
        assert mismatch['head_matches_remote'] is True
        assert mismatch['content_matches'] is False
        assert mismatch['verified'] is False

    def test_fetch_timeout_is_bounded_and_reported(self, tmp_path):
        work = tmp_path / 'work'
        work.mkdir()
        git(work, 'init', '-q', '-b', 'main')
        git(work, 'config', 'user.email', 't@example.invalid')
        git(work, 'config', 'user.name', 'T')
        (work / 'report.md').write_text('x\n')
        git(work, 'add', '.')
        git(work, 'commit', '-q', '-m', 'x')
        # A remote whose transport hangs is bounded by the timeout argument.
        out = release_git.verify_remote(
            work, 'main', git(work, 'rev-parse', 'HEAD').stdout.strip(),
            path='report.md',
            remote=str(tmp_path / 'missing.git'), timeout=10)
        assert out['verified'] is False
        assert out['fetch_rc'] not in (0, None) or out.get('error')
        assert out['fetch_rc'] == 128 or out.get('error')


# ------------------------------------------------------- release reporting ---
from tools import release_baseline as rbase  # noqa: E402
from tools import release_report as rrep  # noqa: E402


def _services(pid=100, inv='inv-1'):
    return {
        'vizhi-staging-engine': {'active': True, 'pid': pid,
                                 'invocation_id': inv, 'start_monotonic': 1},
        'vizhi-staging-web': {'active': True, 'pid': pid + 1,
                              'invocation_id': inv + '-web',
                              'start_monotonic': 2},
        'vizhi-c2-paper': {'active': True, 'pid': pid + 2,
                           'invocation_id': inv + '-c2',
                           'start_monotonic': 3}}


def _release_fixture(tmp_path, *, slots=5, fail_slot=None, extra=None):
    start = datetime(2026, 3, 1, tzinfo=timezone.utc)
    interval = 900
    end = start + timedelta(seconds=interval * (slots - 1))
    repo = tmp_path / 'repo'
    (repo / 'data').mkdir(parents=True)
    (repo / 'README.md').write_text('# synthetic\n')
    git(repo, 'init', '-q', '-b', 'main')
    git(repo, 'config', 'user.email', 't@example.invalid')
    git(repo, 'config', 'user.name', 'T')
    git(repo, 'add', '.')
    git(repo, 'commit', '-q', '-m', 'base')
    commit = git(repo, 'rev-parse', 'HEAD').stdout.strip()
    db_path = tmp_path / 'staging.db'
    db = DBHandler(f'sqlite:///{db_path.as_posix()}')
    uid = db.create_user('syn@test.local', 'password-a1', 'S')['user_id']
    db.log_trade({'user_id': uid, 'pair': 'BTC/USDT', 'side': 'SHORT',
                  'entry_price': 1.0, 'amount': 1.0, 'stop_loss': 0.9,
                  'take_profit': 2.0, 'strategy': 'adaptive', 'is_paper': True,
                  'status': 'OPEN', 'exchange': 'binance'})
    db.Session.remove()
    c2 = tmp_path / 'c2.json'
    c2.write_text(json.dumps({'cycles': 5, 'equity': 1000.0, 'cash': 1000.0,
                              'start_equity': 1000.0, 'positions': [],
                              'equity_history': [
                                  {'ts': start.isoformat(), 'equity': 1000.0},
                                  {'ts': end.isoformat(), 'equity': 1001.0}]}))
    log = tmp_path / 'collector.log'
    log.write_text(f"{start.strftime('%Y-%m-%d %H:%M:%S')} run rc=0\n")
    evidence = tmp_path / 'evidence'
    evidence.mkdir()
    records = []
    for i in range(slots):
        ok = i != fail_slot
        records.append({'ts': (start + timedelta(seconds=interval * i)).isoformat(),
                        'ok': ok,
                        'critical': [] if ok else ['funding_observability'],
                        'sample_no': i + 1,
                        'monitor': {'pid': 11},
                        'service_identity': _services()})
    (evidence / 'monitor.jsonl').write_text(
        '\n'.join(json.dumps(r) for r in records) + '\n')
    if extra:
        with open(evidence / 'monitor.jsonl', 'a') as fh:
            fh.write(json.dumps(extra) + '\n')
    from tools import deploy_preflight as dp
    base = rbase.capture(
        'v16.1', commit, str(db_path), window_start=start.isoformat(),
        services=_services(), collector={'pids': [777], 'running': True},
        fingerprint=dp.financial_fingerprint(str(db_path)),
        db_counts=dp.counts(str(db_path)),
        integrity={'integrity_check': 'ok', 'foreign_key_violations': 0},
        boot_id='boot-x', now=start,
        c2={'cycles': 5, 'equity': 1000.0, 'positions': 0},
        out=str(tmp_path / 'baseline.json'))
    config = {
        'release_id': 'v16.1', 'window_id': 'auto', 'window_hours': 24,
        'window_start': start.isoformat(), 'window_end': end.isoformat(),
        'interval_s': interval, 'evidence_root': str(evidence),
        'staging_db': str(db_path), 'c2_state': str(c2),
        'collector_log': str(log), 'baseline': str(tmp_path / 'baseline.json'),
        'output_root': str(repo / 'reports'), 'repo': str(repo),
        'title': 'SYNTHETIC RELEASE REPORT'}
    return {'repo': repo, 'db': db_path, 'c2': c2, 'config': config,
            'start': start, 'end': end, 'commit': commit, 'baseline': base}


def _ok_verify(db, since):
    checks = {name: {'ok': True} for name in rrep.REQUIRED_CHECKS}
    checks['funding_financial'] = {
        'ok': True, 'mark_ledger': {'quality': 'exact'},
        'books': {'1/adaptive': {'mark_quality': 'exact'}}}
    checks['funding_observability'] = {'ok': True, 'gaps': [],
                                       'unresolved': 0}
    return {'ok': True, 'critical': [], 'checks_asserted': True,
            'checks': checks}


def _generate(config, **kwargs):
    kwargs.setdefault('boot_id', 'boot-x')
    return rrep.generate(config, **kwargs)


class TestReleaseReporting:
    def test_reusable_engine_has_no_release_identity(self):
        source = (ROOT / 'tools' / 'release_report.py').read_text()
        for forbidden in ('1465649', '1465652', '682404', '719666',
                          'V15_24H_FINAL_REPORT', '2026-12-09T21:57',
                          '/home/ubuntu/edge-v15-report'):
            assert forbidden not in source, forbidden

    def test_unique_release_window_output_and_no_overwrite(self, tmp_path):
        f = _release_fixture(tmp_path)
        summary = _generate(
            f['config'], verify_fn=_ok_verify,
            identities_fn=lambda: _services(),
            collector_fn=lambda: {'pids': [777], 'running': True})
        outdir = Path(summary['paths']['dir'])
        assert outdir.parent.name == 'v16.1'
        assert (outdir / 'REPORT.md').is_file()
        assert (outdir / 'summary.json').is_file()
        assert summary['verdict'] == 'PASS'
        with pytest.raises(ValueError):
            _generate(f['config'], verify_fn=_ok_verify,
                          identities_fn=lambda: _services(),
                          collector_fn=lambda: {'pids': [777]})
        # A different window for the same release gets its own directory.
        moved = dict(f['config'], window_start=(f['start'] + timedelta(
            days=1)).isoformat(), window_end=(f['end'] + timedelta(
                days=1)).isoformat())
        second = _generate(moved, verify_fn=_ok_verify,
                               identities_fn=lambda: _services(),
                               collector_fn=lambda: {'pids': [777]})
        assert Path(second['paths']['dir']) != outdir

    def test_missing_baseline_fails_closed(self, tmp_path):
        f = _release_fixture(tmp_path)
        os.unlink(f['config']['baseline'])
        with pytest.raises(ValueError, match='baseline missing'):
            _generate(f['config'], verify_fn=_ok_verify,
                          identities_fn=lambda: _services(),
                          collector_fn=lambda: {'pids': [777]})

    def test_unverifiable_baseline_is_rejected(self, tmp_path):
        f = _release_fixture(tmp_path)
        bad = json.loads(Path(f['config']['baseline']).read_text())
        bad['deployed_commit'] = 'deadbeef'
        Path(f['config']['baseline']).write_text(json.dumps(bad))
        with pytest.raises(ValueError, match='baseline unverifiable'):
            _generate(f['config'], verify_fn=_ok_verify,
                          identities_fn=lambda: _services(),
                          collector_fn=lambda: {'pids': [777]})

    def test_baseline_capture_refuses_unverified_input(self, tmp_path):
        f = _release_fixture(tmp_path)
        from tools import deploy_preflight as dp
        with pytest.raises(rbase.BaselineError):
            rbase.capture('v16.1', f['commit'], str(f['db']),
                          services=_services(pid=0),
                          collector={'pids': [777], 'running': True},
                          fingerprint=dp.financial_fingerprint(str(f['db'])),
                          db_counts=dp.counts(str(f['db'])),
                          integrity={'integrity_check': 'ok',
                                     'foreign_key_violations': 0},
                          boot_id='b', out=str(tmp_path / 'x.json'))
        with pytest.raises(rbase.BaselineError):
            rbase.capture('v16.1', 'f' * 39, str(f['db']),
                          services=_services(),
                          collector={'pids': [777], 'running': True},
                          fingerprint=dp.financial_fingerprint(str(f['db'])),
                          db_counts=dp.counts(str(f['db'])),
                          integrity={'integrity_check': 'ok',
                                     'foreign_key_violations': 0},
                          boot_id='b', out=str(tmp_path / 'y.json'))
        with pytest.raises(rbase.BaselineError):
            rbase.capture('v16.1', f['commit'], str(f['db']),
                          services=_services(),
                          collector={'pids': [], 'running': False},
                          fingerprint=dp.financial_fingerprint(str(f['db'])),
                          db_counts=dp.counts(str(f['db'])),
                          integrity={'integrity_check': 'ok',
                                     'foreign_key_violations': 0},
                          boot_id='b', out=str(tmp_path / 'z.json'))

    def test_service_restart_against_baseline_fails(self, tmp_path):
        f = _release_fixture(tmp_path)
        summary = _generate(
            f['config'], verify_fn=_ok_verify,
            identities_fn=lambda: _services(pid=200, inv='inv-2'),
            collector_fn=lambda: {'pids': [777], 'running': True})
        assert summary['verdict'] == 'FAIL'
        assert summary['service_restarts_vs_baseline']
        assert any('service identity' in x or 'service restarts' in x
                   for x in summary['fails'])

    def test_failed_sample_preserves_fail_verdict(self, tmp_path):
        f = _release_fixture(tmp_path, fail_slot=2)
        summary = _generate(
            f['config'], verify_fn=_ok_verify,
            identities_fn=lambda: _services(),
            collector_fn=lambda: {'pids': [777], 'running': True})
        assert summary['verdict'] == 'FAIL'
        assert len(summary['audit']['failed']) == 1

    def test_incomplete_duration_fails(self, tmp_path):
        f = _release_fixture(tmp_path)
        f['config']['window_end'] = (f['end'] + timedelta(hours=8)).isoformat()
        summary = _generate(
            f['config'], verify_fn=_ok_verify,
            identities_fn=lambda: _services(),
            collector_fn=lambda: {'pids': [777], 'running': True})
        assert summary['duration_ok'] is False
        assert summary['verdict'] == 'FAIL'

    def test_missing_evidence_fails(self, tmp_path):
        f = _release_fixture(tmp_path)
        (Path(f['config']['evidence_root']) / 'monitor.jsonl').write_text('')
        summary = _generate(
            f['config'], verify_fn=_ok_verify,
            identities_fn=lambda: _services(),
            collector_fn=lambda: {'pids': [777], 'running': True})
        assert summary['audit']['missing']
        assert summary['verdict'] == 'FAIL'

    def test_collector_break_fails(self, tmp_path):
        f = _release_fixture(tmp_path)
        summary = _generate(
            f['config'], verify_fn=_ok_verify,
            identities_fn=lambda: _services(),
            collector_fn=lambda: {'pids': [], 'running': False})
        assert summary['verdict'] == 'FAIL'
        assert any('collector' in x for x in summary['fails'])

    def test_financial_integrity_decrease_fails(self, tmp_path):
        f = _release_fixture(tmp_path)
        from tools import deploy_preflight as dp
        original = dp.financial_fingerprint
        missing_row = dict(original(str(f['db'])))
        missing_row['trades_rows'] = missing_row['trades_rows'] - 1
        try:
            dp.financial_fingerprint = lambda db: missing_row
            summary = _generate(
                f['config'], verify_fn=_ok_verify,
                identities_fn=lambda: _services(),
                collector_fn=lambda: {'pids': [777], 'running': True})
        finally:
            dp.financial_fingerprint = original
        assert summary['verdict'] == 'FAIL'
        assert summary['financial_decreased']

    def test_prepared_timer_config_is_not_enabled(self):
        config = json.loads(
            (ROOT / 'deploy' / 'v16_1_report.json').read_text())
        assert config['_prepared_only'] is True
        assert config['release_id'] == 'v16.1'
        assert config['window_id'] == 'auto'
        for unit in ('vizhi-v16-1-report.service',
                     'vizhi-v16-1-report.timer'):
            text = (ROOT / 'deploy' / unit).read_text()
            assert 'PREPARED ONLY' in text
        listing = subprocess.run(
            ['systemctl', 'list-unit-files', 'vizhi-v16-1-report.*',
             '--no-pager'], capture_output=True, text=True).stdout
        assert 'vizhi-v16-1-report' not in listing

    def test_release_checkout_commit_must_match_the_baseline(self, tmp_path):
        f = _release_fixture(tmp_path)
        # A second commit in the release checkout is not the baseline commit.
        (f['repo'] / 'README.md').write_text('# synthetic\n\nmoved\n')
        git(f['repo'], 'add', 'README.md')
        git(f['repo'], 'commit', '-q', '-m', 'moved')
        f['config']['release_checkout'] = str(f['repo'])
        f['config']['verify_checkout_commit'] = True
        summary = _generate(f['config'], verify_fn=_ok_verify,
                            identities_fn=lambda: _services(),
                            collector_fn=lambda: {'pids': [777]})
        assert summary['verdict'] == 'FAIL'
        assert any('running commit' in x for x in summary['fails'])

    def test_generic_self_test_passes(self):
        report = rrep.self_test()
        assert report['ok'] is True


class TestSynthetic24HourWorkflow:
    def test_full_24_hour_window_with_synthetic_evidence(self, tmp_path):
        """97 slots, one failed sample, one duplicate slot: the next window
        workflow must audit the whole duration and keep the FAIL honest."""
        start = datetime(2026, 4, 1, tzinfo=timezone.utc)
        interval = 900
        slots = 97
        end = start + timedelta(seconds=interval * (slots - 1))
        repo = tmp_path / 'repo'
        (repo / 'data').mkdir(parents=True)
        (repo / 'README.md').write_text('# synthetic 24h\n')
        git(repo, 'init', '-q', '-b', 'main')
        git(repo, 'config', 'user.email', 't@example.invalid')
        git(repo, 'config', 'user.name', 'T')
        git(repo, 'add', '.')
        git(repo, 'commit', '-q', '-m', 'base')
        commit = git(repo, 'rev-parse', 'HEAD').stdout.strip()
        db_path = tmp_path / 'staging.db'
        db = DBHandler(f'sqlite:///{db_path.as_posix()}')
        uid = db.create_user('syn24@test.local', 'password-a1', 'S')['user_id']
        db.log_trade({'user_id': uid, 'pair': 'BTC/USDT', 'side': 'SHORT',
                      'entry_price': 1.0, 'amount': 1.0, 'stop_loss': 0.9,
                      'take_profit': 2.0, 'strategy': 'adaptive',
                      'is_paper': True, 'status': 'OPEN',
                      'exchange': 'binance'})
        db.Session.remove()
        c2 = tmp_path / 'c2.json'
        c2.write_text(json.dumps({'cycles': 1, 'equity': 1000.0,
                                  'cash': 1000.0, 'positions': [],
                                  'equity_history': [
                                      {'ts': start.isoformat(),
                                       'equity': 1000.0},
                                      {'ts': end.isoformat(),
                                       'equity': 1002.0}]}))
        log = tmp_path / 'collector.log'
        log.write_text(f"{start.strftime('%Y-%m-%d %H:%M:%S')} run rc=0\n")
        evidence = tmp_path / 'evidence'
        (evidence / 'samples').mkdir(parents=True)
        records = []
        for i in range(slots):
            failed = i == 50
            records.append({
                'ts': (start + timedelta(seconds=interval * i)).isoformat(),
                'ok': not failed,
                'critical': ['funding_observability'] if failed else [],
                'sample_no': i + 1, 'monitor': {'pid': 11},
                'service_identity': _services()})
        (evidence / 'samples' / 'monitor-2026-04-01.jsonl').write_text(
            '\n'.join(json.dumps(r) for r in records[:40]) + '\n')
        (evidence / 'monitor.jsonl').write_text(
            '\n'.join(json.dumps(r) for r in records[40:]) + '\n')
        # A distinct second record in one slot (monitor restart).
        duplicate = dict(records[60], sample_no=900, monitor={'pid': 12})
        with open(evidence / 'samples' / 'monitor-2026-04-02.jsonl', 'w') as fh:
            fh.write(json.dumps(duplicate) + '\n')
        from tools import deploy_preflight as dp
        rbase.capture(
            'v16.1', commit, str(db_path), window_start=start.isoformat(),
            services=_services(), collector={'pids': [777], 'running': True},
            fingerprint=dp.financial_fingerprint(str(db_path)),
            db_counts=dp.counts(str(db_path)),
            integrity={'integrity_check': 'ok', 'foreign_key_violations': 0},
            boot_id='boot-24', now=start,
            out=str(tmp_path / 'baseline.json'))
        config = {
            'release_id': 'v16.1', 'window_id': 'auto', 'window_hours': 24,
            'window_start': start.isoformat(), 'window_end': end.isoformat(),
            'interval_s': interval, 'evidence_root': str(evidence),
            'staging_db': str(db_path), 'c2_state': str(c2),
            'collector_log': str(log),
            'baseline': str(tmp_path / 'baseline.json'),
            'output_root': str(repo / 'reports'), 'repo': str(repo),
            'title': 'SYNTHETIC 24-HOUR REPORT'}
        summary = rrep.generate(
            config, verify_fn=_ok_verify,
            identities_fn=lambda: _services(),
            collector_fn=lambda: {'pids': [777], 'running': True},
            boot_id='boot-24')
        assert summary['audit']['expected'] == 97
        assert summary['audit']['matched'] == 97
        assert summary['audit']['missing'] == []
        assert summary['duration_ok'] is True
        assert len(summary['audit']['failed']) == 1
        assert summary['audit']['duplicate_records'] == 1
        assert summary['verdict'] == 'FAIL'
        assert Path(summary['paths']['report']).is_file()
        assert Path(summary['paths']['raw']).is_file()
        raw_lines = Path(summary['paths']['raw']).read_text().splitlines()
        assert len(raw_lines) == 98          # 97 slots + 1 duplicate record

    def test_historical_v15_report_is_preserved(self):
        text = (ROOT / 'V15_24H_FINAL_REPORT.md').read_text()
        assert '| Verdict | **FAIL** |' in text
        assert 'V15_24H_FINAL_REPORT.md' not in (
            ROOT / 'tools' / 'release_report.py').read_text()
