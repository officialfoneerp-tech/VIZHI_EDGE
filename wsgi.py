"""WSGI entrypoint for the dashboard, served by gunicorn.

Runs as its own process, separate from the trading engine, so a web request
can never stall a trading cycle and a web restart never interrupts trading.

    gunicorn -c gunicorn.conf.py wsgi:application
"""
import os
import logging

from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)

import yaml
from dashboard.app import wire
from database.db_handler import DBHandler
from core.exchange_handler import ExchangeHandler
from core.risk_manager import RiskManager
from core.notifier import TelegramNotifier


def _build():
    with open('config.yaml') as f:
        config = yaml.safe_load(f)

    db = DBHandler(os.environ.get('DATABASE_URL', 'sqlite:///database/tradingbot.db'))
    # The web process needs an exchange client for price lookups and the
    # emergency close path; per-user clients are built on demand per request.
    exchange = ExchangeHandler(config)
    risk_manager = RiskManager(config['risk'])
    notifier = TelegramNotifier(config, exchange=exchange)

    return wire(db=db,
                password=config.get('system', {}).get('dashboard_password', 'admin'),
                exchange=exchange, risk_manager=risk_manager, notifier=notifier)


application = _build()
