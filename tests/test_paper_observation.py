"""30-day autonomous paper-observation mode tests (read-only safety)."""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

from tools import paper_observation_report as por  # noqa: E402
from tools import vizhi_autonomous_runner as runner  # noqa: E402


def make_book(tmp_path, name='c2_original', failed=False):
    d = tmp_path / name
    d.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    closed = [{
        'id': 1, 'pair': 'BTC/USDT:USDT', 'side': 'LONG',
        'entry_time': (now - timedelta(hours=5)).isoformat(),
        'exit_time': (now - timedelta(hours=1)).isoformat(),
        'entry_ms': int((now - timedelta(hours=5)).timestamp() * 1000),
        'exit_ms': int((now - timedelta(hours=1)).timestamp() * 1000),
        'gross_pnl': 12.0, 'cost': 1.2, 'funding': 0.4,
        'net_pnl': 11.2, 'funding_complete': not failed,
        'funding_error': 'missing' if failed else None,
    }]
    state = {
        'version': 1, 'start_equity': 1000.0, 'cash': 1011.2,
        'equity': 1011.2, 'peak': 1011.2, 'max_dd_pct': 0.0,
        'positions': [], 'closed': closed, 'cycles': 3,
        'errors': [], 'last_bar': {},
        'equity_history': [
            {'ts': (now - timedelta(hours=3)).isoformat(), 'equity': 1005.0},
            {'ts': (now - timedelta(minutes=5)).isoformat(), 'equity': 1011.2},
        ],
    }
    health = {
        'status': 'ok', 'updated': now.isoformat(), 'pid': 1,
        'equity': 1011.2, 'cash': 1011.2, 'open_positions': 0,
        'closed_trades': 1, 'funding_unresolved': 1 if failed else 0,
        'max_drawdown_pct': 0.0, 'cycles': 3, 'error': None,
    }
    (d / 'state.json').write_text(json.dumps(state))
    (d / 'health.json').write_text(json.dumps(health))
    return d


def test_load_book_verification_and_fail_closed(tmp_path):
    d = make_book(tmp_path, 'ok_book')
    now = datetime.now(timezone.utc)
    spec = {'dir': str(d), 'label': 'test book'}
    b = por.load_book('c2_original', spec, now - timedelta(days=1),
                      now - timedelta(hours=2), now, now=now)
    assert b['verification']['ok'] is True
    assert b['closed_trades'] == 1 and b['closed_fees'] == 1.2
    assert abs(b['closed_net_pnl'] - 11.2) < 1e-9
    assert b['period_trades']['n'] == 1

    d2 = make_book(tmp_path, 'bad_book', failed=True)
    b2 = por.load_book('c2_original', {'dir': str(d2), 'label': 'bad'},
                       now - timedelta(days=1), now - timedelta(hours=2), now, now=now)
    assert b2['verification']['ok'] is False
    bad = [c['name'] for c in b2['verification']['checks'] if not c['ok']]
    assert any('funding_complete' in x for x in bad)

    # Stale health must fail verification.
    d3 = make_book(tmp_path, 'stale_book')
    h = json.loads((d3 / 'health.json').read_text())
    h['updated'] = (now - timedelta(hours=2)).isoformat()
    (d3 / 'health.json').write_text(json.dumps(h))
    b3 = por.load_book('c2_original', {'dir': str(d3), 'label': 'stale'},
                       now - timedelta(days=1), now - timedelta(hours=2), now, now=now)
    assert b3['verification']['ok'] is False
    assert any('health_fresh' in c['name'] for c in b3['verification']['checks']
               if not c['ok'])


def test_build_snapshot_writes_verified_reports(tmp_path, monkeypatch):
    d = make_book(tmp_path, 'c2_original')
    monkeypatch.setattr(por, 'BOOKS', {'c2_original': {'dir': str(d), 'label': 'test'}})
    monkeypatch.setattr(por, 'load_staging', lambda *a, **k: {
        'source': 'staging_sqlite', 'readable': True, 'books': [],
        'funding_coverage_gaps': [],
        'verification': {'ok': True, 'checks': [{'name': 'stub', 'ok': True}]}})
    monkeypatch.setattr(por, 'service_status', lambda: {
        u: {'state': 'active', 'active': True} for u in por.SERVICE_UNITS})
    now = datetime.now(timezone.utc)
    start = now - timedelta(hours=4)
    rep = por.build_snapshot(start, now - timedelta(hours=2), now,
                             services=por.service_status(), source_commit='abc',
                             now=now)
    assert rep['verification']['ok'] is True
    assert rep['verification']['financial_ok'] is True
    assert rep['live_trading_enabled'] is False
    p = por.write_daily(rep, tmp_path / 'daily')
    assert Path(p['json']).exists() and Path(p['markdown']).exists()
    assert 'Paper observation daily report' in Path(p['markdown']).read_text()

    rep['kind'] = 'weekly_audit'
    rep['period_label'] = 'week_1'
    rep['daily_reports_verified'] = 0
    rep['recoveries_count'] = 0
    rep['alerts_count'] = 0
    p2 = por.write_audit(rep, tmp_path / 'weekly', 'week_01_test')
    assert Path(p2['json']).exists() and Path(p2['markdown']).exists()
    assert 'Per-book period performance' in Path(p2['markdown']).read_text()

    # A tampered identity must fail financial verification and never be written
    # as a verified daily report by the runner.
    st_path = d / 'state.json'
    st = json.loads(st_path.read_text())
    st['closed'][0]['net_pnl'] = 99.0
    st_path.write_text(json.dumps(st))
    rep_bad = por.build_snapshot(start, now - timedelta(hours=2), now,
                                 services=por.service_status(), now=now)
    assert rep_bad['verification']['ok'] is False
    assert any('closed_trade_identity' in c['name'] for c in
               rep_bad['books'][0]['verification']['checks'] if not c['ok'])


