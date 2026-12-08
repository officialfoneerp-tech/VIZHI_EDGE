"""V11: daily paper report and stability monitor operate on read-only copies."""
import json
import os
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


def test_monitor_sample_never_writes_to_the_database(tmp_path, monkeypatch):
    db = tmp_path / 'm.db'
    _db(str(db))
    before = os.path.getsize(db)
    monkeypatch.setattr(sm, 'LOG', str(tmp_path / 'none.log'))
    s = sm.sample(str(db), None, None)
    assert 'resources' in s and 'disk' in s
    assert os.path.getsize(db) == before
    json.dumps(s)
