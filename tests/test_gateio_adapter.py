"""Gate.io USDT perpetual adapter (core/gateio_handler.py).

Every test drives a REAL ccxt.gateio client (the installed version) whose
HTTP layer is the simulator in gate_sim.py, so what is checked is the request
ccxt actually builds and the reply it actually parses. No network, no real
credentials, no orders.
"""
import json
import logging

import ccxt
import pytest

import gate_sim as gs
from core import exchange_errors as xerr
from core.exchange_factory import build_exchange_handler, user_exchange_id
from core.exchange_handler import ExchangeHandler
from core.gateio_handler import GateioHandler, GateVerificationError, is_trigger_id

CFG = {'exchange': 'binance', 'market_type': 'futures', 'dry_run': False,
       'risk': {'leverage': {'default': 10}, 'margin_mode': 'isolated'}}


def handler(sim=None, key=gs.GOOD_KEY, secret=gs.GOOD_SECRET, cfg=None):
    sim = sim or gs.GateSim()
    h = GateioHandler(cfg or CFG, api_key=key, api_secret=secret, user_id=7,
                      client_class=sim.client_class())
    return h, sim


def open_long(h, sim, pair='BTC/USDT', amount=0.001, price=59000):
    """A filled long entry of `amount` base units."""
    o = h.place_limit_entry(pair, 'LONG', amount, price)
    sim.fill(o['id'])
    h._positions_cache = None
    return o


# ============================================================ CONNECTION
class TestConnection:
    def test_valid_credentials_are_verified_against_the_futures_account(self):
        h, sim = handler()
        out = h.verify_connection()
        assert out == {'wallet': 1000.0, 'available': 900.0, 'markets': 7, 'trade_scope': 'confirmed',
                       'switched_mode': False}
        assert sim.calls('GET', '/futures/usdt/accounts')          # the real authenticated endpoint
        # verification changed nothing: no order, no leverage, no position mode
        assert not sim.calls('POST')
        assert sim.orders == {} and sim.price_orders == {}

    def test_invalid_credentials_are_refused_with_a_safe_message(self):
        h, _ = handler(key='not-a-key', secret='whatever-secret-123')
        with pytest.raises(GateVerificationError) as e:
            h.verify_connection()
        assert e.value.code == 'auth'
        assert 'whatever-secret-123' not in e.value.message and 'INVALID_KEY' not in e.value.message

    def test_futures_permission_missing(self):
        h, _ = handler(key=gs.NO_FUTURES_KEY)
        with pytest.raises(GateVerificationError) as e:
            h.verify_connection()
        assert e.value.code == 'futures_permission' and 'Perpetual Futures' in e.value.message

    def test_futures_account_not_opened(self):
        sim = gs.GateSim()
        sim.futures_enabled = False
        h, _ = handler(sim)
        with pytest.raises(GateVerificationError) as e:
            h.verify_connection()
        assert e.value.code == 'futures_not_enabled'

    def test_read_only_key_is_detected_without_placing_anything(self):
        h, sim = handler(key=gs.READONLY_KEY)
        with pytest.raises(GateVerificationError) as e:
            h.verify_connection()
        assert e.value.code == 'read_only' and sim.orders == {}
        probes = sim.calls('DELETE', '/futures/usdt/orders/')
        assert len(probes) == 1                                    # a cancel of a non-existent id

    def test_hedge_mode_account_is_refused(self):
        h, sim = handler(gs.GateSim(dual_mode=True))
        with pytest.raises(GateVerificationError) as e:
            h.verify_connection()
        assert e.value.code == 'hedge_mode'
        assert not sim.calls('POST', '/dual_mode')          # never switched unless asked

    def test_connect_switches_an_empty_hedge_account_to_one_way(self):
        h, sim = handler(gs.GateSim(dual_mode=True))
        out = h.verify_connection(switch_hedge=True)
        assert out['switched_mode'] is True and sim.account['in_dual_mode'] is False
        posts = sim.calls('POST', '/futures/usdt/dual_mode')
        assert len(posts) == 1
        sent = {**posts[0]['query'], **posts[0]['body']}
        assert str(sent.get('dual_mode')).lower() == 'false'
        assert sim.orders == {} and sim.price_orders == {}       # nothing placed

    def test_an_account_already_one_way_is_left_alone(self):
        h, sim = handler()
        assert h.verify_connection(switch_hedge=True)['switched_mode'] is False
        assert not sim.calls('POST', '/dual_mode')

    def test_hedge_account_with_an_open_position_is_not_switched(self):
        sim = gs.GateSim(dual_mode=True)
        sim._position('BTC_USDT')['size'] = 5
        h, _ = handler(sim)
        with pytest.raises(GateVerificationError) as e:
            h.verify_connection(switch_hedge=True)
        assert e.value.code == 'hedge_mode_open' and 'BTC/USDT' in e.value.message
        assert sim.account['in_dual_mode'] is True and not sim.calls('POST', '/dual_mode')

    def test_hedge_account_with_an_open_order_is_not_switched(self):
        sim = gs.GateSim(dual_mode=True)
        sim.orders['1'] = {'id': '1', 'contract': 'BTC_USDT', 'status': 'open', 'size': 1, 'left': 1,
                           'price': '50000', 'tif': 'gtc', 'reduce_only': False, 'is_close': False,
                           'fill_price': '0', 'text': 't-x', 'create_time': 1, 'finish_as': ''}
        h, _ = handler(sim)
        with pytest.raises(GateVerificationError) as e:
            h.verify_connection(switch_hedge=True)
        assert e.value.code in ('hedge_mode_orders', 'hedge_mode')
        assert sim.account['in_dual_mode'] is True and not sim.calls('POST', '/dual_mode')

    def test_a_key_that_cannot_trade_gets_a_clear_message(self):
        sim = gs.GateSim(dual_mode=True)
        h, _ = handler(sim, key=gs.READONLY_KEY)
        with pytest.raises(GateVerificationError) as e:
            h.verify_connection(switch_hedge=True)
        assert e.value.code == 'hedge_mode_switch' and 'one-way' in e.value.message
        assert sim.account['in_dual_mode'] is True

    def test_temporary_network_error_is_not_reported_as_a_bad_key(self):
        h, sim = handler()
        sim.inject('GET', '/futures/usdt/accounts', ccxt.RequestTimeout)
        with pytest.raises(GateVerificationError) as e:
            h.verify_connection()
        assert e.value.code == 'network'

    def test_secret_never_leaves_the_signer(self, caplog):
        """Not in any URL, body or header sent, not in any log line, and not
        in any exception text - across success and every failure path."""
        caplog.set_level(logging.DEBUG)
        h, sim = handler()
        h.verify_connection()
        h.setup_futures_symbol('BTC/USDT')
        open_long(h, sim)
        h.place_stop_loss_order('BTC/USDT', 'LONG', 0.001, 58000)
        sim.inject('POST', '/futures/usdt/orders', 'BALANCE_NOT_ENOUGH')
        h.place_limit_entry('ETH/USDT', 'LONG', 1, 2900)
        sim.inject('GET', '/futures/usdt/orders/', ccxt.NetworkError(f'boom {gs.GOOD_SECRET}'))
        h.fetch_entry_order('BTC/USDT', '1')
        sent = json.dumps([{k: r[k] for k in ('url', 'raw_body', 'headers')} for r in sim.requests])
        assert gs.GOOD_SECRET not in sent
        assert gs.GOOD_SECRET not in caplog.text
        assert gs.GOOD_KEY not in caplog.text
        assert all(r['headers'].get('SIGN') for r in sim.calls(pattern='/futures/usdt/accounts'))

    def test_testnet_uses_the_current_gate_testnet_host(self):
        """ccxt 4.2.82's sandbox host (fx-api-testnet.gateio.ws) is retired."""
        sim = gs.GateSim()
        live, _ = handler(sim)
        assert live.is_testnet() is False
        assert 'api.gateio.ws' in live._client.urls['api']['private']['futures']
        test, _ = handler(sim, cfg=dict(CFG, use_testnet=True))
        assert test.is_testnet() is True
        for scope in ('public', 'private'):
            assert test._client.urls['api'][scope]['futures'] == 'https://api-testnet.gateapi.io/api/v4'
        test.get_margin_snapshot()
        assert sim.requests[-1]['url'].startswith('https://api-testnet.gateapi.io/api/v4/futures/usdt/accounts')

    def test_a_gate_handler_never_uses_platform_env_credentials(self, monkeypatch):
        monkeypatch.setenv('GATEIO_API_KEY', 'owner-key')
        monkeypatch.setenv('GATEIO_API_SECRET', 'owner-secret')
        sim = gs.GateSim()
        h = GateioHandler(CFG, user_id=7, allow_env_fallback=True, client_class=sim.client_class())
        assert h.public_only and not h._client.apiKey
        assert h.place_limit_entry('BTC/USDT', 'LONG', 0.001, 59000) is None
        assert h.close_position('BTC/USDT', 'LONG', 0.001) is False


