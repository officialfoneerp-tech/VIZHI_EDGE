"""WSGI entrypoint for the dashboard, served by gunicorn.

Runs as its own process, separate from the trading engine, so a web request
can never stall a trading cycle and a web restart never interrupts trading.

    gunicorn -c gunicorn.conf.py wsgi:application
"""
import os
import logging
import time

from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logging.Formatter.converter = time.gmtime   # UTC timestamps in logs

import yaml
from dashboard.app import wire
from database.db_handler import DBHandler
from core.exchange_handler import ExchangeHandler
from core.notifier import TelegramNotifier


def _build():
    with open('config.yaml') as f:
        config = yaml.safe_load(f)

    db = DBHandler(os.environ.get('DATABASE_URL', 'sqlite:///database/tradingbot.db'))
    # The web process needs an exchange client for price lookups and the
    # notifier to send login alerts, but it NEVER places trades itself.
    exchange = ExchangeHandler(config)
    notifier = TelegramNotifier(config, exchange=exchange)

    return wire(
        db=db,
        # Only used to bootstrap the first admin on an empty users table;
        # kept in .env (DASHBOARD_PASSWORD), never in the tracked config.yaml.
        password=os.environ.get('DASHBOARD_PASSWORD') or config['system'].get('dashboard_password'),
        exchange=exchange,
        notifier=notifier
    )


application = _build()
