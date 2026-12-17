"""V16.2 — missing-evidence (false-PASS) regression tests.

These tests fail on the audited V16.1 tree (`f426d95`): every one of them
constructs a *missing, unreadable or incomplete* fact and asserts the release
acceptance cannot pass on it.

Covered:
* collector continuity: log missing, unreadable, empty, too few scheduled
  runs, a gap between runs, and a failed run;
* financial fingerprint: unreadable, error field, missing/None required
  fields, and internally inconsistent counts;
* service identity: baseline unit absent from the current answer, zero PID /
  no invocation, or the identity query itself failing;
* host boot identity unreadable;
* C2 state missing/unreadable, cycles going backwards, or an error field;
* monitoring gaps;
* account isolation not asserted or false;
* funding mark quality estimated/mixed;
* runtime verification not asserted or missing a required check.
"""
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from database.db_handler import DBHandler  # noqa: E402
from tools import deploy_preflight as dp  # noqa: E402
from tools import release_baseline as rb  # noqa: E402
from tools import release_report as rr  # noqa: E402

START = datetime(2026, 5, 1, tzinfo=timezone.utc)
INTERVAL = 900
SLOTS = 97
END = START + timedelta(seconds=INTERVAL * (SLOTS - 1))


def git(repo, *args):
    return subprocess.run(['git', '-C', str(repo), *args],
                          capture_output=True, text=True)


def services(pid=100, inv='inv-1', active=True):
    return {
        'vizhi-staging-engine': {'active': active, 'pid': pid,
                                 'invocation_id': inv, 'start_monotonic': 1},
        'vizhi-staging-web': {'active': active, 'pid': pid + 1,
                              'invocation_id': inv + '-web',
                              'start_monotonic': 2},
        'vizhi-c2-paper': {'active': active, 'pid': pid + 2,
                           'invocation_id': inv + '-c2', 'start_monotonic': 3},
    }


def checks(ok=True):
    names = ('heartbeat', 'paper_only', 'customer_heartbeat',
             'strategy_evaluations', 'funding_ledger', 'funding_financial',
             'funding_evidence', 'funding_observability', 'funding_coverage',
             'fees', 'position_recovery', 'account_isolation')
    out = {name: {'ok': ok} for name in names}
    out['funding_financial'] = {
        'ok': ok, 'books': {'1/adaptive': {'mark_quality': 'exact'}},
        'mark_ledger': {'quality': 'exact'}}
    out['funding_observability'] = {'ok': ok, 'gaps': []}
    return out


def verify_ok(db, since):
    return {'ok': True, 'critical': [], 'checks_asserted': True,
            'checks': checks(True)}


