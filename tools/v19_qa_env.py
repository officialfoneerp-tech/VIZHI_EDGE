#!/usr/bin/env python3
"""Isolated synthetic staging QA environment for the VIZHI EDGE dashboard.

Creates a throwaway SQLite DB + config + synthetic users/trades/signals in a
private temp root (never the live staging DB, never exchange keys). Serves the
real Flask app on an isolated localhost port with a deterministic fake public
quote source so charts and mark-to-market work offline.

    /home/ubuntu/edge/.venv/bin/python tools/v19_qa_env.py \
      --root /tmp/vizhi-v19-qa --port 8619
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRICES = {'BTC/USDT': 64000.0, 'ETH/USDT': 3200.0, 'SOL/USDT': 160.0,
          'XAU/USDT': 3750.0, 'ADA/USDT': 0.12}
PATTERN = {'1m': 60, '5m': 300, '15m': 900, '30m': 1800, '1h': 3600, '4h': 14400}

CONFIG = """\
dry_run: true
use_testnet: false
exchange: binance
market_type: futures
timeframe: 1h
htf_timeframe: 4h
server_ip: 203.0.113.10
trading_pairs: [BTC/USDT, ETH/USDT, SOL/USDT]
strategy:
  strategy_mode: supply_demand
  ema_short_period: 9
  ema_long_period: 21
  rsi_period: 14
  volume_ma_period: 20
  atr_period: 14
  adx_period: 14
  macd_fast: 12
  macd_slow: 26
  macd_signal: 9
supply_demand:
  paper_start_equity: 1000
  risk_percent: 2.0
  swing_len: 15
  min_zone_distance: 44
  zone_height_atr: 1.0
  stop_buffer_atr: 1.0
  tp_atr_mult: 2.5
  trend_filter: true
  trend_ema: 50
  entry_fill_or_cancel: true
  cooldown_bars_after_exit: 3
  max_fills_per_zone: 1
  max_open_trades: 3
  long_only: false
  entry_at: mid
supply_demand_v2:
  paper_start_equity: 1000
adaptive:
  risk_percent: 1.0
  paper_start_equity: 1000
  market_filter:
    enabled: true
    leader: BTC/USDT
    min_leader_adx: 35
gold_oil:
  enabled: true
  pairs: [XAU/USDT, CL/USDT]
  timeframe: 4h
  sl_pct: 3.0
  tp_pct: 6.0
  paper_only: true
risk:
  risk_per_trade_percent: 2.0
  max_open_trades: 3
  daily_loss_limit_percent: 10.0
  max_margin_usage_percent: 20
  max_margin_per_trade_pct: 10
  stop_loss_atr_multiplier: 1.5
  take_profit_atr_multiplier: 3.0
  min_trade_value: 5
  use_trailing_stop: false
  leverage:
    default: 10
system:
  dashboard_password: adminpass123
payment:
  amount_usd: 20
  binance_pay_id: QA-PAY-ID-7788
  binance_name: QA Synthetic Store
  usdt_bnb_address: 0xQATestBnbAddressOnly1234567890
  usdt_plasma_address: 0xQATestPlasmaAddressOnly1234567890
hosting:
  provider: Tencent Cloud
  location: Singapore
