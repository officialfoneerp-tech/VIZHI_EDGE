"""Session auth, role gating and subscription gating for the dashboard."""
import functools
import threading
import time
from flask import session, redirect, url_for, request, jsonify, g

# ── Login throttling ────────────────────────────────────────────────
# Accounts here front live exchange API keys, so unlimited password
# guessing is not acceptable. Kept in memory: the dashboard runs as a
# single gunicorn worker, and a counter that resets on restart is far
# better than no counter at all.
# Per-account is the tight limit: it stops someone grinding one victim's
# password. Per-IP is deliberately looser, because a household, office or
# mobile carrier NAT puts many legitimate users behind one address, and a
# strict IP rule would let one person's typo lock out everyone beside them.
_EMAIL_LIMIT = 6
_IP_LIMIT = 30
_FAIL_WINDOW = 15 * 60    # attempts older than this are forgotten
_LOCKOUT = 15 * 60        # how long a tripped key stays locked

_attempts = {}            # key -> [timestamps]
_attempts_lock = threading.Lock()


def _prune(stamps, now):
    return [t for t in stamps if now - t < _FAIL_WINDOW]


def login_blocked(email, ip):
    """Seconds remaining on a lockout, or 0 if the attempt may proceed."""
    now = time.time()
    worst = 0
    with _attempts_lock:
        for key, limit in ((f"e:{(email or '').strip().lower()}", _EMAIL_LIMIT),
                           (f"i:{ip}", _IP_LIMIT)):
            stamps = _prune(_attempts.get(key, []), now)
            _attempts[key] = stamps
            if len(stamps) >= limit:
                remaining = int(_LOCKOUT - (now - stamps[-1]))
                worst = max(worst, remaining)
    return max(0, worst)


def record_login_failure(email, ip):
    now = time.time()
    with _attempts_lock:
        for key in (f"e:{(email or '').strip().lower()}", f"i:{ip}"):
            _attempts[key] = _prune(_attempts.get(key, []), now) + [now]


def clear_login_failures(email, ip):
    """Only the account's counter is cleared on success. The IP counter is
    left alone so an attacker cannot wipe their own budget by signing in to
    an account they legitimately own."""
    with _attempts_lock:
        _attempts.pop(f"e:{(email or '').strip().lower()}", None)


def _wants_json():
    # Covers both /api/... and /admin/api/... so API callers get a status code
    # they can act on rather than an HTML redirect.
    return '/api/' in request.path or request.accept_mimetypes.best == 'application/json'


def current_user(db):
    uid = session.get('uid')
    if not uid:
        return None
    if getattr(g, '_cached_user_id', None) == uid:
        return g._cached_user
    user = db.get_user(uid)
    if not user or user['status'] != 'active':
        session.clear()
        return None
    g._cached_user_id = uid
    g._cached_user = user
    return user


def login_required(db_getter):
    def decorator(f):
        @functools.wraps(f)
        def wrapper(*args, **kwargs):
            user = current_user(db_getter())
            if not user:
                if _wants_json():
                    return jsonify({'error': 'auth_required'}), 401
                return redirect(url_for('login', next=request.path))
            g.user = user
            return f(*args, **kwargs)
        return wrapper
    return decorator


def admin_required(db_getter):
    def decorator(f):
        @functools.wraps(f)
        def wrapper(*args, **kwargs):
            user = current_user(db_getter())
            if not user:
                if _wants_json():
                    return jsonify({'error': 'auth_required'}), 401
                return redirect(url_for('login', next=request.path))
            if user['role'] != 'admin':
                if _wants_json():
                    return jsonify({'error': 'forbidden'}), 403
                return redirect(url_for('index'))
            g.user = user
            return f(*args, **kwargs)
        return wrapper
    return decorator


def subscription_required(db_getter):
    """Gates the trading surface. Admins always pass — they need to be able to
    support an account whose subscription has lapsed."""
    def decorator(f):
        @functools.wraps(f)
        def wrapper(*args, **kwargs):
            db = db_getter()
            user = current_user(db)
            if not user:
                if _wants_json():
                    return jsonify({'error': 'auth_required'}), 401
                return redirect(url_for('login', next=request.path))
            g.user = user
            if user['role'] == 'admin':
                g.subscription = {'plan': 'admin', 'days_left': 9999}
                return f(*args, **kwargs)
            sub = db.active_subscription(user['id'])
            if not sub:
                if _wants_json():
                    return jsonify({'error': 'subscription_required'}), 402
                return redirect(url_for('billing'))
            g.subscription = sub
            return f(*args, **kwargs)
        return wrapper
    return decorator

