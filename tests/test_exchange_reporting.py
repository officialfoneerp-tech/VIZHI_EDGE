"""Exchange-agnostic trade reporting: ONE Telegram path, both exchanges.

The cards are built by `core.alerts`, addressed by `core.notifier`, and called
from `core.supply_demand.run_live` — the same three functions Binance has
always used. These tests prove the venue travels from the live runtime to the
card, that Binance still reports as Binance and Gate.io as Gate.io, that paper
cards are untouched, and that nothing secret can reach Telegram.

The end-to-end cases drive the REAL notifier and the REAL Gate.io adapter over
the Gate REST simulator, with only the HTTP send stubbed out. No network, no
credentials, no orders.
"""
import types

import pytest

import gate_sim as gs
from core import alerts
from core import supply_demand as sd_mod
from core.exchange_factory import EXCHANGE_LABELS, exchange_label
from core.notifier import TelegramNotifier
from test_gateio_lifecycle import CFG, DB, SIG, setup, only_row
from test_live_entry_safety import market, signal, strategy

EQUITY = 1000.0
USER = 7

OPEN_ROW = {'id': 1, 'user_id': 7, 'pair': 'BTC/USDT', 'side': 'SHORT', 'amount': 0.001,
            'entry_price': 84120.0, 'stop_loss': 86000.0, 'take_profit': 80000.0,
            'strategy': 'supply_demand', 'is_paper': False}
CLOSE_ROW = dict(OPEN_ROW, exit_price=80000.0, entry_time='2026-10-01T10:00:00+00:00',
                 exit_time='2026-10-01T12:30:00+00:00')


# ============================================================ THE CARDS
class TestOpenCard:
    def test_gateio_entry_card_carries_every_required_field(self):
        card = alerts.trade_open(OPEN_ROW, 'LIVE', exchange='Gate.io', leverage=10,
                                 order_id='9000000001', protection='ok')
        for needle in ('Exchange', 'Gate.io',          # exchange
                       'BTC/USDT',                      # symbol
                       'SHORT',                         # side
                       '84,120.00',                     # entry price
                       '0.001',                         # filled quantity
                       '$84.12',                        # notional
                       '10x',                           # leverage
                       '86,000.00',                     # SL
                       '80,000.00',                     # TP
                       '9000000001',                    # order id
                       'UTC',                           # timestamp
                       'Protected', '✅ SL + TP'):      # protection status
            assert needle in card, needle
        assert 'Binance' not in card

    def test_binance_entry_card_says_binance_and_nothing_about_gate(self):
        card = alerts.trade_open(OPEN_ROW, 'LIVE', exchange='Binance', leverage=10,
                                 order_id='8803691818', protection='ok')
        assert 'Binance' in card and 'Gate' not in card
        assert '8803691818' in card

    def test_without_an_exchange_the_card_is_exactly_the_old_card(self):
        """Paper and any legacy caller: no venue, leverage, order or protection
        row appears, so the shape is unchanged."""
        before = alerts.trade_open(OPEN_ROW, 'PAPER')
        assert 'Exchange' not in before and 'Leverage' not in before
        assert 'Order' not in before and 'Protected' not in before
        assert 'PAPER' in before and '84,120.00' in before

    @pytest.mark.parametrize('state, shown, absent', [
        ('ok', '✅ SL + TP', 'unverified'),
        ('tp_failed', '⚠️ SL only, TP retry', '✅'),
        ('tp_unverified', '⚠️ SL ok, TP unsure', '✅'),
        ('sl_unverified', '⚠️ SL unverified', '✅'),
        ('sl_failed', '🚨 NONE — closed', '✅'),
    ])
    def test_protection_claims_only_what_was_verified(self, state, shown, absent):
        card = alerts.trade_open(OPEN_ROW, 'LIVE', exchange='Gate.io', protection=state)
        assert shown in card and absent not in card

    def test_an_unknown_protection_state_never_claims_protection(self):
        card = alerts.trade_open(OPEN_ROW, 'LIVE', exchange='Gate.io', protection='something_new')
        assert '⚠️ unconfirmed' in card and '✅' not in card

    def test_long_order_ids_are_clipped_and_escaped(self):
        card = alerts.trade_open(OPEN_ROW, 'LIVE', exchange='Gate.io',
                                 order_id='<b>' + 'x' * 80)
        assert '<b>x' not in card and '&lt;b&gt;' in card
        assert 'x' * 40 not in card


