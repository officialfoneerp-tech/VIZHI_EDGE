# Signal Deck - Automated Crypto Trading Bot

A fully automated cryptocurrency trading bot designed to run 24/7 on a personal VPS. It analyzes Binance USDT-M Futures markets using a multi-indicator strategy, executes trades automatically with dynamic leverage and position sizing, and provides a web dashboard for monitoring PnL in real-time.

## Features

* **Exchange Support:** Built on `ccxt` for Binance USDT-M Futures.
* **Multi-Indicator Strategy:** EMA Crossover, RSI, Volume MA, and ATR.
* **Risk Management:** Dynamic leverage based on volatility, strict position sizing (20% balance cap), emergency fail-safes, cumulative margin tracking, and ATR-based SL/TP.
* **Web Dashboard:** Flask-based dashboard for real-time monitoring and trade history.
* **Dry-Run Mode:** Test your strategy on Testnet without risking real funds, with accurate dynamic leverage reporting.
* **Telegram Notifications:** Get real-time alerts for all trade entries, exits, and daily summaries.

## Setup

1. **Install Dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

2. **Configure API Keys:**
   Copy `.env.example` to `.env` and fill in your exchange API keys.
   ```bash
   cp .env.example .env
   ```

3. **Adjust Configuration:**
   Edit `config.yaml` to set your desired strategy parameters, risk limits, and trading pairs. 
   - By default, it is configured for Binance Futures Testnet (`use_testnet: true`).
   - Change the `dashboard_password` to a strong value before running on a public VPS.

4. **Initialize Database:**
   The SQLite database will be created automatically on first run.

## Running the Bot

Run the main process (which starts both the trading loop and the dashboard in the background):

```bash
python main.py
```

### Accessing the Dashboard

Open your browser and navigate to `http://<your-vps-ip>:5000`.
Default credentials (if configured):
- Username: `admin`
- Password: (defined in `config.yaml` - CHANGE THIS!)

## VPS Deployment (systemd)

To run the bot 24/7 on a Linux VPS, create a systemd service file:

1. Create a file `/etc/systemd/system/tradingbot.service`
2. Add the following (adjust paths as necessary):
   ```ini
   [Unit]
   Description=Crypto Trading Bot
   After=network.target

   [Service]
   User=your_username
   WorkingDirectory=/path/to/trading-bot
   ExecStart=/usr/bin/python3 /path/to/trading-bot/main.py
   Restart=always
   RestartSec=5

   [Install]
   WantedBy=multi-user.target
   ```
3. Enable and start the service:
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable tradingbot
   sudo systemctl start tradingbot
   ```
