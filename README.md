# VIZHI EDGE Trading Bot

A professional, institutional-grade automated trading system designed to trade Perpetual Futures on cryptocurrency exchanges. The bot specializes in precision entries using strictly defined Supply & Demand (Order Block) strategies.

## Features

- **Automated Trading Engine:** Runs continuously to monitor the markets and execute trades based on algorithm logic.
- **Supply & Demand Strategy (PRO):** A strict, PineScript-inspired strategy that relies on Higher Timeframe (HTF) trend alignment, identifying unmitigated "Fair Value Gaps" and "Order Blocks", and executing precision limit entries at the edge of the zone.
- **Dual Timeframe Analysis:** Simultaneously checks lower timeframes for entry precision (e.g. 5m) while confirming the macro trend using higher timeframes (e.g. 1h/4h).
- **Advanced Risk Management:** Stop losses are dynamically placed outside of zones using ATR (Average True Range) calculations to avoid getting stopped out by fake wicks.
- **Telegram Notifications:** Deeply integrated with Telegram. It sends aggregated global alerts for strategy setups, and detailed individual alerts to connected users showing precise Entry, Exit, Stop, R:R and Move percentage without leaking individual account balances.
- **Web Dashboard:** A responsive HTML/Tailwind CSS dashboard for monitoring bot status, real-time simulated Paper Trades, live Equity Curves, open positions, and strategy statistics. Integrated TradingView charts adapt dynamically to clicked trades.

## Project Structure

- `/core`: The core algorithmic trading engine. Contains the strategy files (`supply_demand_pro.py`, `supply_demand_v2.py`), indicators, and the Telegram notification system.
- `/dashboard`: The Flask web application for the frontend dashboard UI and API routes.
- `/database`: SQLite and SQLAlchemy logic for tracking users, active positions, closed trades, and daily statistics.
- `/site`: Static assets and templates for the public-facing platform website.
- `main.py`: The entry point that orchestrates the engine loop, fetches market data, and triggers the strategy evaluations for each active user.
- `deploy.ps1`: The deployment script used to build Tailwind CSS assets and sync files to the production VPS.

## Deployment

The system is deployed directly to the VPS via a PowerShell deploy script.
Run the script to build local UI assets and restart the cloud services:
```powershell
.\deploy.ps1
```

## Strategy Details

### Supply & Demand PRO
This strategy focuses on "Sniper Entries".
1. Identifies the HTF Trend (e.g., UP).
2. Scans for fresh Demand Zones (Drop-Base-Rally) on the lower timeframe.
3. Places a Limit Order at the exact top of the zone and waits.
4. Secures the trade with an ATR-buffered stop loss immediately below the zone, and targets a strict 1:2 Risk-to-Reward ratio.

### Supply & Demand V2
This strategy focuses on "Confirmation Entries".
1. Identifies the zones similar to PRO.
2. Waits for the price to drop into the zone and form a Bullish/Bearish Engulfing pattern.
3. Executes a Market Order on confirmation.

---
*Built for VIZHI EDGE.*