class TestCloseCard:
    def test_gateio_close_card_carries_every_required_field(self):
        card = alerts.trade_close(CLOSE_ROW, 4.12, 'Take Profit', 'LIVE', exchange='Gate.io',
                                  fee=0.0084, order_id='trg-700002')
        for needle in ('Exchange', 'Gate.io',       # exchange
                       'BTC/USDT',                   # symbol
                       'SHORT',                      # side
                       '84,120.00',                  # entry
                       '80,000.00',                  # exit
                       '+$4.12',                     # realized PnL
                       'Fee', '$0.0084',            # fee
                       'R',                          # R multiple
                       'Held', '2h 30m',             # duration
                       'TAKE PROFIT',                # close reason
                       'trg-700002'):                # final order id
            assert needle in card, needle
        assert 'Binance' not in card

    def test_binance_close_card_says_binance(self):
        card = alerts.trade_close(CLOSE_ROW, -1.0, 'Stop Loss', 'LIVE', exchange='Binance',
                                  fee=0.02, order_id='8803691818')
        assert 'Binance' in card and 'Gate' not in card

    def test_fee_falls_back_to_the_row_and_is_shown_as_a_cost(self):
        card = alerts.trade_close(dict(CLOSE_ROW, fees=0.25), 1.0, 'Take Profit', 'LIVE',
                                  exchange='Gate.io')
        assert 'Fee' in card and '$0.25' in card and '-$0.25' not in card

    def test_without_an_exchange_the_close_card_is_the_old_card(self):
        card = alerts.trade_close(CLOSE_ROW, 1.0, 'Take Profit', 'PAPER')
        assert 'Exchange' not in card and 'Fee' not in card and 'Order' not in card


# ====================================================== LABEL RESOLUTION
class TestVenueResolution:
    @pytest.mark.parametrize('given, label', [
        ('binance', 'Binance'), ('gateio', 'Gate.io'), ('mexc', 'MEXC'),
        ('GATEIO', 'Gate.io'), (None, None), ('', None),
        (types.SimpleNamespace(exchange_id='gateio'), 'Gate.io'),
        (types.SimpleNamespace(exchange_id='binance'), 'Binance'),
    ])
    def test_a_handler_or_an_id_both_resolve(self, given, label):
        assert exchange_label(given) == label
        assert TelegramNotifier._venue(given) == label

    def test_an_unknown_exchange_is_named_not_guessed(self):
        assert exchange_label('kraken') == 'Kraken'
        assert TelegramNotifier._venue(types.SimpleNamespace()) is None

    def test_engine_labels_match_the_dashboard_labels(self):
        """The UI and the alerts must never disagree about a venue's name."""
        from dashboard import accounts
        assert {k: v['label'] for k, v in accounts.EXCHANGES.items()} == EXCHANGE_LABELS

    def test_resolution_failure_never_breaks_a_notification(self, monkeypatch):
        import core.exchange_factory as fac
        monkeypatch.setattr(fac, 'exchange_label', lambda e: (_ for _ in ()).throw(RuntimeError('x')))
        assert TelegramNotifier._venue('gateio') is None


# =========================================================== THE NOTIFIER
class RecordingNotifier(TelegramNotifier):
    """The real notifier with only the HTTP send replaced."""

    def __init__(self):
        super().__init__({})
        self.enabled = True
        self.chat_id = 'owner'
        self.sent = []

    def send_message(self, message, chat_id=None, **kw):
        self.sent.append((chat_id, message))
        return True


