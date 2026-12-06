"""Isolated DB benchmark: do composite indexes matter for the multi-user path?

Builds a disposable MariaDB schema from `database/models.py`, fills it with a
realistic multi-account workload, then times the exact query shapes the engine
and dashboard issue, first with the indexes declared today and then after
adding three candidate composites. Read-only w.r.t. VIZHI's real databases.

    sudo mysql -e "DROP DATABASE IF EXISTS vizhi_bench; CREATE DATABASE vizhi_bench"
    VIZHI_BENCH_URL='mysql+pymysql://root@/vizhi_bench?unix_socket=/var/run/mysqld/mysqld.sock' \
      .venv/bin/python research/external_tech/bench_db.py --json /tmp/ve/db_bench.json
"""
import argparse
import json
import os
import random
import statistics
import sys
import time
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

from sqlalchemy import create_engine, text  # noqa: E402

from database.models import Base  # noqa: E402

USERS = 5_000
TRADES = 200_000
SIGNALS = 500_000
FUNDING = 100_000

CANDIDATES = {
    'ix_trades_user_strategy_paper_status':
        ('trades', 'user_id, strategy, is_paper, status'),
    'ix_trades_user_status_paper':
        ('trades', 'user_id, status, is_paper'),
    'ix_trades_status_paper_cover':
        ('trades', 'status, is_paper, user_id, pnl'),
    'ix_trades_user_entry':
        ('trades', 'user_id, entry_time'),
    'ix_signal_dedup':
        ('signal_events', 'user_id, symbol, strategy, source_candle_time'),
}

QUERIES = {
    'closed_paper_per_user': (
        'SELECT id, pnl FROM trades WHERE user_id=:u AND strategy=:s '
        'AND is_paper=1 AND status=:st', {'u': 42, 's': 'adaptive', 'st': 'CLOSED'}),
    'open_trades_per_user': (
        'SELECT id FROM trades WHERE user_id=:u AND status=:st',
        {'u': 42, 'st': 'OPEN'}),
    'admin_closed_aggregate': (
        'SELECT user_id, is_paper, COUNT(id), COALESCE(SUM(pnl),0) '
        'FROM trades WHERE status=:st GROUP BY user_id, is_paper',
        {'st': 'CLOSED'}),
    'daily_user_entry': (
        'SELECT id FROM trades WHERE user_id=:u AND entry_time>=:t AND status=:st',
        {'u': 42, 't': datetime(2026, 11, 30), 'st': 'OPEN'}),
    'funding_by_trade': (
        'SELECT amount FROM paper_funding WHERE trade_id=:t', {'t': 12345}),
    'signal_dedup': (
        'SELECT id FROM signal_events WHERE user_id=:u AND symbol=:sym '
        'AND strategy=:s AND source_candle_time=:ts',
        {'u': 42, 'sym': 'BTC/USDT:USDT', 's': 'adaptive',
         'ts': datetime(2026, 8, 1, 12, 0)}),
}


