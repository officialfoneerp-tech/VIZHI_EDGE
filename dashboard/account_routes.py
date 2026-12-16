"""Account System v1 — the routes layer.

Wires dashboard/accounts.py (the rules) into the Flask app: email
verification pages, the billing additions (submit a payment, request Live),
exchange selection, and the admin decisions screens.

Server-side gates live here and in app.py's set_mode; accounts.py stays the
single source of the rules. Nothing here prints, logs or returns a secret.
"""
import logging

from flask import (Blueprint, abort, jsonify, redirect, render_template,
                   request, url_for)

from dashboard import accounts
from dashboard import mailer
from dashboard.security import client_ip, public_base_url

logger = logging.getLogger(__name__)

bp = Blueprint('account_routes', __name__)


def register(app, db_getter):
    """Attach the routes and the Jinja context helper. Called once from
    dashboard.app after the app and db exist."""
    app.register_blueprint(bp)

    @app.context_processor
    def _account_context():
        try:
            from flask import g, session as _s
            db = db_getter()
            user = getattr(g, 'user', None)
            if user is None:
                uid = _s.get('uid')
                user = db.get_user(int(uid)) if uid else None
            if not user:
                return {}
            trial = accounts.trial_info(db, user['id'])
            return {'acct': {
                'email_verified': accounts.email_verified(db, user),
                'trial': trial,
                'has_paid': accounts.has_paid(db, user['id']),
                'live': accounts.live_state(db, user),
                'exchange': accounts.selected_exchange(db, user['id']),
            }}
        except Exception as e:
            logger.warning(f'account context unavailable: {type(e).__name__}')
            return {}


def _user_or_401(db, wants_json):
    from flask import g
    user = getattr(g, 'user', None)
    if not user:
        if wants_json:
            abort(401)
        abort(401)
    return user


def _admin_or_403(db):
    from dashboard.auth import current_user
    user = current_user(db)
    if not user or user.get('role') != 'admin':
        abort(403)
    return user


# ── Email verification ─────────────────────────────────────────────
_VERIFY_THROTTLE_S = 3600


def _send_verification(db, user):
    """Issue a fresh single-use token and email it. Returns (sent, limited):
    limited when a token was issued less than an hour ago — do not spam."""
    import time as _time
    last = db.get_meta(f'vtsent:{user["id"]}')
    try:
        if last and _time.time() - float(last) < _VERIFY_THROTTLE_S:
            return False, True
    except ValueError:
        pass
    token = accounts.issue_email_token(db, user['id'])
    if not token:
        return False, False
    db.set_meta(f'vtsent:{user["id"]}', str(_time.time()))
    base = public_base_url()
    link = f'{base}/verify-email/{user["id"]}/{token}'
    sent = mailer.send(user['email'], 'Confirm your email — VIZHI EDGE',
                       'Open this link to confirm your email address. It works once '
                       'and expires in 24 hours.\n\n'
                       f'{link}\n\n'
                       'If you did not create this account, ignore this email.')
    if not sent:
        logger.warning(f'verification email not sent (SMTP unconfigured?) user={user["id"]}')
    return sent, False


@bp.route('/verify-email')
def verify_email_page():
    from dashboard.app import _db, get_branding
    from dashboard.auth import current_user
    db = _db()
    user = current_user(db)
    if not user:
        return redirect(url_for('login', next='/verify-email'))
    if accounts.email_verified(db, user):
        return redirect(url_for('index'))
    sent, limited = False, False
    if request.args.get('resend') == '1':
        sent, limited = _send_verification(db, user)
    return render_template('verify_email.html', branding=get_branding(),
                           user=user, trial_days=accounts.TRIAL_DAYS,
                           sent=sent, limited=limited, invalid=False,
                           mail_ready=mailer.configured(),
                           support_email=__import__('dashboard.app', fromlist=['SUPPORT_EMAIL']).SUPPORT_EMAIL)