# =============================================================== MARKETS
class TestMarkets:
    def test_symbol_normalisation_never_resolves_to_spot(self):
        """ccxt's bare 'BTC/USDT' on Gate is the SPOT market. The base handler's
        shortcut would use it; the adapter must always pick the perpetual."""
        plain = gs.GateSim().client_class()({'options': {'defaultType': 'swap'}})
        plain.load_markets()
        assert plain.market('BTC/USDT')['type'] == 'spot'              # the trap, as installed
        h, sim = handler()
        h._client.load_markets()
        assert 'BTC/USDT' not in h._client.markets                     # the adapter never loads spot
        # ccxt 4.5.x also reads /account/detail (unified-account detection)
        assert {r['path'] for r in sim.calls('GET')} <= {'/futures/usdt/contracts', '/spot/currencies',
                                                         '/account/detail'}
        assert h.get_exchange_symbol('BTC/USDT') == 'BTC/USDT:USDT'
        assert h.get_exchange_symbol('BTC/USDT:USDT') == 'BTC/USDT:USDT'
        assert h._market('BTC/USDT')['id'] == 'BTC_USDT' and h._market('BTC/USDT')['swap']
        assert h.normalize_symbol('BTC/USDT:USDT') == 'BTC/USDT'       # back to the internal form

    def test_only_tradable_usdt_perpetuals_are_discovered(self):
        h, _ = handler()
        pairs = h.supported_pairs()
        assert 'BTC/USDT' in pairs and 'DOGE/USDT' in pairs
        assert 'DELIST/USDT' not in pairs                              # in_delisting
        assert not h.supports_symbol('1000PEPE/USDT')                  # Binance-only name
        market = {'BTC/USDT': 1, '1000PEPE/USDT': 2, 'DELIST/USDT': 3}
        assert h.tradable_market(market) == {'BTC/USDT': 1}

    def test_unknown_market_fails_closed(self):
        h, sim = handler()
        with pytest.raises(ccxt.BadSymbol):
            h._market('NOPE/USDT')
        assert h.place_limit_entry('NOPE/USDT', 'LONG', 1, 1) is None
        assert h.setup_futures_symbol('NOPE/USDT') is False
        assert not sim.calls('POST')

    def test_unreadable_market_list_offers_nothing(self):
        h, sim = handler()
        sim.inject('GET', '/futures/usdt/contracts', ccxt.NetworkError)
        assert h.tradable_market({'BTC/USDT': 1}) == {}

    @pytest.mark.parametrize('pair, base, contracts, back', [
        ('BTC/USDT', 0.00357, 35, 0.0035),          # 1 contract = 0.0001 BTC, rounded DOWN
        ('BTC/USDT', 0.0003, 3, 0.0003),            # float noise must not lose a contract
        ('ETH/USDT', 1.239, 123, 1.23),
        ('DOGE/USDT', 1234.0, 123, 1230.0),         # 1 contract = 10 DOGE
        ('PEPE/USDT', 35000000.0, 3, 30000000.0),   # 1 contract = 10,000,000 PEPE
    ])
    def test_contract_size_conversion(self, pair, base, contracts, back):
        h, _ = handler()
        assert h.to_contracts(pair, base) == contracts
        assert h.to_base(pair, contracts) == pytest.approx(back)
        assert h.rules.format_amount(pair, base) == pytest.approx(back)

    def test_tick_size_min_quantity_and_min_notional(self):
        h, _ = handler()
        assert h.rules.format_price('BTC/USDT', 59000.123) == 59000.1
        assert h.rules.format_price('DOGE/USDT', 0.1234567) == pytest.approx(0.12346)
        assert h.rules.validate_amount('DOGE/USDT', 9.0) == (False, 'amount 9.0 < min 10.0')
        assert h.rules.validate_amount('DOGE/USDT', 10.0)[0] is True
        ok, _msg, min_cost = h.rules.validate_notional('BTC/USDT', 0.00005, 60000.0)
        assert ok is False and min_cost == pytest.approx(6.0)          # one contract at the price
        assert h.rules.validate_notional('BTC/USDT', 0.0002, 60000.0)[0] is True

    def test_amount_below_one_contract_is_never_sent(self):
        h, sim = handler()
        assert h.place_limit_entry('DOGE/USDT', 'LONG', 9.99, 0.2) is None
        assert not sim.calls('POST', '/futures/usdt/orders')

    def test_format_amount_raises_for_an_unknown_market(self):
        """Returning the amount unrounded (as the Binance rules do) would make
        the orphan check treat an unmapped position as 'below one step'."""
        h, _ = handler()
        with pytest.raises(ccxt.BadSymbol):
            h.rules.format_amount('NOPE/USDT', 5)