class Env:
    def __init__(self, tmp_path):
        self.root = tmp_path
        self.repo = tmp_path / 'repo'
        (self.repo / 'data').mkdir(parents=True)
        (self.repo / 'README.md').write_text('# v162\n')
        git(self.repo, 'init', '-q', '-b', 'main')
        git(self.repo, 'config', 'user.email', 't@example.invalid')
        git(self.repo, 'config', 'user.name', 'T')
        git(self.repo, 'add', '.')
        git(self.repo, 'commit', '-q', '-m', 'base')
        self.commit = git(self.repo, 'rev-parse', 'HEAD').stdout.strip()
        self.db = tmp_path / 'staging.db'
        db = DBHandler(f'sqlite:///{self.db.as_posix()}')
        uid = db.create_user('v162@test.local', 'password-a1', 'V')['user_id']
        db.log_trade({'user_id': uid, 'pair': 'BTC/USDT', 'side': 'SHORT',
                      'entry_price': 1.0, 'amount': 1.0, 'stop_loss': 0.9,
                      'take_profit': 2.0, 'strategy': 'adaptive',
                      'is_paper': True, 'status': 'OPEN',
                      'exchange': 'binance'})
        db.Session.remove()
        self.c2 = tmp_path / 'c2.json'
        self.c2.write_text(json.dumps({
            'cycles': 50, 'equity': 1000.0, 'cash': 1000.0,
            'start_equity': 1000.0, 'positions': [],
            'equity_history': [
                {'ts': START.isoformat(), 'equity': 1000.0},
                {'ts': END.isoformat(), 'equity': 1001.0}]}))
        self.log = tmp_path / 'collector.log'
        runs = [START + timedelta(hours=h) for h in (2, 8, 14, 20)]
        self.log.write_text('\n'.join(
            f"{r.strftime('%Y-%m-%dT%H:%M:%S+00:00')} rc=0"
            for r in runs) + '\n')
        self.evidence = tmp_path / 'evidence'
        (self.evidence / 'samples').mkdir(parents=True)
        records = []
        for i in range(SLOTS):
            records.append({
                'ts': (START + timedelta(seconds=INTERVAL * i)).isoformat(),
                'ok': True, 'critical': [], 'sample_no': i + 1,
                'monitor': {'pid': 11},
                'service_identity': services()})
        (self.evidence / 'monitor.jsonl').write_text(
            '\n'.join(json.dumps(r) for r in records) + '\n')
        self.baseline_path = tmp_path / 'baseline.json'
        self.baseline = rb.capture(
            'v16.2', self.commit, str(self.db),
            window_start=START.isoformat(), services=services(),
            collector={'pids': [777], 'running': True},
            fingerprint=dp.financial_fingerprint(str(self.db)),
            db_counts=dp.counts(str(self.db)),
            integrity={'integrity_check': 'ok', 'foreign_key_violations': 0},
            boot_id='boot-162', now=START, out=str(self.baseline_path),
            c2={'cycles': 50, 'equity': 1000.0,
                'positions': 0})
        self.config = {
            'release_id': 'v16.2', 'window_id': 'w1',
            'window_start': START.isoformat(),
            'window_end': END.isoformat(), 'interval_s': INTERVAL,
            'evidence_root': str(self.evidence), 'staging_db': str(self.db),
            'c2_state': str(self.c2), 'collector_log': str(self.log),
            'baseline': str(self.baseline_path),
            'output_root': str(self.repo / 'reports'),
            'repo': str(self.repo), 'title': 'V16.2 TEST',
            'collector': {'required': True, 'interval_s': 6 * 3600},
            'require_c2': True}

    def run(self, **kwargs):
        kwargs.setdefault('verify_fn', verify_ok)
        kwargs.setdefault('identities_fn', lambda: services())
        kwargs.setdefault('collector_fn',
                          lambda: {'pids': [777], 'running': True})
        kwargs.setdefault('boot_id', 'boot-162')
        return rr.generate(self.config, **kwargs)


@pytest.fixture()
def env(tmp_path):
    return Env(tmp_path)


class TestCollectorContinuity:
    def test_missing_log_fails(self, env):
        os.unlink(env.log)
        summary = env.run()
        assert summary['verdict'] == 'FAIL'
        assert any('collector' in x for x in summary['fails'])

    def test_unreadable_log_fails(self, env):
        os.unlink(env.log)
        env.log.mkdir()                      # a directory is unreadable as text
        summary = env.run()
        assert summary['verdict'] == 'FAIL'
        assert any('collector' in x for x in summary['fails'])

    def test_empty_log_fails(self, env):
        env.log.write_text('')
        summary = env.run()
        assert summary['verdict'] == 'FAIL'
        assert any('collector' in x for x in summary['fails'])

    def test_too_few_scheduled_runs_fail(self, env):
        env.log.write_text(
            f"{(START + timedelta(hours=2)).isoformat()} rc=0\n")
        summary = env.run()
        assert summary['verdict'] == 'FAIL'
        assert any('collector' in x for x in summary['fails'])

    def test_a_gap_between_runs_fails(self, env):
        times = [START + timedelta(hours=1), START + timedelta(hours=2),
                 START + timedelta(hours=12), START + timedelta(hours=13)]
        env.log.write_text('\n'.join(
            f"{t.strftime('%Y-%m-%dT%H:%M:%S+00:00')} rc=0"
            for t in times) + '\n')
        summary = env.run()
        assert summary['verdict'] == 'FAIL'
        assert any('collector' in x for x in summary['fails'])

    def test_failed_run_fails(self, env):
        with open(env.log, 'a') as fh:
            fh.write(f"{(START + timedelta(hours=14)).isoformat()} rc=1\n")
        summary = env.run()
        assert summary['verdict'] == 'FAIL'
        assert any('collector' in x for x in summary['fails'])

    def test_a_healthy_log_passes(self, env):
        assert env.run()['verdict'] == 'PASS'