@bp.route('/resend_verification', methods=['POST'])
def resend_verification():
    """The verify_email.html form target. Login + CSRF (Flask-WTF) apply."""
    from dashboard.app import _db, get_branding
    from dashboard.auth import current_user
    db = _db()
    user = current_user(db)
    if not user:
        return redirect(url_for('login', next='/verify-email'))
    if accounts.email_verified(db, user):
        return redirect(url_for('index'))
    sent, limited = _send_verification(db, user)
    return render_template('verify_email.html', branding=get_branding(),
                           user=user, trial_days=accounts.TRIAL_DAYS,
                           sent=sent, limited=limited, invalid=False,
                           mail_ready=mailer.configured(),
                           support_email=__import__('dashboard.app', fromlist=['SUPPORT_EMAIL']).SUPPORT_EMAIL)


@bp.route('/verify-email/done')
def verify_email_link_done():
    """Landing for users who are already verified."""
    from dashboard.app import _db
    from dashboard.auth import current_user
    db = _db()
    if current_user(db):
        return redirect(url_for('index'))
    return redirect(url_for('login'))


@bp.route('/verify-email/<int:uid>/<token>')
def verify_email_link(uid, token):
    from dashboard.app import _db, get_branding, SUPPORT_EMAIL
    db = _db()
    if not accounts.check_email_token(db, uid, token):
        return render_template('verify_email.html', branding=get_branding(),
                               user={}, trial_days=accounts.TRIAL_DAYS,
                               sent=False, limited=False, invalid=True,
                               mail_ready=mailer.configured(),
                               support_email=SUPPORT_EMAIL), 400
    res = accounts.complete_verification(db, uid, ip=client_ip())
    return render_template('verify_email.html', branding=get_branding(),
                           user=db.get_user(uid) or {}, trial_days=accounts.TRIAL_DAYS,
                           sent=False, limited=False, invalid=False, done=True,
                           trial_granted=res.get('trial', False),
                           mail_ready=mailer.configured(),
                           support_email=SUPPORT_EMAIL)


# ── User actions ───────────────────────────────────────────────────
@bp.route('/api/account/submit_payment', methods=['POST'])
def api_submit_payment():
    from dashboard.app import _db
    from dashboard.auth import current_user
    db = _db()
    user = current_user(db)
    if not user:
        return jsonify({'error': 'auth_required'}), 401
    d = request.get_json(silent=True) or {}
    try:
        payment_cfg = __import__('dashboard.app', fromlist=['ConfigWriter']).ConfigWriter().load_config().get('payment', {}) or {}
    except Exception:
        payment_cfg = {}
    res = accounts.submit_payment(db, user['id'], d.get('method'), d.get('network'),
                                  d.get('reference'), payment_cfg,
                                  ip=client_ip())
    return (jsonify({'success': res['ok'], 'error': res.get('error'),
                     'payment_id': res.get('payment_id')}),
            200 if res['ok'] else 400)


@bp.route('/api/account/request_live', methods=['POST'])
def api_request_live():
    from dashboard.app import _db
    from dashboard.auth import current_user
    db = _db()
    user = current_user(db)
    if not user:
        return jsonify({'error': 'auth_required'}), 401
    d = request.get_json(silent=True) or {}
    exchange = str(d.get('exchange') or '').strip()
    if exchange:
        if not accounts.select_exchange(db, user['id'], exchange):
            return jsonify({'success': False, 'error': 'Unknown exchange.'}), 400
    res = accounts.request_live(db, user, ip=client_ip())
    return (jsonify({'success': res['ok'], 'status': res.get('status'),
                     'error': res.get('error')}),
            200 if res['ok'] else 400)


@bp.route('/api/account/select_exchange', methods=['POST'])
def api_select_exchange():
    from dashboard.app import _db
    from dashboard.auth import current_user
    db = _db()
    user = current_user(db)
    if not user:
        return jsonify({'error': 'auth_required'}), 401
    ex = (request.get_json(silent=True) or {}).get('exchange')
    if not accounts.select_exchange(db, user['id'], ex):
        return jsonify({'success': False, 'error': 'Unknown exchange.'}), 400
    db.log_action(user['id'], 'exchange_selected', f'user={user["id"]} exchange={ex}',
                  client_ip())
    return jsonify({'success': True, 'exchange': ex})


