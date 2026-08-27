import os
import requests
import logging

logger = logging.getLogger(__name__)


def fmt_price(value):
    """Format a price with enough decimals to actually be readable.

    Most of the traded pairs are sub-dollar — RUNE at 0.4177, 1000PEPE at
    0.000012 — so a fixed 2-decimal format renders them as "$0.42" and
    "$0.00", which makes the alert useless for exactly the pairs it is most
    needed on.
    """
    if value is None:
        return "N/A"
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "N/A"
    a = abs(v)
    if a >= 100:
        return f"${v:,.2f}"
    if a >= 1:
        return f"${v:.4f}"
    if a >= 0.01:
        return f"${v:.5f}"
    return f"${v:.8f}".rstrip('0').rstrip('.')


class TelegramNotifier:
    def __init__(self):
        self.token = os.getenv("TELEGRAM_BOT_TOKEN")
        self.chat_id = os.getenv("TELEGRAM_CHAT_ID")
        self.enabled = bool(self.token and self.chat_id and self.token != "your_telegram_bot_token_here")
        if self.enabled:
            logger.info("✅ Telegram Notifications Enabled.")

    def send_message(self, message: str, chat_id=None):
        """Sends to the owner by default, or to `chat_id` for a specific user."""
        if not self.enabled:
            return False
        target = chat_id or self.chat_id
        if not target:
            return False
        try:
            url = f"https://api.telegram.org/bot{self.token}/sendMessage"
            r = requests.post(url, json={"chat_id": target, "text": message,
                                         "parse_mode": "HTML"}, timeout=8)
            ok = r.json().get('ok', False)
            if not ok:
                logger.warning(f"Telegram rejected message to {target}: {r.text[:160]}")
            return ok
        except Exception as e:
            logger.error(f"Telegram notification failed: {e}")
            return False

    def poll_link_requests(self, db):
        """Reads new messages to the bot and links any that carry a valid code.

        Telegram will not tell us a user's chat id until they message the bot,
        so linking has to start from their side. The update offset is kept in
        the database, otherwise every restart would replay old messages.
        """
        if not self.enabled:
            return 0
        try:
            offset = db.get_meta('tg_update_offset')
            params = {'timeout': 0}
            if offset:
                params['offset'] = int(offset) + 1
            r = requests.get(f"https://api.telegram.org/bot{self.token}/getUpdates",
                             params=params, timeout=10).json()
            if not r.get('ok'):
                return 0

            linked = 0
            last_id = None
            for upd in r.get('result', []):
                last_id = upd.get('update_id', last_id)
                msg = upd.get('message') or {}
                text = (msg.get('text') or '').strip()
                chat = msg.get('chat') or {}
                chat_id = chat.get('id')
                if not chat_id or not text:
                    continue

                code = None
                for token in text.replace('/link', ' ').split():
                    if token.upper().startswith('SD-'):
                        code = token.upper().strip('.,')
                        break
                if not code:
                    if text.lower().startswith('/start'):
                        self.send_message(
                            '<b>Signal Deck</b>\nTo receive your own trade alerts here, open '
                            '<b>My Bot</b> on your dashboard, copy your link code and send it '
                            'to me — it looks like <code>SD-XXXXXX</code>.', chat_id=chat_id)
                    continue

                user = db.link_telegram_by_code(code, chat_id, chat.get('username'))
                if user:
                    linked += 1
                    self.send_message(
                        f"<b>✅ Alerts connected</b>\nThis chat now receives trade alerts for "
                        f"<b>{user['name'] or user['email']}</b>.", chat_id=chat_id)
                    logger.info(f"[user {user['id']}] linked Telegram chat {chat_id}")
                else:
                    self.send_message('That code is not valid or has already been used. '
                                      'Generate a fresh one on your dashboard.', chat_id=chat_id)

            if last_id is not None:
                db.set_meta('tg_update_offset', str(last_id))
            return linked
        except Exception as e:
            logger.warning(f"Telegram link poll failed: {e}")
            return 0

    @staticmethod
    def _who(trade):
        """Alerts now cover several customers' accounts, so an alert that does
        not say whose trade it is cannot be acted on."""
        uid = trade.get('user_id')
        return f"\n<b>Account:</b> user {uid}" if uid else ""

    def notify_user(self, db, trade, message):
        """Delivers to the account that owns the trade, if they've linked a chat.
        Returns True when it reached them."""
        uid = trade.get('user_id')
        if not uid or not db:
            return False
        target = db.telegram_target(uid)
        if not target:
            return False
        return self.send_message(message, chat_id=target['chat_id'])

    def notify_trade_open(self, trade: dict, mode: str, db=None):
        emoji = "🚀" if trade.get('side') == "LONG" else "📉"
        if db:
            self.notify_user(db, trade, (
                f"<b>{emoji} Trade opened</b>\n"
                f"<b>Pair:</b> {trade.get('pair')}   <b>{trade.get('side')}</b>\n"
                f"<b>Entry:</b> {fmt_price(trade.get('entry_price'))}\n"
                f"<b>Stop:</b> {fmt_price(trade.get('stop_loss'))}   "
                f"<b>Target:</b> {fmt_price(trade.get('take_profit'))}"))
        msg = (
            f"<b>{emoji} TRADE OPENED [{mode.upper()}]</b>{self._who(trade)}\n"
            f"<b>Pair:</b> {trade.get('pair')}\n"
            f"<b>Side:</b> {trade.get('side')}\n"
            f"<b>Amount:</b> {trade.get('amount', 0):.6f}\n"
            f"<b>Entry:</b> {fmt_price(trade.get('entry_price'))}\n"
            f"<b>Stop Loss:</b> {fmt_price(trade.get('stop_loss'))}\n"
            f"<b>Take Profit:</b> {fmt_price(trade.get('take_profit'))}"
        )
        self.send_message(msg)

    def notify_trade_close(self, trade: dict, pnl: float, reason: str, mode: str, db=None):
        if db:
            mark = "🟢" if pnl >= 0 else "🔴"
            self.notify_user(db, trade, (
                f"<b>{mark} Trade closed — {reason}</b>\n"
                f"<b>Pair:</b> {trade.get('pair')}   <b>{trade.get('side')}</b>\n"
                f"<b>Entry:</b> {fmt_price(trade.get('entry_price'))}   "
                f"<b>Exit:</b> {fmt_price(trade.get('exit_price'))}\n"
                f"<b>Result:</b> ${pnl:+.4f}"))
        """
        Fix: Accepts thread-safe dict snapshot instead of ORM object.
        Guards against NoneType exit_price formatting!
        """
        emoji = "🟢 PROFIT" if pnl >= 0 else "🔴 LOSS"
        msg = (
            f"<b>{emoji} TRADE CLOSED [{mode.upper()}]</b>{self._who(trade)}\n"
            f"<b>Pair:</b> {trade.get('pair')}\n"
            f"<b>Side:</b> {trade.get('side')}\n"
            f"<b>Entry:</b> {fmt_price(trade.get('entry_price'))}\n"
            f"<b>Exit:</b> {fmt_price(trade.get('exit_price'))}\n"
            f"<b>PnL:</b> ${pnl:+.4f}\n"
            f"<b>Reason:</b> {reason}"
        )
        self.send_message(msg)

    def notify_bot_status(self, status: str):
        msg = f"<b>🤖 BOT STATUS UPDATE</b>\nStatus: <b>{status.upper()}</b>"
        self.send_message(msg)