def seed(engine):
    Base.metadata.create_all(engine)
    rng = random.Random(17)
    now = datetime(2026, 12, 1, tzinfo=timezone.utc)
    with engine.begin() as c:
        c.execute(text('SET SESSION sql_mode=\'\''))
        c.execute(text('DELETE FROM paper_funding'))
        c.execute(text('DELETE FROM signal_events'))
        c.execute(text('DELETE FROM trades'))
        users = [{'id': i + 1, 'email': f'u{i}@x.test',
                  'password_hash': 'x', 'role': 'user', 'status': 'active',
                  'created_at': now} for i in range(USERS)]
        c.execute(Base.metadata.tables['users'].insert(), users)

        strategies = ['supply_demand', 'adaptive', 'supply_demand_v2', 'gold_oil']
        rows = []
        for i in range(TRADES):
            paper = 0 if rng.random() < 0.2 else 1
            status = 'CLOSED' if rng.random() < 0.7 else rng.choice(
                ['OPEN', 'PENDING', 'CANCELLED'])
            rows.append({
                'user_id': rng.randint(1, USERS),
                'symbol': rng.choice(['BTC/USDT:USDT', 'ETH/USDT:USDT',
                                      'SOL/USDT:USDT', 'XRP/USDT:USDT']),
                'direction': rng.choice(['LONG', 'SHORT']),
                'entry_price': 100.0, 'amount': 1.0, 'stop_loss': 99.0,
                'take_profit': 103.0, 'strategy': rng.choice(strategies),
                'is_paper': paper, 'pnl': rng.gauss(0, 3),
                'status': status,
                'entry_time': now - timedelta(hours=rng.randint(1, 8000)),
                'exit_time': now if status == 'CLOSED' else None,
            })
        c.execute(Base.metadata.tables['trades'].insert(), rows)

        sig = []
        for i in range(SIGNALS):
            sig.append({
                'timestamp': now - timedelta(hours=rng.randint(1, 8000)),
                'user_id': rng.randint(1, USERS),
                'symbol': rng.choice(['BTC/USDT:USDT', 'ETH/USDT:USDT',
                                      'SOL/USDT:USDT']),
                'side': rng.choice(['LONG', 'SHORT']),
                'strategy': rng.choice(strategies),
                'entry_price': 100.0, 'stop_loss': 99.0, 'take_profit': 103.0,
                'signal_status': rng.choice(['DETECTED', 'ACCEPTED', 'REJECTED']),
                'source_candle_time': datetime(2026, 8, 1, 12, 0),
            })
        c.execute(Base.metadata.tables['signal_events'].insert(), sig)

        fund = [{'user_id': rng.randint(1, USERS), 'trade_id': rng.randint(1, TRADES),
                 'strategy': rng.choice(strategies), 'pair': 'BTC/USDT:USDT',
                 'side': 'LONG', 'settlement_ms': 1700000000000,
                 'rate': 0.0001, 'notional': 100.0, 'amount': rng.gauss(0, 0.1),
                 'settlement_id': f'{i}:x'}
                for i in range(FUNDING)]
        c.execute(Base.metadata.tables['paper_funding'].insert(), fund)


def timed(engine, sql, params, reps=7):
    with engine.connect() as c:
        c.execute(text(sql), params).fetchall()
        ts = []
        for _ in range(reps):
            t = time.perf_counter()
            c.execute(text(sql), params).fetchall()
            ts.append((time.perf_counter() - t) * 1000)
    return round(statistics.median(ts), 2)


def explain(engine, sql, params):
    with engine.connect() as c:
        row = c.execute(text('EXPLAIN ' + sql), params).fetchall()
    out = []
    for r in row:
        m = r._mapping
        out.append({'table': m.get('table'), 'type': m.get('type'),
                    'key': m.get('key'), 'rows': m.get('rows'),
                    'extra': m.get('Extra')})
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--json', default='/tmp/ve/db_bench.json')
    args = ap.parse_args(argv)
    url = os.environ.get('VIZHI_BENCH_URL')
    if not url:
        print('VIZHI_BENCH_URL is required'); return 2
    engine = create_engine(url, pool_pre_ping=True)
    t = time.perf_counter()
    seed(engine)
    print(f'seeded in {time.perf_counter() - t:.1f}s: '
          f'{USERS} users, {TRADES} trades, {SIGNALS} signals, {FUNDING} funding')
    out = {'rows': {'users': USERS, 'trades': TRADES, 'signals': SIGNALS,
                    'funding': FUNDING}, 'before': {}, 'after': {}, 'explain': {}}
    for name, (sql, params) in QUERIES.items():
        out['before'][name] = timed(engine, sql, params)
        out['explain'][name] = {'before': explain(engine, sql, params)}
    with engine.begin() as c:
        for idx, (table, cols) in CANDIDATES.items():
            c.execute(text(f'ALTER TABLE {table} ADD INDEX {idx} ({cols}), '
                           f'ALGORITHM=INPLACE, LOCK=NONE'))
    for name, (sql, params) in QUERIES.items():
        out['after'][name] = timed(engine, sql, params)
        out['explain'][name]['after'] = explain(engine, sql, params)
    for name in QUERIES:
        b, a = out['before'][name], out['after'][name]
        print(f'{name:24} before {b:8.2f} ms  after {a:8.2f} ms  '
              f'x{b / a if a else 0:6.2f}  '
              f"key={out['explain'][name]['after'][0]['key']}")
    if args.json:
        json.dump(out, open(args.json, 'w'), indent=2, default=str)
        print('written', args.json)
    engine.dispose()
    return 0


if __name__ == '__main__':
    sys.exit(main())