def test_service_recovery_allowlist_and_event(tmp_path, monkeypatch):
    state = runner.default_state()
    state['paper_observation'] = runner.start_paper_observation(state)
    ok, detail = runner._restart_paper_unit('some-live-engine')
    assert ok is False and 'allowlist' in detail

    calls = []
    def fake_restart(unit):
        calls.append(unit)
        return True, ''
    monkeypatch.setattr(runner, '_restart_paper_unit', fake_restart)
    monkeypatch.setattr(runner, '_wait_unit_active', lambda unit, timeout=25: 'active')
    after, ev = runner._attempt_service_recovery('vizhi-c2-paper', state, 'failed')
    assert after == 'active' and ev['recovered'] is True
    assert calls == ['vizhi-c2-paper']
    assert not state['paper_observation']['failed_services']
    assert state['paper_observation']['recovery_events']

    # Persistent failure is recorded and kept unresolved.
    monkeypatch.setattr(runner, '_wait_unit_active', lambda unit, timeout=25: 'failed')
    after2, ev2 = runner._attempt_service_recovery('vizhi-c2-paper', state, 'failed')
    assert after2 == 'failed' and ev2['recovered'] is False
    assert 'vizhi-c2-paper' in state['paper_observation']['failed_services']


def test_timeout_state_never_triggers_restart(monkeypatch):
    """A systemctl timeout is unverified, not a dead service (2027-01-02)."""
    state = runner.default_state()
    calls = []
    monkeypatch.setattr(runner, '_unit_active_state',
                        lambda unit: 'error:TimeoutExpired')
    monkeypatch.setattr(runner.time, 'sleep', lambda s: None)
    monkeypatch.setattr(runner, '_restart_paper_unit',
                        lambda unit: calls.append(unit) or (True, ''))
    monkeypatch.setattr(runner, '_read_json', lambda *a, **k: {})
    out = runner.paper_monitoring(recover=True, state=state)
    assert calls == []
    assert set(out['services'].values()) == {'error:TimeoutExpired'}
    assert any('unverifiable' in a for a in out['alerts'])
    assert state['paper_observation']['recovery_events']
    assert state['paper_observation']['recovery_events'][-1]['skipped'] is True
    assert state['paper_observation']['recovery_events'][-1]['recovered'] is False
    assert not state['paper_observation'].get('failed_services')


def test_attempt_recovery_refuses_unverified_state(monkeypatch):
    state = runner.default_state()
    calls = []
    monkeypatch.setattr(runner, '_restart_paper_unit',
                        lambda unit: calls.append(unit) or (True, ''))
    after, ev = runner._attempt_service_recovery(
        'vizhi-c2-paper', state, 'error:TimeoutExpired')
    assert after == 'error:TimeoutExpired'
    assert ev['skipped'] is True and ev['recovered'] is False
    assert calls == []


def test_probe_rechecks_transient_error_then_active(monkeypatch):
    seq = iter(['error:TimeoutExpired', 'active'])
    monkeypatch.setattr(runner, '_unit_active_state',
                        lambda unit: next(seq))
    monkeypatch.setattr(runner.time, 'sleep', lambda s: None)
    assert runner._probe_unit_state('vizhi-staging-engine') == 'active'
    assert runner._confirmed_service_failure('error:TimeoutExpired') is False
    assert runner._confirmed_service_failure('failed') is True


def test_start_observation_and_init_preserves_window(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, 'STATE_ROOT', tmp_path)
    monkeypatch.setattr(runner, 'STATE_FILE', tmp_path / 'state.json')
    monkeypatch.setattr(runner, 'REPORT_DIR', tmp_path / 'reports')
    monkeypatch.setattr(runner, 'PROGRESS_MD', tmp_path / 'reports' / 'p.md')
    monkeypatch.setattr(runner, 'PROGRESS_JSON', tmp_path / 'reports' / 'p.json')
    monkeypatch.setattr(runner, 'ALERTS_MD', tmp_path / 'reports' / 'a.md')
    st = runner.default_state()
    start = datetime(2026, 12, 24, 4, 0, tzinfo=timezone.utc)
    obs = runner.start_paper_observation(st, days=30, started_utc=start)
    assert obs['active'] is True
    assert obs['end_utc'] == (start + timedelta(days=30)).isoformat()
    assert obs['safety']['live_trading_enabled'] is False
    assert obs['safety']['new_strategies'] is False
    assert obs['safety']['parameter_tuning'] is False
    assert st['status'] == 'paper_observation'
    runner.save_state(st)
    loaded = runner.init_runner(300)
    assert loaded['status'] == 'paper_observation'
    assert loaded['monitoring_only'] is True