# =============================================================== ACCOUNT
class TestAccount:
    def test_balances_come_from_the_futures_account(self):
        h, sim = handler()
        assert h.get_actual_wallet_balance() == 1000.0 and h.get_wallet_balance() == 1000.0
        assert h.get_actual_balance() == 900.0 and h.get_balance() == 900.0
        assert all(r['path'] == '/futures/usdt/accounts' for r in sim.calls('GET', 'accounts'))

    def test_margin_snapshot_has_the_same_shape_as_binance(self):
        h, _ = handler()
        snap = h.get_margin_snapshot()
        assert snap == {'wallet': 1000.0, 'available': 900.0, 'position_margin': 60.0, 'order_margin': 40.0}
        binance = ExchangeHandler.__new__(ExchangeHandler)
        binance.public_only = False
        binance.exchange = type('X', (), {'fetch_balance': staticmethod(lambda: {'info': {
            'totalWalletBalance': '1', 'availableBalance': '1', 'totalPositionInitialMargin': '0',
            'totalOpenOrderInitialMargin': '0'}})})()
        assert set(snap) == set(binance.get_margin_snapshot())

    @pytest.mark.parametrize('breakage', ['missing_field', 'zero_wallet', 'dual_mode', 'unified', 'network'])
    def test_margin_snapshot_fails_closed(self, breakage):
        sim = gs.GateSim(dual_mode=(breakage == 'dual_mode'),
                         margin_mode=(1 if breakage == 'unified' else None))
        if breakage == 'missing_field':
            del sim.account['order_margin']
        if breakage == 'zero_wallet':
            sim.account['total'] = '0'
        if breakage == 'network':
            sim.inject('GET', '/futures/usdt/accounts', ccxt.RequestTimeout, times=5)
        h, _ = handler(sim)
        with pytest.raises(Exception):
            h.get_margin_snapshot()

    def test_trading_balance_reads_do_not_raise_on_error(self):
        h, sim = handler()
        sim.inject('GET', '/futures/usdt/accounts', ccxt.NetworkError, times=2)
        assert h.get_balance() == 0.0 and h.get_wallet_balance() == 0.0

    def test_leverage_is_isolated_and_verified_from_the_reply(self):
        h, sim = handler()
        assert h.setup_futures_symbol('BTC/USDT') is True
        call = sim.calls('POST', '/positions/BTC_USDT/leverage')[0]
        assert call['query'] == {'leverage': '10'}                 # isolated: no cross_leverage_limit
        assert sim.positions['BTC_USDT']['leverage'] == '10'
        assert h.get_leverage('BTC/USDT') == 10
        h.setup_futures_symbol('BTC/USDT')
        assert len(sim.calls('POST', 'leverage')) == 1             # cached, not re-sent

    def test_leverage_not_confirmed_fails_closed(self, monkeypatch):
        h, sim = handler()
        real = sim._position_row
        monkeypatch.setattr(sim, '_position_row', lambda n: dict(real(n), leverage='3'))
        assert h.setup_futures_symbol('BTC/USDT') is False
        assert 'BTC/USDT' not in h._leverage_cache

    def test_cross_margin_reply_fails_closed(self, monkeypatch):
        h, sim = handler()
        real = sim._position_row
        monkeypatch.setattr(sim, '_position_row',
                            lambda n: dict(real(n), leverage='0', cross_leverage_limit='10'))
        assert h.setup_futures_symbol('BTC/USDT') is False

    def test_leverage_above_the_market_maximum_fails_closed(self):
        h, sim = handler()
        assert h.setup_futures_symbol('LOWLEV/USDT') is False       # max 5x, 10x configured
        assert not sim.calls('POST', 'leverage')

    def test_dual_mode_and_cross_config_fail_closed(self):
        h, _ = handler(gs.GateSim(dual_mode=True))
        assert h.setup_futures_symbol('BTC/USDT') is False
        cross = dict(CFG, risk={'leverage': {'default': 10}, 'margin_mode': 'cross'})
        h2, sim2 = handler(cfg=cross)
        assert h2.setup_futures_symbol('BTC/USDT') is False and not sim2.calls('POST')

    def test_leverage_api_error_fails_closed(self):
        h, sim = handler()
        sim.inject('POST', 'leverage', ccxt.RequestTimeout)
        assert h.setup_futures_symbol('BTC/USDT') is False

    def test_position_mode_is_never_written(self):
        h, sim = handler()
        h.ensure_one_way_position_mode()
        assert not sim.calls('POST')