class TestFinancialFingerprint:
    def test_unreadable_fingerprint_fails(self, env, monkeypatch):
        monkeypatch.setattr(dp, 'financial_fingerprint',
                            lambda db: {'error': 'unable to open database'})
        summary = env.run()
        assert summary['verdict'] == 'FAIL'
        assert any('fingerprint' in x.lower() for x in summary['fails'])

    def test_missing_required_field_fails(self, env, monkeypatch):
        fp = dict(dp.financial_fingerprint(str(env.db)))
        fp.pop('paper_funding_total')
        monkeypatch.setattr(dp, 'financial_fingerprint', lambda db: fp)
        summary = env.run()
        assert summary['verdict'] == 'FAIL'
        assert any('fingerprint' in x.lower() for x in summary['fails'])

    def test_none_field_fails(self, env, monkeypatch):
        fp = dict(dp.financial_fingerprint(str(env.db)))
        fp['paper_realised_pnl'] = None
        monkeypatch.setattr(dp, 'financial_fingerprint', lambda db: fp)
        summary = env.run()
        assert summary['verdict'] == 'FAIL'

    def test_inconsistent_counts_fail(self, env, monkeypatch):
        fp = dict(dp.financial_fingerprint(str(env.db)))
        fp['paper_funding_rows_distinct'] = fp['paper_funding_rows'] + 5
        monkeypatch.setattr(dp, 'financial_fingerprint', lambda db: fp)
        summary = env.run()
        assert summary['verdict'] == 'FAIL'

    def test_unresolved_coverage_fails(self, env, monkeypatch):
        fp = dict(dp.financial_fingerprint(str(env.db)))
        fp['funding_coverage_unresolved'] = 1
        monkeypatch.setattr(dp, 'financial_fingerprint', lambda db: fp)
        summary = env.run()
        assert summary['verdict'] == 'FAIL'


class TestServiceAndHostIdentity:
    def test_missing_service_identity_fails(self, env):
        current = services()
        current.pop('vizhi-staging-web')
        summary = env.run(identities_fn=lambda: current)
        assert summary['verdict'] == 'FAIL'
        assert any('identity' in x.lower() for x in summary['fails'])

    def test_zero_pid_or_no_invocation_fails(self, env):
        current = services()
        current['vizhi-staging-engine'] = {'active': True, 'pid': 0,
                                           'invocation_id': None}
        summary = env.run(identities_fn=lambda: current)
        assert summary['verdict'] == 'FAIL'

    def test_identity_query_error_fails(self, env):
        def boom():
            raise RuntimeError('systemd unavailable')
        summary = env.run(identities_fn=boom)
        assert summary['verdict'] == 'FAIL'

    def test_unreadable_boot_identity_fails(self, env):
        summary = env.run(boot_id='')
        assert summary['verdict'] == 'FAIL'
        assert any('boot' in x.lower() for x in summary['fails'])

    def test_changed_boot_identity_fails(self, env):
        summary = env.run(boot_id='other-boot')
        assert summary['verdict'] == 'FAIL'


class TestC2Continuity:
    def test_missing_c2_state_fails(self, env):
        os.unlink(env.c2)
        summary = env.run()
        assert summary['verdict'] == 'FAIL'
        assert any('c2' in x.lower() for x in summary['fails'])

    def test_unreadable_c2_state_fails(self, env):
        env.c2.write_text('{not json')
        summary = env.run()
        assert summary['verdict'] == 'FAIL'

    def test_cycles_going_backwards_fail(self, env):
        state = json.loads(env.c2.read_text())
        state['cycles'] = 10
        env.c2.write_text(json.dumps(state))
        summary = env.run()
        assert summary['verdict'] == 'FAIL'
        assert any('c2' in x.lower() for x in summary['fails'])

    def test_c2_error_field_fails(self, env):
        state = json.loads(env.c2.read_text())
        state['errors'] = ['execution loop failed']
        env.c2.write_text(json.dumps(state))
        summary = env.run()
        assert summary['verdict'] == 'FAIL'


