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
import logging
import requests

from core import alerts
from core.alerts import fmt_price  # noqa: F401  (imported from here elsewhere)

logger = logging.getLogger(__name__)

# Commands anyone can send the bot, and the one-line help shown for each.
COMMANDS = [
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


_SCRUB = None


def scrub_for_ai(text):
    """Remove what must never leave for an outside AI service: email
    addresses, request signatures, API keys and secrets, bearer tokens and
    long hex/base64 runs that could be one. The Privacy Policy promises this.
    """
    import re
    global _SCRUB
    if _SCRUB is None:
        _SCRUB = [
            (re.compile(r'[\w.+-]+@[\w-]+(\.[\w-]+)+'), '<email>'),
            (re.compile(r'(?i)(signature|sign|apikey|api_key|api-key|secret|token|passphrase|password|key)'
                        r'(["\']?\s*[:=]\s*["\']?)[^\s&"\',}]+'), r'\1\2<redacted>'),
            (re.compile(r'(?i)bearer\s+[\w.~+/=-]+'), 'Bearer <redacted>'),
            (re.compile(r'\b[A-Fa-f0-9]{32,}\b'), '<hex>'),
            (re.compile(r'\b[A-Za-z0-9+/_-]{40,}={0,2}'), '<redacted>'),
        ]
    out = str(text or '')
    for pat, rep in _SCRUB:
        out = pat.sub(rep, out)
    return out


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
        self.enabled = bool(self.token and self.chat_id
                            and self.token != "your_telegram_bot_token_here")
        if self.enabled:
            logger.info("✅ Telegram Notifications Enabled.")

    # ------------------------------------------------------------------
    # transport
    # ------------------------------------------------------------------
    def send_message(self, message: str, chat_id=None):
        """Sends to the owner by default, or to `chat_id` for a specific user."""
        if not self.enabled or not message:
            return False
        target = chat_id or self.chat_id
        if not target:
            return False
            
        def _post(text, html=True):
            payload = {"chat_id": target, "text": text, "disable_web_page_preview": True}
            if html:
                payload["parse_mode"] = "HTML"
            return requests.post(f"https://api.telegram.org/bot{self.token}/sendMessage",
                                 json=payload, timeout=8)

        def _send():
            # Pieces go out in order from one thread, so a long report arrives
            # in sequence. A piece whose HTML broke at a cut is re-sent as
            # plain text: raw tags beat a missing report.
            for part in split_message(message):
                try:
                    r = _post(part)
                    if not r.json().get('ok', False) and 'parse' in r.text.lower():
                        r = _post(part, html=False)
                    if not r.json().get('ok', False):
                        logger.warning(f"Telegram rejected message to {target}: {r.text[:160]}")
                except Exception as e:
                    logger.error(f"Telegram notification failed: {e}")

        import threading
        threading.Thread(target=_send, daemon=True).start()
        return True

    def notify_user(self, db, trade, message):
        """Delivers to the account that owns the trade, if they've linked a
        chat. Returns True when it reached them."""
        uid = trade.get('user_id')
        if not uid or not db:
            return False
        target = db.telegram_target(uid)
        if not target:
            return False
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
                leverage=leverage, order_id=order_id, protection=protection))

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
                fee=fee, order_id=order_id))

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

    def notify_error_with_ai(self, exception_msg, traceback_str, db=None):
        """Sends a critical live error to the admin, using Gemini to summarize it."""
        def _analyze_and_send():
            try:
                msg = ""
                # Try to get Gemini insights
                if db:
                    enc_key = db.get_meta('gemini_api_key')
                    if enc_key:
                        from core import config_writer as cw
                        cw_inst = cw.ConfigWriter()
                        api_key = cw_inst.decrypt_secret(enc_key)
                        if api_key:
                            from google import genai
                            from google.genai import types
                            client = genai.Client(api_key=api_key)
                            exception_msg_ai = scrub_for_ai(exception_msg)
                            traceback_ai = scrub_for_ai(traceback_str)
                            prompt = f"You are an expert AI debugger for the VIZHI EDGE trading bot. The bot just crashed or caught a critical error in its live loop. Analyze the error and provide a 1-3 sentence summary of the root cause, and 1-2 bullet points on how to fix it. Keep it extremely brief for a Telegram alert.\n\nError Message: {exception_msg_ai}\n\nTraceback:\n{traceback_ai}"
                            from core import ai_analyst
                            model_name = ai_analyst.get_gemini_model(db, 'gemini-2.5-flash')
                            res_text = ai_analyst.call_gemini_with_retry(client, model_name, prompt)
                            msg = f"🚨 <b>LIVE BUG DETECTED</b> 🚨\n\n<b>Error:</b> {alerts.esc(exception_msg)}\n\n<b>🤖 AI Diagnosis:</b>\n{alerts.esc(res_text)}"

                
                # Fallback if Gemini fails or isn't configured
                if not msg:
                    msg = f"🚨 <b>LIVE BUG DETECTED</b> 🚨\n\n<b>Error:</b> {alerts.esc(exception_msg)}\n\n<pre>{alerts.esc(traceback_str[-800:])}</pre>"
                
                self.send_message(msg)
            except Exception as e:
                logger.error(f"Failed to generate AI error report: {e}")
                self.send_message(f"🚨 <b>LIVE BUG DETECTED</b> 🚨\n\n<b>Error:</b> {alerts.esc(exception_msg)}\n\n<pre>{alerts.esc(traceback_str[-800:])}</pre>")
                
        import threading
        threading.Thread(target=_analyze_and_send, daemon=True).start()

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
            
            # Also trigger Gemini AI Analysis for the admin
            try:
                from core.ai_analyst import trigger_ai_report_background
                trigger_ai_report_background(db, self)
            except Exception as ai_e:
                logger.error(f"Failed to trigger AI report: {ai_e}")
                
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
    def poll_link_requests(self, db):
        """Reads new messages to the bot: link codes, and commands.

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

                if code:
                    user = db.link_telegram_by_code(code, chat_id, chat.get('username'))
                    if user:
                        linked += 1
                        self.send_message(
                            f"<b>✅ Alerts connected</b>\nThis chat now receives trade "
                            f"alerts for <b>{alerts.esc(user['name'] or user['email'])}</b>.\n\n"
                            + self._help_text(), chat_id=chat_id)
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
            logger.warning(f"Telegram link poll failed: {e}")
            return 0

    def _help_text(self):
        lines = [f"<b>{cmd}</b> — {what}" for cmd, what in COMMANDS]
        return "<b>Commands</b>\n" + "\n".join(lines)

    def _handle_command(self, db, chat_id, text):
        """Answer a command with the figures of the account that chat is
        linked to — never any other account's."""
        cmd = text.split()[0].lower().lstrip('/').split('@')[0]

        if cmd in ('start', 'help'):
            user = db.user_by_telegram_chat(chat_id)
            if not user:
                self.send_message(
                    '<b>VIZHI EDGE</b>\nTo receive your own trade alerts here, open '
                    '<b>My Bot</b> on your dashboard, copy your link code and send it '
                    'to me — it looks like <code>SD-XXXXXX</code>.', chat_id=chat_id)
            else:
                self.send_message(self._help_text(), chat_id=chat_id)
            return

        user = db.user_by_telegram_chat(chat_id)
        if not user:
            self.send_message('This chat is not linked to an account yet. Send me your '
                              '<code>SD-XXXXXX</code> code from the dashboard first.',
                              chat_id=chat_id)
            return

        try:
            st = db.get_user_settings(user['id']) or {}
            strategy = st.get('strategy_mode') or 'supply_demand_v2'   # the default an unsaved account runs
            paper = bool(st.get('paper_mode'))

            if cmd in ('today', 'pnl'):
                msg = self.build_report(db, user['id'], strategy, paper,
                                        title='Today so far')
                self.send_message(msg or 'Nothing to report yet.', chat_id=chat_id)

            elif cmd == 'report':
                from datetime import datetime, timezone, timedelta
                y = datetime.now(timezone.utc) - timedelta(days=1)
                msg = self.build_report(db, user['id'], strategy, paper,
                                        day=y.strftime('%Y-%m-%d'),
                                        title=y.strftime('%d %b %Y'))
                self.send_message(msg or 'Nothing to report yet.', chat_id=chat_id)

            elif cmd in ('open', 'positions'):
                rows = self._price_open_book(
                    db.open_positions_for(user['id'], strategy, paper))
                unreal = sum(r['pnl'] for r in rows if r.get('pnl') is not None) \
                    if any(r.get('pnl') is not None for r in rows) else None
                self.send_message(alerts.open_book(rows, unrealised=unreal),
                                  chat_id=chat_id)

            elif cmd == 'status':
                day = db.track_day(user['id'], strategy, paper)
                rows = [
                    ('Strategy', alerts.strategy_label(strategy)),
                    ('Mode', 'PAPER' if paper else 'REAL MONEY'),
                    ('Bot', 'running' if st.get('bot_enabled') else 'stopped'),
                    ('Open', str(len(db.open_positions_for(user['id'], strategy, paper)))),
                    ('Today', f"{day['wins']}W / {day['losses']}L  "
                              f"{alerts.fmt_money(day['pnl'])}"),
                ]
                last = db.get_meta('last_cycle')
                if last:
                    rows.append(('Last scan', alerts.fmt_duration(last) + ' ago'))
                self.send_message(alerts.status_card(rows), chat_id=chat_id)

            elif cmd == 'resume':
                if st.get('health_status') == 'SAFE':
                    db.set_user_health_status(user['id'], 'READY', None)
                    self.send_message("🔄 <b>Safety Gate Reset</b>\nRe-running startup checks on next cycle. The bot will return to SAFE mode if the issue is not actually resolved.", chat_id=chat_id)
                else:
                    self.send_message("The bot is already READY (not in SAFE mode).", chat_id=chat_id)

            else:
                self.send_message(self._help_text(), chat_id=chat_id)
        except Exception as e:
            logger.warning(f"Telegram command /{cmd} failed for user {user['id']}: {e}")
            self.send_message('Could not read that just now — try again in a minute.',
                              chat_id=chat_id)

