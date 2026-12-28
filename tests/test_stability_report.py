"""V11: daily paper report and stability monitor operate on read-only copies."""
import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import daily_paper_report as dpr  # noqa: E402
from tools import stability_monitor as sm  # noqa: E402


def _db(path):
    from database.db_handler import DBHandler
    db = DBHandler(f'sqlite:///{path}')
    u1 = db.create_user('rep1@test.local', 'password-a1', 'R1')['user_id']
    u2 = db.create_user('rep2@test.local', 'password-a1', 'R2')['user_id']
    db.update_user_settings(u1, paper_mode=True, strategy_mode='adaptive',
                            bot_enabled=True)
    db.update_user_settings(u2, paper_mode=True, strategy_mode='gold_oil',
                            bot_enabled=True)
    row = db.log_trade({'user_id': u1, 'pair': 'BTC/USDT:USDT',
                        'side': 'SHORT', 'amount': 0.002,
                        'entry_price': 50000.0, 'stop_loss': 52000.0,
                        'take_profit': 46000.0, 'status': 'CLOSED',
                        'is_paper': True, 'strategy': 'adaptive',
                        'exchange': 'binance'})
    from database.models import Trade
    s = db.get_session()
    try:
        t = s.query(Trade).filter_by(id=row['id']).one()
        t.pnl = -1.5
        from datetime import datetime, timezone
        t.exit_time = datetime.now(timezone.utc)
        t.status = 'CLOSED'
        s.commit()
    finally:
        db.Session.remove()
    db.Session.remove()
    return u1, u2


def test_daily_report_covers_every_paper_book(tmp_path):
    db = tmp_path / 'r.db'
    _db(str(db))
    c2 = tmp_path / 'c2.json'
    c2.write_text(json.dumps({'equity': 999.3, 'positions': [{}, {}],
                              'cash': 1000.0, 'start_equity': 1000.0}))
    rep = dpr.report(str(db), str(c2))
    strategies = {b['strategy'] for b in rep['books']}
    assert {'adaptive', 'gold_oil', 'c2_trend_pullback'} <= strategies
    assert any(b.get('pnl_today') for b in rep['books'])
    md = dpr.markdown(rep)
    assert 'Paper only' in md and 'gold_oil' in md


def _db_fingerprint(path):
    """Content identity of a database: schema + every row count + the bytes
    of every row, ordered. A WAL checkpoint rewrites pages but changes none of
    this."""
    import hashlib
    con = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
    try:
        tables = sorted(r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"))
        h = hashlib.sha256()
        counts = {}
        for table in tables:
            rows = con.execute(f'SELECT * FROM "{table}"').fetchall()
            counts[table] = len(rows)
            for row in sorted(rows, key=repr):
                h.update(repr(row).encode())
        return {'tables': tables, 'counts': counts, 'hash': h.hexdigest()}
    finally:
        con.close()


def test_monitor_default_paths_point_at_canonical_staging_runtime():
    """Storage consolidation moved staging.env/bot.log under runtime/.

    The monitor's dashboard login and log-window check silently failed closed
    when staging_verify kept reading the removed /home/ubuntu/edge-staging
    paths. Pin the defaults to the canonical location and keep overrides
    available for tests/tools.
    """
    from tools import staging_verify as sv
    root = os.path.dirname(os.path.dirname(os.path.abspath(sv.__file__)))
    assert sv.BOT_LOG == os.path.join(
        root, 'runtime', 'edge-staging', 'logs', 'bot.log')
    assert sv.DEFAULT_ENV_FILE == os.path.join(
        root, 'runtime', 'edge-staging', 'staging.env')
    assert sm.LOG == sv.BOT_LOG


def test_env_file_accepts_explicit_path(tmp_path):
    from tools import staging_verify as sv
    p = tmp_path / 'staging.env'
    p.write_text('ADMIN_EMAIL=ops@example.test\nDASHBOARD_PASSWORD=pw\n')
    got = sv.env_file(str(p))
    assert got['ADMIN_EMAIL'] == 'ops@example.test'
    assert got['DASHBOARD_PASSWORD'] == 'pw'


def test_monitor_sample_never_writes_to_the_database(tmp_path, monkeypatch):
    """The monitor is a read-only observer.

    V14 replaced a byte-size comparison with a content fingerprint. The size
    check was not a reliable witness: SQLite checkpoints the WAL when the last
    connection closes, and the fixture leaves 700 kB of data in the WAL, so
    the file grows by 250 kB on ANY later close — including in V13 where the
    same test passed only because of connection ordering (measured: baseline
    growth 4096 -> 249856 on the first run). A fingerprint cannot move without
    a real write, and it is strictly stronger than the size test: it pins the
    schema, every row count and every row's bytes.
    """
    db = tmp_path / 'm.db'
    _db(str(db))
    before = _db_fingerprint(db)
    monkeypatch.setattr(sm, 'LOG', str(tmp_path / 'none.log'))
    s = sm.sample(str(db), None, None)
    assert 'resources' in s and 'disk' in s
    assert _db_fingerprint(db) == before
    json.dumps(s)