# ================================================================= ENTRY
class TestEntry:
    def test_new_limit_entry_request_and_normalised_reply(self):
        h, sim = handler()
        o = h.place_limit_entry('BTC/USDT', 'LONG', 0.00357, 59000.123)
        body = sim.calls('POST', '/futures/usdt/orders')[0]['body']
        assert body == {'contract': 'BTC_USDT', 'size': 35, 'price': '59000.1'}     # not reduce-only
        assert o['id'] and o['amount'] == pytest.approx(0.0035) and o['filled'] == 0.0
        assert h.fetch_entry_order('BTC/USDT', o['id']) == ('open', 0.0, None)

    def test_short_entry_is_a_negative_size(self):
        h, sim = handler()
        h.place_limit_entry('DOGE/USDT', 'SHORT', 500, 0.21)
        assert sim.calls('POST', '/futures/usdt/orders')[0]['body']['size'] == -50

    def test_immediate_fill(self):
        sim = gs.GateSim()
        sim.fill_mode['BTC_USDT'] = 'fill'
        h, _ = handler(sim)
        o = h.place_limit_entry('BTC/USDT', 'LONG', 0.002, 59000)
        assert o['filled'] == pytest.approx(0.002)
        st, amt, avg = h.fetch_entry_order('BTC/USDT', o['id'])
        assert (st, avg) == ('closed', 59000.0) and amt == pytest.approx(0.002)

    def test_partial_fill_then_cancelled_remainder(self):
        sim = gs.GateSim()
        sim.fill_mode['BTC_USDT'] = 'partial'
        h, _ = handler(sim)
        o = h.place_limit_entry('BTC/USDT', 'LONG', 0.002, 59000)
        st, amt, _ = h.fetch_entry_order('BTC/USDT', o['id'])
        assert st == 'open' and amt == pytest.approx(0.001)
        assert h.cancel_entry_order('BTC/USDT', o['id']) is True
        st, amt, avg = h.fetch_entry_order('BTC/USDT', o['id'])
        assert st == 'closed' and amt == pytest.approx(0.001) and avg == 59000.0

    def test_cancelled_with_nothing_filled_is_gone(self):
        h, _ = handler()
        o = h.place_limit_entry('BTC/USDT', 'LONG', 0.002, 59000)
        assert h.cancel_entry_order('BTC/USDT', o['id']) is True
        assert h.fetch_entry_order('BTC/USDT', o['id']) == ('gone', 0.0, None)

    def test_only_confirmed_not_found_is_gone(self):
        h, _ = handler()
        assert h.fetch_entry_order('BTC/USDT', '424242') == ('gone', 0.0, None)

    @pytest.mark.parametrize('fault', [ccxt.RequestTimeout, ccxt.NetworkError, ccxt.RateLimitExceeded,
                                       ccxt.ExchangeNotAvailable, 'TOO_BUSY', 'INVALID_KEY',
                                       'TOO_FAST', ValueError])
    def test_temporary_fetch_error_is_unknown_never_gone(self, fault):
        h, sim = handler()
        o = h.place_limit_entry('BTC/USDT', 'LONG', 0.002, 59000)
        sim.inject('GET', '/futures/usdt/orders/', fault)
        assert h.fetch_entry_order('BTC/USDT', o['id'])[0] == 'unknown'
        assert h.fetch_entry_order('BTC/USDT', o['id'])[0] == 'open'       # still there next time

    @pytest.mark.parametrize('fault', [ccxt.RequestTimeout, ccxt.NetworkError,
                                       ccxt.ExchangeNotAvailable, 'TOO_BUSY', 'SERVER_ERROR', 'TOO_FAST'])
    def test_unknown_placement_is_reported_unknown(self, fault):
        """The order may exist: the caller keeps the row PENDING and never re-sends."""
        h, sim = handler()
        sim.inject('POST', '/futures/usdt/orders', fault)
        out = h.place_limit_entry('BTC/USDT', 'LONG', 0.002, 59000)
        assert out['error'] == 'unknown' and out['message'] in xerr.AMBIGUOUS

    @pytest.mark.parametrize('label, category', [
        ('BALANCE_NOT_ENOUGH', xerr.INSUFFICIENT_MARGIN), ('INSUFFICIENT_AVAILABLE', xerr.INSUFFICIENT_MARGIN),
        ('INVALID_PRECISION', xerr.INVALID_PRECISION), ('SIZE_TOO_SMALL', xerr.INVALID_QUANTITY),
        ('PRICE_TOO_DEVIATED', xerr.INVALID_ORDER), ('READ_ONLY', xerr.AUTHENTICATION)])
    def test_definitive_rejection_carries_only_the_internal_category(self, label, category):
        h, sim = handler()
        sim.inject('POST', '/futures/usdt/orders', label)
        out = h.place_limit_entry('BTC/USDT', 'LONG', 0.002, 59000)
        assert out == {'error': 'rejected', 'message': category}          # no raw Gate text

    def test_delisting_market_is_not_traded(self):
        h, sim = handler()
        assert h.place_limit_entry('DELIST/USDT', 'LONG', 5, 1.0) is None
        assert not sim.calls('POST', '/futures/usdt/orders')

    def test_string_sizes_from_the_current_gate_api_are_parsed(self):
        sim = gs.GateSim(string_sizes=True)
        sim.fill_mode['BTC_USDT'] = 'partial'
        h, _ = handler(sim)
        o = h.place_limit_entry('BTC/USDT', 'LONG', 0.002, 59000)
        assert h.fetch_entry_order('BTC/USDT', o['id'])[1] == pytest.approx(0.001)
        assert h.fetch_positions_cached(0)[0]['contracts'] == pytest.approx(0.001)

    def test_market_entries_are_not_supported_in_this_release(self):
        h, sim = handler()
        assert h.execute_market_buy('BTC/USDT', 0.001) is None
        assert h.execute_trade('LONG', 'BTC/USDT', {}, {'close': 1}) is None
        with pytest.raises(NotImplementedError):
            h.exchange.create_order('BTC/USDT:USDT', 'market', 'buy', 1)
        assert not sim.calls('POST')


