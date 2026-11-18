"""A simulated Gate.io APIv4 futures REST server for tests.

It replaces the HTTP layer (`client.fetch`) of a REAL `ccxt.gateio` instance,
so everything above it is the installed ccxt: request building (paths, bodies,
signing headers), response parsing and error mapping. Nothing here talks to
the network, and no real credentials are used.

Payload shapes follow the Gate.io APIv4 documentation and the samples in the
installed ccxt/gate.py. `string_sizes=True` returns sizes as strings, as the
current Gate API does; the default returns integers, as the older API did.
"""
import json
import re
import time
from urllib.parse import urlparse, parse_qs

import ccxt

GOOD_KEY = 'gatekey-GOOD-0123456789'
GOOD_SECRET = 'gatesecret-DO-NOT-LEAK-abcdef0123456789'
READONLY_KEY = 'gatekey-READONLY-0123456789'
NO_FUTURES_KEY = 'gatekey-NOFUT-0123456789'


def contract(name, multiplier, tick, min_size=1, max_lev='100', last='100', **extra):
    c = {
        'name': name, 'type': 'direct', 'quanto_multiplier': str(multiplier),
        'order_price_round': str(tick), 'mark_price_round': str(tick),
        'order_size_min': min_size, 'order_size_max': 1000000,
        'leverage_min': '1', 'leverage_max': str(max_lev),
        'order_price_deviate': '0.5', 'mark_price': str(last), 'last_price': str(last),
        'index_price': str(last), 'maker_fee_rate': '-0.00005', 'taker_fee_rate': '0.0005',
        'maintenance_rate': '0.005', 'in_delisting': False, 'status': 'trading',
        'funding_rate': '0.0001', 'funding_interval': 28800, 'orders_limit': 50,
    }
    c.update(extra)
    return c


DEFAULT_CONTRACTS = [
    contract('BTC_USDT', '0.0001', '0.1', max_lev='125', last='60000'),
    contract('ETH_USDT', '0.01', '0.01', last='3000'),
    contract('DOGE_USDT', '10', '0.00001', max_lev='75', last='0.2'),
    contract('PEPE_USDT', '10000000', '0.000000001', max_lev='75', last='0.00001'),
    contract('AAA_USDT', '1', '0.0001', last='1.0'),
    contract('BBB_USDT', '1', '0.0001', last='1.0'),
    contract('LOWLEV_USDT', '1', '0.0001', max_lev='5', last='1.0'),
    contract('DELIST_USDT', '1', '0.0001', last='1.0', in_delisting=True, status='delisting'),
]


