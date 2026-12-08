"""V10: deployment preflight must be quiesce-aware, WAL-safe and reversible."""
import json
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import deploy_preflight as dp  # noqa: E402

RUNBOOK = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       'STAGING_DEPLOYMENT_V8.md')


def _make_db(path):
    con = sqlite3.connect(path)
    con.execute('PRAGMA journal_mode=WAL')
    con.executescript('''
        CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT);
        CREATE TABLE trades (id INTEGER PRIMARY KEY, user_id INTEGER, pair TEXT,
                            status TEXT, entry_time TEXT, exchange TEXT);
        CREATE TABLE paper_funding (id INTEGER PRIMARY KEY, user_id INTEGER,
                                    trade_id INTEGER, amount REAL);
        CREATE TABLE user_settings (id INTEGER PRIMARY KEY, user_id INTEGER);
        CREATE TABLE bot_state (key TEXT PRIMARY KEY, value TEXT);
    ''')
    con.execute("INSERT INTO users (id, email) VALUES (1, 'a@b.c')")
    con.execute("INSERT INTO trades (id, user_id, pair) VALUES (1, 1, 'BTC/USDT:USDT')")
    con.execute('INSERT INTO paper_funding (id, user_id, trade_id, amount) '
                "VALUES (1, 1, 1, 0.01)")
    con.commit()
    con.close()


def test_wal_safe_backup_and_restore_preserve_state(tmp_path):
    db = tmp_path / 'staging.db'
    _make_db(str(db))
    rep = dp.preflight(str(db), str(tmp_path / 'work'),
                       release_commit='a' * 40, runbook=RUNBOOK)
    assert rep['ok'], rep
    assert rep['checks']['checkpoint']['journal_mode'] == 'wal'
    assert rep['checks']['backup_verify']['integrity_check'] == 'ok'
    assert rep['checks']['counts_match']['ok']
    assert rep['checks']['restore']['ok']
    assert not os.path.exists(rep['checks']['backup']['path'] + '-wal')
    rc = rep['checks']['rollback_target']
    assert open(rc['path']).read().strip() == 'a' * 40


def test_committed_wal_rows_are_in_the_backup(tmp_path):
    db = tmp_path / 'wal.db'
    _make_db(str(db))
    con = sqlite3.connect(str(db))
    con.execute("INSERT INTO trades (id, user_id, pair) VALUES (2, 1, 'ETH/USDT:USDT')")
    con.commit()                     # still in the WAL, not the main file
    bk = dp.backup(str(db), str(tmp_path / 'b.db'))
    con.close()
    assert dp.counts(bk['path'])['trades'] == 2


def test_running_writer_blocks_preflight(tmp_path):
    db = tmp_path / 'held.db'
    _make_db(str(db))
    import subprocess, sys, time
    child = subprocess.Popen([
        sys.executable, '-c',
        'import sqlite3,time; c=sqlite3.connect(%r); '
        'c.execute("select count(*) from trades").fetchone(); time.sleep(20)'
        % str(db)])
    try:
        time.sleep(0.7)
        rep = dp.preflight(str(db), str(tmp_path / 'work'),
                           release_commit='b' * 40, runbook=RUNBOOK)
    finally:
        child.terminate()
        child.wait(timeout=10)
    assert rep['ok'] is False
    assert rep['checks']['writers']['count'] >= 1
    assert any(p['pid'] == child.pid
               for p in rep['checks']['writers']['processes'])


def test_migration_is_idempotent_and_readable(tmp_path):
    db = tmp_path / 'mig.db'
    _make_db(str(db))
    bk = dp.backup(str(db), str(tmp_path / 'b.db'))
    first = dp.migrate_and_read(bk['path'], str(tmp_path / 'm1'))
    assert first['migration_complete']
    assert first['columns_added'] == ['exchange_event_id', 'venue',
                                      'venue_account']
    second = dp.migrate_and_read(bk['path'], str(tmp_path / 'm2'))
    assert second['migration_complete']


def test_runbook_requires_quiesce_wal_and_c2_untouched():
    out = dp.runbook_checks(RUNBOOK)
    assert out['ok'], out['missing_steps']
    bad = os.path.join(os.path.dirname(RUNBOOK), 'tests', '_bad_runbook.md')
    with open(bad, 'w') as fh:
        fh.write('restart things later\n')
    try:
        assert dp.runbook_checks(bad)['ok'] is False
    finally:
        os.remove(bad)


