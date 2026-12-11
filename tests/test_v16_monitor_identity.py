"""V16 Phase 5 — monitoring integrity across restarts and rotation.

The V15 audit found a monitor sample numbered `1` in the middle of a 24-hour
window (its process had been restarted by a host-level package upgrade), a
service-down sample with `critical: []`, and acceptance evidence that only
survived because a human read `monitor.jsonl.1`. These tests pin the fixes:

* cumulative sample numbering and restart detection persist in
  `monitor_state.json`;
* an interruption is detected from `InvocationID`, so a reset `NRestarts`
  counter cannot hide it;
* every sample records financial/reconciliation/resource/collector facts;
* date-partitioned samples are never rotated away.
"""
import json
import os
import time
from datetime import datetime, timezone

import pytest

from tools import stability_monitor as mon


def _sample(ts='2026-12-10T06:00:00+00:00', **kw):
    record = {'ts': ts, 'ok': True, 'critical': [], 'sample_no': 1,
              'services': {'vizhi-staging-engine': True}}
    record.update(kw)
    return record


class TestIdentityAndRestarts:
    def test_monitor_restart_is_detected_from_pid(self):
        prev = {'pid': 111, 'run_id': 'a', 'boot_id': 'boot-1', 'services': {}}
        out = mon.restart_findings(prev, {}, 'boot-1', 222)
        assert out['monitor_restart'] is True
        assert out['previous_pid'] == 111
        assert out['host_reboot'] is False

    def test_host_reboot_is_detected_from_boot_id(self):
        prev = {'pid': os.getpid(), 'boot_id': 'boot-1', 'services': {}}
        out = mon.restart_findings(prev, {}, 'boot-2', os.getpid())
        assert out['host_reboot'] is True
        assert out['monitor_restart'] is False

    def test_service_restart_is_detected_even_when_nrestarts_resets(self):
        prev = {'pid': os.getpid(), 'boot_id': 'b', 'services': {
            'vizhi-staging-engine': {'pid': 10, 'invocation_id': 'aa',
                                     'n_restarts': 0},
            'vizhi-c2-paper': {'pid': 30, 'invocation_id': 'cc',
                               'n_restarts': 0}}}
        now = {'vizhi-staging-engine': {'pid': 11, 'invocation_id': 'bb',
                                        'n_restarts': 0},
               'vizhi-c2-paper': {'pid': 30, 'invocation_id': 'cc',
                                  'n_restarts': 0}}
        out = mon.restart_findings(prev, now, 'b', os.getpid())
        assert [r['unit'] for r in out['service_restarts']] == [
            'vizhi-staging-engine']
        assert out['service_restarts'][0]['old_pid'] == 10
        assert out['service_restarts'][0]['new_pid'] == 11

    def test_same_identity_is_not_a_restart(self):
        ident = {'vizhi-staging-engine': {'pid': 10, 'invocation_id': 'aa'}}
        prev = {'pid': os.getpid(), 'boot_id': 'b', 'services': ident}
        out = mon.restart_findings(prev, ident, 'b', os.getpid())
        assert not out['monitor_restart']
        assert not out['host_reboot']
        assert out['service_restarts'] == []

    def test_first_sample_has_nothing_to_compare(self):
        out = mon.restart_findings({}, {'vizhi-staging-engine': {
            'pid': 1, 'invocation_id': 'x'}}, 'b', 1)
        assert out == {'monitor_restart': False, 'host_reboot': False,
                       'service_restarts': [], 'previous_pid': None,
                       'previous_run_id': None}


