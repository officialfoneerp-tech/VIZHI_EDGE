"""Telegram delivery.

This module decides WHO gets a message and WHEN. What the message looks like
lives in `core.alerts` — keeping the two apart is what stops six call sites
growing six different house styles, which is exactly what happened before.

Two audiences, always:
  * the account that owns the trade, if they have linked a chat — their card
    never names another customer;
  * the owner channel, which sees every account and therefore carries the
    account number.

`fmt_price` is re-exported because other modules import it from here.
"""

import os
import json
import logging
import requests

from core import alerts
from core.alerts import fmt_price  # noqa: F401  (imported from here elsewhere)

logger = logging.getLogger(__name__)

# Commands anyone can send the bot, and the one-line help shown for each.
# The same list fills Telegram's own "/" menu (register_commands).
COMMANDS = [
    ('/menu', 'Buttons: status, today, open positions'),
    ('/today', 'See today\'s PnL and win rate'),
    ('/open', 'List open positions and unrealised PnL'),
    ('/report', 'Get a full report for yesterday'),
    ('/status', 'Check if the bot is running or paused'),
    ('/resume', 'Clear SAFE mode and resume trading'),
    ('/help', 'Show this message'),
]

# Telegram refuses anything over 4096 characters ("message is too long"), which
# silently dropped the nightly AI report. Stay under it with some margin.
TELEGRAM_MAX_CHARS = 4000


# Buttons. A press comes back as a callback whose data is "ve:<view>"
# (Telegram allows 64 bytes). Each view is drawn fresh from the database for
# the account the chat is linked to - a button carries no account and no
# figures, so an old or forwarded card cannot show anyone else's data.
CB_PREFIX = 've:'
VIEWS = ('menu', 'today', 'report', 'open', 'resume', 'resume_yes')


def keyboard(*rows):
    """Inline keyboard from rows of (label, target). A target that is an
    https URL opens a link; anything else is a view name."""
    out = []
    for row in rows:
        buttons = []
        for label, target in row or ():
            if str(target).startswith('https://'):
                buttons.append({'text': label, 'url': target})
            else:
                buttons.append({'text': label, 'callback_data': CB_PREFIX + target})
        if buttons:
            out.append(buttons)
    return {'inline_keyboard': out} if out else None


# Under a trade card sent to its owner.
TRADE_BUTTONS = keyboard([('📂 Open positions', 'open'), ('📊 Today', 'today')])


def split_message(text, limit=TELEGRAM_MAX_CHARS):
    """Cut `text` into pieces of at most `limit` characters, on line breaks
    where possible so a card is never split mid-row."""
    if len(text) <= limit:
        return [text]
    parts, current = [], ''
    for line in text.split('\n'):
        while len(line) > limit:            # one line longer than a whole message
            if current:
                parts.append(current)
                current = ''
            parts.append(line[:limit])
            line = line[limit:]
        candidate = f"{current}\n{line}" if current else line
        if len(candidate) > limit:
            parts.append(current)
            current = line
        else:
            current = candidate
    if current:
        parts.append(current)
    return [p for p in parts if p.strip()]


