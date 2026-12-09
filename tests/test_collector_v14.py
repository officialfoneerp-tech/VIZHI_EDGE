"""V14 — the seven-day collector is restart-safe and gap-aware.

The V13 collector had no state: a restart moved the schedule silently, a missed
tick left no trace, and re-running a slot overwrote the evidence. These tests
pin the four properties the audit asked for, without touching the live
collection history (all paths are temporary directories).
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

from database.db_handler import DBHandler  # noqa: E402
from tools import paper_report_collector as coll  # noqa: E402


@pytest.fixture()
def stagedb(tmp_path):
    db = tmp_path / 'staging.db'
    h = DBHandler(f'sqlite:///{db}')
    uid = h.create_user('collector@test.local', 'password-a1', 'C')['user_id']
    h.log_trade({'user_id': uid, 'pair': 'BTC/USDT', 'side': 'LONG',
                 'entry_price': 100.0, 'amount': 1.0, 'stop_loss': 95.0,
                 'take_profit': 110.0, 'strategy': 'adaptive',
                 'is_paper': True, 'status': 'OPEN'})
    h.Session.remove()
    return db


def run_collector(db, outdir, extra=()):
    return coll.main(['--once', '--db', str(db), '--outdir', str(outdir),
                      '--interval', '3600'] + list(extra))


def test_first_run_creates_state_and_report(stagedb, tmp_path, monkeypatch):
    monkeypatch.setenv('VIZHI_NO_MARKS', '1')
    outdir = tmp_path / 'reports'
    assert run_collector(stagedb, outdir) == 0
    state = json.loads((outdir / 'collector_state.json').read_text())
    assert len(state['runs']) == 1
    run = state['runs'][0]
    assert run['rc'] == 0
    assert run['boundary']['commit'], 'the deployment boundary must be recorded'
    assert run['financial_validity']['status'] in ('complete', 'partial')
    assert list(outdir.glob('paper_report_*.json'))


def test_rerun_in_the_same_slot_is_idempotent(stagedb, tmp_path, monkeypatch):
    monkeypatch.setenv('VIZHI_NO_MARKS', '1')
    outdir = tmp_path / 'reports'
    run_collector(stagedb, outdir)
    run_collector(stagedb, outdir)
    state = json.loads((outdir / 'collector_state.json').read_text())
    assert len(state['runs']) == 2
    assert state['runs'][-1].get('skipped'), 'same slot must not re-collect'


def test_existing_reports_are_never_rewritten(stagedb, tmp_path, monkeypatch):
    monkeypatch.setenv('VIZHI_NO_MARKS', '1')
    outdir = tmp_path / 'reports'
    outdir.mkdir()
    keeper = outdir / 'paper_report_2026-12-01.json'
    keeper.write_text('{"historic": true}')
    run_collector(stagedb, outdir)
    assert keeper.read_text() == '{"historic": true}'


def test_a_missed_window_is_recorded_not_hidden(stagedb, tmp_path, monkeypatch):
    monkeypatch.setenv('VIZHI_NO_MARKS', '1')
    outdir = tmp_path / 'reports'
    outdir.mkdir()
    now = datetime.now(timezone.utc)
    old = now - timedelta(hours=5)
    state = {'created_utc': (now - timedelta(days=1)).isoformat(),
             'interval_s': 3600, 'runs': [{'slot_utc': old.isoformat(),
                                           'finished_utc': old.isoformat(),
                                           'rc': 0}]}
    (outdir / 'collector_state.json').write_text(json.dumps(state))
    run_collector(stagedb, outdir)
    refreshed = json.loads((outdir / 'collector_state.json').read_text())
    assert refreshed['missed_slots'], 'a 5h outage must be visible in state'
    assert all(m.get('reason') for m in refreshed['missed_slots'])
    log = (outdir / 'collector.log').read_text()
    assert 'GAP' in log


def test_financial_validity_is_computed_not_assumed():
    partial = {'books': [{'source': 'staging', 'user_id': 1,
                          'strategy': 'adaptive', 'equity': 1000.0}]}
    verdict = coll.financial_validity(partial)
    assert verdict['status'] == 'partial'
    assert any('funding' in p for p in verdict['problems'])
    full = {'books': [{'source': 'staging', 'user_id': 1,
                       'strategy': 'adaptive', 'equity': 1000.0,
                       'funding': 0.0, 'unrealised': 1.0,
                       'equity_mtm': 1001.0, 'fees': 0.1}]}
    assert coll.financial_validity(full)['status'] == 'complete'


def test_deployment_boundary_carries_the_commit():
    boundary = coll.deployment_boundary(str(ROOT))
    assert len(boundary['commit'] or '') == 40