class TestEvidenceDurability:
    def test_daily_file_survives_rotation(self, tmp_path):
        outdir = str(tmp_path)
        os.makedirs(os.path.join(outdir, 'samples'))
        for i in range(3):
            mon.append_sample(outdir, _sample(f'2026-12-10T06:0{i}:00+00:00'),
                              max_bytes=1, keep=2)
        # A one-byte limit rotates the live file on every write…
        assert os.path.exists(os.path.join(outdir, 'monitor.jsonl.2'))
        day = os.path.join(outdir, 'samples',
                           'monitor-%s.jsonl' % datetime.now(
                               timezone.utc).strftime('%Y-%m-%d'))
        assert os.path.exists(day)
        with open(day, encoding='utf-8') as fh:
            assert len([ln for ln in fh if ln.strip()]) == 3
        # …but every sample is still readable through the day file.
        newest = mon.previous_sample(outdir)
        assert newest['ts'] == '2026-12-10T06:02:00+00:00'

    def test_previous_sample_finds_a_rotated_record(self, tmp_path):
        outdir = str(tmp_path)
        with open(os.path.join(outdir, 'monitor.jsonl.1'), 'w') as fh:
            fh.write(json.dumps(_sample('2026-12-10T05:00:00+00:00')) + '\n')
        with open(os.path.join(outdir, 'monitor.jsonl'), 'w') as fh:
            fh.write(json.dumps(_sample('2026-12-10T05:15:00+00:00')) + '\n')
        assert mon.previous_sample(outdir)['ts'] == \
            '2026-12-10T05:15:00+00:00'
        assert mon.previous_sample(os.path.join(outdir, 'monitor.jsonl.1'))[
            'ts'] == '2026-12-10T05:00:00+00:00'

    def test_cli_once_continues_numbering_and_reports_a_restart(
            self, tmp_path, monkeypatch):
        outdir = str(tmp_path)
        os.makedirs(os.path.join(outdir, 'samples'))
        now = datetime.now(timezone.utc).isoformat()
        mon.write_json_atomic(os.path.join(outdir, mon.STATE), {
            'schema': 1, 'pid': 987654, 'run_id': 'previous-run',
            'boot_id': 'same-boot', 'first_ts': '2026-12-09T21:57:24+00:00',
            'last_ts': now, 'samples': 41, 'interval_s': 900,
            'services': {
                'vizhi-staging-engine': {'pid': 10, 'invocation_id': 'old'},
                'vizhi-staging-web': {'pid': 20, 'invocation_id': 'same'},
                'vizhi-c2-paper': {'pid': 30, 'invocation_id': 'same'}},
            'collector': {'pids': [719666]}})
        # Record ids never change in this test except the engine, which was
        # restarted: NRestarts still reads 0, exactly like the real incident.
        ident = {
            'vizhi-staging-engine': {'pid': 11, 'invocation_id': 'new',
                                     'n_restarts': 0},
            'vizhi-staging-web': {'pid': 20, 'invocation_id': 'same',
                                  'n_restarts': 0},
            'vizhi-c2-paper': {'pid': 30, 'invocation_id': 'same',
                               'n_restarts': 0}}

        def fake_sample(*a, **kw):
            return {'ts': datetime.now(timezone.utc).isoformat(), 'ok': True,
                    'critical': [], 'heartbeat_age_s': 1.0,
                    'services': {'vizhi-staging-engine': True},
                    'paper_only': True, 'financial': {'mark_quality': {}},
                    'resources': {}, 'disk': {}, 'collector': {'pids': []}}

        monkeypatch.setattr(mon, 'sample', fake_sample)
        monkeypatch.setattr(mon, 'service_identities', lambda: ident)
        monkeypatch.setattr(mon, 'boot_id', lambda: 'same-boot')
        monkeypatch.setattr(mon, 'collector_state',
                            lambda: {'pids': [719666], 'running': True})
        monkeypatch.setattr(mon, 'previous_sample', lambda p: None)
        monkeypatch.setattr(mon, 'process_stats', lambda n: {})
        monkeypatch.setattr(mon, 'disk_usage', lambda: {})
        monkeypatch.setattr(mon, 'db_files', lambda db: {})
        monkeypatch.setattr('sys.argv', ['monitor', '--staging-db', 'x',
                                         '--outdir', outdir, '--once'])
        assert mon.main() == 1          # the restart makes the sample fail
        day = os.path.join(outdir, 'samples',
                           'monitor-%s.jsonl' % datetime.now(
                               timezone.utc).strftime('%Y-%m-%d'))
        rows = [json.loads(line) for line in open(day) if line.strip()]
        assert len(rows) == 1
        record = rows[0]
        assert record['sample_no'] == 42
        assert record['monitor']['restart_detected'] is True
        assert record['monitor']['previous_pid'] == 987654
        assert set(record['critical']) >= {'monitor_restart',
                                           'service_restart'}
        assert record['service_restarts'][0]['unit'] == 'vizhi-staging-engine'
        state = json.load(open(os.path.join(outdir, mon.STATE)))
        assert state['samples'] == 42
        assert state['services']['vizhi-staging-engine']['invocation_id'] == \
            'new'

    def test_cumulative_numbering_survives_a_second_restart(
            self, tmp_path, monkeypatch):
        outdir = str(tmp_path)
        mon.write_json_atomic(os.path.join(outdir, mon.STATE), {
            'pid': 555, 'boot_id': 'b', 'samples': 96, 'services': {},
            'last_ts': '2026-12-10T21:12:00+00:00'})
        ident = {'vizhi-staging-engine': {'pid': 1, 'invocation_id': 'i'}}
        monkeypatch.setattr(mon, 'sample', lambda *a, **kw: {
            'ts': '2026-12-10T21:27:00+00:00', 'ok': True, 'critical': [],
            'heartbeat_age_s': 1.0, 'services': {}, 'resources': {},
            'disk': {}, 'collector': {'pids': []}})
        monkeypatch.setattr(mon, 'service_identities', lambda: ident)
        monkeypatch.setattr(mon, 'boot_id', lambda: 'b')
        monkeypatch.setattr(mon, 'collector_state', lambda: {'pids': []})
        monkeypatch.setattr(mon, 'previous_sample', lambda p: None)
        monkeypatch.setattr(mon, 'process_stats', lambda n: {})
        monkeypatch.setattr(mon, 'disk_usage', lambda: {})
        monkeypatch.setattr(mon, 'db_files', lambda db: {})
        monkeypatch.setattr('sys.argv', ['monitor', '--staging-db', 'x',
                                         '--outdir', outdir, '--once'])
        mon.main()
        today = datetime.now(timezone.utc).strftime('%Y-%m-%d')
        day = os.path.join(outdir, 'samples', f'monitor-{today}.jsonl')
        record = json.loads(open(day).read().splitlines()[0])
        assert record['sample_no'] == 97
        assert record['monitor']['restart_detected'] is True


