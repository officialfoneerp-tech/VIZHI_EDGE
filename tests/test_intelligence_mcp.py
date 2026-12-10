"""Security and functional tests for the read-only intelligence MCP server."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from database.db_handler import DBHandler
from database.models import Trade
from intelligence_mcp.server import (IntelligenceServer, Rate, bounded,
                                     handle, redact, tool_list)


class FakeMarket:
    def __init__(self):
        self.calls = []

    def _env(self, data, source='fake:market', exchange='binance'):
        return {'source': source, 'exchange': exchange,
                'timestamp': datetime.now(timezone.utc).isoformat(),
                'freshness': {'as_of': datetime.now(timezone.utc).isoformat(),
                              'age_s': 0.0},
                'data': data}

    def ohlcv(self, exchange, symbol, timeframe='1h', limit=200):
        self.calls.append(('ohlcv', exchange, symbol))
        now = int(datetime.now(timezone.utc).timestamp() * 1000)
        rows = []
        for i in range(limit):
            px = 100 + i * 0.1
            rows.append({'ts': now - (limit - i) * 3600_000,
                         'open': px, 'high': px + 0.2, 'low': px - 0.2,
                         'close': px + 0.05, 'volume': 10.0})
        return self._env(rows, exchange=exchange)

    def ticker(self, exchange, symbol):
        self.calls.append(('ticker', exchange, symbol))
        return self._env({'symbol': symbol, 'last': 100.0}, exchange=exchange)

    def order_book(self, exchange, symbol, limit=20):
        self.calls.append(('book', exchange, symbol))
        return self._env({'best_bid': 99.9, 'best_ask': 100.1,
                          'spread_bps': 20.0}, exchange=exchange)

    def trades(self, exchange, symbol, limit=200):
        self.calls.append(('trades', exchange, symbol))
        return self._env({'taker_buy_ratio': 0.55, 'imbalance': 0.1},
                         exchange=exchange)


@pytest.fixture()
def server(tmp_path):
    path = tmp_path / 'mcp.db'
    db = DBHandler(f'sqlite:///{path}')
    uid = db.create_user('mcp@test.local', 'password-a1', 'MCP')['user_id']
    db.update_user_settings(uid, paper_mode=True, strategy_mode='adaptive')
    row = db.log_trade({'user_id': uid, 'pair': 'WIF/USDT', 'side': 'SHORT',
                        'entry_price': 1.0, 'amount': 10.0,
                        'stop_loss': 1.1, 'take_profit': 0.8,
                        'strategy': 'adaptive', 'is_paper': True,
                        'exchange': 'binance', 'status': 'OPEN'})
    tid = int(row['id'])
    s = db.get_session()
    try:
        t = s.query(Trade).filter_by(id=tid).one()
        t.status = 'CLOSED'
        t.exit_time = datetime.now(timezone.utc)
        t.pnl = 1.0
        t.fees = 0.05
        s.commit()
    finally:
        db.Session.remove()
    db.record_paper_funding({
        'user_id': uid, 'trade_id': tid, 'strategy': 'adaptive',
        'pair': 'WIF/USDT', 'side': 'SHORT', 'settlement_ms': 1,
        'rate': 0.001, 'notional': 100.0, 'amount': 0.1,
        'mark_source': 'venue_mark', 'venue': 'binance-usdm',
        'settlement_id': f'{tid}:1'})
    db.upsert_funding_coverage({
        'user_id': uid, 'strategy': 'adaptive', 'venue': 'binance-usdm',
        'pair': 'WIF/USDT', 'status': 'complete', 'reason': None,
        'checked_ms': int(datetime.now(timezone.utc).timestamp() * 1000),
        'expected': 1, 'booked': 1})
    db.Session.remove()
    db.engine.dispose()
    srv = IntelligenceServer(db_path=str(path), owner_token='owner-token',
                             allowed_users='1', market=FakeMarket())
    srv.test_uid = uid
    return srv


def test_initialize_and_tool_list(server):
    init = handle(server, {'jsonrpc': '2.0', 'id': 1, 'method': 'initialize',
                           'params': {'protocolVersion': '2025-06-18',
                                      'capabilities': {}, 'clientInfo':
                                          {'name': 't', 'version': '1'}}})
    assert init['result']['protocolVersion'] == '2025-06-18'
    assert init['result']['capabilities']['tools'] is not None
    tools = tool_list()
    names = {t['name'] for t in tools}
    for required in ('engine_health', 'paper_performance', 'positions',
                     'signal_diagnostics', 'funding_reconciliation',
                     'market_data', 'open_interest', 'funding_rates',
                     'liquidity', 'order_flow', 'historical_replay',
                     'market_regime', 'resource_usage', 'git_release'):
        assert required in names
    assert not any(x in names for x in ('sql', 'shell', 'trade', 'withdraw'))
    assert all(t['annotations']['readOnlyHint'] for t in tools)


def test_owner_auth_rejects_wrong_call_token(server):
    resp = handle(server, {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
                           'params': {'name': 'paper_performance',
                                      'arguments': {},
                                      '_meta': {'owner_token': 'wrong'}}})
    assert resp['error']['code'] == -32001


def test_tenant_isolation(server):
    resp = handle(server, {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call',
                           'params': {'name': 'paper_performance',
                                      'arguments': {'user_id': 999}}})
    assert resp['result']['isError'] is True
    assert 'tenant' in resp['result']['structuredContent']['data']['error']


def test_paper_performance_and_funding_include_provenance(server):
    resp = handle(server, {'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call',
                           'params': {'name': 'paper_performance',
                                      'arguments': {}}})
    doc = resp['result']['structuredContent']
    assert doc['source'] and doc['timestamp'] and doc['freshness']
    assert doc['data'][0]['strategy'] == 'adaptive'
    assert doc['data'][0]['funding'] == pytest.approx(0.1)
    resp = handle(server, {'jsonrpc': '2.0', 'id': 5, 'method': 'tools/call',
                           'params': {'name': 'funding_reconciliation',
                                      'arguments': {}}})
    doc = resp['result']['structuredContent']
    assert doc['data']['ledger_total'] == pytest.approx(0.1)
    assert doc['data']['coverage'][0]['status'] == 'complete'


def test_market_tools_are_read_only_and_have_provenance(server):
    for name, args in (
            ('market_data', {'exchange': 'binance', 'symbol': 'BTC/USDT:USDT'}),
            ('market_ticker', {'exchange': 'gateio', 'symbol': 'BTC/USDT:USDT'}),
            ('liquidity', {'exchange': 'binance', 'symbol': 'BTC/USDT:USDT'}),
            ('order_flow', {'exchange': 'binance', 'symbol': 'BTC/USDT:USDT'}),
            ('market_regime', {'exchange': 'binance', 'symbol': 'BTC/USDT:USDT'})):
        resp = handle(server, {'jsonrpc': '2.0', 'id': 6, 'method': 'tools/call',
                               'params': {'name': name, 'arguments': args}})
        assert resp['result']['isError'] is False, resp
        doc = resp['result']['structuredContent']
        assert doc['source'] and doc['timestamp'] and doc['freshness']
        assert doc['exchange'] == args['exchange']
    assert server.market.calls


def test_replay_cached_only_never_fetches_network(server):
    resp = handle(server, {'jsonrpc': '2.0', 'id': 7, 'method': 'tools/call',
                           'params': {'name': 'historical_replay',
                                      'arguments': {'pairs': ['NOPE/USDT'],
                                                    'bars': 500,
                                                    'cached_only': True}}})
    doc = resp['result']['structuredContent']
    assert doc['data']['NOPE/USDT:USDT']['status'] == 'DATA_NOT_CACHED'


def test_rate_limit_and_unknown_tool(server):
    server.rate = Rate(limit=1)
    first = handle(server, {'jsonrpc': '2.0', 'id': 8, 'method': 'tools/call',
                            'params': {'name': 'paper_performance',
                                       'arguments': {}}})
    second = handle(server, {'jsonrpc': '2.0', 'id': 9, 'method': 'tools/call',
                             'params': {'name': 'paper_performance',
                                        'arguments': {}}})
    assert first['result']['isError'] is False
    assert second['result']['isError'] is True
    unknown = handle(server, {'jsonrpc': '2.0', 'id': 10,
                              'method': 'tools/call',
                              'params': {'name': 'sql', 'arguments': {}}})
    assert unknown['result']['isError'] is True


def test_redaction_and_bounded_output():
    out = redact({'api_key': 'x', 'nested': {'token': 'y', 'ok': 1},
                  'authorization': 'Bearer z'})
    assert out['api_key'] == '<redacted>'
    assert out['nested']['token'] == '<redacted>'
    assert out['nested']['ok'] == 1
    assert out['authorization'] == '<redacted>'
    big = {'data': 'x' * 1000, 'source': 's'}
    assert bounded(big, max_bytes=100)['truncated'] is True


def test_database_is_opened_read_only(server):
    assert server.db().read_only is True
