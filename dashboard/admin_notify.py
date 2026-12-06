"""Admin-only notifications for customer and payment requests.

The customer never receives these messages. Email is optional and uses the
existing SMTP settings; Telegram uses the platform bot's owner chat. Both are
best-effort: a notification failure must never roll back a payment or a
request that was already recorded.
"""
import html
import logging
import os

from dashboard import mailer

logger = logging.getLogger(__name__)


def admin_email(db):
    try:
        from dashboard.accounts import super_admin_id
        uid = super_admin_id(db)
        user = db.get_user(uid) if uid else None
        return (user or {}).get('email') or os.environ.get('ADMIN_EMAIL') or None
    except Exception:
        return os.environ.get('ADMIN_EMAIL') or None


def _telegram():
    try:
        from dashboard import app as app_module
        return getattr(app_module, 'notifier_instance', None)
    except Exception:
        return None


def notify_admin(db, subject, body, telegram_body=None):
    """Send one admin-only notification. Returns which channels were queued."""
    text = f'VIZHI EDGE — {subject}\n{body}'
    email = admin_email(db)
    sent_email = False
    if email:
        try:
            sent_email = bool(mailer.send(email, f'[VIZHI EDGE] {subject}', text))
        except Exception as e:
            logger.error(f'Admin email notification failed: {type(e).__name__}')
    sent_tg = False
    bot = _telegram()
    if bot is not None:
        try:
            sent_tg = bool(bot.send_message(html.escape(telegram_body or text)))
        except Exception as e:
            logger.error(f'Admin Telegram notification failed: {type(e).__name__}')
    return {'email': sent_email, 'telegram': sent_tg}
