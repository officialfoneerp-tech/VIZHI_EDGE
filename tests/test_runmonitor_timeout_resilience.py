"""Regression: systemd/D-Bus timeouts are unknown, not service failures.

Incident 2027-01-02: host memory/swap exhaustion made `systemctl` slow. The
stability monitor's probes had no timeout and could stall a sample, while the
autonomous runner treated `TimeoutExpired` as a dead service and issued a
restart that later killed otherwise healthy units. These tests pin the
bounded probes and the no-false-restart rule.
"""
from __future__ import annotations

import subprocess

from tools import stability_monitor as mon
from tools import staging_verify as sv


def _timeout(cmd=('systemctl', 'is-active', 'x'), seconds=10):
    return subprocess.TimeoutExpired(cmd, seconds)


def test_staging_verify_svc_timeout_returns_false(monkeypatch):
    def boom(*a, **kw):
        raise _timeout()

    monkeypatch.setattr(sv.subprocess, 'run', boom)
    assert sv.svc('vizhi-staging-engine') is False


def test_process_stats_timeout_is_reported_not_raised(monkeypatch):
    monkeypatch.setattr(mon.subprocess, 'run',
                        lambda *a, **kw: (_ for _ in ()).throw(_timeout()))
    out = mon.process_stats('vizhi-staging-engine')
    assert out['pid'] == 0 and 'TimeoutExpired' in out['error']


def test_unit_identity_timeout_is_error_not_zero_restart(monkeypatch):
    monkeypatch.setattr(mon.subprocess, 'run',
                        lambda *a, **kw: (_ for _ in ()).throw(_timeout()))
    ident = mon.unit_identity('vizhi-staging-engine')
    assert ident['pid'] == 0 and ident['invocation_id'] is None
    assert 'TimeoutExpired' in ident['error']

    prev = {'pid': 999, 'run_id': 'r', 'boot_id': 'b', 'services': {
        'vizhi-staging-engine': {'pid': 42, 'invocation_id': 'old'}}}
    findings = mon.restart_findings(
        prev, {'vizhi-staging-engine': ident}, 'b', 999)
    assert findings['service_restarts'] == []
    assert findings['monitor_restart'] is False


def test_merge_service_identities_preserves_previous_on_probe_error():
    previous = {'vizhi-staging-engine': {
        'pid': 42, 'invocation_id': 'inv-1', 'n_restarts': 0,
        'start_monotonic': 100, 'error': None}}
    probed = {'vizhi-staging-engine': {
        'pid': 0, 'invocation_id': None, 'n_restarts': 0,
        'start_monotonic': 0, 'error': 'TimeoutExpired: timed out'}}
    merged = mon.merge_service_identities(previous, probed)
    item = merged['vizhi-staging-engine']
    assert item['pid'] == 42 and item['invocation_id'] == 'inv-1'
    assert 'TimeoutExpired' in item['probe_error']
    # A later successful probe still detects a real restart during the outage.
    later = {'vizhi-staging-engine': {
        'pid': 43, 'invocation_id': 'inv-2', 'n_restarts': 0,
        'start_monotonic': 200, 'error': None}}
    findings = mon.restart_findings(
        {'pid': 1, 'boot_id': 'b', 'services': merged}, later, 'b', 1)
    assert [r['unit'] for r in findings['service_restarts']] == [
        'vizhi-staging-engine']


def test_collector_state_timeout_does_not_raise(monkeypatch):
    monkeypatch.setattr(mon.subprocess, 'run',
                        lambda *a, **kw: (_ for _ in ()).throw(_timeout()))
    out = mon.collector_state()
    assert out['running'] is False and out['pids'] == []
    assert 'TimeoutExpired' in out['error']
