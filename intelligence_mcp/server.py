"""VIZHI EDGE read-only intelligence MCP server (V1).

Transport: stdio (MCP JSON-RPC 2.0, protocol 2025-06-18).
No tool can trade, withdraw, modify an account, run a shell or execute
arbitrary SQL. The database is opened read-only and every response is bounded,
cached, rate-limited and redacted.

This is owner-side research tooling. It is deliberately NOT deployed and it is
not exposed by the staging services.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import math
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

PROTOCOL_VERSION = '2025-06-18'
SERVER_NAME = 'vizhi-edge-intelligence'
SERVER_VERSION = '1.0.0'
DEFAULT_DB = os.environ.get('MCP_STAGING_DB',
                            '/home/ubuntu/edge-staging/data/staging.db')
MAX_RESPONSE_BYTES = 200_000
MAX_ROWS = 200
MAX_CANDLES = 500
MAX_PAIRS = 3
MAX_TRADES = 300
MARKET_TTL_S = 30
DB_TTL_S = 10
RATE_LIMIT = 60          # calls per minute, per tool
SECRET_WORDS = re.compile(
    r'(api[_-]?key|secret|token|password|passwd|authorization|cookie|'
    r'session|private[_-]?key|credential)', re.I)


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def redact(value, depth=0):
    """Recursively redact credential-shaped keys/strings. Bounded depth."""
    if depth > 8:
        return '<redacted-depth>'
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if SECRET_WORDS.search(str(k)):
                out[k] = '<redacted>'
            else:
                out[k] = redact(v, depth + 1)
        return out
    if isinstance(value, list):
        return [redact(v, depth + 1) for v in value[:MAX_ROWS]]
    if isinstance(value, str):
        # A Fernet token or a long opaque credential-looking value is never
        # useful in a research response.
        if value.startswith('gAAAAA') or len(value) > 300:
            return '<redacted>'
        return value
    return value


def envelope(data, *, source, exchange=None, as_of=None, age_s=None,
             **extra):
    return {
        'source': source,
        'exchange': exchange,
        'timestamp': utc_now(),
        'freshness': {'as_of': as_of or utc_now(),
                      'age_s': None if age_s is None else round(float(age_s), 3)},
        'data': redact(data),
        **extra,
    }


def bounded(obj, max_bytes=MAX_RESPONSE_BYTES):
    """Keep a response under the byte cap without silently changing numbers."""
    text = json.dumps(obj, default=str, separators=(',', ':'))
    if len(text.encode()) <= max_bytes:
        return obj
    return {'truncated': True, 'bytes': len(text.encode()),
            'limit': max_bytes,
            'source': obj.get('source') if isinstance(obj, dict) else None,
            'timestamp': utc_now(),
            'data': None,
            'reason': 'response exceeded the MCP byte budget'}


class TTL:
    def __init__(self):
        self._d = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key, ttl_s):
        now = time.time()
        with self._lock:
            hit = self._d.get(key)
            if hit and now - hit[0] <= ttl_s:
                return hit[1]
            if hit:
                self._d.pop(key, None)
        return None

    def put(self, key, value):
        with self._lock:
            self._d[key] = (time.time(), value)
            while len(self._d) > 128:
                self._d.popitem(last=False)


class Rate:
    def __init__(self, limit=RATE_LIMIT, window_s=60):
        self.limit = int(limit)
        self.window = float(window_s)
        self._hits = {}
        self._lock = threading.Lock()

    def allow(self, key):
        now = time.time()
        with self._lock:
            hits = [t for t in self._hits.get(key, []) if now - t < self.window]
            if len(hits) >= self.limit:
                self._hits[key] = hits
                return False
            hits.append(now)
            self._hits[key] = hits
            return True


class OwnerAuth:
    def __init__(self, token):
        if not token:
            raise RuntimeError('MCP_OWNER_TOKEN is required; refusing to start')
        self.token = str(token)

    def check(self, supplied):
        return bool(supplied) and hmac.compare_digest(
            str(supplied), self.token)


class MarketData:
    """Keyless public market data. No credential is ever attached."""
    def __init__(self, timeout=12):
        self.timeout = timeout
        self.ttl = TTL()
        self._ccxt = {}

    def _client(self, exchange):
        ex = str(exchange or 'binance').lower()
        if ex not in ('binance', 'gateio', 'gate'):
            raise ValueError('exchange must be binance or gateio')
        if ex == 'gate':
            ex = 'gateio'
        if ex in self._ccxt:
            return self._ccxt[ex]
        import ccxt
        cls = getattr(ccxt, ex, None) or getattr(ccxt, 'gate', None)
        if cls is None:
            raise ValueError(f'ccxt does not provide {exchange}')
        kwargs = {'enableRateLimit': True, 'timeout': self.timeout * 1000,
                  'options': {'defaultType': 'future'}}
        client = cls(kwargs)
        client.load_markets()
        self._ccxt[ex] = client
        return client

    def _cached(self, key, ttl, fn):
        hit = self.ttl.get(key, ttl)
        if hit is not None:
            return hit, True
        value = fn()
        self.ttl.put(key, value)
        return value, False

    def ohlcv(self, exchange, symbol, timeframe='1h', limit=200):
        limit = max(20, min(int(limit), MAX_CANDLES))
        key = ('ohlcv', exchange, symbol, timeframe, limit)
        def fetch():
            client = self._client(exchange)
            rows = client.fetch_ohlcv(symbol, timeframe, limit=limit) or []
            return [{'ts': int(r[0]), 'open': float(r[1]), 'high': float(r[2]),
                     'low': float(r[3]), 'close': float(r[4]),
                     'volume': float(r[5])} for r in rows[-limit:]]
        value, cached = self._cached(key, MARKET_TTL_S, fetch)
        age = time.time() - self.ttl._d[key][0] if key in self.ttl._d else 0.0
        return envelope(value, source=f'ccxt:{exchange}:fetch_ohlcv',
                        exchange=exchange, as_of=utc_now(), age_s=age,
                        cached=cached, symbol=symbol, timeframe=timeframe)

    def ticker(self, exchange, symbol):
        key = ('ticker', exchange, symbol)
        def fetch():
            client = self._client(exchange)
            t = client.fetch_ticker(symbol) or {}
            return {'symbol': symbol, 'last': t.get('last'),
                    'bid': t.get('bid'), 'ask': t.get('ask'),
                    'quote_volume': t.get('quoteVolume'),
                    'timestamp': t.get('timestamp')}
        value, cached = self._cached(key, MARKET_TTL_S, fetch)
        return envelope(value, source=f'ccxt:{exchange}:fetch_ticker',
                        exchange=exchange, age_s=0 if cached else None,
                        cached=cached, symbol=symbol)

    def order_book(self, exchange, symbol, limit=20):
        limit = max(5, min(int(limit), 50))
        key = ('book', exchange, symbol, limit)
        def fetch():
            client = self._client(exchange)
            b = client.fetch_order_book(symbol, limit=limit) or {}
            bids = [(float(p), float(q)) for p, q in (b.get('bids') or [])]
            asks = [(float(p), float(q)) for p, q in (b.get('asks') or [])]
            best_bid = bids[0][0] if bids else None
            best_ask = asks[0][0] if asks else None
            spread = ((best_ask - best_bid) / best_bid * 10000
                      if best_bid and best_ask else None)
            return {'bids': bids[:limit], 'asks': asks[:limit],
                    'best_bid': best_bid, 'best_ask': best_ask,
                    'spread_bps': round(spread, 4) if spread is not None else None,
                    'bid_depth_quote': round(sum(p * q for p, q in bids[:limit]), 2),
                    'ask_depth_quote': round(sum(p * q for p, q in asks[:limit]), 2)}
        value, cached = self._cached(key, MARKET_TTL_S, fetch)
        return envelope(value, source=f'ccxt:{exchange}:fetch_order_book',
                        exchange=exchange, age_s=0 if cached else None,
                        cached=cached, symbol=symbol)

    def trades(self, exchange, symbol, limit=200):
        limit = max(20, min(int(limit), 500))
        key = ('trades', exchange, symbol, limit)
        def fetch():
            client = self._client(exchange)
            rows = client.fetch_trades(symbol, limit=limit) or []
            buy = sum(float(r.get('amount') or 0) for r in rows
                      if str(r.get('side') or '').lower() == 'buy')
            sell = sum(float(r.get('amount') or 0) for r in rows
                       if str(r.get('side') or '').lower() == 'sell')
            total = buy + sell
            return {'trades': len(rows), 'buy_qty': round(buy, 8),
                    'sell_qty': round(sell, 8),
                    'taker_buy_ratio': round(buy / total, 6) if total else None,
                    'imbalance': round((buy - sell) / total, 6) if total else None,
                    'last_price': rows[-1].get('price') if rows else None}
        value, cached = self._cached(key, MARKET_TTL_S, fetch)
        return envelope(value, source=f'ccxt:{exchange}:fetch_trades',
                        exchange=exchange, age_s=0 if cached else None,
                        cached=cached, symbol=symbol)


class IntelligenceServer:
    TOOLS = OrderedDict()

    def __init__(self, db_path=None, owner_token=None, allowed_users=None,
                 market=None):
        self.db_path = str(db_path or DEFAULT_DB)
        self.auth = OwnerAuth(owner_token or os.environ.get('MCP_OWNER_TOKEN'))
        users = allowed_users or os.environ.get('MCP_ALLOWED_USER_IDS') or '1'
        self.allowed_users = {int(x) for x in str(users).split(',') if x.strip()}
        self.default_user = min(self.allowed_users)
        self.market = market or MarketData()
        self.cache = TTL()
        self.rate = Rate()
        self._db = None

    def db(self):
        if self._db is None:
            from database.db_handler import DBHandler
            if not Path(self.db_path).exists():
                raise FileNotFoundError(f'staging DB not found: {self.db_path}')
            self._db = DBHandler(f'sqlite:///{self.db_path}', read_only=True)
        return self._db

    def _user(self, args):
        uid = args.get('user_id', self.default_user)
        try:
            uid = int(uid)
        except (TypeError, ValueError):
            raise ValueError('user_id must be an integer')
        if uid not in self.allowed_users:
            raise PermissionError('tenant not allowed for this MCP server')
        return uid

    def _limit(self, args, default=50, maximum=MAX_ROWS):
        try:
            n = int(args.get('limit', default))
        except (TypeError, ValueError):
            n = default
        return max(1, min(n, maximum))

    # ---- health / release ------------------------------------------------
    def engine_health(self, args):
        units = {}
        for unit in ('vizhi-staging-engine', 'vizhi-staging-web',
                     'vizhi-c2-paper', 'vizhi-stability-monitor'):
            p = subprocess.run(['systemctl', 'show', unit, '-p',
                                'ActiveState', '-p', 'NRestarts', '-p',
                                'MainPID'], capture_output=True, text=True,
                               timeout=5)
            d = {}
            for line in (p.stdout or '').splitlines():
                if '=' in line:
                    k, v = line.split('=', 1)
                    d[k] = v
            units[unit] = {'active': d.get('ActiveState') == 'active',
                           'nrestarts': int(d.get('NRestarts') or 0),
                           'pid': int(d.get('MainPID') or 0)}
        hb = None
        try:
            from database.db_handler import DBHandler
            db = self.db()
            hb = db.get_meta('last_heartbeat')
        except Exception:
            pass
        age = None
        try:
            from tools.staging_verify import age_s
            age = age_s(hb)
        except Exception:
            pass
        return envelope({'services': units, 'last_heartbeat': hb,
                         'heartbeat_age_s': age,
                         'paper_only': self._paper_only()},
                        source='systemd+bot_state', age_s=age)

    def monitoring_health(self, args):
        base = Path('/home/ubuntu/edge/research/external_tech/evidence/stability_v14')
        hb = None
        try:
            hb = json.loads((base / 'monitor_heartbeat.json').read_text())
        except (OSError, ValueError):
            pass
        samples = 0
        last = None
        try:
            for line in (base / 'monitor.jsonl').read_text(
                    encoding='utf-8').splitlines():
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                samples += 1
                last = d
        except OSError:
            pass
        timer = subprocess.run(
            ['systemctl', 'is-active', 'vizhi-stability-monitor-check.timer'],
            capture_output=True, text=True, timeout=5).stdout.strip()
        collector = []
        ps = subprocess.run(['ps', '-eo', 'pid=,args='], capture_output=True,
                            text=True, timeout=5).stdout
        for line in ps.splitlines():
            if 'paper_report_collector.py' in line and 'bash' not in line.split(None, 1)[0]:
                collector.append(line.strip())
        age = None
        if hb and hb.get('ts'):
            try:
                age = (datetime.now(timezone.utc) - datetime.fromisoformat(
                    str(hb['ts']).replace('Z', '+00:00'))).total_seconds()
            except ValueError:
                pass
        return envelope({'heartbeat': hb, 'heartbeat_age_s': age,
                         'samples': samples, 'latest_sample': last,
                         'self_check_timer': timer,
                         'collector_processes': collector},
                        source='monitor_evidence+systemd', age_s=age)

    def resource_usage(self, args):
        def mem():
            d = {}
            try:
                for line in Path('/proc/meminfo').read_text().splitlines():
                    k, v = line.split(':', 1)
                    d[k] = v.strip()
            except OSError:
                pass
            return d
        def rss(unit):
            p = subprocess.run(['systemctl', 'show', unit, '-p', 'MainPID'],
                               capture_output=True, text=True, timeout=5)
            pid = int((p.stdout.strip().split('=')[-1] or 0) or 0)
            if not pid:
                return {'pid': 0}
            try:
                text = Path(f'/proc/{pid}/status').read_text()
                m = re.search(r'VmRSS:\s+(\d+)', text)
                return {'pid': pid, 'rss_mb': round(int(m.group(1)) / 1024, 1)
                        if m else None}
            except OSError:
                return {'pid': pid}
        disk = shutil.disk_usage('/home/ubuntu')
        return envelope({
            'meminfo': mem(), 'disk': {'total_gb': round(disk.total / 1e9, 2),
                                       'used_gb': round(disk.used / 1e9, 2),
                                       'free_gb': round(disk.free / 1e9, 2)},
            'services': {u: rss(u) for u in
                         ('vizhi-staging-engine', 'vizhi-staging-web',
                          'vizhi-c2-paper', 'vizhi-stability-monitor')}},
            source='procfs+systemd')

    def git_release(self, args):
        def git(*cmd):
            p = subprocess.run(['git', '-C', str(ROOT), *cmd],
                               capture_output=True, text=True, timeout=8)
            return p.stdout.strip(), p.returncode
        head, rc1 = git('rev-parse', 'HEAD')
        status, rc2 = git('status', '--porcelain')
        describe, _ = git('describe', '--tags', '--always')
        return envelope({'head': head, 'describe': describe,
                         'dirty': bool(status),
                         'changed_files': status.splitlines()[:20],
                         'branch': git('rev-parse', '--abbrev-ref', 'HEAD')[0]},
                        source='git', as_of=utc_now(),
                        rc={'head': rc1, 'status': rc2})

    # ---- paper / positions ------------------------------------------------
    def _paper_only(self):
        try:
            con = sqlite3.connect(f'file:{self.db_path}?mode=ro', uri=True)
            try:
                rows = con.execute('SELECT paper_mode, api_key_enc FROM user_settings').fetchall()
                return bool(rows) and all(bool(r[0]) and not r[1] for r in rows)
            finally:
                con.close()
        except sqlite3.Error:
            return None

    def paper_performance(self, args):
        uid = self._user(args)
        db = self.db()
        from tools.daily_paper_report import start_equity_map
        stakes = start_equity_map(root=str(ROOT))
        con = sqlite3.connect(f'file:{self.db_path}?mode=ro', uri=True)
        con.row_factory = sqlite3.Row
        try:
            books = [tuple(r) for r in con.execute(
                'SELECT DISTINCT strategy FROM trades WHERE user_id=? '
                'AND is_paper=1', (uid,)).fetchall()]
            out = []
            for (strategy,) in books:
                start = float(stakes.get(strategy, 1000.0))
                row = con.execute(
                    "SELECT COUNT(*) n, COALESCE(SUM(pnl),0) pnl, "
                    "COALESCE(SUM(fees),0) fees FROM trades WHERE user_id=? "
                    "AND strategy=? AND is_paper=1 AND status='CLOSED'",
                    (uid, strategy)).fetchone()
                funding = con.execute(
                    'SELECT COALESCE(SUM(amount),0) FROM paper_funding '
                    'WHERE user_id=? AND strategy=?', (uid, strategy)).fetchone()[0]
                curve = db.realized_pnl_curve(uid, strategy=strategy, paper=True) or []
                eq = start
                peak = eq
                dd = 0.0
                for pnl in curve:
                    eq += float(pnl)
                    peak = max(peak, eq)
                    if peak > 0:
                        dd = max(dd, (peak - eq) / peak * 100.0)
                out.append({'user_id': uid, 'strategy': strategy,
                            'start_equity': start,
                            'closed_trades': int(row['n'] or 0),
                            'realised_pnl': round(float(row['pnl'] or 0), 10),
                            'fees': round(float(row['fees'] or 0), 10),
                            'funding': round(float(funding or 0), 10),
                            'equity_realised': round(start + float(row['pnl'] or 0)
                                                     + float(funding or 0), 10),
                            'max_drawdown_pct': round(dd, 3)})
            return envelope(out, source='staging_db:trades+paper_funding')
        finally:
            con.close()

    def positions(self, args):
        uid = self._user(args)
        status = str(args.get('status') or 'OPEN').upper()
        if status not in ('OPEN', 'CLOSED'):
            raise ValueError('status must be OPEN or CLOSED')
        strategy = args.get('strategy')
        limit = self._limit(args, 100)
        con = sqlite3.connect(f'file:{self.db_path}?mode=ro', uri=True)
        con.row_factory = sqlite3.Row
        try:
            sql = ('SELECT id,pair,side,amount,entry_price,exit_price,pnl,fees,'
                   'stop_loss,take_profit,status,strategy,exchange,entry_time,'
                   'exit_time FROM trades WHERE user_id=? AND is_paper=1 '
                   'AND status=?')
            params = [uid, status]
            if strategy:
                sql += ' AND strategy=?'
                params.append(str(strategy))
            sql += ' ORDER BY id DESC LIMIT ?'
            params.append(limit)
            rows = [dict(r) for r in con.execute(sql, params)]
            return envelope(rows, source='staging_db:trades', exchange='mixed',
                            count=len(rows), status=status)
        finally:
            con.close()

    # ---- diagnostics / funding -------------------------------------------
    def signal_diagnostics(self, args):
        uid = self._user(args)
        strategy = str(args.get('strategy') or 'adaptive')
        hours = max(1, min(int(args.get('hours', 48)), 168))
        from core.entry_diagnostics import diagnose
        db = self.db()
        out = diagnose(db, uid, strategy, hours=hours)
        return envelope(out, source='entry_diagnostics+signal_events')

    def funding_reconciliation(self, args):
        uid = self._user(args)
        con = sqlite3.connect(f'file:{self.db_path}?mode=ro', uri=True)
        con.row_factory = sqlite3.Row
        try:
            rows = [dict(r) for r in con.execute(
                'SELECT trade_id,pair,side,settlement_ms,rate,notional,amount,'
                'mark_source,venue,exchange_event_id FROM paper_funding '
                'WHERE user_id=? ORDER BY settlement_ms DESC LIMIT ?',
                (uid, self._limit(args, 100)))]
            coverage = [dict(r) for r in con.execute(
                'SELECT pair,venue,status,expected_settlements,'
                'booked_settlements,checked_ms,reason FROM funding_coverage '
                'WHERE user_id=? ORDER BY pair', (uid,))]
            total = con.execute('SELECT COALESCE(SUM(amount),0) FROM '
                                'paper_funding WHERE user_id=?', (uid,)).fetchone()[0]
            return envelope({'ledger_total': round(float(total or 0), 10),
                             'rows': rows, 'coverage': coverage,
                             'coverage_gaps': [c for c in coverage
                                               if c['status'] not in
                                               ('complete', 'not_applicable')]},
                            source='staging_db:paper_funding+funding_coverage')
        finally:
            con.close()

    # ---- public market data ----------------------------------------------
    def market_data(self, args):
        exchange = str(args.get('exchange') or 'binance').lower()
        symbol = str(args.get('symbol') or 'BTC/USDT:USDT')
        timeframe = str(args.get('timeframe') or '1h')
        limit = max(20, min(int(args.get('limit', 200)), MAX_CANDLES))
        return self.market.ohlcv(exchange, symbol, timeframe, limit)

    def market_ticker(self, args):
        return self.market.ticker(str(args.get('exchange') or 'binance'),
                                  str(args.get('symbol') or 'BTC/USDT:USDT'))

    def liquidity(self, args):
        return self.market.order_book(
            str(args.get('exchange') or 'binance'),
            str(args.get('symbol') or 'BTC/USDT:USDT'),
            max(5, min(int(args.get('limit', 20)), 50)))

    def order_flow(self, args):
        return self.market.trades(
            str(args.get('exchange') or 'binance'),
            str(args.get('symbol') or 'BTC/USDT:USDT'),
            max(20, min(int(args.get('limit', 200)), 500)))

    def open_interest(self, args):
        exchange = str(args.get('exchange') or 'binance').lower()
        symbol = str(args.get('symbol') or 'BTC/USDT:USDT')
        if exchange in ('gate', 'gateio'):
            contract = symbol.split(':')[0].replace('/', '_').upper()
            url = ('https://api.gateio.ws/api/v4/futures/usdt/contracts/'
                   + urllib.parse.quote(contract))
            data = self._http_json(url)
            return envelope({'contract': contract,
                             'open_interest': data.get('open_interest'),
                             'position_loan': data.get('position_loan'),
                             'mark_price': data.get('mark_price'),
                             'index_price': data.get('index_price')},
                            source='gateio:public:contract',
                            exchange='gate-usdt', as_of=utc_now())
        sym = symbol.split(':')[0].replace('/', '').upper()
        data = self._http_json(
            'https://fapi.binance.com/fapi/v1/openInterest?symbol=' + sym)
        return envelope({'symbol': sym, 'open_interest': data.get('openInterest'),
                         'time': data.get('time')},
                        source='binance-usdm:public:openInterest',
                        exchange='binance-usdm', as_of=utc_now())

    def funding_rates(self, args):
        exchange = str(args.get('exchange') or 'binance').lower()
        symbol = str(args.get('symbol') or 'BTC/USDT:USDT')
        if exchange in ('gate', 'gateio'):
            contract = symbol.split(':')[0].replace('/', '_').upper()
            url = ('https://api.gateio.ws/api/v4/futures/usdt/funding_rate?'
                   'contract=' + urllib.parse.quote(contract) + '&limit=20')
            data = self._http_json(url)
            return envelope({'contract': contract, 'rates': data[-20:]},
                            source='gateio:public:funding_rate',
                            exchange='gate-usdt', as_of=utc_now())
        sym = symbol.split(':')[0].replace('/', '').upper()
        data = self._http_json(
            'https://fapi.binance.com/fapi/v1/premiumIndex?symbol=' + sym)
        hist = self._http_json(
            'https://fapi.binance.com/fapi/v1/fundingRate?symbol=' + sym
            + '&limit=20')
        return envelope({'symbol': sym, 'current': data, 'history': hist[-20:]},
                        source='binance-usdm:public:premiumIndex+fundingRate',
                        exchange='binance-usdm', as_of=utc_now())

    def _http_json(self, url):
        key = ('http', url)
        hit = self.cache.get(key, MARKET_TTL_S)
        if hit is not None:
            return hit
        req = urllib.request.Request(url, headers={
            'User-Agent': 'vizhi-edge-intelligence/1.0 (+read-only)',
            'Accept': 'application/json'})
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode('utf-8'))
        self.cache.put(key, data)
        return data

    # ---- regime / replay -------------------------------------------------
    def market_regime(self, args):
        exchange = str(args.get('exchange') or 'binance').lower()
        symbol = str(args.get('symbol') or 'BTC/USDT:USDT')
        limit = max(60, min(int(args.get('limit', 200)), MAX_CANDLES))
        env = self.market.ohlcv(exchange, symbol, str(args.get('timeframe') or '1h'), limit)
        rows = env['data']
        import pandas as pd
        from core.market_intelligence import analyze_market
        df = pd.DataFrame(rows)
        qv = 0.0
        try:
            t = self.market.ticker(exchange, symbol)
            qv = float((t.get('data') or {}).get('quote_volume') or 0.0)
        except Exception:
            pass
        intel = analyze_market(symbol, df, quote_volume=qv)
        return envelope(intel.as_dict(), source='market_intelligence:analyze_market',
                        exchange=exchange, as_of=intel.as_of,
                        candles=len(rows), freshness=env['freshness'])

    def historical_replay(self, args):
        pairs = args.get('pairs') or ['BTC/USDT:USDT']
        if isinstance(pairs, str):
            pairs = [pairs]
        pairs = [str(p) if ':' in str(p) else str(p) + ':USDT'
                 for p in pairs][:MAX_PAIRS]
        bars = max(300, min(int(args.get('bars', 1000)), 2000))
        cached_only = bool(args.get('cached_only', True))
        sys.path.insert(0, str(ROOT / 'tools'))
        from strategy_replay import (CACHE, load_cached, prepare, htf_frame,
                                     simulate_pair, metrics)
        import yaml
        from core.supply_demand import SupplyDemand
        with open(ROOT / 'config.yaml', encoding='utf-8') as fh:
            config = yaml.safe_load(fh)
        sd = SupplyDemand(config)
        out = {}
        for pair in pairs:
            tag = (f"{pair.replace('/', '_').replace(':', '-')}_1h_{bars}.csv")
            cache_path = Path(CACHE) / tag
            if cached_only and not cache_path.exists():
                out[pair] = {'status': 'DATA_NOT_CACHED',
                             'reason': 'cached_only=true and no local cache file'}
                continue
            try:
                df = load_cached(pair, '1h', bars, refresh=False)
            except Exception as e:
                out[pair] = {'status': 'DATA_UNAVAILABLE',
                             'reason': f'{type(e).__name__}: {str(e)[:120]}'}
                continue
            if len(df) < 300:
                out[pair] = {'status': 'INSUFFICIENT_BARS', 'bars': len(df)}
                continue
            d = prepare(df, config)
            htf = htf_frame(df, config.get('htf_timeframe', '4h'))
            trades, open_n = simulate_pair(sd, d, htf, config, 0.0007,
                                           funding=[])
            out[pair] = {'status': 'OK', 'metrics': metrics(trades),
                         'open': open_n, 'from': str(d['timestamp'].iloc[0].date()),
                         'to': str(d['timestamp'].iloc[-1].date())}
        return envelope(out, source='strategy_replay:cached',
                        as_of=utc_now(), cached_only=cached_only)

    # ---- dispatch --------------------------------------------------------
    def call(self, name, args):
        if name not in self.TOOLS:
            raise KeyError(f'unknown tool {name}')
        if not self.rate.allow(name):
            raise RuntimeError('rate limit exceeded for this tool')
        key = hashlib.sha256((name + json.dumps(args, sort_keys=True,
                                                default=str)).encode()).hexdigest()
        cached = self.cache.get(key, DB_TTL_S)
        if cached is not None:
            return cached
        fn = getattr(self, self.TOOLS[name]['handler'])
        value = fn(args or {})
        value = bounded(value)
        self.cache.put(key, value)
        return value


def _tool(name, description, handler, props=None, required=None):
    return {'name': name, 'description': description,
            'inputSchema': {'type': 'object',
                            'properties': props or {},
                            'required': required or [],
                            'additionalProperties': False},
            'annotations': {'readOnlyHint': True, 'destructiveHint': False,
                            'idempotentHint': True, 'openWorldHint': True},
            'handler': handler}


IntelligenceServer.TOOLS = OrderedDict((t['name'], t) for t in [
    _tool('engine_health', 'Engine, dashboard, C2 and monitor service health '
          'plus heartbeat and paper-only status.', 'engine_health'),
    _tool('monitoring_health', '24-hour monitor heartbeat, samples, timer and '
          'seven-day collector continuity.', 'monitoring_health'),
    _tool('resource_usage', 'Host memory, disk and service RSS (read-only).',
          'resource_usage'),
    _tool('git_release', 'Git release identity and dirty state of the '
          'reporting checkout.', 'git_release'),
    _tool('paper_performance', 'Per-book paper equity, realised P&L, fees, '
          'funding and drawdown.', 'paper_performance',
          {'user_id': {'type': 'integer'}}),
    _tool('positions', 'Open or closed paper positions for one tenant.',
          'positions', {'user_id': {'type': 'integer'},
                        'status': {'type': 'string', 'enum': ['OPEN', 'CLOSED']},
                        'strategy': {'type': 'string'},
                        'limit': {'type': 'integer', 'minimum': 1,
                                  'maximum': MAX_ROWS}}),
    _tool('signal_diagnostics', 'Why a strategy did or did not trade: signals, '
          'rejections, gate blocks and stage counts.', 'signal_diagnostics',
          {'user_id': {'type': 'integer'}, 'strategy': {'type': 'string'},
           'hours': {'type': 'integer', 'minimum': 1, 'maximum': 168}}),
    _tool('funding_reconciliation', 'Funding ledger, coverage and gaps for one '
          'tenant.', 'funding_reconciliation',
          {'user_id': {'type': 'integer'}}),
    _tool('market_data', 'Keyless public OHLCV from Binance or Gate.io.',
          'market_data', {'exchange': {'type': 'string',
                                       'enum': ['binance', 'gateio']},
                          'symbol': {'type': 'string'},
                          'timeframe': {'type': 'string'},
                          'limit': {'type': 'integer', 'minimum': 20,
                                    'maximum': MAX_CANDLES}}),
    _tool('market_ticker', 'Keyless public last/bid/ask/quote volume.',
          'market_ticker', {'exchange': {'type': 'string',
                                         'enum': ['binance', 'gateio']},
                            'symbol': {'type': 'string'}}),
    _tool('liquidity', 'Keyless public order-book spread and top-of-book depth.',
          'liquidity', {'exchange': {'type': 'string',
                                     'enum': ['binance', 'gateio']},
                        'symbol': {'type': 'string'},
                        'limit': {'type': 'integer', 'minimum': 5,
                                  'maximum': 50}}),
    _tool('order_flow', 'Keyless public taker buy/sell flow and imbalance.',
          'order_flow', {'exchange': {'type': 'string',
                                      'enum': ['binance', 'gateio']},
                         'symbol': {'type': 'string'},
                         'limit': {'type': 'integer', 'minimum': 20,
                                   'maximum': 500}}),
    _tool('open_interest', 'Keyless public open interest from the venue.',
          'open_interest', {'exchange': {'type': 'string',
                                         'enum': ['binance', 'gateio']},
                            'symbol': {'type': 'string'}}),
    _tool('funding_rates', 'Keyless public current and recent funding rates.',
          'funding_rates', {'exchange': {'type': 'string',
                                         'enum': ['binance', 'gateio']},
                            'symbol': {'type': 'string'}}),
    _tool('market_regime', 'Causal regime, trend, volatility, liquidity and '
          'structure from public candles.', 'market_regime',
          {'exchange': {'type': 'string', 'enum': ['binance', 'gateio']},
           'symbol': {'type': 'string'}, 'timeframe': {'type': 'string'},
           'limit': {'type': 'integer', 'minimum': 60,
                     'maximum': MAX_CANDLES}}),
    _tool('historical_replay', 'Existing Supply & Demand replay on cached '
          'public candles; no execution or DB write.', 'historical_replay',
          {'pairs': {'type': 'array', 'items': {'type': 'string'}},
           'bars': {'type': 'integer', 'minimum': 300, 'maximum': 2000},
           'cached_only': {'type': 'boolean'}}),
])


def tool_list():
    return [{k: v for k, v in t.items() if k != 'handler'}
            for t in IntelligenceServer.TOOLS.values()]


def serve_stdio(server, instream=None, outstream=None):
    instream = instream or sys.stdin
    outstream = outstream or sys.stdout
    for line in instream:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            outstream.write(json.dumps({'jsonrpc': '2.0', 'id': None,
                                        'error': {'code': -32700,
                                                  'message': 'parse error'}}) + '\n')
            outstream.flush()
            continue
        if isinstance(req, list):
            responses = [handle(server, r) for r in req]
            outstream.write(json.dumps(responses) + '\n')
            outstream.flush()
            continue
        resp = handle(server, req)
        if resp is not None:
            outstream.write(json.dumps(resp, default=str) + '\n')
            outstream.flush()


def handle(server, req):
    if not isinstance(req, dict):
        return {'jsonrpc': '2.0', 'id': None,
                'error': {'code': -32600, 'message': 'invalid request'}}
    method = req.get('method')
    rid = req.get('id')
    if method == 'initialize':
        return {'jsonrpc': '2.0', 'id': rid, 'result': {
            'protocolVersion': PROTOCOL_VERSION,
            'capabilities': {'tools': {'listChanged': False}},
            'serverInfo': {'name': SERVER_NAME, 'version': SERVER_VERSION},
            'instructions': 'Read-only VIZHI EDGE intelligence. No trading, '
                            'withdrawal, account modification, shell or '
                            'arbitrary SQL. Owner authentication is required.'}}
    if method == 'notifications/initialized':
        return None
    if method == 'ping':
        return {'jsonrpc': '2.0', 'id': rid, 'result': {}}
    if method == 'tools/list':
        return {'jsonrpc': '2.0', 'id': rid,
                'result': {'tools': tool_list()}}
    if method == 'tools/call':
        params = req.get('params') or {}
        name = params.get('name')
        args = params.get('arguments') or {}
        # stdio owner authentication: the process is launched with the owner
        # token in its environment. A per-call token is optional but checked
        # when supplied.
        meta = params.get('_meta') or {}
        supplied = meta.get('owner_token')
        if supplied is not None and not server.auth.check(supplied):
            return {'jsonrpc': '2.0', 'id': rid,
                    'error': {'code': -32001, 'message': 'owner auth failed'}}
        try:
            result = server.call(name, args)
            text = json.dumps(result, default=str)
            return {'jsonrpc': '2.0', 'id': rid, 'result': {
                'content': [{'type': 'text', 'text': text}],
                'structuredContent': result, 'isError': False}}
        except Exception as e:                    # noqa: BLE001 - reported
            err = envelope({'error': f'{type(e).__name__}: {str(e)[:300]}'},
                           source='intelligence_mcp')
            return {'jsonrpc': '2.0', 'id': rid, 'result': {
                'content': [{'type': 'text', 'text': json.dumps(err)}],
                'structuredContent': err, 'isError': True}}
    return {'jsonrpc': '2.0', 'id': rid,
            'error': {'code': -32601, 'message': f'unknown method {method}'}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', default=DEFAULT_DB)
    ap.add_argument('--transport', choices=['stdio'], default='stdio')
    ap.add_argument('--demo', action='store_true')
    args = ap.parse_args()
    token = os.environ.get('MCP_OWNER_TOKEN')
    if not token:
        print('MCP_OWNER_TOKEN is required', file=sys.stderr)
        return 2
    server = IntelligenceServer(db_path=args.db, owner_token=token)
    if args.demo:
        for req in (
            {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
             'params': {'protocolVersion': PROTOCOL_VERSION,
                        'capabilities': {}, 'clientInfo':
                            {'name': 'demo', 'version': '1'}}},
            {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'},
            {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call',
             'params': {'name': 'engine_health', 'arguments': {}}},
            {'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call',
             'params': {'name': 'paper_performance', 'arguments': {}}},
        ):
            print(json.dumps(handle(server, req), indent=2, default=str))
        return 0
    serve_stdio(server)
    return 0


if __name__ == '__main__':
    sys.exit(main())