class NotifierDB:
    def telegram_target(self, uid):
        return {'chat_id': f'chat-{uid}'}

    def __getattr__(self, name):
        return lambda *a, **k: None


class ReportDB(DB):
    """The lifecycle fake DB plus what a real row carries to a card: the
    owning account, the track flags and the closed-row detail."""

    def telegram_target(self, uid):
        return {'chat_id': f'chat-{uid}'}

    def promote_pending(self, tid, px, amt):
        row = super().promote_pending(tid, px, amt)
        if row:
            row.update(user_id=USER, strategy='supply_demand', is_paper=False)
        return row

    def close_trade(self, tid, exit_px, pnl, reason, fees=None):
        r = self.rows[tid]
        entry, side, amount = r.entry_price, r.side, r.amount
        stop, target = r.stop_loss, r.take_profit
        super().close_trade(tid, exit_px, pnl, reason, fees=fees)
        return {'id': tid, 'user_id': USER, 'pair': r.pair, 'side': side, 'amount': amount,
                'entry_price': entry, 'exit_price': exit_px, 'stop_loss': stop,
                'take_profit': target, 'pnl': pnl, 'exit_reason': reason,
                'strategy': 'supply_demand', 'is_paper': False,
                'entry_time': '2026-10-01T10:00:00+00:00',
                'exit_time': '2026-10-01T12:30:00+00:00'}


class TestNotifierPassthrough:
    def test_open_passes_the_venue_from_the_runtime_to_the_card(self):
        n, db = RecordingNotifier(), NotifierDB()
        n.notify_trade_open(OPEN_ROW, 'LIVE', db=db, balance=7.24,
                            exchange=types.SimpleNamespace(exchange_id='gateio'),
                            leverage=10, order_id='9000000001', protection='ok')
        chat, msg = n.sent[0]
        assert chat == 'chat-7'
        assert 'Gate.io' in msg and '10x' in msg and '9000000001' in msg and '✅ SL + TP' in msg

    def test_close_passes_the_venue_fee_and_order_id(self):
        n, db = RecordingNotifier(), NotifierDB()
        n.notify_trade_close(CLOSE_ROW, 4.12, 'Take Profit', 'LIVE', db=db,
                             exchange='gateio', fee=0.0084, order_id='trg-700002')
        _chat, msg = n.sent[0]
        assert 'Gate.io' in msg and 'Fee' in msg and 'trg-700002' in msg

    def test_the_binance_call_shape_still_works_untouched(self):
        """Exactly the old call, with no new arguments: it must still deliver
        and must claim no venue it was not given."""
        n, db = RecordingNotifier(), NotifierDB()
        n.notify_trade_open(OPEN_ROW, 'LIVE', db=db, balance=50.0)
        n.notify_trade_close(CLOSE_ROW, 1.0, 'Take Profit', 'LIVE', db=db, balance=50.0)
        assert len(n.sent) == 2
        assert all('Exchange' not in m for _c, m in n.sent)

    def test_nothing_is_sent_without_a_db(self):
        n = RecordingNotifier()
        n.notify_trade_open(OPEN_ROW, 'LIVE', exchange='gateio')
        assert n.sent == []


# ================================================================ SECURITY
class TestSecurity:
    def test_no_credential_on_a_card_even_if_the_row_carries_one(self):
        poisoned = dict(OPEN_ROW, api_key=gs.GOOD_KEY, api_secret=gs.GOOD_SECRET)
        card = alerts.trade_open(poisoned, 'LIVE', exchange='Gate.io', leverage=10,
                                 order_id='9000000001', protection='ok')
        assert gs.GOOD_KEY not in card and gs.GOOD_SECRET not in card

    def test_a_raw_exchange_payload_cannot_become_a_protection_claim(self):
        raw = 'gateio {"label":"BALANCE_NOT_ENOUGH","message":"Not enough balance"}'
        card = alerts.trade_open(OPEN_ROW, 'LIVE', exchange='Gate.io', protection=raw)
        assert 'BALANCE_NOT_ENOUGH' not in card and 'label' not in card
        assert '⚠️ unconfirmed' in card

    def test_protection_text_is_a_closed_set(self):
        assert set(alerts.PROTECTION_TEXT) == {'ok', 'tp_failed', 'tp_unverified',
                                               'sl_unverified', 'sl_failed'}
        assert alerts.protection_text(None) is None