# ============================================================ PROTECTION
class TestProtection:
    def test_stop_loss_is_a_reduce_only_closing_trigger_order(self):
        h, sim = handler()
        open_long(h, sim)
        sl = h.place_stop_loss_order('BTC/USDT', 'LONG', 0.001, 58000.04)
        assert is_trigger_id(sl)
        body = sim.calls('POST', '/futures/usdt/price_orders')[0]['body']
        assert body['initial'] == {'contract': 'BTC_USDT', 'size': -10, 'price': '0', 'tif': 'ioc',
                                   'reduce_only': True}
        assert body['trigger'] == {'strategy_type': 0, 'price_type': 0, 'price': '58000', 'rule': 2}
        st = h.fetch_order_status(sl, 'BTC/USDT')
        assert st['status'] == 'open' and st['reduce_only'] is True

    def test_take_profit_is_a_reduce_only_closing_trigger_order(self):
        h, sim = handler()
        open_long(h, sim)
        tp = h.place_take_profit_order('BTC/USDT', 'LONG', 0.001, 63000)
        body = sim.calls('POST', '/futures/usdt/price_orders')[0]['body']
        assert body['initial']['size'] == -10 and body['initial']['reduce_only'] is True
        assert body['trigger']['rule'] == 1 and body['trigger']['price'] == '63000'
        assert h.fetch_order_status(tp, 'BTC/USDT')['status'] == 'open'

    def test_short_position_protection_is_mirrored(self):
        h, sim = handler()
        o = h.place_limit_entry('DOGE/USDT', 'SHORT', 500, 0.21)
        sim.fill(o['id'])
        h.place_stop_loss_order('DOGE/USDT', 'SHORT', 500, 0.25)
        h.place_take_profit_order('DOGE/USDT', 'SHORT', 500, 0.15)
        sl, tp = [r['body'] for r in sim.calls('POST', '/futures/usdt/price_orders')]
        assert (sl['initial']['size'], sl['trigger']['rule']) == (50, 1)      # buy back as price rises
        assert (tp['initial']['size'], tp['trigger']['rule']) == (50, 2)      # buy back as price falls
        assert sl['initial']['reduce_only'] and tp['initial']['reduce_only']

    def test_trigger_ids_cannot_collide_with_regular_order_ids(self):
        h, sim = handler()
        open_long(h, sim)
        sl = h.place_stop_loss_order('BTC/USDT', 'LONG', 0.001, 58000)
        raw = sl[len('trg-'):]
        sim.orders[raw] = {'id': int(raw), 'contract': 'BTC_USDT', 'size': 5, 'left': 5, 'price': '1',
                           'status': 'open', 'fill_price': '0', 'is_reduce_only': False}
        assert h.fetch_order_status(sl, 'BTC/USDT')['reduce_only'] is True     # the trigger order
        assert h.cancel_order(sl, 'BTC/USDT') is True
        assert sim.orders[raw]['status'] == 'open'                             # regular one untouched
        assert sim.price_orders[raw]['status'] == 'finished'

    def test_fired_stop_closes_the_position_and_reads_closed(self):
        h, sim = handler()
        open_long(h, sim)
        sl = h.place_stop_loss_order('BTC/USDT', 'LONG', 0.001, 58000)
        sim.trigger(sl[4:])
        assert h.fetch_order_status(sl, 'BTC/USDT')['status'] == 'closed'
        assert h.fetch_positions_cached(0) == []

    def test_a_trigger_without_a_position_cannot_open_exposure(self):
        """Reduce-only: when the position is already gone the order fails
        instead of opening the opposite side."""
        h, sim = handler()
        open_long(h, sim)
        tp = h.place_take_profit_order('BTC/USDT', 'LONG', 0.001, 63000)
        assert h.close_position('BTC/USDT', 'LONG', 0.001)
        sim.trigger(tp[4:])
        assert sim.positions['BTC_USDT']['size'] == 0
        assert h.fetch_order_status(tp, 'BTC/USDT')['status'] == 'stale'

    def test_an_order_gate_did_not_mark_reduce_only_is_cancelled_and_refused(self):
        h, sim = handler()
        open_long(h, sim)
        sim.ignore_reduce_only = True
        assert h.place_stop_loss_order('BTC/USDT', 'LONG', 0.001, 58000) is None
        assert [p['status'] for p in sim.price_orders.values()] == ['finished']     # cancelled again
        assert sim.calls('DELETE', '/futures/usdt/price_orders/')

    @pytest.mark.parametrize('status, finish, expect', [
        ('open', '', 'open'), ('finished', 'succeeded', 'closed'), ('finished', 'cancelled', 'stale'),
        ('finished', 'failed', 'stale'), ('finished', 'expired', 'stale'), ('invalid', '', 'stale'),
        ('inactive', '', 'unknown'), ('finished', 'something_new', 'unknown'), ('', '', 'unknown')])
    def test_trigger_state_mapping(self, status, finish, expect):
        h, sim = handler()
        open_long(h, sim)
        sl = h.place_stop_loss_order('BTC/USDT', 'LONG', 0.001, 58000)
        sim.price_orders[sl[4:]].update(status=status, finish_as=finish)
        assert h.fetch_order_status(sl, 'BTC/USDT')['status'] == expect

    def test_missing_trigger_order_is_gone_only_when_gate_says_so(self):
        h, sim = handler()
        assert h.fetch_order_status('trg-999', 'BTC/USDT') == {'status': 'gone'}    # AUTO_ORDER_NOT_FOUND
        sim.inject('GET', '/futures/usdt/price_orders/', ccxt.RequestTimeout)
        assert h.fetch_order_status('trg-999', 'BTC/USDT') == {'status': 'unknown'}
        sim.inject('GET', '/futures/usdt/price_orders/', 'TOO_BUSY')
        assert h.fetch_order_status('trg-999', 'BTC/USDT') == {'status': 'unknown'}

    def test_auto_order_not_found_is_recognised_though_ccxt_does_not_know_the_label(self):
        exc = ccxt.ExchangeError('gateio {"label": "AUTO_ORDER_NOT_FOUND", "message": "x"}')
        assert not isinstance(exc, ccxt.OrderNotFound)
        assert xerr.is_order_not_found(exc, 'gateio') is True

    @pytest.mark.parametrize('fault', [ccxt.RequestTimeout, 'AUTO_TRIGGER_PRICE_LESS_LAST',
                                       'BALANCE_NOT_ENOUGH', 'READ_ONLY'])
    def test_failed_placement_returns_none(self, fault):
        h, sim = handler()
        open_long(h, sim)
        sim.inject('POST', '/futures/usdt/price_orders', fault)
        assert h.place_stop_loss_order('BTC/USDT', 'LONG', 0.001, 58000) is None

    def test_stop_on_the_wrong_side_of_the_market_is_rejected_by_gate(self):
        h, sim = handler()
        open_long(h, sim)
        assert h.place_stop_loss_order('BTC/USDT', 'LONG', 0.001, 61000) is None    # above last 60000

    def test_unified_create_order_is_not_relied_on_for_trigger_orders(self):
        """Why the adapter builds the price-order request itself: ccxt 4.2.82
        cannot build a MARKET trigger order at all (it raises before sending).
        Newer builds (4.5.x) can; the adapter's own request is the same on
        both, which is what the other tests in this class pin down."""
        h, sim = handler()
        open_long(h, sim)
        try:
            h._client.create_order('BTC/USDT:USDT', 'market', 'sell', 10, None,
                                   {'stopLossPrice': 58000, 'reduceOnly': True})
        except ccxt.InvalidOrder:
            assert not sim.calls('POST', '/futures/usdt/price_orders')
            assert tuple(int(x) for x in ccxt.__version__.split('.')[:2]) < (4, 3)
        else:
            body = sim.calls('POST', '/futures/usdt/price_orders')[0]['body']
            assert body['initial']['reduce_only'] is True and int(body['initial']['size']) == -10