class TestSampleContent:
    def test_sample_records_financial_resources_and_identity(self, monkeypatch):
        captured = {}

        def fake_verify(db, dashboard=None, since=None,
                        require_log_evidence=False, funding_kwargs=None):
            return {'ok': True, 'critical': [], 'checks': {
                'heartbeat': {'age_s': 1, 'ok': True},
                'services': {'x': True}, 'writers': [],
                'paper_only': {'ok': True},
                'customer_heartbeat': {'ok': True},
                'strategy_evaluations': {'ok': True},
                'funding_ledger': {'ok': True},
                'funding_coverage': {'ok': True},
                'funding_evidence': {'ok': True},
                'funding_observability': {'ok': True, 'books': {
                    '1/adaptive': {'verified_zero': 1}}},
                'funding_financial': {'ok': True, 'books': {
                    '1/adaptive': {'mark_quality': 'exact'}}},
                'position_recovery': {'ok': True, 'open': 3},
                'account_isolation': {'ok': True},
                'fees': {'ok': True, 'missing': 0},
                'dashboard': {'ok': True},
            }}
        monkeypatch.setattr(mon.sv, 'verify', fake_verify)
        monkeypatch.setattr(mon, 'process_stats', lambda n: {})
        monkeypatch.setattr(mon, 'disk_usage', lambda: {})
        monkeypatch.setattr(mon, 'db_files', lambda db: {})
        monkeypatch.setattr(mon, 'collector_state',
                            lambda: {'pids': [719666], 'running': True})
        monkeypatch.delenv('VIZHI_SKIP_EVIDENCE', raising=False)
        ident = {'vizhi-staging-engine': {'pid': 1, 'invocation_id': 'i'}}
        sample = mon.sample('unused.db', None, 'since', identity=ident,
                            boot='boot-1')
        assert sample['service_identity'] == ident
        assert sample['boot_id'] == 'boot-1'
        assert sample['collector']['pids'] == [719666]
        assert sample['financial']['funding_financial_ok'] is True
        assert sample['financial']['mark_quality'] == {'1/adaptive': 'exact'}
        assert sample['financial']['mark_quality_not_exact'] == []
        assert sample['financial']['position_recovery']['open'] == 3
        assert sample['financial']['verified_zero_books'] == {
            '1/adaptive': 1}
