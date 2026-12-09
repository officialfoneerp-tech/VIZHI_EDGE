"""Test harness for the dashboard.

Runs the real Flask app against a throwaway SQLite database in a temp
directory, with NO exchange client (exchange=None) and NO notifier. Nothing
here reads .env, touches config.yaml in the repo, or talks to Binance or the
production database.

    .venv/Scripts/python -m pytest tests -q
"""
import os
import sys
import types
import pathlib
import tempfile

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Everything the app writes relative to the working directory — session key,
# dev encryption key, config reads — goes into a private temp dir.
TMP = pathlib.Path(tempfile.mkdtemp(prefix='vizhi_test_'))
os.environ['SESSION_KEY_PATH'] = str(TMP / '.session_key')
os.environ['ADMIN_EMAIL'] = 'admin@test.local'
os.environ.pop('DATABASE_URL', None)

TEST_CONFIG = """\
dry_run: true
use_testnet: false
timeframe: 1h
trading_pairs:
  - BTC/USDT
  - ETH/USDT
strategy:
  strategy_mode: supply_demand
supply_demand:
  paper_start_equity: 250
supply_demand_v2:
  paper_start_equity: 250
risk:
  risk_per_trade_percent: 2.0
  max_open_trades: 3
  daily_loss_limit_percent: 10.0
  max_drawdown_percent: 15.0
  max_total_stop_risk_pct: 10.0
  max_margin_usage_percent: 20
  stop_loss_atr_multiplier: 1.5
  take_profit_atr_multiplier: 3.0
  min_trade_value: 5
  use_trailing_stop: false
system:
  dashboard_password: adminpass123
"""
(TMP / 'config.yaml').write_text(TEST_CONFIG)
os.chdir(TMP)

# Safety net: importing the real main.py would load the repo's .env and pull
# in the engine. Nothing in the dashboard should import it any more (see
# test_endpoints_no_longer_import_main); if something does, it gets this inert
# module instead of the engine.
sys.modules.setdefault('main', types.ModuleType('main'))


@pytest.fixture(scope='session')
def env():
    from database.db_handler import DBHandler
    from dashboard import app as appmod

    db = DBHandler(f"sqlite:///{(TMP / 'test.db').as_posix()}")
    appmod.wire(db=db, password='adminpass123', exchange=None)
    appmod.app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)

    admin = db.verify_login('admin@test.local', 'adminpass123')
    a = db.create_user('alice@test.local', 'password-a1', 'Alice')
    b = db.create_user('bob@test.local', 'password-b1', 'Bob')
    assert a['ok'] and b['ok'], (a, b)

    class Env:
        pass
    e = Env()
    e.app, e.db, e.mod = appmod.app, db, appmod
    e.admin_id, e.alice_id, e.bob_id = admin['id'], a['user_id'], b['user_id']
    return e


@pytest.fixture
def client_for(env):
    """client_for(user_id) -> a test client signed in as that user.

    The account counts as having accepted the current Terms / Privacy / Risk
    versions (as every real account must before using the app); pass
    accepted=False to test the acceptance gate itself."""
    def make(uid, accepted=True):
        key = f'legal_accepted:{int(uid)}'
        env.db.set_meta(key, env.mod.LEGAL_VERSION if accepted else '')
        c = env.app.test_client()
        with c.session_transaction() as s:
            s['uid'] = uid
        return c
    return make


@pytest.fixture
def sd_live_switched_on(env, monkeypatch):
    """Supply & Demand V1/V2 real money as an operator would switch it back on
    (LIVE_ENABLED_STRATEGIES). Since 2026-11-21 it is off by default; tests
    about the real-money flow itself (keys, approval, restarts) run with it
    on, and tests/test_sd_real_money_gate.py covers the default."""
    monkeypatch.setattr(env.mod, 'LIVE_ENABLED_STRATEGIES',
                        env.mod.LIVE_ENABLED_STRATEGIES | {'supply_demand'})

# V14: never let a unit test reach an exchange. Funding-schedule discovery and
# instrument classification both honour these switches, so the suite is
# deterministic and offline unless a test injects its own provider/lookup.
os.environ['VIZHI_FUNDING_OFFLINE'] = '1'
os.environ['VIZHI_METADATA_OFFLINE'] = '1'