"""


class FakeExchange:
    exchange_id = 'binance'

    def fetch_ticker(self, symbol):
        return {'last': float(PRICES.get(symbol, 100.0))}

    def fetch_ohlcv(self, symbol, timeframe='15m', limit=300):
        step = PATTERN.get(timeframe, 900) * 1000
        now = int(time.time() * 1000)
        start = (now // step) * step - step * (limit - 1)
        base = float(PRICES.get(symbol, 100.0))
        rows = []
        px = base * 0.92
        for i in range(limit):
            wave = ((i % 24) - 12) * base * 0.001
            o = px
            c = base * 0.92 + base * 0.10 * i / max(1, limit - 1) + wave
            h = max(o, c) + base * 0.003
            l = min(o, c) - base * 0.003
            rows.append([start + i * step, o, h, l, c, 1000 + i])
            px = c
        return rows


def seed(root: Path, port: int):
    root.mkdir(parents=True, exist_ok=True)
    (root / 'config.yaml').write_text(CONFIG)
    os.environ['SESSION_KEY_PATH'] = str(root / 'session.key')
    os.environ['ADMIN_EMAIL'] = 'qa-admin@vizhi.test'
    os.environ['SIGNUPS_CLOSED'] = '0'
    os.environ['DATABASE_URL'] = f'sqlite:///{(root / "qa.db").as_posix()}'
    os.chdir(root)
    sys.path.insert(0, str(ROOT))
    from database.db_handler import DBHandler
    from dashboard import app as appmod
    from dashboard import accounts as acct
    from database.models import Trade
    import uuid

    db = DBHandler(f'sqlite:///{(root / "qa.db").as_posix()}')
    appmod.wire(db=db, password='QaAdmin-2026!', exchange=FakeExchange())
    appmod.cached_price = lambda symbol, uid=None: float(
        PRICES.get(str(symbol).split(':')[0], 100.0))
    appmod.app.config.update(TESTING=False, WTF_CSRF_ENABLED=True)
    now = datetime.now(timezone.utc)
    users = {}

    def mk(email, pw, name, role='user', paper=True, strategy='supply_demand',
           verified=True, enabled=False, exchange='binance'):
        res = db.create_user(email, pw, name, role=role, trial_days=30)
        assert res['ok'], res
        uid = res['user_id']
        if verified:
            acct.complete_verification(db, uid)
        db.grant_subscription(uid, 'yearly' if role == 'admin' else 'monthly',
                              3650 if role == 'admin' else 30, 0.0, 'QA seed')
        db.update_user_settings(uid, paper_mode=paper, strategy_mode=strategy,
                                bot_enabled=enabled, max_open_trades=3,
                                risk_per_trade_percent=2.0,
                                daily_loss_limit_percent=10.0)
        db.set_meta(f'legal_accepted:{uid}', appmod.LEGAL_VERSION)
        users[email] = {'uid': uid, 'password': pw}
        return uid

    # wire() bootstraps ADMIN_EMAIL with dashboard_password as owner/admin.
    admin_row = db.verify_login('qa-admin@vizhi.test', 'QaAdmin-2026!')
    assert admin_row, 'QA admin bootstrap failed'
    admin = admin_row['id']
    acct.complete_verification(db, admin)
    db.update_user_settings(admin, paper_mode=False, strategy_mode='adaptive',
                            bot_enabled=True, max_open_trades=3,
                            risk_per_trade_percent=2.0,
                            daily_loss_limit_percent=10.0)
    db.set_meta(f'legal_accepted:{admin}', appmod.LEGAL_VERSION)
    users['qa-admin@vizhi.test'] = {'uid': admin, 'password': 'QaAdmin-2026!'}
    alice = mk('qa-alice@vizhi.test', 'QaAlice-2026!', 'QA Alice',
               paper=True, strategy='supply_demand', enabled=True)
    bob = mk('qa-bob@vizhi.test', 'QaBob-2026!', 'QA Bob',
             paper=True, strategy='adaptive', enabled=False)
    dave = mk('qa-dave@vizhi.test', 'QaDave-2026!', 'QA Dave',
              paper=False, strategy='adaptive', enabled=False)
    carol = mk('qa-carol@vizhi.test', 'QaCarol-2026!', 'QA Carol',
               paper=True, strategy='supply_demand', verified=False, enabled=False)

    def pending(uid, pair, side, entry, stop, target, amount, strategy,
                is_paper=True, strategy_exchange='binance'):
        row = db.create_pending({
            'user_id': uid, 'pair': pair, 'side': side, 'amount': amount,
            'entry_price': entry, 'stop_loss': stop, 'take_profit': target,
            'entry_atr': entry * 0.01, 'strategy': strategy,
            'is_paper': is_paper, 'zone_key': 'qa-' + uuid.uuid4().hex[:8],
            'entry_reason': 'QA synthetic open position', 'market_regime': 'UP',
            'exchange': strategy_exchange,
        })
        return row

    def open_position(uid, pair, side, entry, stop, target, amount, strategy,
                      is_paper=True):
        row = pending(uid, pair, side, entry, stop, target, amount, strategy,
                      is_paper=is_paper)
        assert row and row.get('id'), row
        res = db.promote_pending(row['id'], entry, amount)
        assert res, res
        return row['id']

    def closed(uid, pair, side, entry, exit_px, pnl, strategy, is_paper,
               exit_dt, reason='Take Profit', amount=1.0):
        row = db.log_trade({
            'user_id': uid, 'pair': pair, 'side': side, 'amount': amount,
            'entry_price': entry, 'stop_loss': entry * 0.95,
            'take_profit': entry * 1.05, 'strategy': strategy,
            'is_paper': is_paper, 'entry_atr': entry * 0.01,
            'zone_key': 'qa-closed-' + uuid.uuid4().hex[:8],
            'entry_reason': 'QA synthetic closed trade', 'market_regime': 'UP',
            'exchange': 'binance',
        })
        tid = row['id']
        db.close_trade(tid, exit_px, pnl, reason, fees=0.10)
        s = db.get_session()
        try:
            t = s.query(Trade).filter_by(id=tid).first()
            t.entry_time = exit_dt - timedelta(hours=4)
            t.exit_time = exit_dt
            t.pnl = pnl
            t.exit_price = exit_px
            t.fees = 0.10
            s.commit()
        finally:
            db.Session.remove()
        return tid

    # Alice paper supply_demand: deterministic open unrealised +$5, realised +$15.5
    open_position(alice, 'BTC/USDT', 'LONG', 62000.0, 60000.0, 68000.0, 0.002,
                  'supply_demand')
    open_position(alice, 'SOL/USDT', 'LONG', 150.0, 140.0, 180.0, 0.1,
                  'supply_demand')
    pending(alice, 'ETH/USDT', 'LONG', 3000.0, 2800.0, 3450.0, 0.1,
            'supply_demand', is_paper=True)
    today = now.replace(hour=3, minute=0, second=0, microsecond=0)
    closed(alice, 'BTC/USDT', 'LONG', 100.0, 101.25, 12.5, 'supply_demand',
           True, today, 'Take Profit')
    closed(alice, 'ETH/USDT', 'SHORT', 100.0, 100.5, -5.0, 'supply_demand',
           True, today - timedelta(hours=1), 'Stop Loss')
    closed(alice, 'SOL/USDT', 'LONG', 100.0, 101.0, 8.0, 'supply_demand',
           True, today - timedelta(days=2), 'Time')
    pending(dave, 'BTC/USDT', 'LONG', 61000.0, 59000.0, 67000.0, 0.001,
            'adaptive', is_paper=False)
    # Bob paper adaptive: one open +$10 unrealised, two closed realised +4
    open_position(bob, 'ETH/USDT', 'SHORT', 3300.0, 3420.0, 3000.0, 0.1,
                  'adaptive')
    closed(bob, 'BTC/USDT', 'LONG', 60000.0, 61000.0, 6.0, 'adaptive',
           True, today - timedelta(hours=2), 'Take Profit', amount=0.001)
    closed(bob, 'SOL/USDT', 'LONG', 150.0, 148.0, -2.0, 'adaptive',
           True, today - timedelta(days=1), 'Stop Loss', amount=1.0)
    # Dave real adaptive: 3 daily buckets, total +15, win rate 75%
    closed(dave, 'BTC/USDT', 'LONG', 60000.0, 60500.0, 10.0, 'adaptive',
           False, today, 'Take Profit', amount=0.002)
    closed(dave, 'ETH/USDT', 'SHORT', 3300.0, 3340.0, -4.0, 'adaptive',
           False, today - timedelta(hours=2), 'Stop Loss', amount=0.1)
    closed(dave, 'SOL/USDT', 'LONG', 150.0, 153.0, 6.0, 'adaptive',
           False, today - timedelta(days=1), 'Take Profit', amount=1.0)
    closed(dave, 'ADA/USDT', 'LONG', 0.10, 0.105, 3.0, 'adaptive',
           False, today - timedelta(days=2), 'Time', amount=600.0)

    # Signals, accepted + rejected
    def sig(uid, symbol, side, strategy, status, rejection=None, trade_id=None):
        db.log_signal_event({
            'user_id': uid, 'symbol': symbol, 'side': side, 'strategy': strategy,
            'timeframe': '4h', 'entry_price': PRICES.get(symbol, 100.0),
            'stop_loss': PRICES.get(symbol, 100.0) * 0.97,
            'take_profit': PRICES.get(symbol, 100.0) * 1.09,
            'rvol': 1.8, 'market_regime': 'UP', 'signal_status': status,
            'rejection_reason': rejection, 'trade_id': trade_id,
            'entry_reason': 'QA synthetic signal',
            'source_candle_time': now.isoformat(),
        })

    sig(alice, 'BTC/USDT', 'LONG', 'supply_demand', 'ACCEPTED')
    sig(alice, 'ETH/USDT', 'SHORT', 'supply_demand', 'REJECTED',
        'SAME_SIDE_CAP (2)')
    sig(bob, 'ETH/USDT', 'SHORT', 'adaptive', 'ACCEPTED')
    sig(bob, 'SOL/USDT', 'LONG', 'adaptive', 'REJECTED', 'MAX_OPEN_TRADES (3)')

    # Pair snapshot / engine meta
    memeta = {'t': now.isoformat(), 'mode': 'auto', 'eligible': 120,
              'scanned': 340}
    items = {'pairs_meta': json.dumps(memeta), 'last_heartbeat': now.isoformat(),
             'last_cycle': now.isoformat(), 'last_market_update': now.isoformat(),
             'pair_count': '3', 'dry_run': 'True'}
    for i, pair in enumerate(['BTC/USDT', 'ETH/USDT', 'SOL/USDT', 'XAU/USDT',
                              'ADA/USDT'], 1):
        px = PRICES[pair]
        items[f'pairs_top_{i:02d}'] = json.dumps([pair, px, round(1.25 * i, 2),
                                                  round(1e9 / i, 2)])
    for i in range(6, 11):
        items[f'pairs_top_{i:02d}'] = ''
    try:
        db.set_meta_many(items)
    except Exception:
        for k, v in items.items():
            db.set_meta(k, v)

    risk_users = [admin, alice, bob, dave]
    strategies_by_uid = {admin: 'adaptive', alice: 'supply_demand',
                         bob: 'adaptive', dave: 'adaptive'}
    paper_by_uid = {admin: False, alice: True, bob: True, dave: False}
    def publish_fresh(stamp):
        meta = {'last_heartbeat': stamp, 'last_cycle': stamp,
                'last_market_update': stamp,
                'pairs_meta': json.dumps({'t': stamp, 'mode': 'auto',
                                          'eligible': 120, 'scanned': 340})}
        for uid in risk_users:
            meta[f'entry_risk:{uid}'] = json.dumps({
                'daily_loss_limit_percent': 10.0, 'max_drawdown_percent': 15.0,
                'max_open_trades': 3, 'risk_per_trade_percent': 2.0,
                'daily_loss_limit_reached': False,
                'losing_streak_reached': False,
                'peak_drawdown_limit_reached': False,
                'kill_switch': False, 'published_at': stamp})
            meta[f'last_scan:{uid}'] = json.dumps({
                'at': stamp, 'strategy': strategies_by_uid[uid],
                'paper': paper_by_uid[uid], 'pairs': 3,
                'sample': ['BTC/USDT', 'ETH/USDT', 'SOL/USDT']})
            meta[f'user_heartbeat:{uid}'] = stamp
            if strategies_by_uid[uid] == 'adaptive':
                meta[f'adaptive_market:{uid}'] = json.dumps({
                    'leader': 'BTC/USDT', 'adx': 45.0, 'min_adx': 35.0,
                    'updated_at': stamp})
        try:
            db.set_meta_many(meta)
        except Exception:
            for k, v in meta.items():
                db.set_meta(k, v)
    publish_fresh(datetime.now(timezone.utc).isoformat())

    ready = {
        '_strategies_by_uid': {str(k): v for k, v in strategies_by_uid.items()},
        '_paper_by_uid': {str(k): v for k, v in paper_by_uid.items()},
        'base_url': f'http://127.0.0.1:{port}',
        'root': str(root), 'port': port,
        'accounts': {
            'admin': {'email': 'qa-admin@vizhi.test', 'password': 'QaAdmin-2026!'},
            'alice': {'email': 'qa-alice@vizhi.test', 'password': 'QaAlice-2026!'},
            'bob': {'email': 'qa-bob@vizhi.test', 'password': 'QaBob-2026!'},
            'dave': {'email': 'qa-dave@vizhi.test', 'password': 'QaDave-2026!'},
            'carol_unverified': {'email': 'qa-carol@vizhi.test',
                                 'password': 'QaCarol-2026!'},
        },
        'expected': {
            'alice_paper': {
                'start_equity': 1000.0, 'realised': 15.5,
                'open_unrealised': 5.0, 'equity_realised': 1015.5,
                'equity_mtm': 1020.5, 'closed': 3, 'wins': 2,
                'win_rate': 66.7, 'open_positions': 2,
                'today_pnl': 7.5,
            },
            'dave_real': {
                'closed_total': 4, 'total_pnl': 15.0, 'wins': 3,
                'win_rate': 75.0,
                'daily': {'today': 6.0, 'yesterday': 6.0, 'two_days_ago': 3.0},
            },
        },
        'prices': PRICES,
    }
    (root / 'ready.json').write_text(json.dumps(ready, indent=2))
    return db, appmod, ready


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', default='/tmp/vizhi-v19-qa')
    ap.add_argument('--port', type=int, default=8619)
    ap.add_argument('--reset', action='store_true')
    args = ap.parse_args()
    root = Path(args.root)
    if args.reset and root.exists() and str(root).startswith('/tmp/'):
        shutil.rmtree(root)
    db, appmod, ready = seed(root, args.port)
    from werkzeug.serving import make_server
    srv = make_server('127.0.0.1', args.port, appmod.app, threaded=True)
    def _heartbeat_loop():
        while True:
            time.sleep(20)
            try:
                seed_publish = ready.get('_publish')
            except Exception:
                pass
    # publish_fresh closure is internal to seed(); repeat the same metadata
    # update in the server so long QA runs never see a stale synthetic engine.
    risk_emails = ['qa-admin@vizhi.test', 'qa-alice@vizhi.test',
                   'qa-bob@vizhi.test', 'qa-dave@vizhi.test']
    uids = []
    for e in risk_emails:
        sess = db.get_session()
        try:
            from database.models import User
            u = sess.query(User).filter_by(email=e).first()
            if u:
                uids.append(u.id)
        finally:
            db.Session.remove()
    def _refresh():
        while True:
            time.sleep(20)
            stamp = datetime.now(timezone.utc).isoformat()
            meta = {'last_heartbeat': stamp, 'last_cycle': stamp,
                    'last_market_update': stamp,
                    'pairs_meta': json.dumps({'t': stamp, 'mode': 'auto',
                                              'eligible': 120, 'scanned': 340})}
            for uid in uids:
                meta[f'entry_risk:{uid}'] = json.dumps({
                    'daily_loss_limit_percent': 10.0,
                    'max_drawdown_percent': 15.0, 'max_open_trades': 3,
                    'risk_per_trade_percent': 2.0,
                    'daily_loss_limit_reached': False,
                    'losing_streak_reached': False,
                    'peak_drawdown_limit_reached': False,
                    'kill_switch': False, 'published_at': stamp})
                meta[f'user_heartbeat:{uid}'] = stamp
                meta[f'last_scan:{uid}'] = json.dumps({
                    'at': stamp, 'strategy': ready.get('_strategies_by_uid', {}).get(str(uid), 'adaptive'),
                    'paper': ready.get('_paper_by_uid', {}).get(str(uid), True), 'pairs': 3,
                    'sample': ['BTC/USDT', 'ETH/USDT', 'SOL/USDT']})
                if ready.get('_strategies_by_uid', {}).get(str(uid)) == 'adaptive':
                    meta[f'adaptive_market:{uid}'] = json.dumps({
                        'leader': 'BTC/USDT', 'adx': 45.0, 'min_adx': 35.0,
                        'updated_at': stamp})
            try:
                db.set_meta_many(meta)
            except Exception:
                pass
    threading.Thread(target=_refresh, daemon=True).start()
    print('QA env ready', ready['base_url'], flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
