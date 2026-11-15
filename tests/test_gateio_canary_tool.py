"""Safety invariants of the Gate.io canary tool (tools/gateio_canary_trade.py).

The first canary attempt sent an order id of 'dryrun': the canary config's
`dry_run: true` was carried into the handler silently, so the adapter stubbed
the order instead of sending it. Nothing reached Gate.io, but the tool reported
"leverage set + verified" for a call that had done nothing, and only stopped one
step later. These tests pin the fixes:

  * the handler is built in dry-run WHATEVER the config says, so nothing the
    tool builds can trade until it is armed explicitly;
  * arming happens only on --execute, after the typed confirmation;
  * a stub order id can never flow onward;
  * leverage is read back from Gate.io rather than taken from
    setup_futures_symbol()'s return value, which is True unconditionally in
    dry-run.

No network, no credentials, no orders: the exchange is the Gate REST simulator.
"""
import importlib.util
import pathlib
import types

import pytest

import gate_sim as gs
from core.gateio_handler import GateioHandler

ROOT = pathlib.Path(__file__).resolve().parents[1]
CFG = {'market_type': 'futures', 'dry_run': False,
       'risk': {'leverage': {'default': 10}, 'margin_mode': 'isolated'}}


@pytest.fixture(scope='module')
def tool():
    """tools/gateio_canary_trade.py imported without running it."""
    spec = importlib.util.spec_from_file_location(
        'gateio_canary_trade', ROOT / 'tools' / 'gateio_canary_trade.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def handler(sim=None, **over):
    sim = sim or gs.GateSim()
    h = GateioHandler(dict(CFG, **over), api_key=gs.GOOD_KEY, api_secret=gs.GOOD_SECRET,
                      user_id=2, client_class=sim.client_class())
    return h, sim


# ------------------------------------------------------- the handler is safe
def test_the_handler_is_built_in_dry_run_whatever_the_config_says(tool, monkeypatch):
    """The exact defect: a config with dry_run true (or false) must not decide
    whether the canary can trade. handler() forces dry-run on."""
    sim = gs.GateSim()
    seen = {}

    class FakeCW:
        def load_config(self):
            return {'dry_run': False, 'market_type': 'futures',   # even armed in config
                    'risk': {'leverage': {'default': 10}, 'margin_mode': 'isolated'}}

        def decrypt_secret(self, v):
            return {'K': gs.GOOD_KEY, 'S': gs.GOOD_SECRET}[v]

    class FakeGate(GateioHandler):
        def __init__(self, cfg, **kw):
            seen['dry_run'] = cfg.get('dry_run')
            super().__init__(cfg, client_class=sim.client_class(), **kw)

    import core.config_writer as cwmod
    import core.gateio_handler as ghmod
    monkeypatch.setattr(cwmod, 'ConfigWriter', FakeCW)
    monkeypatch.setattr(ghmod, 'GateioHandler', FakeGate)

    db = types.SimpleNamespace(get_user_settings=lambda uid: {'api_key_enc': 'K', 'api_secret_enc': 'S'})
    h, cfg = tool.handler(db)
    assert seen['dry_run'] is True, 'the config value must not be carried in'
    assert h.dry_run is True
    assert cfg['dry_run'] is True
    assert cfg['exchange'] == 'gateio'
    # and in that state the adapter sends nothing
    out = h.place_limit_entry('DOGE/USDT', 'LONG', 10.0, 0.2)   # 1 contract = 10 DOGE
    assert out == {'id': 'dryrun', 'status': 'open'}
    assert not sim.calls('POST')


def test_a_dry_run_handler_is_refused_by_assert_live(tool):
    h, _ = handler(dry_run=True)
    with pytest.raises(SystemExit):
        tool.assert_live(h)


def test_a_credentialless_handler_is_refused(tool):
    sim = gs.GateSim()
    h = GateioHandler(CFG, user_id=2, client_class=sim.client_class())   # no keys
    assert h.public_only is True
    with pytest.raises(SystemExit):
        tool.assert_live(h)


def test_a_testnet_handler_is_refused_for_the_live_canary(tool):
    h, _ = handler(use_testnet=True)
    assert h.is_testnet() is True
    with pytest.raises(SystemExit):
        tool.assert_live(h)


def test_a_live_credentialled_mainnet_handler_passes(tool):
    h, _ = handler()
    assert h.dry_run is False and h.public_only is False and h.is_testnet() is False
    assert tool.assert_live(h) is True


# --------------------------------------------------------- stub order ids
@pytest.mark.parametrize('bad', ['dryrun', 'DryRun', ' dryrun ', 'none', 'null', 'mock', '0', '', None])
def test_a_stub_order_id_aborts(tool, bad):
    with pytest.raises(SystemExit):
        tool.assert_real_order_id(bad)


@pytest.mark.parametrize('good', ['9000000001', 700001, 'trg-700001'])
def test_a_real_order_id_is_accepted_and_returned_as_text(tool, good):
    assert tool.assert_real_order_id(good) == str(good)


# ------------------------------------------------- leverage read from Gate
def test_leverage_is_verified_from_the_exchange(tool):
    h, sim = handler()
    assert h.setup_futures_symbol('DOGE/USDT') is True
    ok, detail = tool.verify_leverage(h, 'DOGE/USDT', 10)
    assert ok is True
    assert "leverage='10'" in detail and "mode='single'" in detail
    # pos_margin_mode is reported explicitly - it is the field that decides,
    # and the one whose absence from the report hid the 2026-10-02 failure
    assert "pos_margin_mode='isolated'" in detail
    # the cross default is shown but labelled as not a signal
    assert "cross_leverage_limit='75'" in detail and 'not a margin-mode signal' in detail


def test_the_cross_default_does_not_fail_verification(tool):
    """The regression: Gate keeps cross_leverage_limit at the contract default
    (75) after a correct isolated set. That must not be read as cross margin."""
    h, sim = handler()
    h.setup_futures_symbol('DOGE/USDT')
    assert sim._position_row('DOGE_USDT')['cross_leverage_limit'] == '75'
    ok, _detail = tool.verify_leverage(h, 'DOGE/USDT', 10)
    assert ok is True


def test_pos_margin_mode_cross_fails_verification(tool, monkeypatch):
    h, sim = handler()
    h.setup_futures_symbol('DOGE/USDT')
    real = sim._position_row
    monkeypatch.setattr(sim, '_position_row',
                        lambda n: dict(real(n), pos_margin_mode='cross'))
    ok, detail = tool.verify_leverage(h, 'DOGE/USDT', 10)
    assert ok is False and "pos_margin_mode='cross'" in detail


def test_a_missing_pos_margin_mode_is_accepted_by_the_tool_too(tool, monkeypatch):
    h, sim = handler()
    h.setup_futures_symbol('DOGE/USDT')
    real = sim._position_row
    monkeypatch.setattr(sim, '_position_row',
                        lambda n: {k: v for k, v in real(n).items() if k != 'pos_margin_mode'})
    ok, detail = tool.verify_leverage(h, 'DOGE/USDT', 10)
    assert ok is True and 'pos_margin_mode=None' in detail


def test_a_dry_run_boolean_is_not_trusted(tool):
    """setup_futures_symbol() returns True in dry-run without calling Gate.io -
    the bug that printed 'leverage set + verified'. verify_leverage must still
    say no, because the exchange holds nothing."""
    h, sim = handler(dry_run=True)
    assert h.setup_futures_symbol('DOGE/USDT') is True        # the misleading True
    assert not sim.calls('POST', 'leverage')                 # nothing was set
    ok, _detail = tool.verify_leverage(h, 'DOGE/USDT', 10)
    assert ok is False


def test_cross_margin_or_dual_mode_fails_verification(tool, monkeypatch):
    h, sim = handler()
    h.setup_futures_symbol('DOGE/USDT')
    real = sim._position_row
    monkeypatch.setattr(sim, '_position_row', lambda n: dict(real(n), leverage='0',
                                                             cross_leverage_limit='10'))
    ok, detail = tool.verify_leverage(h, 'DOGE/USDT', 10)
    assert ok is False and 'cross_leverage_limit' in detail

    monkeypatch.setattr(sim, '_position_row', lambda n: dict(real(n), mode='dual_long'))
    ok2, detail2 = tool.verify_leverage(h, 'DOGE/USDT', 10)
    assert ok2 is False and 'dual_long' in detail2


def test_an_unreadable_position_fails_verification(tool):
    import ccxt
    h, sim = handler()
    sim.inject('GET', '/futures/usdt/positions/', ccxt.RequestTimeout, times=3)
    ok, detail = tool.verify_leverage(h, 'DOGE/USDT', 10)
    assert ok is False and 'position read failed' in detail


# ------------------------------------------------------------ the shape
def test_plan_mode_can_never_arm(tool):
    """--plan must leave dry-run on; only the --execute path clears it."""
    src = (ROOT / 'tools' / 'gateio_canary_trade.py').read_text(encoding='utf-8')
    plan_block = src.split("if args.plan:")[1].split('return 0')[0]
    assert 'dry_run' in plan_block and 'h.dry_run = False' not in plan_block
    # exactly one place clears dry-run, and it sits after the confirmation
    assert src.count('h.dry_run = False') == 1
    after_confirm = src.split("Type CANARY to send it")[1]
    assert 'h.dry_run = False' in after_confirm
    assert after_confirm.index('h.dry_run = False') < after_confirm.index('execute(h, db, cfg')


def test_every_order_call_is_preceded_by_a_live_assertion(tool):
    src = (ROOT / 'tools' / 'gateio_canary_trade.py').read_text(encoding='utf-8')
    body = src.split('def execute(')[1]
    assert body.index('assert_live(h)') < body.index('h.place_limit_entry(')
    assert 'assert_real_order_id(' in body
    assert body.count('h.place_limit_entry(') == 1, 'exactly ONE entry may be sent'
    assert body.count('h.close_position(') == 2, 'one planned close + one emergency close'


# ================================ CARD REPORTING (2026-10-02 "(none)" regression)
# A successful real canary printed "TELEGRAM OPEN CARD (none)" / "CLOSE CARD
# (none)". The product had composed both cards correctly; the tool captured at
# send_message, which only fires once db.telegram_target(uid) finds a linked
# chat. The canary account has none, so a perfect report looked like a failure.
TRADE = {'id': 2, 'user_id': 2, 'pair': 'BNB/USDT', 'side': 'LONG', 'amount': 0.001,
         'entry_price': 778.2, 'stop_loss': 739.3, 'take_profit': 817.1,
         'strategy': 'gateio_canary', 'is_paper': False}
CLOSED = dict(TRADE, exit_price=778.15, pnl=-0.00082818,
              entry_time='2026-10-02T09:10:00+00:00', exit_time='2026-10-02T09:11:30+00:00')


class UnlinkedDB:
    """An account with no Telegram chat - what the canary actually has."""

    def telegram_target(self, uid):
        return None

    def __getattr__(self, name):
        return lambda *a, **k: None


class LinkedDB(UnlinkedDB):
    def telegram_target(self, uid):
        return {'chat_id': 'CHAT-77', 'name': 'canary', 'username': None}


def test_the_card_is_captured_even_with_no_telegram_linked(tool):
    n = tool.Captured()
    n.notify_trade_open(TRADE, 'LIVE', db=UnlinkedDB(), exchange='gateio',
                        leverage=10, order_id='32369624577721296', protection='ok')
    assert len(n.cards) == 1, 'the composed card must be captured regardless of delivery'
    assert n.sends == [], 'nothing may be handed to the transport without a recipient'
    card = n.cards[0]
    assert 'Exchange' in card and 'Gate.io' in card and 'Binance' not in card
    assert '32369624577721296' in card and 'SL + TP' in card and '10x' in card


def test_the_close_card_is_captured_too(tool):
    n = tool.Captured()
    n.notify_trade_close(CLOSED, -0.00082818, 'Canary close', 'LIVE', db=UnlinkedDB(),
                         exchange='gateio', fee=0.00116)
    assert len(n.cards) == 1 and n.sends == []
    card = n.cards[0]
    assert 'Gate.io' in card and 'CANARY CLOSE' in card and 'Fee' in card


def test_delivery_happens_and_is_recorded_when_a_chat_is_linked(tool):
    n = tool.Captured()
    n.notify_trade_open(TRADE, 'LIVE', db=LinkedDB(), exchange='gateio', protection='ok')
    assert len(n.cards) == 1
    assert len(n.sends) == 1 and n.sends[0][0] == 'CHAT-77'
    assert 'Gate.io' in n.sends[0][1]


def test_show_says_not_delivered_rather_than_none(tool, capsys):
    n = tool.Captured()
    n.notify_trade_open(TRADE, 'LIVE', db=UnlinkedDB(), exchange='gateio', protection='ok')
    n.show('TELEGRAM OPEN CARD')
    out = capsys.readouterr().out
    assert 'Gate.io' in out
    assert 'NOT delivered' in out and 'no Telegram chat linked' in out
    assert '(none' not in out, 'a composed card must never be reported as "(none)"'


def test_show_reports_none_only_when_nothing_was_composed(tool, capsys):
    n = tool.Captured()
    n.show('TELEGRAM OPEN CARD')
    out = capsys.readouterr().out
    assert '(none' in out and 'reporting fault' in out


def test_no_telegram_token_can_reach_the_output(tool, capsys):
    n = tool.Captured()
    n.n.token = '123456789:AAFakeTokenValueThatMustNeverBePrinted0000'
    n.notify_trade_open(TRADE, 'LIVE', db=LinkedDB(), exchange='gateio', protection='ok')
    n.show('TELEGRAM OPEN CARD')
    out = capsys.readouterr().out
    assert n.n.token not in out
    import re
    assert not re.search(r'\d{8,}:[A-Za-z0-9_-]{30,}', out)


def test_binance_reporting_is_unchanged_by_this_fix(tool):
    """Same wrapper, Binance venue: still says Binance, still declines to
    deliver without a linked chat, still delivers with one."""
    binance_row = dict(TRADE, pair='BTC/USDT', strategy='supply_demand')
    n = tool.Captured()
    n.notify_trade_open(binance_row, 'LIVE', db=UnlinkedDB(), exchange='binance',
                        leverage=10, order_id='8803691818', protection='ok')
    assert len(n.cards) == 1 and n.sends == []
    assert 'Exchange  Binance' in n.cards[0]
    assert 'Gate' not in n.cards[0], 'no trace of the other venue'
    n2 = tool.Captured()
    n2.notify_trade_open(binance_row, 'LIVE', db=LinkedDB(), exchange='binance')
    assert len(n2.sends) == 1 and 'Exchange  Binance' in n2.sends[0][1]