def test_report_is_json_serialisable(tmp_path):
    db = tmp_path / 'j.db'
    _make_db(str(db))
    rep = dp.preflight(str(db), str(tmp_path / 'w'), release_commit='c' * 40,
                       runbook=RUNBOOK)
    json.dumps(rep)
    assert 'checks' in rep


def test_rollback_target_is_the_running_commit_not_the_release(tmp_path):
    repo = tmp_path / 'checkout'
    repo.mkdir()
    import subprocess
    subprocess.run(['git', 'init', '-q'], cwd=repo, check=True)
    subprocess.run(['git', 'config', 'user.email', 't@t'], cwd=repo, check=True)
    subprocess.run(['git', 'config', 'user.name', 't'], cwd=repo, check=True)
    (repo / 'a.txt').write_text('x')
    subprocess.run(['git', 'add', '.'], cwd=repo, check=True)
    subprocess.run(['git', 'commit', '-qm', 'run'], cwd=repo, check=True)
    sha = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=repo,
                         capture_output=True, text=True).stdout.strip()
    db = tmp_path / 's.db'
    _make_db(str(db))
    rep = dp.preflight(str(db), str(tmp_path / 'w'), release_commit='f' * 40,
                       runbook=RUNBOOK, running_checkout=str(repo))
    assert rep['running_commit'] == sha
    assert rep['rollback_target'] == sha
    assert open(rep['checks']['rollback_target']['path']).read().strip() == sha
    assert open(os.path.join(os.path.dirname(
        rep['checks']['rollback_target']['path']), 'release-commit.txt')
    ).read().strip() == 'f' * 40


def _meta(kind='swap', symbol='BTCUSDT'):
    return lambda exchange, pair: {'kind': kind, 'settle': 'USDT',
                                  'symbol': symbol, 'id': symbol}


def test_active_instrument_without_evidence_blocks_deployment(tmp_path):
    db = tmp_path / 'cov.db'
    _make_db(str(db))
    con = sqlite3.connect(str(db))
    con.execute("INSERT INTO trades (id, user_id, pair, status) VALUES (2, 1, 'BTC/USDT:USDT', 'OPEN')")
    con.execute("INSERT INTO trades (id, user_id, pair, status) VALUES (3, 1, 'NOPE/USDT:USDT', 'OPEN')")
    con.commit()
    con.close()
    lookup = lambda ex, pair: ({'kind': 'swap', 'symbol': 'BTCUSDT'}
                               if pair.startswith('BTC')
                               else {'kind': 'swap', 'symbol': 'NOPEUSDT'})
    cov = dp.funding_coverage(str(db), instrument_lookup=lookup)
    assert not cov['ok']
    assert [u['pair'] for u in cov['unresolved']] == ['NOPE/USDT:USDT']
    assert any(r['pair'] == 'BTC/USDT:USDT' for r in cov['resolved'])


def test_spot_active_instrument_needs_no_evidence(tmp_path):
    db = tmp_path / 'spot.db'
    _make_db(str(db))
    con = sqlite3.connect(str(db))
    con.execute("INSERT INTO trades (id, user_id, pair, status) VALUES (4, 1, 'PAXG/USDT', 'OPEN')")
    con.commit()
    con.close()
    lookup = lambda ex, pair: {'kind': 'spot', 'symbol': 'PAXGUSDT'}
    cov = dp.funding_coverage(str(db), instrument_lookup=lookup)
    assert cov['ok'] and 'PAXG/USDT' in cov['spot']


def test_metadata_not_symbol_spelling_decides_instrument(tmp_path):
    db = tmp_path / 'meta.db'
    _make_db(str(db))
    con = sqlite3.connect(str(db))
    con.execute("INSERT INTO trades (id,user_id,pair,status,exchange) "
                "VALUES (5,1,'ABC/USDT:USDT','OPEN','binance')")
    con.execute("INSERT INTO trades (id,user_id,pair,status,exchange) "
                "VALUES (6,1,'UNKNOWN/USDT:USDT','OPEN','binance')")
    con.commit(); con.close()
    lookup = lambda ex, pair: ({'kind': 'spot'} if pair.startswith('ABC')
                               else {'error': 'not listed'})
    cov = dp.funding_coverage(str(db), instrument_lookup=lookup)
    assert 'ABC/USDT:USDT' in cov['spot']
    reasons = {u['pair']: u['reason'] for u in cov['unresolved']}
    assert 'UNKNOWN/USDT:USDT' in reasons
    assert reasons['UNKNOWN/USDT:USDT'] == 'venue instrument metadata unavailable'
    assert cov['ok'] is False
