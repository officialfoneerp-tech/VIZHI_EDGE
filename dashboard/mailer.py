"""Outbound email for account verification.

Configured entirely by environment variables, so no credential lives in the
repository or in config.yaml:

    SMTP_HOST, SMTP_PORT (default 587), SMTP_USER, SMTP_PASSWORD,
    SMTP_FROM (default SMTP_USER), SMTP_SECURITY = starttls (default) | ssl | none

Nothing is sent, and send() returns False, until SMTP_HOST is set. The
message body (which carries a one-time link) is never logged.
"""
import logging
import os
import smtplib
import ssl
from email.message import EmailMessage

logger = logging.getLogger(__name__)


def configured():
    return bool(os.environ.get('SMTP_HOST'))


def send(to, subject, body):
    """Send one plain-text email. True on success; never raises."""
    host = os.environ.get('SMTP_HOST')
    if not host:
        logger.warning('Email not sent: SMTP_HOST is not configured.')
        return False
    user = os.environ.get('SMTP_USER') or ''
    sender = os.environ.get('SMTP_FROM') or user
    security = (os.environ.get('SMTP_SECURITY') or 'starttls').lower()
    try:
        port = int(os.environ.get('SMTP_PORT') or (465 if security == 'ssl' else 587))
        msg = EmailMessage()
        msg['From'], msg['To'], msg['Subject'] = sender, to, subject
        msg.set_content(body)
        context = ssl.create_default_context()
        if security == 'ssl':
            smtp = smtplib.SMTP_SSL(host, port, timeout=15, context=context)
        else:
            smtp = smtplib.SMTP(host, port, timeout=15)
        with smtp:
            if security == 'starttls':
                smtp.starttls(context=context)
            if user:
                smtp.login(user, os.environ.get('SMTP_PASSWORD') or '')
            smtp.send_message(msg)
        return True
    except Exception as e:
        # type only: an SMTP error can echo the address or credentials
        logger.error(f'Email could not be sent: {type(e).__name__}')
        return False