class TestMonitoringAndAttribution:
    def test_a_monitoring_gap_fails(self, env):
        # Two records within their slots but 1450 s apart: every slot matches
        # and a gap remains. A gap must still fail the window.
        extra = (env.evidence / 'monitor.jsonl')
        records = [json.loads(line) for line in extra.read_text().splitlines()]
        records = records[:2]
        records[0]['ts'] = (START - timedelta(seconds=100)).isoformat()
        records[1]['ts'] = (START + timedelta(seconds=INTERVAL + 450)
                            ).isoformat()
        extra.write_text('\n'.join(json.dumps(r) for r in records) + '\n')
        summary = env.run()
        assert summary['audit']['gaps']
        assert summary['verdict'] == 'FAIL'

    def test_account_isolation_not_asserted_fails(self, env):
        def verify(db, since):
            out = verify_ok(db, since)
            out['checks'].pop('account_isolation')
            return out
        summary = env.run(verify_fn=verify)
        assert summary['verdict'] == 'FAIL'
        assert any('account_isolation' in x for x in summary['fails'])

    def test_account_isolation_false_fails(self, env):
        def verify(db, since):
            out = verify_ok(db, since)
            out['checks']['account_isolation'] = {'ok': False}
            return out
        summary = env.run(verify_fn=verify)
        assert summary['verdict'] == 'FAIL'

    def test_estimated_mark_quality_fails(self, env):
        def verify(db, since):
            out = verify_ok(db, since)
            out['checks']['funding_financial']['books']['1/adaptive'][
                'mark_quality'] = 'estimated'
            return out
        summary = env.run(verify_fn=verify)
        assert summary['verdict'] == 'FAIL'
        assert any('mark' in x.lower() for x in summary['fails'])

    def test_checks_not_asserted_fails(self, env):
        def verify(db, since):
            out = verify_ok(db, since)
            out['checks_asserted'] = False
            return out
        summary = env.run(verify_fn=verify)
        assert summary['verdict'] == 'FAIL'

    def test_runtime_verification_without_checks_fails(self, env):
        summary = env.run(
            verify_fn=lambda db, since: {'ok': True, 'critical': []})
        assert summary['verdict'] == 'FAIL'


class TestAutomaticWindowSelection:
    def test_first_completed_window_is_selected(self):
        anchor = datetime(2026, 6, 1, 21, 57, 24, tzinfo=timezone.utc)
        cfg = {'window_hours': 24, 'window_id': 'auto'}
        base = {'window_start': anchor.isoformat()}
        start, end, wid = rr.resolve_window(
            cfg, base, anchor + timedelta(hours=26, minutes=13))
        assert start == anchor
        assert end == anchor + timedelta(hours=24)
        assert wid == anchor.strftime('%Y%m%dT%H%MZ') + '-24h'

    def test_consecutive_windows_do_not_overlap(self):
        anchor = datetime(2026, 6, 1, 21, 57, 24, tzinfo=timezone.utc)
        cfg = {'window_hours': 24, 'window_id': 'auto'}
        base = {'window_start': anchor.isoformat()}
        first = rr.resolve_window(cfg, base, anchor + timedelta(hours=26))
        second = rr.resolve_window(cfg, base, anchor + timedelta(hours=50))
        assert first[0] == anchor and first[1] == anchor + timedelta(hours=24)
        assert second[0] == anchor + timedelta(hours=24)
        assert second[1] == anchor + timedelta(hours=48)
        assert first[2] != second[2]

    def test_an_incomplete_first_window_is_refused(self):
        anchor = datetime(2026, 6, 1, tzinfo=timezone.utc)
        with pytest.raises(ValueError, match='not completed'):
            rr.resolve_window({'window_hours': 24, 'window_id': 'auto'},
                              {'window_start': anchor.isoformat()},
                              anchor + timedelta(hours=10))

    def test_prepared_timer_config_requires_continuity(self):
        # The active V16.7 config is the one the report timer runs; the
        # historical V16.1/V16.2 config files were renamed in be52c5f.
        config = json.loads(
            (ROOT / 'deploy' / 'v16_7_report.json').read_text())
        assert config['collector'] == {'required': True, 'interval_s': 21600}
        assert config['require_c2'] is True
        assert config['release_checkout'] == '/home/ubuntu/edge'
        assert config['verify_checkout_commit'] is True