# ============================================================ END TO END
def run_live(h, db, notifier, signals, **kw):
    mk = market(list(signals))
    narrow = getattr(h, 'tradable_market', None)          # as main.py does
    return sd_mod.run_live(strategy(signals), USER, db, narrow(mk) if callable(narrow) else mk,
                           h, EQUITY, notifier=notifier, max_open=10, can_enter=True,
                           strategy_name='supply_demand', **kw)


class BinanceLike:
    """A Binance handler stand-in: same ExchangeHandler surface run_live uses,
    exchange_id 'binance'. Proves the shared path labels Binance correctly
    without touching a real Binance client."""
    dry_run, public_only, exchange_id, market_type = False, False, 'binance', 'futures'

    def __init__(self):
        self.rules = types.SimpleNamespace(format_amount=lambda s, a: float(a),
                                           format_price=lambda s, p: float(p))
        self.exchange = types.SimpleNamespace(fetch_my_trades=lambda *a, **k: [],
                                              fetch_open_orders=lambda *a, **k: [])
        self.positions = {}

    normalize_symbol = staticmethod(lambda s: s.split(':')[0].upper())

    def get_margin_snapshot(self):
        return {'wallet': EQUITY, 'available': 900.0, 'position_margin': 0.0, 'order_margin': 0.0}

    def _calculate_dynamic_leverage(self, atr_pct):
        return 10

    def get_leverage(self, pair):
        return 10

    def setup_futures_symbol(self, pair, atr_pct=None):
        return True

    def place_limit_entry(self, pair, side, amount, price):
        self.positions[pair] = amount
        return {'id': 'BIN-1', 'status': 'closed'}

    def fetch_entry_order(self, pair, oid):
        return ('closed', self.positions.get(pair, 0.0), 84120.0)

    def place_stop_loss_order(self, pair, side, amount, price):
        return 'BIN-SL'

    def place_take_profit_order(self, pair, side, amount, price):
        return 'BIN-TP'

    def fetch_order_status(self, oid, pair):
        return {'status': 'open'}

    def cancel_entry_order(self, pair, oid):
        return True

    def cancel_order(self, oid, pair):
        return True

    def fetch_positions_cached(self, max_age_s=30):
        return [{'symbol': p + ':USDT', 'contracts': abs(v)} for p, v in self.positions.items()]


def test_gateio_entry_reports_through_the_existing_path_with_real_values():
    h, sim, _ = setup()
    db = ReportDB()
    sim.fill_mode['AAA_USDT'] = 'fill'
    n = RecordingNotifier()
    run_live(h, db, n, SIG)
    row = only_row(db)
    assert row.status == 'OPEN'
    assert len(n.sent) == 1
    chat, msg = n.sent[0]
    assert chat == 'chat-7'
    assert 'Exchange' in msg and 'Gate.io' in msg and 'Binance' not in msg
    assert 'AAA/USDT' in msg and 'LONG' in msg
    assert '10x' in msg                                   # the leverage actually set
    assert row.entry_order_id in msg                      # the real Gate.io order id
    assert '✅ SL + TP' in msg                            # both verified on Gate
    assert gs.GOOD_SECRET not in msg and gs.GOOD_KEY not in msg
    # the real remote protective ids exist and are NOT leaked onto the entry card
    assert row.stop_order_id.startswith('trg-') and row.stop_order_id not in msg