# ============================================================== POSITION
class TestPositions:
    def test_open_position_is_normalised_to_base_units(self):
        h, sim = handler()
        open_long(h, sim, 'DOGE/USDT', 500, 0.19)
        p = h.fetch_positions_cached(0)[0]
        assert h.normalize_symbol(p['symbol']) == 'DOGE/USDT'
        assert p['contracts'] == 500.0 and p['side'] == 'long' and p['gate_contracts'] == 50.0
        assert float(p['info']['positionAmt']) == 500.0

    def test_short_position_is_signed(self):
        h, sim = handler()
        o = h.place_limit_entry('DOGE/USDT', 'SHORT', 500, 0.21)
        sim.fill(o['id'])
        p = h.fetch_positions_cached(0)[0]
        assert p['side'] == 'short' and float(p['info']['positionAmt']) == -500.0

    def test_flat_positions_are_not_reported(self):
        h, sim = handler()
        h.setup_futures_symbol('BTC/USDT')              # Gate lists the zero-size position row
        assert sim.positions and h.fetch_positions_cached(0) == []

    def test_dual_mode_position_fails_closed(self):
        h, sim = handler()
        open_long(h, sim)
        sim.positions['BTC_USDT']['mode'] = 'dual_long'
        with pytest.raises(RuntimeError):
            h.fetch_positions_cached(0)

    def test_untracked_positions_use_the_normalised_fields(self):
        h, sim = handler()
        open_long(h, sim, 'DOGE/USDT', 500, 0.19)
        assert h.get_untracked_positions({'DOGE/USDT'}) == []
        out = h.get_untracked_positions(set())
        assert out[0]['amount'] == 500.0 and out[0]['notional'] == pytest.approx(100.0)


# ========================================================== CANCEL / CLOSE
class TestCancelClose:
    def test_pending_cancellation(self):
        h, sim = handler()
        o = h.place_limit_entry('BTC/USDT', 'LONG', 0.002, 59000)
        assert h.cancel_entry_order('BTC/USDT', o['id']) is True
        assert sim.orders[o['id']]['finish_as'] == 'cancelled'

    def test_cancel_failure_is_reported_not_assumed(self):
        h, sim = handler()
        o = h.place_limit_entry('BTC/USDT', 'LONG', 0.002, 59000)
        sim.inject('DELETE', '/futures/usdt/orders/', ccxt.RequestTimeout)
        assert h.cancel_entry_order('BTC/USDT', o['id']) is False
        assert h.fetch_entry_order('BTC/USDT', o['id'])[0] == 'open'

    def test_reduce_only_market_close(self):
        h, sim = handler()
        open_long(h, sim, amount=0.003)
        assert h.close_position('BTC/USDT', 'LONG', 0.003)
        body = sim.calls('POST', '/futures/usdt/orders')[-1]['body']
        body['price'] = str(body['price'])                 # 0 on ccxt 4.2.x, '0' on 4.5.x
        assert body == {'contract': 'BTC_USDT', 'size': -30, 'price': '0', 'reduce_only': True, 'tif': 'ioc'}
        assert h.fetch_positions_cached(0) == []

    def test_close_can_never_open_the_other_side(self):
        """A recorded size larger than the real position is clipped by reduce-only."""
        h, sim = handler()
        open_long(h, sim, amount=0.001)
        assert h.close_position('BTC/USDT', 'LONG', 0.005)
        assert sim.positions['BTC_USDT']['size'] == 0

    def test_close_with_no_position_fails_without_creating_exposure(self):
        h, sim = handler()
        assert h.close_position('BTC/USDT', 'LONG', 0.001) is False
        assert sim.positions.get('BTC_USDT', {'size': 0})['size'] == 0

    def test_close_error_returns_false(self):
        h, sim = handler()
        open_long(h, sim)
        sim.inject('POST', '/futures/usdt/orders', ccxt.RequestTimeout)
        assert h.close_position('BTC/USDT', 'LONG', 0.001) is False

    def test_protective_cleanup_cancels_the_trigger_order(self):
        h, sim = handler()
        open_long(h, sim)
        tp = h.place_take_profit_order('BTC/USDT', 'LONG', 0.001, 63000)
        assert h.cancel_order(tp, 'BTC/USDT') is True
        assert h.fetch_order_status(tp, 'BTC/USDT')['status'] == 'stale'
        assert h.cancel_order(tp, 'BTC/USDT') is False                 # already gone: not "cancelled"


# ====================================================== ACCOUNT LISTINGS
class TestAccountListings:
    def test_open_orders_and_trigger_orders_for_reconciliation(self):
        h, sim = handler()
        o = h.place_limit_entry('DOGE/USDT', 'LONG', 500, 0.19)
        open_long(h, sim)
        sl = h.place_stop_loss_order('BTC/USDT', 'LONG', 0.001, 58000)
        regular = h.fetch_account_open_orders()
        assert [(x['id'], h.normalize_symbol(x['symbol']), x['side'], x['type'], x['amount'], x['reduceOnly'])
                for x in regular] == [(o['id'], 'DOGE/USDT', 'buy', 'limit', 500.0, False)]
        trig = h.fetch_account_trigger_orders()
        assert trig == [{'algoId': sl, 'symbol': 'BTC/USDT:USDT', 'side': 'sell', 'quantity': 0.001,
                         'orderType': 'trigger'}]

    def test_the_client_view_answers_in_engine_units(self):
        h, sim = handler()
        o = h.place_limit_entry('DOGE/USDT', 'LONG', 500, 0.19)
        rows = h.exchange.fetch_open_orders('DOGE/USDT')
        assert [(r['id'], r['side'], r['type'], r['amount'], r['price']) for r in rows] == \
               [(o['id'], 'buy', 'limit', 500.0, 0.19)]
        sim.fill(o['id'])
        fills = h.exchange.fetch_my_trades('DOGE/USDT', limit=20)
        assert [(f['side'], f['amount'], f['price']) for f in fills] == [('buy', 500.0, 0.19)]

    def test_a_full_page_cannot_be_trusted_and_raises(self, monkeypatch):
        h, _ = handler()
        monkeypatch.setattr(h._client, 'fetch_open_orders', lambda *a, **k: [{}] * 100)
        with pytest.raises(RuntimeError):
            h.fetch_account_open_orders()
        with pytest.raises(RuntimeError):
            h.fetch_account_trigger_orders()


