"""Admin-only notifications: no customer mail, failures never break the request."""
import types

from dashboard import admin_notify


def test_notify_admin_uses_email_and_telegram(monkeypatch):
    sent = []
    monkeypatch.setattr(admin_notify, 'admin_email', lambda db: 'owner@example.test')
    monkeypatch.setattr(admin_notify.mailer, 'send',
                        lambda to, subject, body: sent.append(('email', to, subject)) or True)
    bot = types.SimpleNamespace(sent=[],
                                send_message=lambda text: bot.sent.append(text) or True)
    monkeypatch.setattr(admin_notify, '_telegram', lambda: bot)
    out = admin_notify.notify_admin(None, 'New payment request', 'Payment #7')
    assert out == {'email': True, 'telegram': True}
    assert sent and sent[0][1] == 'owner@example.test'
    assert bot.sent and 'Payment #7' in bot.sent[0]


def test_notification_failure_is_contained(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError('smtp down')
    monkeypatch.setattr(admin_notify, 'admin_email', lambda db: 'owner@example.test')
    monkeypatch.setattr(admin_notify.mailer, 'send', boom)
    bad = types.SimpleNamespace(send_message=boom)
    monkeypatch.setattr(admin_notify, '_telegram', lambda: bad)
    assert admin_notify.notify_admin(None, 'x', 'y') == {'email': False, 'telegram': False}
