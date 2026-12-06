# Launch configuration — owner-managed secrets

No credential in this document is real. Put values only in the files named
below; never commit them and never paste them into chat.

## Binance Futures Demo (virtual money only)

1. Create/obtain a **Binance Futures Demo** key at the Demo API page.
2. Run in your own terminal:

```bash
cd ~/edge
.venv/bin/python tools/binance_demo_setup.py
```

The script prompts with hidden input:

```
1. Enter Binance API Key:
2. Enter Binance Secret Key:
```

It writes only to `~/.config/vizhi-edge/binance-demo.env` with `chmod 600`
and directory `700`. It prints no key material.

3. Verify authentication and virtual balance:

```bash
.venv/bin/python tools/binance_demo_validate.py
```

4. Optional authenticated execution exercise (places and cancels one
   far-from-market limit order on the Demo account; no position, no real
   money):

```bash
.venv/bin/python tools/binance_demo_validate.py --exercise
```

The validator enforces `enable_demo_trading(True)` (CCXT 4.5+), pins every
futures endpoint to `https://demo-fapi.binance.com` (including V2/V3 private
and coin-margined paths), and blocks every request outside the Demo hosts.
Production `.env` keys are never read by these tools.

The authenticated Demo execution probe is:

```bash
.venv/bin/python tools/binance_demo_execution_probe.py
```

Last result: 41/41 checks PASS (LONG/SHORT, SL/TP, partial close, cancel,
flatten, restart recovery, fees and realized PNL), all orders/positions
cleaned up, virtual balance about 4,998.72 USDT.

## SMTP (admin-only notifications; customer email verification is deferred)

Set these in the production environment only:

```
SMTP_HOST=smtp.example.com
SMTP_PORT=587
SMTP_USER=notifications@example.com
SMTP_PASSWORD=<secret>
SMTP_FROM=notifications@example.com
SMTP_SECURITY=starttls
ADMIN_EMAIL=owner@example.com
```

`SMTP_HOST` empty means no mail is sent. This does not block registration,
trial or payment; customer verification remains optional.

## Telegram admin notifications

```
TELEGRAM_BOT_TOKEN=<bot token>
TELEGRAM_CHAT_ID=<owner chat id>
```

Admin notifications for **new payment request**, **payment confirmed/rejected**
and **LIVE access request** use this owner chat. Customer messages are not
sent to this chat.

## Separation rules

| Purpose | File / environment | Endpoint |
|---|---|---|
| Demo execution tests | `~/.config/vizhi-edge/binance-demo.env` | `https://demo-fapi.binance.com` |
| Production trading | production `.env` only | live Binance |
| Platform market data | `BINANCE_API_KEY` in production | public read |

Never copy demo keys into production `.env`; never copy production keys into
the demo env file.


## Funding across a settlement instant

Run shortly before 00:00, 08:00 or 16:00 UTC:

```bash
.venv/bin/python tools/binance_demo_funding_probe.py
```

It holds one tiny Demo position across the settlement, prints the signed
funding events, then closes and cancels everything. This is still **NOT
VERIFIED** until it produces at least one real event.