# ==================================================== ERROR NORMALISATION
class TestErrors:
    @pytest.mark.parametrize('exc, category', [
        (ccxt.AuthenticationError('x'), xerr.AUTHENTICATION), (ccxt.PermissionDenied('x'), xerr.AUTHENTICATION),
        (ccxt.InsufficientFunds('x'), xerr.INSUFFICIENT_MARGIN), (ccxt.InvalidOrder('x'), xerr.INVALID_ORDER),
        (ccxt.OrderNotFound('x'), xerr.ORDER_NOT_FOUND), (ccxt.RateLimitExceeded('x'), xerr.RATE_LIMIT),
        (ccxt.DDoSProtection('x'), xerr.RATE_LIMIT), (ccxt.RequestTimeout('x'), xerr.NETWORK),
        (ccxt.NetworkError('x'), xerr.NETWORK), (ccxt.ExchangeNotAvailable('x'), xerr.EXCHANGE_UNAVAILABLE),
        (ccxt.OnMaintenance('x'), xerr.EXCHANGE_UNAVAILABLE), (ccxt.ExchangeError('x'), xerr.UNKNOWN),
        (ValueError('x'), xerr.UNKNOWN)])
    def test_exception_classes(self, exc, category):
        assert xerr.classify_exchange_error(exc, 'gateio') == category
        assert xerr.classify_exchange_error(exc, 'binance') == category

    @pytest.mark.parametrize('label, category', [
        ('INVALID_KEY', xerr.AUTHENTICATION), ('INVALID_SIGNATURE', xerr.AUTHENTICATION),
        ('READ_ONLY', xerr.AUTHENTICATION), ('FORBIDDEN', xerr.AUTHENTICATION),
        ('BALANCE_NOT_ENOUGH', xerr.INSUFFICIENT_MARGIN), ('INSUFFICIENT_AVAILABLE', xerr.INSUFFICIENT_MARGIN),
        ('INVALID_PRECISION', xerr.INVALID_PRECISION),
        ('SIZE_TOO_SMALL', xerr.INVALID_QUANTITY), ('SIZE_TOO_LARGE', xerr.INVALID_QUANTITY),
        ('PRICE_TOO_DEVIATED', xerr.INVALID_ORDER), ('INCREASE_POSITION', xerr.INVALID_ORDER),
        ('ORDER_NOT_FOUND', xerr.ORDER_NOT_FOUND), ('AUTO_ORDER_NOT_FOUND', xerr.ORDER_NOT_FOUND),
        ('TOO_FAST', xerr.RATE_LIMIT), ('TOO_MANY_REQUESTS', xerr.RATE_LIMIT),
        ('TOO_BUSY', xerr.EXCHANGE_UNAVAILABLE), ('SERVER_ERROR', xerr.EXCHANGE_UNAVAILABLE),
        ('INTERNAL', xerr.EXCHANGE_UNAVAILABLE), ('SOMETHING_NEW', xerr.UNKNOWN)])
    def test_gate_labels_through_the_real_ccxt_error_path(self, label, category):
        h, sim = handler()
        sim.inject('GET', '/futures/usdt/orders/', label)
        with pytest.raises(Exception) as e:
            h._client.fetch_order('1', 'BTC/USDT:USDT')
        assert xerr.classify_exchange_error(e.value, 'gateio') == category

    def test_safe_messages_never_contain_exchange_text(self):
        for category in xerr.CATEGORIES:
            msg = xerr.safe_error_message(category, 'Gate.io')
            assert 'Gate.io' in msg and 'label' not in msg and '{' not in msg

    def test_every_category_the_spec_names_exists(self):
        assert set(xerr.CATEGORIES) >= {'authentication', 'insufficient_margin', 'invalid_precision',
                                        'invalid_quantity', 'invalid_order', 'order_not_found',
                                        'rate_limit', 'network', 'exchange_unavailable'}