class TelegramNotifier:
    def __init__(self, config=None, exchange=None):
        self.token = os.getenv("TELEGRAM_BOT_TOKEN")
        self.chat_id = os.getenv("TELEGRAM_CHAT_ID")
        self.config = config or {}
        # Quotes only. This is the PLATFORM client, authenticated with the
        # owner's keys — a price is identical for everyone and safe to share,
        # a balance or a position is not. Reading either from here and showing
        # it to a customer is exactly the leak that put the owner's wallet on
        # every subscriber's dashboard once already.
        self.exchange = exchange
        self._price_cache = {}
        # The bot works for customers with the token alone: they link their
        # own chats. TELEGRAM_CHAT_ID is only where the owner's alerts go
        # (engine errors, the watchdog); without it those are not sent.
        self.enabled = bool(self.token and self.token != "your_telegram_bot_token_here")
        if self.enabled:
            logger.info("✅ Telegram Notifications Enabled.")
            if not self.chat_id:
                logger.warning("TELEGRAM_CHAT_ID is not set: owner alerts are off "
                               "(link the admin account, then run tools/telegram_owner.py)")

    # ------------------------------------------------------------------
    # transport
    # ------------------------------------------------------------------
    def send_message(self, message: str, chat_id=None, wait=False, buttons=None):
        """Sends to the owner by default, or to `chat_id` for a specific user.

        In the background by default (returns True once queued). wait=True
        sends before returning and says whether Telegram accepted it.
        `buttons` (from keyboard()) go under the last piece only."""
        if not self.enabled or not message:
            return False
        target = chat_id or self.chat_id
        if not target:
            return False
            
        def _post(text, html=True, markup=None):
            payload = {"chat_id": target, "text": text, "disable_web_page_preview": True}
            if html:
                payload["parse_mode"] = "HTML"
            if markup:
                payload["reply_markup"] = markup
            return requests.post(f"https://api.telegram.org/bot{self.token}/sendMessage",
                                 json=payload, timeout=8)

        def _send():
            # Pieces go out in order from one thread, so a long report arrives
            # in sequence. A piece whose HTML broke at a cut is re-sent as
            # plain text: raw tags beat a missing report.
            delivered = True
            parts = split_message(message)
            for i, part in enumerate(parts):
                markup = buttons if i == len(parts) - 1 else None
                try:
                    r = _post(part, markup=markup)
                    if not r.json().get('ok', False) and 'parse' in r.text.lower():
                        r = _post(part, html=False, markup=markup)
                    if not r.json().get('ok', False):
                        delivered = False
                        logger.warning(f"Telegram rejected message to {target}: {r.text[:160]}")
                except Exception as e:
                    delivered = False
                    # the request URL holds the bot token: never log the text
                    logger.error(f"Telegram notification failed: {type(e).__name__}")
            return delivered

        if wait:
            # A short-lived process (the cron watchdog) must not exit before
            # the message has gone: a daemon thread dies with the process.
            return _send()
        import threading
        threading.Thread(target=_send, daemon=True).start()
        return True

    def _api(self, method, payload, timeout=8):
        return requests.post(f"https://api.telegram.org/bot{self.token}/{method}",
                             json=payload, timeout=timeout).json()

    def edit_message(self, chat_id, message_id, text, buttons=None):
        """Redraw a card in place (a button press). False when Telegram will
        not - too long, too old, deleted - and the caller sends a new one."""
        if not text or len(text) > TELEGRAM_MAX_CHARS:
            return False
        payload = {'chat_id': chat_id, 'message_id': message_id, 'text': text,
                   'parse_mode': 'HTML', 'disable_web_page_preview': True}
        if buttons:
            payload['reply_markup'] = buttons
        try:
            r = self._api('editMessageText', payload)
        except Exception as e:
            logger.warning(f"Telegram edit failed: {type(e).__name__}")
            return False
        if r.get('ok'):
            return True
        # Refresh pressed with nothing changed: the card is already right.
        return 'not modified' in str(r.get('description', '')).lower()

    def answer_callback(self, callback_id, text=None):
        """Stops the button's spinner; `text` shows as a short toast."""
        if not callback_id:
            return
        payload = {'callback_query_id': callback_id}
        if text:
            payload['text'] = text
        try:
            self._api('answerCallbackQuery', payload, timeout=5)
        except Exception as e:
            logger.warning(f"Telegram callback answer failed: {type(e).__name__}")

    def register_commands(self):
        """Fill Telegram's "/" menu with our commands. Once per start."""
        if not self.enabled:
            return False
        try:
            r = self._api('setMyCommands', {'commands': [
                {'command': cmd.lstrip('/'), 'description': what} for cmd, what in COMMANDS]})
            return bool(r.get('ok'))
        except Exception as e:
            logger.warning(f"Telegram setMyCommands failed: {type(e).__name__}")
            return False

    def notify_user(self, db, trade, message, buttons=None):
        """Delivers to the account that owns the trade, if they've linked a
        chat. Returns True when it reached them."""
        uid = trade.get('user_id')
        if not uid or not db:
            return False
        target = db.telegram_target(uid)
        if not target:
            return False
        if buttons:
            return self.send_message(message, chat_id=target['chat_id'], buttons=buttons)
        return self.send_message(message, chat_id=target['chat_id'])

    # ------------------------------------------------------------------
    # context — the "where does this leave me" footer on every trade card
    # ------------------------------------------------------------------
    def _price(self, pair, max_age_s=20):
        """Last traded price, cached briefly. None if it cannot be read —
        an open-book card without prices still beats no reply."""
        if not self.exchange:
            return None
        import time
        hit = self._price_cache.get(pair)
        if hit and time.time() - hit[0] < max_age_s:
            return hit[1]
        try:
            px = self.exchange.fetch_ticker(pair)
            px = float(px.get('last') or px.get('close')) if isinstance(px, dict) else float(px)
            self._price_cache[pair] = (time.time(), px)
            return px
        except Exception:
            # Stale beats blank on a price.
            return hit[1] if hit else None

    def _price_open_book(self, rows):
        """Add a live price and running PnL to each open row.

        The displayed PnL is clamped to the bracket. A strategy that acts on
        CLOSED candles cannot realise a price the candle has not closed at:
        a position 20% past its stop is going to be booked at the stop, so
        reporting the raw ticker would show a loss the trade will never take.
        """
        out = []
        for r in rows:
            r = dict(r)
            px = self._price(r['pair'])
            entry = r.get('entry_price')
            if px and entry:
                long = str(r.get('side', '')).upper() == 'LONG'
                stop, target = r.get('stop_loss'), r.get('take_profit')
                if stop and ((long and px <= stop) or (not long and px >= stop)):
                    px, r['pending'] = stop, 'Stop Loss'
                elif target and ((long and px >= target) or (not long and px <= target)):
                    px, r['pending'] = target, 'Take Profit'
                direction = 1.0 if long else -1.0
                r['price'] = px
                r['pnl_pct'] = (px - entry) / entry * 100.0 * direction if entry > 0 else 0.0
                if r.get('amount'):
                    r['pnl'] = (px - entry) * r['amount'] * direction
            out.append(r)
        return out

    def paper_start(self, strategy):
        block = self.config.get(strategy) or {}
        return float(block.get('paper_start_equity', 100.0))

    def _context(self, db, trade, balance=None):
        """Today's record for THIS track, plus the account's standing.

        Built per track, not per account: a user running a simulated book and
        a real one must never see one summarised into the other. Any failure
        here returns None — a missing footer is a cosmetic loss, a missing
        alert is not.
        """
        if not db or not trade.get('user_id'):
            return None
        try:
            strategy = trade.get('strategy') or 'mean_reversion'
            paper = bool(trade.get('is_paper'))
            day = db.track_day(trade['user_id'], strategy, paper)
            ctx = {'today_wins': day['wins'], 'today_losses': day['losses'],
                   'today_pnl': day['pnl']}
            if paper:
                # Simulated equity is the notional stake plus everything the
                # track has realised — it is not, and must never be labelled,
                # a balance.
                start = self.paper_start(strategy)
                total = db.track_summary(trade['user_id'], strategy, paper,
                                         start_equity=start)
                ctx['balance'] = start + total['pnl']
                ctx['balance_label'] = 'Equity'
            elif balance is not None:
                ctx['balance'] = balance
            
            # Add username to context if available
            u = db.get_user(trade['user_id'])
            if u:
                ctx['username'] = u.get('name') or u.get('email', '').split('@')[0]
            else:
                ctx['username'] = f"user {trade['user_id']}"
                
            return ctx
        except Exception as e:
            logger.warning(f"alert context failed: {e}")
            return None

    # ------------------------------------------------------------------
    # trade alerts
    # ------------------------------------------------------------------
    @staticmethod
    def _venue(exchange):
        """Label for the exchange that placed the order. `exchange` is whatever
        the caller holds — the live ExchangeHandler or its id — so one
        notification path serves every exchange and none of them is named in
        this module. None when the caller gave nothing (paper has no venue)."""
        from core.exchange_factory import exchange_label
        try:
            return exchange_label(exchange)
        except Exception:
            return None

    def notify_trade_open(self, trade: dict, mode: str, db=None, balance=None,
                          exchange=None, leverage=None, order_id=None, protection=None):
        """`exchange`, `leverage`, `order_id` and `protection` come from the
        runtime that actually placed the order; omitting them (the paper paths)
        leaves the card exactly as it was."""
        ctx = self._context(db, trade, balance)
        if db:
            self.notify_user(db, trade, alerts.trade_open(
                trade, mode, context=ctx, exchange=self._venue(exchange),
                leverage=leverage, order_id=order_id, protection=protection),
                buttons=TRADE_BUTTONS)

    def notify_trade_close(self, trade: dict, pnl: float, reason: str,
                           mode: str, db=None, balance=None,
                           exchange=None, fee=None, order_id=None):
        # `close_trade` returns the closed row, but some call sites pass a
        # pre-close snapshot; either way the reason is authoritative here.
        trade = dict(trade)
        trade.setdefault('exit_reason', reason)
        ctx = self._context(db, trade, balance)
        if db:
            self.notify_user(db, trade, alerts.trade_close(
                trade, pnl, reason, mode, context=ctx, exchange=self._venue(exchange),
                fee=fee, order_id=order_id),
                buttons=TRADE_BUTTONS)

    def notify_momentum(self, db, user_id, target, closed, opened,
                        per_leg=None, paper=True, equity=None, closed_pnl=None):
        """Momentum holds a basket on a clock — the alert is the whole book
        after a rebalance, not one leg at a time."""
        msg = alerts.momentum_rebalance(user_id, target, closed, opened,
                                        per_leg=per_leg, paper=paper,
                                        equity=equity, closed_pnl=closed_pnl)
        if db:
            self.notify_user(db, {'user_id': user_id}, msg)

    def notify_sd_cycle(self, db, user_id, placed=None, filled=None, paper=False):
        msg = alerts.sd_cycle(user_id, placed, filled, paper=paper)
        if not msg:
            return
        if db:
            self.notify_user(db, {'user_id': user_id}, msg)

    def notify_bot_status(self, status: str):
        self.send_message(alerts.alert(f"Bot status: {str(status).upper()}",
                                       'ok' if status == 'running' else 'warning'))

    def notify_alert(self, message, level='warning', db=None, user_id=None):
        """Operational alerts — untracked position, engine trouble."""
        msg = alerts.alert(message, level)
        if db and user_id:
            self.notify_user(db, {'user_id': user_id}, msg)
        self.send_message(msg)

    def notify_error(self, exception_msg, traceback_str, db=None):
        """A critical engine error, to the owner's chat: the message and the
        end of the trace. Sent from a thread so a slow Telegram never holds
        up a trading cycle. `db` is accepted for the callers' convenience."""
        msg = (f"🚨 <b>ENGINE ERROR</b> 🚨\n\n<b>Error:</b> {alerts.esc(exception_msg)}\n\n"
               f"<pre>{alerts.esc((traceback_str or '')[-800:])}</pre>")

        def _send():
            try:
                self.send_message(msg)
            except Exception as e:
                logger.error(f"Failed to send the error alert: {e}")
        import threading
        threading.Thread(target=_send, daemon=True).start()

    # ------------------------------------------------------------------
    # reports
    # ------------------------------------------------------------------
    def build_report(self, db, user_id, strategy, paper, day=None,
                     balance=None, title=None):
        """One track's card for one day. Returns None if it cannot be built."""
        try:
            stats = db.track_day(user_id, strategy, paper, day)
            # A paper track knows the stake it began from, so its drawdown is
            # real. A funded account does not — deposits and withdrawals are
            # not in the trades table — so it gets none rather than a wrong one.
            start = self.paper_start(strategy) if paper else None
            total = db.track_summary(user_id, strategy, paper, start_equity=start)
            stats['drawdown'] = total['max_drawdown'] or None
            stats['open_count'] = len(db.open_positions_for(user_id, strategy, paper))

            if paper:
                stats['equity'] = start + total['pnl']
                stats['equity_label'] = 'Equity'
                if start:
                    stats['total_pct'] = total['pnl'] / start * 100.0
            elif balance is not None:
                stats['equity'] = balance
                stats['equity_label'] = 'Balance'

            # Percent moves are meaningless on a day with nothing realised —
            # "+0.00%" beside "0 trades" is a row that says nothing twice.
            if stats['trades'] and stats.get('equity') is not None:
                opening = stats['equity'] - stats['pnl']
                if opening:
                    # Measured against the equity the day STARTED from, not
                    # the original stake: otherwise a good day late in a
                    # doubled account reads as half the move it was.
                    stats['pnl_pct'] = stats['pnl'] / opening * 100.0

            return alerts.daily_report(stats, title=title)
        except Exception as e:
            logger.warning(f"daily report failed for user {user_id}: {e}")
            return None

    def maybe_send_daily_reports(self, db, balances=None):
        """Fire the daily push once, after the UTC day rolls over.

        The last-sent date is kept in the database rather than in memory, so a
        restart during the day cannot make it send twice — and a bot that was
        down at midnight still reports when it comes back.
        """
        if not self.enabled:
            return False
        from datetime import datetime, timezone, timedelta
        today = datetime.now(timezone.utc).strftime('%Y-%m-%d')
        try:
            if db.get_meta('tg_last_daily_report') == today:
                return False
            yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).strftime('%Y-%m-%d')
            # Stamp first: a crash midway through must not re-send the whole
            # roster on the next 60-second cycle.
            db.set_meta('tg_last_daily_report', today)
            label = datetime.strptime(yesterday, '%Y-%m-%d').strftime('%d %b %Y')
            sent = self._send_reports_for(db, yesterday, label, balances)
            logger.info(f"Telegram daily reports sent for {yesterday} ({sent} users)")

            return True
        except Exception as e:
            logger.warning(f"daily report scheduling failed: {e}")
            return False

    def _send_reports_for(self, db, day, label, balances=None):
        """One card per account that actually has something to report.

        A customer's figures go only to that customer. Broadcasting one
        person's PnL to the others would leak their trading data and
        contradicts the published privacy policy — a public "proof" feed has
        to carry the owner's own results or an anonymised aggregate.
        """
        sent = 0
        balances = balances or {}
        for u in db.list_trading_roster():
            uid = u.get('id')
            if not uid:
                continue
            strategy = u.get('strategy_mode') or 'supply_demand_v2'   # the default an unsaved account runs
            paper = bool(u.get('paper_mode'))

            # Every registered account is on the roster, most of them idle.
            # Reporting a flat day to someone who never started a bot trains
            # them to ignore the channel.
            day_stats = db.track_day(uid, strategy, paper, day)
            open_now = db.open_positions_for(uid, strategy, paper)
            if not day_stats['trades'] and not open_now and not u.get('bot_enabled'):
                continue

            msg = self.build_report(db, uid, strategy, paper, day=day,
                                    balance=balances.get(uid), title=label)
            if not msg:
                continue
            target = db.telegram_target(uid)
            if target and self.send_message(msg, chat_id=target['chat_id']):
                sent += 1
        return sent

    # ------------------------------------------------------------------
    # inbound: linking and on-demand commands
    # ------------------------------------------------------------------
    def poll_link_requests(self, db, wait=0):
        """Reads new messages and button presses: link codes, commands, menus.

        Telegram will not tell us a user's chat id until they message the bot,
        so linking has to start from their side. The update offset is kept in
        the database, otherwise every restart would replay old messages.
        `wait` > 0 is long polling: Telegram holds the request open until
        something arrives, so a reply goes out at once.
        """
        if not self.enabled:
            return 0
        try:
            offset = db.get_meta('tg_update_offset')
            # Asked for by name: Telegram otherwise keeps whatever an earlier
            # client chose, which may leave button presses out.
            params = {'timeout': int(wait), 'allowed_updates': json.dumps(['message', 'callback_query'])}
            if offset:
                params['offset'] = int(offset) + 1
            r = requests.get(f"https://api.telegram.org/bot{self.token}/getUpdates",
                             params=params, timeout=int(wait) + 10).json()
            if not r.get('ok'):
                if wait:
                    import time
                    time.sleep(3)          # do not hammer Telegram while it refuses
                return 0

            linked = 0
            last_id = None
            for upd in r.get('result', []):
                last_id = upd.get('update_id', last_id)
                if upd.get('callback_query'):
                    self._handle_callback(db, upd['callback_query'])
                    continue
                msg = upd.get('message') or {}
                text = (msg.get('text') or '').strip()
                chat = msg.get('chat') or {}
                chat_id = chat.get('id')
                if not chat_id or not text:
                    continue

                # A code typed, pasted, or arriving as "/start SD-XXXXXX" from
                # the dashboard's one-tap t.me link.
                code = None
                for token in text.replace('/link', ' ').split():
                    if token.upper().startswith('SD-'):
                        code = token.upper().strip('.,')
                        break

                if code:
                    user = db.link_telegram_by_code(code, chat_id, chat.get('username'))
                    if user:
                        linked += 1
                        self.send_message(
                            f"<b>✅ Alerts connected</b>\nThis chat now receives trade "
                            f"alerts for <b>{alerts.esc(user['name'] or user['email'])}</b>.\n\n"
                            + self._help_text(), chat_id=chat_id,
                            buttons=keyboard([('🏠 Open the menu', 'menu')]))
                        logger.info(f"[user {user['id']}] linked Telegram chat {chat_id}")
                    else:
                        self.send_message('That code is not valid or has already been '
                                          'used. Generate a fresh one on your dashboard.',
                                          chat_id=chat_id)
                    continue

                if text.startswith('/'):
                    self._handle_command(db, chat_id, text)

            if last_id is not None:
                db.set_meta('tg_update_offset', str(last_id))
            return linked
        except Exception as e:
            # the request URL holds the bot token: never log the text
            logger.warning(f"Telegram link poll failed: {type(e).__name__}")
            if wait:
                import time
                time.sleep(3)
            return 0

    def _help_text(self):
        lines = [f"<b>{cmd}</b> — {what}" for cmd, what in COMMANDS]
        return "<b>Commands</b>\n" + "\n".join(lines)

    # ------------------------------------------------------------------
    # views: one card per screen, drawn for the account linked to the chat
    # ------------------------------------------------------------------
    @staticmethod
    def _dashboard_url(path=''):
        base = (os.getenv('PUBLIC_URL') or '').strip().rstrip('/')
        return base + path if base.startswith('https://') else None

    def _menu_buttons(self, st):
        rows = [[('📊 Today', 'today'), ('📂 Open', 'open')],
                [('📅 Yesterday', 'report'), ('🔄 Refresh', 'menu')]]
        if st.get('health_status') == 'SAFE':
            rows.append([('▶️ Resume trading', 'resume')])
        url = self._dashboard_url()
        if url:
            rows.append([('🌐 Open dashboard', url)])
        return keyboard(*rows)

    def _status_card(self, db, user, st, strategy, paper, notice=None):
        day = db.track_day(user['id'], strategy, paper)
        rows = [
            ('Account', user.get('name') or (user.get('email') or '').split('@')[0] or f"#{user['id']}"),
            ('Strategy', alerts.strategy_label(strategy)),
            ('Mode', 'PAPER' if paper else 'REAL MONEY'),
            ('Bot', 'running' if st.get('bot_enabled') else 'stopped'),
            ('Open', str(len(db.open_positions_for(user['id'], strategy, paper)))),
            ('Today', f"{day['wins']}W / {day['losses']}L  "
                      f"{alerts.fmt_money(day['pnl'])}"),
        ]
        if st.get('health_status') == 'SAFE':
            rows.append(('Safety', 'SAFE - new trades paused'))
        last = db.get_meta('last_cycle')
        if last:
            rows.append(('Last scan', alerts.fmt_duration(last) + ' ago'))
        card = alerts.status_card(rows, title='VIZHI EDGE')
        return f"{notice}\n\n{card}" if notice else card

    def _view(self, db, user, name, notice=None):
        """(text, buttons) for one screen of one account."""
        st = db.get_user_settings(user['id']) or {}
        strategy = st.get('strategy_mode') or 'supply_demand_v2'   # the default an unsaved account runs
        paper = bool(st.get('paper_mode'))
        nav = keyboard([('🔄 Refresh', name), ('🏠 Menu', 'menu')])

        if name == 'today':
            msg = self.build_report(db, user['id'], strategy, paper, title='Today so far')
            return msg or 'Nothing to report yet today.', nav

        if name == 'report':
            from datetime import datetime, timezone, timedelta
            y = datetime.now(timezone.utc) - timedelta(days=1)
            msg = self.build_report(db, user['id'], strategy, paper,
                                    day=y.strftime('%Y-%m-%d'), title=y.strftime('%d %b %Y'))
            return msg or 'Nothing to report for yesterday.', \
                keyboard([('📊 Today', 'today'), ('🏠 Menu', 'menu')])

        if name == 'open':
            rows = self._price_open_book(db.open_positions_for(user['id'], strategy, paper))
            unreal = sum(r['pnl'] for r in rows if r.get('pnl') is not None) \
                if any(r.get('pnl') is not None for r in rows) else None
            return alerts.open_book(rows, unrealised=unreal), nav

        if name == 'resume':
            if st.get('health_status') != 'SAFE':
                return self._view(db, user, 'menu', notice='✅ The bot is not in SAFE mode.')
            why = st.get('safe_mode_reason')
            text = ("⏸ <b>Resume trading?</b>\n"
                    + (f"SAFE mode reason: {alerts.esc(why)}\n" if why else '')
                    + "\nThe bot re-runs its startup checks on the next cycle and goes "
                      "back to SAFE if the problem is still there.")
            return text, keyboard([('✅ Yes, resume', 'resume_yes'), ('✖ Cancel', 'menu')])

        # 'menu' (also /status)
        return self._status_card(db, user, st, strategy, paper, notice), self._menu_buttons(st)

    def _resume(self, db, user, via):
        """Clear SAFE mode for this account. True if it was SAFE."""
        st = db.get_user_settings(user['id']) or {}
        if st.get('health_status') != 'SAFE':
            return False
        db.set_user_health_status(user['id'], 'READY', None)
        try:
            db.log_action(user['id'], 'safe_mode_resume', f'Telegram {via}', None)
        except Exception:
            pass
        return True

    def _handle_callback(self, db, cq):
        """A button press: redraw that card in place for the linked account."""
        cid = cq.get('id')
        data = str(cq.get('data') or '')
        msg = cq.get('message') or {}
        chat_id = (msg.get('chat') or {}).get('id')
        view = data[len(CB_PREFIX):] if data.startswith(CB_PREFIX) else None
        if not chat_id or view not in VIEWS:
            self.answer_callback(cid)
            return
        user = db.user_by_telegram_chat(chat_id)
        if not user:
            self.answer_callback(cid, 'This chat is not linked to an account.')
            return
        try:
            if view == 'resume_yes':
                done = self._resume(db, user, 'button')
                text, kb = self._view(db, user, 'menu', notice=(
                    '🔄 <b>SAFE mode cleared</b> - checks run again on the next cycle.'
                    if done else '✅ The bot is not in SAFE mode.'))
            else:
                text, kb = self._view(db, user, view)
        except Exception as e:
            logger.warning(f"Telegram button {view} failed for user {user['id']}: {type(e).__name__}: {e}")
            self.answer_callback(cid, 'Could not read that just now - try again in a minute.')
            return
        self.answer_callback(cid)
        if not (msg.get('message_id') and self.edit_message(chat_id, msg['message_id'], text, kb)):
            self.send_message(text, chat_id=chat_id, buttons=kb)

    def _handle_command(self, db, chat_id, text):
        """Answer a command with the figures of the account that chat is
        linked to — never any other account's."""
        cmd = text.split()[0].lower().lstrip('/').split('@')[0]

        user = db.user_by_telegram_chat(chat_id)
        if cmd in ('start', 'help', 'menu') and not user:
            url = self._dashboard_url('/settings')
            self.send_message(
                '<b>VIZHI EDGE</b>\nTo receive your own trade alerts here, open '
                '<b>Settings</b> on your dashboard, press <b>Get my link code</b> and send '
                'the code to me — it looks like <code>SD-XXXXXX</code>.', chat_id=chat_id,
                buttons=keyboard([('🌐 Open dashboard', url)]) if url else None)
            return
        if not user:
            self.send_message('This chat is not linked to an account yet. Send me your '
                              '<code>SD-XXXXXX</code> code from the dashboard first.',
                              chat_id=chat_id)
            return

        try:
            if cmd == 'help':
                self.send_message(self._help_text(), chat_id=chat_id,
                                  buttons=keyboard([('🏠 Menu', 'menu')]))
                return
            if cmd == 'resume':
                if self._resume(db, user, 'command'):
                    self.send_message("🔄 <b>Safety Gate Reset</b>\nRe-running startup checks on next cycle. The bot will return to SAFE mode if the issue is not actually resolved.",
                                      chat_id=chat_id, buttons=keyboard([('🏠 Menu', 'menu')]))
                else:
                    self.send_message("The bot is already READY (not in SAFE mode).", chat_id=chat_id,
                                      buttons=keyboard([('🏠 Menu', 'menu')]))
                return
            view = {'today': 'today', 'pnl': 'today', 'report': 'report', 'open': 'open',
                    'positions': 'open'}.get(cmd, 'menu')    # start, menu, status, anything else
            msg, kb = self._view(db, user, view)
            self.send_message(msg, chat_id=chat_id, buttons=kb)
        except Exception as e:
            logger.warning(f"Telegram command /{cmd} failed for user {user['id']}: {type(e).__name__}: {e}")
            self.send_message('Could not read that just now — try again in a minute.',
                              chat_id=chat_id)