def test_gateio_close_reports_through_the_existing_path_with_real_values():
    h, sim, _ = setup()
    db = ReportDB()
    sim.fill_mode['AAA_USDT'] = 'fill'
    n = RecordingNotifier()
    run_live(h, db, n, SIG)
    row = only_row(db)
    sl = row.stop_order_id
    sim.set_price('AAA_USDT', 0.974)
    sim.trigger(sl[4:])
    n.sent.clear()
    res = sd_mod.run_live(strategy({}), USER, db, {}, h, EQUITY, notifier=n, max_open=10,
                          can_enter=False, strategy_name='supply_demand')
    assert res['reconciled'] == ['AAA/USDT'] and row.status == 'CLOSED'
    _chat, msg = n.sent[0]
    assert 'Gate.io' in msg and 'Binance' not in msg
    assert 'STOP LOSS' in msg                             # close reason
    assert 'AAA/USDT' in msg and 'LONG' in msg
    assert '0.97400' in msg                               # the real exit price
    assert 'Fee' in msg and 'Held' in msg
    assert sl in msg                                      # the trigger order that closed it
    assert gs.GOOD_SECRET not in msg


def test_a_gateio_entry_whose_stop_fails_reports_that_it_is_not_protected():
    h, sim, _ = setup()
    db = ReportDB()
    sim.fill_mode['AAA_USDT'] = 'fill'
    sim.inject('POST', '/futures/usdt/price_orders', 'AUTO_TRIGGER_PRICE_LESS_LAST')
    n = RecordingNotifier()
    res = run_live(h, db, n, SIG)
    assert res['safe_mode_trigger'] == 'UNPROTECTED_POSITION_FLATTENED'
    _chat, msg = n.sent[0]
    assert '🚨 NONE — closed' in msg and '✅' not in msg
    assert 'AUTO_TRIGGER_PRICE_LESS_LAST' not in msg and 'label' not in msg


def test_binance_reports_as_binance_on_the_same_shared_path():
    """Requirement 4: the Gate.io work must not relabel or reshape Binance."""
    h, db, n = BinanceLike(), ReportDB(), RecordingNotifier()
    run_live(h, db, n, {'AAA/USDT': signal(84120.0, 82000.0)})
    assert only_row(db).status == 'OPEN'
    _chat, msg = n.sent[0]
    assert 'Exchange' in msg and 'Binance' in msg
    assert 'Gate' not in msg and 'gateio' not in msg
    assert '10x' in msg and 'BIN-1' in msg and '✅ SL + TP' in msg


def test_the_two_exchanges_use_the_same_notification_functions():
    """One path, not two: the Gate.io card is produced by the same notifier and
    alerts functions as the Binance one, with only the venue differing."""
    import ast
    import inspect
    import textwrap

    def value_literals(fn):
        """Every string the code USES, ignoring comments and docstrings."""
        tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
        docs = {id(n.value) for n in ast.walk(tree)
                if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)}
        return [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant)
                and isinstance(n.value, str) and id(n) not in docs]

    src = inspect.getsource(sd_mod.run_live)
    assert src.count('notifier.notify_trade_open') == 2      # step 1 fill + fill on placement
    assert src.count('notifier.notify_trade_close') == 1
    assert src.count('exchange=exchange') == 3               # the venue comes from the runtime

    # No exchange is named where the card is built or addressed, and none is
    # hardcoded where the trade path chooses what to report.
    watched = (sd_mod.run_live, alerts.trade_open, alerts.trade_close,
               TelegramNotifier._venue, TelegramNotifier.notify_trade_open,
               TelegramNotifier.notify_trade_close)
    for fn in watched:
        for lit in value_literals(fn):
            low = lit.lower()
            for name in ('gateio', 'gate.io', 'binance', 'mexc'):
                assert name not in low, f'{fn.__name__} hardcodes {name!r} in {lit!r}'