# ================================================ TESTNET VALIDATION SCRIPT
class TestTestnetValidationScript:
    """tools/gateio_testnet_validate.py, rehearsed against the simulator so the
    script itself is known to run before it meets Gate's testnet."""

    def _run(self, sim, **cfg):
        import importlib.util
        import pathlib
        path = pathlib.Path(__file__).resolve().parents[1] / 'tools' / 'gateio_testnet_validate.py'
        spec = importlib.util.spec_from_file_location('gateio_testnet_validate', path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        h, _ = handler(sim, cfg=dict(CFG, use_testnet=True, **cfg))
        lines = []
        mod.guard_testnet_only(h)
        rep = mod.run_validation(h, 'BTC/USDT', report=mod.Report(out=lines.append), wait_s=0.0)
        return mod, rep, lines

    def test_every_check_passes_on_a_gate_that_behaves_as_documented(self):
        sim = gs.GateSim()
        sim.match_by_price, sim.book_size = True, 3
        mod, rep, lines = self._run(sim)
        assert rep.failed == [] and rep.inconclusive == [], ' | '.join(lines)
        assert len(rep.rows) >= 40
        # it cleaned up after itself
        assert sim.positions['BTC_USDT']['size'] == 0
        assert not [o for o in sim.orders.values() if o['status'] == 'open']
        assert not [p for p in sim.price_orders.values() if p['status'] == 'open']
        assert gs.GOOD_SECRET not in ' | '.join(lines)

    def test_a_misbehaving_gate_is_reported_as_failed(self):
        sim = gs.GateSim()
        sim.match_by_price, sim.book_size = True, 3
        sim.ignore_reduce_only = True
        mod, rep, lines = self._run(sim)
        assert any(r[0].startswith('9.1') for r in rep.failed)
        assert sim.positions['BTC_USDT']['size'] == 0            # still flattened in cleanup

    def test_a_bad_key_stops_at_the_first_check(self):
        import importlib.util
        import pathlib
        sim = gs.GateSim()
        path = pathlib.Path(__file__).resolve().parents[1] / 'tools' / 'gateio_testnet_validate.py'
        spec = importlib.util.spec_from_file_location('gateio_testnet_validate', path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        h, _ = handler(sim, key='bad', cfg=dict(CFG, use_testnet=True))
        rep = mod.run_validation(h, 'BTC/USDT', report=mod.Report(out=lambda s: None), wait_s=0.0)
        assert len(rep.rows) == 1 and rep.failed and not sim.calls('POST')

    def test_the_guard_refuses_a_mainnet_client(self):
        import importlib.util
        import pathlib
        path = pathlib.Path(__file__).resolve().parents[1] / 'tools' / 'gateio_testnet_validate.py'
        spec = importlib.util.spec_from_file_location('gateio_testnet_validate', path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mainnet, _ = handler()
        with pytest.raises(SystemExit):
            mod.guard_testnet_only(mainnet)
        test, _ = handler(cfg=dict(CFG, use_testnet=True))
        mod.guard_testnet_only(test)
        with pytest.raises(SystemExit):
            test._client.fetch('https://api.gateio.ws/api/v4/futures/usdt/accounts')


# ================================================================ FACTORY
class TestFactory:
    def test_binance_still_gets_the_original_handler(self, monkeypatch):
        import core.exchange_handler as eh

        class FakeBinance:
            def __init__(self, cfg):
                self.cfg, self.apiKey = cfg, cfg.get('apiKey')
            def check_required_credentials(self):
                return True
        monkeypatch.setattr(eh.ccxt, 'binance', FakeBinance)
        h = build_exchange_handler(dict(CFG), api_key='k', api_secret='s', user_id=1, allow_env_fallback=False)
        assert type(h) is ExchangeHandler and h.exchange_id == 'binance'
        assert h.exchange.cfg['options'] == {'defaultType': 'future'}

    def test_gateio_gets_the_adapter(self):
        sim = gs.GateSim()
        h = build_exchange_handler(dict(CFG), 'gateio', api_key=gs.GOOD_KEY, api_secret=gs.GOOD_SECRET,
                                   user_id=1, client_class=sim.client_class())
        assert isinstance(h, GateioHandler) and h.exchange_id == 'gateio'
        assert h._client.options['defaultType'] == 'swap'

    def test_user_exchange_comes_from_the_registry(self):
        class DB:
            def __init__(self, v):
                self.v = v
            def get_meta(self, key):
                assert key == 'excred:5'
                return self.v
        assert user_exchange_id(DB('{"x":"gateio","fp":"abc"}'), 5, 'binance') == 'gateio'
        assert user_exchange_id(DB(None), 5, 'binance') == 'binance'       # legacy key: platform exchange
        assert user_exchange_id(DB('not json'), 5, 'binance') == 'binance'


# ====================================== LEVERAGE VERIFICATION (2026-10-02 regression)
# The payload Gate.io really returned for BNB_USDT after a SUCCESSFUL isolated
# 10x set. The old verifier rejected it because cross_leverage_limit was '75',
# so setup_futures_symbol() reported "did not confirm isolated 10x" and the
# canary refused to place its order. cross_leverage_limit is the leverage that
# would apply IF the position were on cross margin; Gate keeps it at the
# contract's default and it says nothing about the current margin mode.
REAL_BNB_POSITION = {
    'contract': 'BNB_USDT', 'size': '0', 'leverage': '10',
    'cross_leverage_limit': '75', 'mode': 'single', 'pos_margin_mode': 'isolated',
    'leverage_max': '75', 'margin': '0', 'risk_limit': '10000000',
    'entry_price': '0', 'mark_price': '770.1', 'update_time': '1790880876',
}


class TestLeverageConfirmation:
    def test_the_payload_gate_really_sent_is_accepted(self):
        assert GateioHandler._leverage_confirmed(REAL_BNB_POSITION, 10) is True

    def test_the_old_rule_was_what_rejected_it(self):
        """Documents the defect so it cannot return: the only reason the real
        payload failed was a cross_leverage_limit of 75."""
        assert float(REAL_BNB_POSITION['cross_leverage_limit']) != 0
        assert GateioHandler._leverage_confirmed(REAL_BNB_POSITION, 10) is True

    @pytest.mark.parametrize('cross', ['0', '75', '125', '', None, 'nonsense'])
    def test_cross_leverage_limit_never_decides_the_verdict(self, cross):
        assert GateioHandler._leverage_confirmed(
            dict(REAL_BNB_POSITION, cross_leverage_limit=cross), 10) is True

    def test_leverage_zero_is_cross_margin_and_fails(self):
        assert GateioHandler._leverage_confirmed(dict(REAL_BNB_POSITION, leverage='0'), 10) is False
        # even when the caller asks for 0, which is never a valid isolated request
        assert GateioHandler._leverage_confirmed(dict(REAL_BNB_POSITION, leverage='0'), 0) is False

    def test_pos_margin_mode_cross_fails_despite_a_matching_leverage(self):
        assert GateioHandler._leverage_confirmed(
            dict(REAL_BNB_POSITION, pos_margin_mode='cross'), 10) is False

    @pytest.mark.parametrize('mode', ['dual_long', 'dual_short'])
    def test_dual_hedge_mode_fails(self, mode):
        assert GateioHandler._leverage_confirmed(dict(REAL_BNB_POSITION, mode=mode), 10) is False

    def test_a_list_reply_is_dual_mode_and_fails(self):
        assert GateioHandler._leverage_confirmed([REAL_BNB_POSITION, REAL_BNB_POSITION], 10) is False
        assert GateioHandler._leverage_confirmed(None, 10) is False

    @pytest.mark.parametrize('lev', ['5', '20', '9.9', '', None, 'x'])
    def test_the_wrong_leverage_fails(self, lev):
        assert GateioHandler._leverage_confirmed(dict(REAL_BNB_POSITION, leverage=lev), 10) is False

    def test_a_MISSING_pos_margin_mode_is_accepted_deliberately(self):
        """Defined behaviour: older Gate replies omit the field, and a leverage
        above zero already means isolated, so absence is not a contradiction.
        A field that is present and says otherwise still fails."""
        without = {k: v for k, v in REAL_BNB_POSITION.items() if k != 'pos_margin_mode'}
        assert 'pos_margin_mode' not in without
        assert GateioHandler._leverage_confirmed(without, 10) is True
        assert GateioHandler._leverage_confirmed(dict(without, pos_margin_mode=''), 10) is True
        assert GateioHandler._leverage_confirmed(dict(without, pos_margin_mode=None), 10) is True
        assert GateioHandler._leverage_confirmed(dict(without, pos_margin_mode='cross'), 10) is False

    @pytest.mark.parametrize('value', ['isolated', 'ISOLATED', ' Isolated '])
    def test_pos_margin_mode_is_compared_loosely(self, value):
        assert GateioHandler._leverage_confirmed(
            dict(REAL_BNB_POSITION, pos_margin_mode=value), 10) is True

    def test_the_simulator_now_sends_the_real_payload_shape(self):
        h, sim = handler()
        assert h.setup_futures_symbol('DOGE/USDT') is True
        row = sim._position_row('DOGE_USDT')
        assert row['leverage'] == '10' and row['mode'] == 'single'
        assert row['pos_margin_mode'] == 'isolated'
        assert row['cross_leverage_limit'] == '75', 'the cross default must survive an isolated set'

    def test_setting_cross_explicitly_still_moves_the_cross_limit(self):
        h, sim = handler()
        h._client.set_leverage(10, 'DOGE/USDT:USDT', {'marginMode': 'cross'})
        row = sim._position_row('DOGE_USDT')
        assert row['leverage'] == '0' and row['cross_leverage_limit'] == '10'
        assert row['pos_margin_mode'] == 'cross'
        assert GateioHandler._leverage_confirmed(row, 10) is False
