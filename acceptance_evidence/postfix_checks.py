"""Acceptance probes for the pinned implementation. Exchanges are local doubles."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

import pandas as pd
import pytest
from sqlalchemy import event

from core import supply_demand as sd
from core import strategy_lifecycle as lc
from database.models import Trade
from test_independent_audit_cases import PAIR, FlatVenue, db, replay_fixture, settle, trade
from test_live_entry_safety import FakeExchange, market, signal, strategy
from tests.test_live_safety import FakeExchange as ProtectionVenue
from test_replay_integrity import CFG, StubStrategy
from tools import adaptive_walkforward, paper_forward, strategy_matrix


def fill(identifier, side, price, amount, fee):
    return dict(id=identifier, side=side, price=price, amount=amount,
                fee=dict(cost=fee, currency='USDT'))


def test_F03_actual_fill_fees(db):
    trade(db)
    settle(db, FlatVenue([fill('entry', 'buy', 100, 2, .12),
                          fill('first', 'sell', 95, 1, .21),
                          fill('second', 'sell', 105, 1, .37)]))
    row, = db.strategy_trades(1, 'supply_demand', False)
    assert row['exit_price'] == 100
    assert row['pnl'] == pytest.approx(-.70)


def test_F03_duplicate_fill_cannot_change_vwap(db):
    trade(db)
    first = fill('first', 'sell', 95, 1, .1)
    settle(db, FlatVenue([first, first.copy(), fill('second', 'sell', 105, 1, .1)]))
    row, = db.strategy_trades(1, 'supply_demand', False)
    assert row['exit_price'] == pytest.approx(100)


def test_F04_empty_close_history_waits_for_confirmed_fills(db):
    tid = trade(db)
    settle(db, FlatVenue([]))
    assert [t.id for t in db.get_open_trades(user_id=1)] == [tid]


def test_F12_concurrent_workers_reserve_one_account_symbol(db, monkeypatch):
    import os
    url=os.environ.get('AUDIT_OWNERSHIP_DB_URL')
    if url:
        from sqlalchemy.engine import make_url
        from database.db_handler import DBHandler
        u=make_url(url)
        assert (u.host,u.port,u.database)==('127.0.0.1',43368,'vizhi_ownership_test')
        db=DBHandler(url)
    scheduled = Barrier(2)
    insert = db.create_pending

    def synchronized(data):
        scheduled.wait(timeout=5)
        return insert(data)

    monkeypatch.setattr(db, 'create_pending', synchronized)
    pair = 'AAA/USDT'

    def cycle(name):
        ex = FakeExchange()
        result = sd.run_live(strategy({pair: signal(1.0, .975)}), 1, db,
                             market([pair]), ex, 100, strategy_name=name,
                             min_notional=5, max_open=3)
        return result['placed']

    with ThreadPoolExecutor(2) as pool:
        placements = list(pool.map(cycle, ['supply_demand', 'supply_demand_v2']))
    rows = db.get_pending_trades(user_id=1)
    assert (sum(map(len, placements)), len(rows)) == (1, 1)


def test_F13_late_funding_revises_previously_closed_book(db):
    trade(db)
    ex = FlatVenue([fill('exit', 'sell', 100, 2, .10)])
    calls = []

    def history():
        calls.append(None)
        if len(calls) == 1:
            raise TimeoutError('offline settlement delay')
        return [{'id':'one', 'symbol':PAIR, 'currency':'USDT', 'amount':-3.0}]

    ex.exchange.fetch_funding_history = history
    for _ in range(3):
        settle(db, ex)
    assert db.get_daily_loss(1) == pytest.approx(-3.2), len(calls)


def test_F13_derivative_symbol_is_normalized_for_funding(db):
    trade(db)
    ex = FlatVenue([fill('exit', 'sell', 100, 2, .10)])
    ex.exchange.fetch_funding_history = lambda: [
        {'id':'one', 'symbol':PAIR + ':USDT', 'currency':'USDT', 'amount':-3.0}]
    settle(db, ex)
    assert db.get_daily_loss(1) == pytest.approx(-3.2)


def test_N01_paper_funding_isolated_by_trade_owner(db, monkeypatch):
    second = db.create_user('other@example.test', __import__('secrets').token_urlsafe(24))
    tid = trade(db, paper=True)
    now = datetime.now(timezone.utc)
    with db.engine.begin() as c:
        c.execute(Trade.__table__.update().where(Trade.id == tid).values(
            user_id=second['user_id'], status='CLOSED', entry_time=now-timedelta(hours=2),
            exit_time=now-timedelta(minutes=30), pnl=0))
    ms = int((now-timedelta(hours=1)).timestamp()*1000)
    monkeypatch.setattr(paper_forward, 'fetch_settlements', lambda *a: ([(ms,.01)], None))
    paper_forward.apply_paper_funding(db, None, {}, ['supply_demand'], user_id=1)
    assert db.paper_funding_total(1, 'supply_demand') == 0


def test_N02_paper_funding_uses_only_candles_closed_at_settlement():
    ts = pd.Timestamp('2026-01-01T04:00Z')
    candles = pd.DataFrame({'timestamp':[ts-pd.Timedelta(hours=1),ts], 'close':[100,999]})
    assert paper_forward.mark_at({PAIR:{'df':candles}}, PAIR, ts.value//10**6) == 100


def pending(db, stop):
    row = db.create_pending(dict(user_id=1, pair=PAIR, side='LONG', amount=2,
                                 entry_price=100, stop_loss=stop, take_profit=120,
                                 strategy='supply_demand'))
    db.set_entry_order_id(row['id'], 'fixture-fill')
    return row['id']


def test_F15_failed_emergency_reduction_is_never_reported_closed(db, monkeypatch):
    pending(db, None)
    ex = ProtectionVenue(positions=[dict(symbol=PAIR, contracts=2)],
                      entry_status=('closed',2,100),close_ok=False)
    monkeypatch.setattr(db, 'promote_pending', lambda *a, **k: None)
    result = settle(db, ex)
    assert any(call[0]=='close_position' for call in ex.calls)
    assert not any('emergency-closed' in error for error in result['errors']), result


def test_F15_recovery_reuses_existing_protection_identity(db, monkeypatch):
    pending(db, 95)
    ex = ProtectionVenue(positions=[dict(symbol=PAIR, contracts=2)],
                      entry_status=('closed',2,100))
    promote = db.promote_pending
    monkeypatch.setattr(db, 'promote_pending', lambda *a, **k: None)
    settle(db, ex)
    assert sum(call[0]=='sl' for call in ex.calls) == 1
    monkeypatch.setattr(db, 'promote_pending', promote)
    settle(db, ex)
    assert sum(call[0]=='sl' for call in ex.calls) == 1, ex.calls


def test_R01_next_open_is_the_entry_execution_price():
    df, htf = replay_fixture()
    df.loc[251, ['open', 'low', 'high', 'close']] = [101, 100, 103, 101]
    rows = strategy_matrix.replay_pair(StubStrategy(), 'supply_demand', df, htf,
                                       None, CFG, fee=0)
    assert rows[0]['entry'] == 101


def test_R03_walkforward_does_not_fabricate_fresh_btc_rows(monkeypatch):
    raw, htf = replay_fixture()
    leader = raw.iloc[:251].copy()
    observed = []
    monkeypatch.setattr(adaptive_walkforward, 'replay_pair',
                        lambda _m,_n,_w,_h,lead,*args,**kwargs: observed.append(lead) or [])
    adaptive_walkforward._fold_trades(object(), CFG, PAIR, raw, htf, leader, [],
                                      0, 250, 280, warm=240)
    passed_leader, = observed
    assert passed_leader.ts.max() <= leader.ts.max(), (passed_leader.ts.max(),leader.ts.max())


def test_V04_shared_execution_code_manifest_includes_v2_runtime():
    assert 'core/supply_demand.py' in lc.SOURCE_FILES['supply_demand_v2']


def test_F11_unknown_stop_persistence_cannot_report_durable_success(db):
    tid = trade(db)
    ex = ProtectionVenue(positions=[dict(symbol=PAIR, contracts=2)])

    @event.listens_for(db.engine, 'before_cursor_execute')
    def reject_persistence(conn, cursor, stmt, params, context, many):
        if stmt.startswith('UPDATE trades SET') and 'stop_order_id' in stmt:
            raise OSError('simulated write fault')
        if 'SELECT stop_order_id FROM trades WHERE id =' in stmt:
            raise OSError('simulated read-back fault')

    try:
        result = settle(db, ex)
    finally:
        event.remove(db.engine, 'before_cursor_execute', reject_persistence)
    row, = db.get_open_trades(user_id=1)
    assert row.id == tid and row.stop_order_id is None
    assert result['bracketed'] == []


def test_V02_restore_must_verify_other_tables(tmp_path):
    import gzip
    from tools import restore_db
    dump = tmp_path / 'sample.gz'
    with gzip.open(dump, 'wb') as stream:
        stream.write(b'CREATE TABLE `trades` (id INT);\n-- Dump completed\n')
    statements = []

    def run(args, **kwargs):
        statements.extend(args)
        return SimpleNamespace(returncode=0, stdout='1\n')

    result = restore_db.restore(dump, 'mysql://fixture@127.0.0.1/vizhi_restore_test',
                                yes=True, run=run)
    assert 'verified_tables' in result and len(result['verified_tables']) > 1, statements


def test_F05_later_entry_fills_update_cumulative_basis(db):
    tid = trade(db, amount=1)
    db.set_entry_order_id(tid, 'fixture-entry')
    ex = ProtectionVenue(positions=[dict(symbol=PAIR, contracts=2)],
                         entry_status=('closed',2,105))
    settle(db, ex)
    row, = db.get_open_trades(user_id=1)
    assert row.amount == 2
    assert row.entry_price == 105


def test_F06_live_call_site_passes_marked_equity():
    import ast
    root = Path(__file__).resolve().parents[1]
    tree = ast.parse((root/'main.py').read_text())
    checked = [n for n in ast.walk(tree) if isinstance(n,ast.Call) and
               isinstance(n.func,ast.Attribute) and n.func.attr=='peak_drawdown_limit_reached'
               and not any(k.arg=='paper' for k in n.keywords)]
    assert len(checked)==3
    assert all(any(k.arg=='current_equity' for k in call.keywords) for call in checked), [
        n.lineno for n in checked]


def test_F16_retry_after_entitlement_write_does_not_grant_twice(db, monkeypatch):
    from dashboard import accounts
    from database.models import Subscription
    session=db.get_session()
    now=datetime.now(timezone.utc)
    bill=Subscription(user_id=1, plan='monthly', status='pending',
                      started_at=now, expires_at=now, notes='payment method=binance ref=fixture1')
    session.add(bill)
    session.commit()
    pid=bill.id
    db.Session.remove()
    mark_paid=accounts.mark_paid
    monkeypatch.setattr(accounts, 'mark_paid', lambda *a:False)
    assert not accounts.decide_payment(db,pid,'confirm',1)['ok']
    monkeypatch.setattr(accounts, 'mark_paid', mark_paid)
    assert accounts.decide_payment(db,pid,'confirm',1)['ok']
    session=db.get_session()
    grants=session.query(Subscription).filter_by(notes=f'Payment #{pid} confirmed').count()
    db.Session.remove()
    assert grants==1


def test_R02_known_open_target_precedes_later_stop():
    df, htf = replay_fixture()
    df.loc[251, ['open','low','high','close']] = [110,98,111,104]
    rows = strategy_matrix.replay_pair(StubStrategy(),'supply_demand',df,htf,None,CFG,fee=0)
    assert rows[0]['reason']=='Take Profit'


def test_R07_known_four_hour_cadence_cannot_pass_with_a_skipped_interval():
    from tools.momentum_lab import audit_funding
    hour=3600000
    rates=[(i*hour,.001) for i in (0,4,8,16,20,24,28)]
    outcome=audit_funding(PAIR,rates,0,28*hour)
    assert not outcome['complete'], outcome


def test_R10_old_rows_from_successful_refresh_do_not_pass_as_current():
    from core.gold_oil import GoldOil
    model=GoldOil({})
    old=pd.Timestamp.now(tz='UTC')-pd.Timedelta(days=1)
    exchange=SimpleNamespace(exchange_id='offline',fetch_ohlcv=lambda *a,**k:[
        [old.value//10**6,100,105,98,101,1]])
    assert model.candles(exchange,PAIR) is None


def test_F01_two_sqlite_closers_can_only_post_once(db):
    tid=trade(db)
    gate=Barrier(2)

    @event.listens_for(db.engine,'after_cursor_execute')
    def align(conn, cursor, stmt, params, ctx, many):
        if stmt.lstrip().upper().startswith('SELECT') and 'FROM trades' in stmt:
            gate.wait(timeout=5)

    try:
        with ThreadPoolExecutor(2) as pool:
            rows=list(pool.map(lambda _:db.close_trade(tid,95,-10),range(2)))
    finally:
        event.remove(db.engine,'after_cursor_execute',align)
    assert all(rows)
    assert db.get_daily_loss()==-10


def test_F09_failed_post_close_order_cleanup_is_retried(db):
    tid=trade(db)
    db.update_stop_loss(tid,95,'local-sibling')
    ex=FlatVenue([fill('one','sell',100,2,.1)])
    attempts=[]

    def cancel(oid,pair):
        attempts.append(oid)
        return len(attempts)>1

    ex.cancel_order=cancel
    settle(db,ex)
    settle(db,ex)
    assert attempts==['local-sibling','local-sibling']


def test_F19_partial_exit_does_not_shrink_original_risk(db):
    tid=trade(db,amount=2)
    db.update_open_amount(tid,1)
    db.close_trade(tid,105,10)
    row,=db.strategy_trades(1,'supply_demand',False)
    assert row['r_multiple']==1