def test_observation_cycle_schedules_and_commits(monkeypatch, tmp_path):
    # Never let a scheduling test write the live runner state file.
    monkeypatch.setattr(runner, 'STATE_ROOT', tmp_path)
    monkeypatch.setattr(runner, 'STATE_FILE', tmp_path / 'state.json')
    monkeypatch.setattr(runner, 'PAPER_OBS_DIR', tmp_path / 'obs')
    monkeypatch.setattr(runner, 'PAPER_OBS_DAILY', tmp_path / 'obs' / 'daily')
    monkeypatch.setattr(runner, 'PAPER_OBS_WEEKLY', tmp_path / 'obs' / 'weekly')
    state = runner.default_state()
    start = datetime.now(timezone.utc) - timedelta(days=8)
    runner.start_paper_observation(state, days=30, started_utc=start)
    fake_paper = {
        'services': {u: 'active' for u in runner.SERVICE_UNITS_ALLOWED},
        'books': {}, 'alerts': [], 'service_recoveries': [], 'monitor_heartbeat': {},
    }
    monkeypatch.setattr(runner, 'paper_monitoring', lambda recover=False, state=None: fake_paper)
    monkeypatch.setattr(runner, '_telegram_notify',
                        lambda state, level, msg: {'ok': True, 'error': None})
    daily_calls, audit_calls, commits = [], [], []
    def fake_daily(st, paper, now_dt):
        daily_calls.append(now_dt.date().isoformat())
        p = {'json': str(tmp_path / 'obs' / 'daily' / f'd_{now_dt.date()}.json'),
             'markdown': str(tmp_path / 'obs' / 'daily' / f'd_{now_dt.date()}.md')}
        Path(p['json']).parent.mkdir(parents=True, exist_ok=True)
        Path(p['json']).write_text('{}'); Path(p['markdown']).write_text('# ok\n')
        st['paper_observation']['last_daily_report_date'] = now_dt.strftime('%Y-%m-%d')
        st['paper_observation']['last_daily_report_paths'] = p
        st['paper_observation']['daily_reports_verified'] = 1
        return p, {'verification': {'ok': True}}
    def fake_audit(st, paper, now_dt, kind, ps, pe, label, week_number=None,
                   period_baseline_override=None):
        audit_calls.append((kind, label))
        p = {'json': str(tmp_path / 'obs' / 'weekly' / f'{label}.json'),
             'markdown': str(tmp_path / 'obs' / 'weekly' / f'{label}.md')}
        Path(p['json']).parent.mkdir(parents=True, exist_ok=True)
        Path(p['json']).write_text('{}'); Path(p['markdown']).write_text('# audit\n')
        st['paper_observation']['last_weekly_report_paths'] = p
        return p, {'verification': {'ok': True}}
    def fake_checkpoint(st, paper=None, commit=True):
        commits.append(commit)
        st['paper_observation']['last_commit_utc'] = runner.iso()
        return 'deadbeef' if commit else None
    monkeypatch.setattr(runner, '_generate_observation_daily', fake_daily)
    monkeypatch.setattr(runner, '_generate_observation_audit', fake_audit)
    monkeypatch.setattr(runner, 'checkpoint', fake_checkpoint)

    st = runner.run_observation_cycle(state)
    assert st['status'] == 'paper_observation' and st['paper_observation']['active'] is True
    assert len(daily_calls) == 1 and len(audit_calls) == 1
    assert audit_calls[0][0] == 'weekly_audit'
    assert st['paper_observation']['weekly_audits_completed'] == 1
    assert st['paper_observation']['startup_notified'] is True
    assert commits[-1] is True
    # Same day/no new week/no recovery: no duplicate reports and no forced commit.
    st = runner.run_observation_cycle(st)
    assert len(daily_calls) == 1 and len(audit_calls) == 1
    assert commits[-1] is False


def test_telegram_notify_does_not_store_secret(monkeypatch):
    monkeypatch.setenv('TELEGRAM_BOT_TOKEN', 'secret-token-value')
    monkeypatch.setenv('TELEGRAM_CHAT_ID', '12345')
    monkeypatch.delenv('VIZHI_TELEGRAM_DISABLE', raising=False)
    calls = []
    class Resp:
        status_code = 200
        def json(self):
            return {'ok': True}
    def fake_post(url, json=None, timeout=None):
        calls.append((url, json))
        return Resp()
    import requests
    monkeypatch.setattr(requests, 'post', fake_post)
    state = runner.default_state()
    rec = runner._telegram_notify(state, 'critical', 'test failure')
    assert rec['ok'] is True and len(calls) == 1
    assert calls[0][1]['chat_id'] == '12345'
    blob = json.dumps(state)
    assert 'secret-token-value' not in blob
    assert state['paper_observation']['telegram']['configured'] is True
    assert state['paper_observation']['telegram']['messages_sent'] == 1