# ── Admin ──────────────────────────────────────────────────────────
@bp.route('/admin/accounts')
def admin_accounts_page():
    from flask import g
    from dashboard.app import _db, get_branding
    db = _db()
    actor = _admin_or_403(db)
    overview = accounts.admin_overview(db)
    users = {u['id']: u for u in db.list_users()}
    rows = []
    for uid, o in overview.items():
        u = users.get(uid) or {}
        rows.append({'uid': uid, 'email': u.get('email'), 'name': u.get('name'),
                     'status': u.get('status'), 'role': u.get('role'), **o})
    rows.sort(key=lambda r: (r['payment_status'] != 'pending',
                             r['live_status'] != 'LIVE_REQUESTED',
                             -(r['uid'] or 0)))
    payments = accounts.list_payments(db, limit=40)
    from dashboard.app import CURRENCY
    return render_template('admin_accounts.html', branding=get_branding(),
                           actor=actor, rows=rows, payments=payments,
                           currency=CURRENCY,
                           admin_whatsapp=accounts.DEFAULT_ADMIN_WHATSAPP)


def _manage_refusal(db, actor, uid):
    """None when `actor` may act on account `uid`, else the 403/404 response
    (accounts.may_manage: not yourself, not the owner, and only the owner
    manages another admin)."""
    target = db.get_user(uid)
    if not target:
        return jsonify({'success': False, 'error': 'No such user.'}), 404
    why = accounts.may_manage(db, actor, target)
    if why:
        db.log_action(actor['id'], 'admin_action_refused', f'user={uid} {request.path}', client_ip())
        return jsonify({'success': False, 'error': why}), 403
    return None


@bp.route('/api/admin/accounts/decide', methods=['POST'])
def api_admin_decide():
    from flask import g
    from dashboard.app import _db
    db = _db()
    actor = _admin_or_403(db)
    d = request.get_json(silent=True) or {}
    kind, action = d.get('kind'), d.get('action')
    ip = client_ip()
    try:
        if kind == 'payment':
            payment_owner = accounts.payment_user_id(db, int(d.get('id')))
            if payment_owner is not None:
                refused = _manage_refusal(db, actor, payment_owner)
                if refused:
                    return refused
            res = accounts.decide_payment(db, int(d.get('id')), action, actor['id'], ip)
            ok = res['ok']
        elif kind == 'live':
            refused = _manage_refusal(db, actor, int(d.get('id')))
            if refused:
                return refused
            res = accounts.decide_live(db, int(d.get('id')), action, actor['id'],
                                       note=d.get('note'), ip=ip)
            ok = res['ok']
        elif kind == 'trial':
            refused = _manage_refusal(db, actor, int(d.get('id')))
            if refused:
                return refused
            res = accounts.admin_trial(db, int(d.get('id')), action, actor['id'], ip)
            ok = bool(res)
        else:
            return jsonify({'success': False, 'error': 'Unknown decision kind.'}), 400
    except (TypeError, ValueError):
        return jsonify({'success': False, 'error': 'Bad id.'}), 400
    return (jsonify({'success': ok, 'error': res.get('error') if isinstance(res, dict) else None}),
            200 if ok else 400)


@bp.route('/api/admin/accounts/verify_email', methods=['POST'])
def api_admin_verify_email():
    """Manual verification when SMTP is not configured."""
    from flask import g
    from dashboard.app import _db
    db = _db()
    actor = _admin_or_403(db)
    d = request.get_json(silent=True) or {}
    try:
        uid = int(d.get('id'))
    except (TypeError, ValueError):
        return jsonify({'success': False, 'error': 'Bad id.'}), 400
    refused = _manage_refusal(db, actor, uid)
    if refused:
        return refused
    res = accounts.complete_verification(db, uid, actor_id=actor['id'],
                                         ip=client_ip())
    return jsonify({'success': bool(res.get('verified')), 'trial': bool(res.get('trial'))})