class TestWindowAndBaselineCompleteness:
    def test_baseline_without_c2_continuity_fails(self, env):
        baseline = json.loads(env.baseline_path.read_text())
        baseline.pop('c2', None)
        env.baseline_path.write_text(json.dumps(baseline))
        summary = env.run()
        assert summary['verdict'] == 'FAIL'
        assert any('C2 continuity' in x for x in summary['fails'])

    def test_a_window_that_has_not_ended_fails(self, env):
        env.config['window_end'] = (datetime.now(timezone.utc)
                                    + timedelta(hours=6)).isoformat()
        summary = env.run()
        assert summary['verdict'] == 'FAIL'
        assert any('not ended' in x for x in summary['fails'])

    def test_baseline_must_name_the_c2_service(self, env):
        baseline = json.loads(env.baseline_path.read_text())
        baseline['services'].pop('vizhi-c2-paper')
        assert rb.validate(baseline)


class TestBaselineC2Capture:
    """V16.7 20261215T1757Z-24h failed on a baseline with ``c2: {}``.

    The report's fail-closed check was right; the baseline CLI wrote an
    empty C2 snapshot. The CLI now requires ``--c2-state`` and captures
    (or refuses) at baseline time, and the deploy path uses the same
    validated reader.
    """

    def _capture(self, env, out, **kw):
        return rb.capture(
            'v16.2', env.commit, str(env.db),
            window_start=START.isoformat(), services=services(),
            collector={'pids': [777], 'running': True},
            fingerprint=dp.financial_fingerprint(str(env.db)),
            db_counts=dp.counts(str(env.db)),
            integrity={'integrity_check': 'ok', 'foreign_key_violations': 0},
            boot_id='boot-162', now=START, out=str(out), **kw)

    def test_capture_from_c2_state_records_continuity(self, env, tmp_path):
        c2 = tmp_path / 'c2-state.json'
        c2.write_text(json.dumps({
            'cycles': 77, 'equity': 1001.25, 'cash': 1000.0,
            'positions': [{'pair': 'BTC/USDT'}, {'pair': 'ETH/USDT'}]}))
        out = tmp_path / 'baseline-c2.json'
        base = self._capture(env, out, c2_state=str(c2))
        assert base['c2'] == {'cycles': 77, 'equity': 1001.25,
                              'positions': 2}
        assert json.loads(out.read_text())['c2']['cycles'] == 77

    def test_capture_refuses_unreadable_c2_state(self, env, tmp_path):
        out = tmp_path / 'baseline-missing.json'
        with pytest.raises(rb.BaselineError):
            self._capture(env, out, c2_state=str(tmp_path / 'absent.json'))
        assert not out.exists()

    @pytest.mark.parametrize('payload', [
        {}, {'cycles': 5}, {'equity': 1000.0},
        {'cycles': True, 'equity': 1000.0},
        {'cycles': 5, 'equity': 0}, {'cycles': 5, 'equity': -1}])
    def test_capture_refuses_incomplete_c2_snapshot(self, env, tmp_path,
                                                    payload):
        c2 = tmp_path / 'c2-bad.json'
        c2.write_text(json.dumps(payload))
        out = tmp_path / 'baseline-bad.json'
        with pytest.raises(rb.BaselineError):
            self._capture(env, out, c2_state=str(c2))
        assert not out.exists()

    def test_cli_requires_c2_state(self):
        proc = subprocess.run(
            [sys.executable, str(ROOT / 'tools' / 'release_baseline.py'),
             '--release-id', 'v16.2', '--commit', 'a' * 40,
             '--staging-db', '/nonexistent', '--out', '/tmp/never.json'],
            capture_output=True, text=True)
        assert proc.returncode != 0
        assert '--c2-state' in proc.stderr

    def test_deploy_path_uses_validated_c2_reader(self):
        src = (ROOT / 'tools' / 'staging_deploy.py').read_text()
        assert 'c2_state=args.c2_state' in src
        assert "c2_snapshot = {'error'" not in src