class GateSim:
    def __init__(self, contracts=None, wallet='1000', available='900', position_margin='60',
                 order_margin='40', dual_mode=False, string_sizes=False, margin_mode=None):
        self.contracts = {c['name']: dict(c) for c in (contracts or DEFAULT_CONTRACTS)}
        self.account = {
            'user': 1, 'currency': 'USDT', 'total': str(wallet), 'available': str(available),
            'position_margin': str(position_margin), 'order_margin': str(order_margin),
            'unrealised_pnl': '0', 'point': '0', 'in_dual_mode': dual_mode,
            'position_initial_margin': str(position_margin), 'maintenance_margin': '0',
        }
        if margin_mode is not None:
            self.account['margin_mode'] = margin_mode
        self.string_sizes = string_sizes
        self.orders = {}             # id -> raw futures order
        self.price_orders = {}       # id -> raw price-triggered order
        self.positions = {}          # contract -> {'size': signed int, 'leverage': str, ...}
        self.trades = []             # raw my_trades rows
        self.fill_mode = {}          # contract -> 'rest' | 'fill' | 'partial'
        self.requests = []           # every request: dict(method, path, query, body, headers)
        self._faults = []            # [pattern, method, spec, times]
        self._oid = 9000000000
        self._pid = 700000
        self.ignore_reduce_only = False     # a misbehaving exchange: drops the flag
        self.price_order_lag = 0            # N reads of a fresh trigger order say "not found"
        self.futures_enabled = True
        self.match_by_price = False         # True: a limit priced through the market fills
        self.book_size = 10 ** 9            # contracts available at the best price

    # ── wiring ──────────────────────────────────────────────────────
    def client_class(self):
        """A ccxt.gateio subclass whose HTTP layer is this simulator."""
        sim = self

        class SimGate(getattr(ccxt, 'gateio', None) or ccxt.gate):   # 4.5.x has only `gate`
            def __init__(self, config=None):
                super().__init__(config or {})
                self.enableRateLimit = False

            def fetch(self, url, method='GET', headers=None, body=None):
                return sim.handle(self, url, method, headers or {}, body)

        return SimGate

    def inject(self, method, pattern, spec, times=1):
        """Make matching requests fail. `spec` is an exception instance/class
        (raised as-is, e.g. ccxt.RequestTimeout) or a Gate error label string
        (answered as an error body, mapped by ccxt)."""
        self._faults.append([re.compile(pattern), method, spec, times])

    def calls(self, method=None, pattern=None):
        rx = re.compile(pattern) if pattern else None
        return [r for r in self.requests
                if (method is None or r['method'] == method) and (rx is None or rx.search(r['path']))]

    # ── helpers ─────────────────────────────────────────────────────
    def _n(self, value):
        return str(value) if self.string_sizes else int(value)

    @staticmethod
    def _error(client, url, method, headers, label, message='simulated', status=400):
        payload = {'label': label, 'message': message}
        text = json.dumps(payload)
        client.handle_errors(status, 'error', url, method, headers, text, payload, None, None)
        raise ccxt.ExchangeError(client.id + ' ' + text)

    def _position(self, name):
        # cross_leverage_limit is the contract's CROSS default (e.g. '75' on a
        # 75x market). Real Gate.io leaves it there whatever the isolated
        # leverage is, so it is NOT a margin-mode signal - the simulator used
        # to return '0' and that made a broken verifier look correct.
        return self.positions.setdefault(name, {
            'size': 0, 'leverage': '0',
            'cross_leverage_limit': str(self.contracts[name]['leverage_max']),
            'entry_price': '0',
            'mode': 'dual_long' if self.account['in_dual_mode'] else 'single'})

    def _position_row(self, name):
        p = self._position(name)
        c = self.contracts[name]
        try:
            isolated = float(p['leverage'] or 0) > 0
        except (TypeError, ValueError):
            isolated = False
        return {'contract': name, 'size': self._n(p['size']), 'leverage': p['leverage'],
                'cross_leverage_limit': p['cross_leverage_limit'], 'mode': p['mode'],
                'pos_margin_mode': 'isolated' if isolated else 'cross',
                'entry_price': p['entry_price'], 'mark_price': c['last_price'],
                'value': str(abs(p['size']) * float(c['quanto_multiplier']) * float(c['last_price'])),
                'margin': '1', 'unrealised_pnl': '0', 'realised_pnl': '0', 'maintenance_rate': '0.005',
                'liq_price': '0', 'leverage_max': c['leverage_max'], 'risk_limit': '1000000',
                'open_time': 1700000000, 'update_time': 1700000000, 'user': 1}

    def _order_row(self, o):
        row = dict(o)
        row['size'], row['left'] = self._n(o['size']), self._n(o['left'])
        return row

    def _execute(self, name, signed, price):
        """Apply a fill of `signed` contracts to the position."""
        p = self._position(name)
        p['size'] += signed
        p['entry_price'] = str(price)
        self.trades.append({'trade_id': str(len(self.trades) + 1), 'create_time': time.time() + len(self.trades),
                            'contract': name, 'order_id': '0', 'size': self._n(signed),
                            'price': str(price), 'role': 'taker', 'fee': '0.01'})

    def set_price(self, name, price):
        self.contracts[name]['last_price'] = self.contracts[name]['mark_price'] = str(price)

    def fill(self, order_id, contracts=None, price=None):
        """Fill a resting order (fully, or `contracts` of it)."""
        o = self.orders[str(order_id)]
        left = abs(o['left'])
        qty = left if contracts is None else min(left, contracts)
        sign = 1 if o['size'] > 0 else -1
        px = float(price if price is not None else o['price'])
        self._execute(o['contract'], sign * qty, px)
        o['left'] = sign * (left - qty)
        o['fill_price'] = str(px)
        if o['left'] == 0:
            o['status'], o['finish_as'] = 'finished', 'filled'

    def trigger(self, price_order_id):
        """Fire a price-triggered order: a reduce-only market close."""
        po = self.price_orders[str(price_order_id)]
        init = po['initial']
        name = init['contract']
        pos = self._position(name)['size']
        size = int(init['size'])
        if init.get('is_reduce_only'):
            if pos == 0 or (pos > 0) == (size > 0):
                po['status'], po['finish_as'] = 'finished', 'failed'
                return
            size = max(size, -pos) if size < 0 else min(size, -pos)
        self._execute(name, size, float(self.contracts[name]['last_price']))
        po['status'], po['finish_as'] = 'finished', 'succeeded'

    # ── the HTTP layer ──────────────────────────────────────────────
    def handle(self, client, url, method, headers, body):
        u = urlparse(url)
        path = u.path.split('/api/v4', 1)[-1]
        query = {k: v[0] for k, v in parse_qs(u.query).items()}
        data = json.loads(body) if body else {}
        self.requests.append({'method': method, 'path': path, 'query': query, 'body': data,
                              'headers': dict(headers or {}), 'url': url, 'raw_body': body})

        for fault in self._faults:
            rx, m, spec, times = fault
            if times > 0 and m == method and rx.search(path):
                fault[3] -= 1
                if isinstance(spec, str):
                    self._error(client, url, method, headers, spec)
                raise spec() if isinstance(spec, type) else spec

        # ---- public ----
        if method == 'GET' and path == '/futures/usdt/contracts':
            return list(self.contracts.values())
        if method == 'GET' and path in ('/futures/btc/contracts', '/delivery/usdt/contracts',
                                        '/options/underlyings', '/margin/currency_pairs',
                                        '/spot/currencies'):
            return []
        if method == 'GET' and path == '/spot/currency_pairs':
            # A spot market with the SAME base/quote as a perpetual: on Gate,
            # ccxt's bare 'BTC/USDT' is this one.
            return [{'id': 'BTC_USDT', 'base': 'BTC', 'quote': 'USDT', 'fee': '0.2',
                     'min_base_amount': '0.0001', 'min_quote_amount': '1',
                     'amount_precision': 4, 'precision': 2, 'trade_status': 'tradable'}]
        if method == 'GET' and path == '/futures/usdt/order_book':
            last = float(self.contracts[query['contract']]['last_price'])
            return {'current': time.time(), 'update': time.time(),
                    'asks': [{'p': str(last), 's': self.book_size}],
                    'bids': [{'p': str(last * 0.999), 's': self.book_size}]}
        if method == 'GET' and path == '/futures/usdt/tickers':
            name = query.get('contract')
            rows = [{'contract': n, 'last': c['last_price'], 'mark_price': c['mark_price'],
                     'volume_24h_quote': '1000000', 'high_24h': c['last_price'],
                     'low_24h': c['last_price'], 'change_percentage': '0'}
                    for n, c in self.contracts.items() if name in (None, n)]
            return rows

        # ---- private: authentication ----
        # Keys are recognised by prefix so each test can use its own key.
        key = str((headers or {}).get('KEY') or '')
        kind = next((k for k in (GOOD_KEY, READONLY_KEY, NO_FUTURES_KEY)
                     if key.startswith(k.rsplit('-', 1)[0])), None)
        if kind is None or not (headers or {}).get('SIGN'):
            self._error(client, url, method, headers, 'INVALID_KEY', 'Invalid key provided', 401)
        if kind == NO_FUTURES_KEY and path.startswith('/futures/'):
            self._error(client, url, method, headers, 'FORBIDDEN', 'No permission for futures', 403)
        if kind == READONLY_KEY and method != 'GET':
            self._error(client, url, method, headers, 'READ_ONLY', 'API key is read-only', 403)

        if path == '/account/detail' and method == 'GET':
            # read by newer ccxt builds (4.5.x) to detect a unified account
            return {'user_id': 1, 'tier': 0, 'key': {'mode': 1}}

        m = re.fullmatch(r'/futures/usdt/accounts', path)
        if m and method == 'GET':
            if not self.futures_enabled:
                self._error(client, url, method, headers, 'USER_NOT_FOUND',
                            'please transfer funds first to create futures account')
            return dict(self.account)

        if path == '/futures/usdt/positions' and method == 'GET':
            return [self._position_row(n) for n in self.positions]

        if path == '/futures/usdt/dual_mode' and method == 'POST':
            # Gate.io: refused while any position or order is open.
            want = str(query.get('dual_mode', data.get('dual_mode', ''))).lower() in ('true', '1')
            busy = any(p['size'] for p in self.positions.values()) \
                or any(o['status'] == 'open' for o in self.orders.values()) \
                or any(o['status'] == 'open' for o in self.price_orders.values())
            if busy:
                self._error(client, url, method, headers, 'POSITION_NOT_EMPTY',
                            'position or order exists, cannot change dual mode')
            self.account['in_dual_mode'] = want
            for pos in self.positions.values():
                pos['mode'] = 'dual_long' if want else 'single'
            return dict(self.account)

        m = re.fullmatch(r'/futures/usdt/positions/([A-Z0-9_]+)', path)
        if m and method == 'GET':
            return self._position_row(m.group(1))

        m = re.fullmatch(r'/futures/usdt/positions/([A-Z0-9_]+)/leverage', path)
        if m and method == 'POST':
            name = m.group(1)
            if name not in self.contracts:
                self._error(client, url, method, headers, 'CONTRACT_NOT_FOUND')
            if self.account['in_dual_mode']:
                return [self._position_row(name), self._position_row(name)]
            lev = query.get('leverage', '0')
            if float(lev) > float(self.contracts[name]['leverage_max']):
                self._error(client, url, method, headers, 'LEVERAGE_TOO_HIGH')
            p = self._position(name)
            p['leverage'] = str(lev)
            if 'cross_leverage_limit' in query:          # only a cross request moves it
                p['cross_leverage_limit'] = str(query['cross_leverage_limit'])
            return self._position_row(name)

        if path == '/futures/usdt/orders' and method == 'POST':
            return self._create_order(client, url, method, headers, data)
        if path == '/futures/usdt/orders' and method == 'GET':
            rows = [self._order_row(o) for o in self.orders.values()
                    if (query.get('status') != 'open' or o['status'] == 'open')
                    and query.get('contract') in (None, o['contract'])]
            return rows
        m = re.fullmatch(r'/futures/usdt/orders/([^/]+)', path)
        if m:
            o = self.orders.get(m.group(1))
            if o is None:
                self._error(client, url, method, headers, 'ORDER_NOT_FOUND', 'order not found', 404)
            if method == 'DELETE':
                if o['status'] != 'open':
                    self._error(client, url, method, headers, 'ORDER_NOT_FOUND', 'order finished', 404)
                o['status'], o['finish_as'] = 'finished', 'cancelled'
            return self._order_row(o)

        if path == '/futures/usdt/price_orders' and method == 'POST':
            return self._create_price_order(client, url, method, headers, data)
        if path == '/futures/usdt/price_orders' and method == 'GET':
            return [self._price_row(p) for p in self.price_orders.values()
                    if (query.get('status') != 'open' or p['status'] == 'open')
                    and query.get('contract') in (None, p['initial']['contract'])]
        m = re.fullmatch(r'/futures/usdt/price_orders/([^/]+)', path)
        if m:
            po = self.price_orders.get(m.group(1))
            if po is None:
                self._error(client, url, method, headers, 'AUTO_ORDER_NOT_FOUND', 'order not found', 404)
            if method == 'GET' and po.get('_lag', 0) > 0:
                po['_lag'] -= 1
                self._error(client, url, method, headers, 'AUTO_ORDER_NOT_FOUND', 'order not found', 404)
            if method == 'DELETE':
                if po['status'] != 'open':
                    self._error(client, url, method, headers, 'AUTO_ORDER_NOT_FOUND', 'finished', 404)
                po['status'], po['finish_as'] = 'finished', 'cancelled'
            return self._price_row(po)

        if path in ('/futures/usdt/my_trades', '/futures/usdt/my_trades_timerange') and method == 'GET':
            return [t for t in self.trades if query.get('contract') in (None, t['contract'])]

        raise AssertionError(f'GateSim: unhandled {method} {path}')

    def _price_row(self, po):
        row = {k: v for k, v in po.items() if not k.startswith('_')}
        row['initial'] = dict(po['initial'], size=self._n(po['initial']['size']))
        return row

    def _create_order(self, client, url, method, headers, data):
        name = data.get('contract')
        c = self.contracts.get(name)
        if c is None:
            self._error(client, url, method, headers, 'CONTRACT_NOT_FOUND')
        try:
            size = int(data['size'])
        except (TypeError, ValueError, KeyError):
            self._error(client, url, method, headers, 'INVALID_PARAM_VALUE', 'invalid size')
        if size == 0 and not data.get('close'):
            self._error(client, url, method, headers, 'SIZE_TOO_SMALL')
        if c.get('in_delisting'):
            self._error(client, url, method, headers, 'CONTRACT_IN_DELISTING')
        price = str(data.get('price'))
        market = float(price) == 0
        reduce_only = bool(data.get('reduce_only')) and not self.ignore_reduce_only
        pos = self._position(name)['size']
        if reduce_only:
            if pos == 0 or (pos > 0) == (size > 0):
                self._error(client, url, method, headers, 'INCREASE_POSITION',
                            'reduce-only order would increase the position')
            size = max(size, -pos) if size < 0 else min(size, -pos)
        self._oid += 1
        oid = str(self._oid)
        o = {'id': int(oid), 'contract': name, 'size': size, 'left': size, 'price': price,
             'tif': data.get('tif', 'gtc'), 'is_reduce_only': reduce_only, 'is_close': False,
             'is_liq': False, 'text': data.get('text') or 'api', 'fill_price': '0', 'status': 'open',
             'create_time': time.time(), 'mkfr': '0', 'tkfr': '0.0005', 'refu': 0, 'iceberg': 0,
             'user': 1}
        self.orders[oid] = o
        mode = 'fill' if market else self.fill_mode.get(name, 'rest')
        px = float(c['last_price']) if market else float(price)
        crosses = (size > 0 and px >= float(c['last_price'])) or (size < 0 and px <= float(c['last_price']))
        if mode == 'rest' and self.match_by_price and not market and crosses:
            self.fill(oid, contracts=min(abs(size), self.book_size), price=float(c['last_price']))
        elif mode == 'fill':
            self.fill(oid, price=px)
        elif mode == 'partial':
            self.fill(oid, contracts=max(1, abs(size) // 2), price=px)
        return self._order_row(o)

    def _create_price_order(self, client, url, method, headers, data):
        init = dict(data.get('initial') or {})
        trig = dict(data.get('trigger') or {})
        name = init.get('contract')
        c = self.contracts.get(name)
        if c is None:
            self._error(client, url, method, headers, 'CONTRACT_NOT_FOUND')
        last = float(c['last_price'])
        price = float(trig.get('price'))
        rule = int(trig.get('rule'))
        if rule == 1 and not price > last:       # fires when price >= trigger
            self._error(client, url, method, headers, 'AUTO_TRIGGER_PRICE_GREATE_LAST',
                        'Trigger.Price must > last_price')
        if rule == 2 and not price < last:       # fires when price <= trigger
            self._error(client, url, method, headers, 'AUTO_TRIGGER_PRICE_LESS_LAST',
                        'Trigger.Price must < last_price')
        self._pid += 1
        pid = str(self._pid)
        reduce_only = bool(init.get('reduce_only')) and not self.ignore_reduce_only
        self.price_orders[pid] = {
            'id': int(pid), 'user': 1, 'status': 'open', 'reason': '', 'trade_id': 0,
            'create_time': time.time(), 'finish_time': 0, 'is_stop_order': False, 'order_type': '',
            'trigger': {'strategy_type': 0, 'price_type': int(trig.get('price_type', 0)),
                        'price': str(trig.get('price')), 'rule': rule, 'expiration': 0},
            'initial': {'contract': name, 'size': int(init.get('size')), 'price': str(init.get('price')),
                        'tif': init.get('tif', 'gtc'), 'text': 'api', 'iceberg': 0,
                        'is_close': False, 'is_reduce_only': reduce_only, 'auto_size': ''},
            '_lag': self.price_order_lag,
        }
        return {'id': int(pid)}
