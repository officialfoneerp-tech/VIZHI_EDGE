"""Web-layer security for the dashboard: response headers, the public static
file allowlist, and user-safe error messages.

Nothing here touches trading logic. `install(app)` is called once from
dashboard/app.py.
"""
import logging
import os
import secrets

from flask import abort, request
from ccxt.base import errors as ccxt_errors   # not `ccxt.X`: tests swap the module

logger = logging.getLogger(__name__)

# --------------------------------------------------------------------------
# Content Security Policy
#
# Origins are exactly what the pages load: Google Fonts (CSS + font files),
# cdnjs (Chart.js) and TradingView (tv.js and the chart iframe, dashboard only,
# on demand). Cloudflare's email-decode script is served same-origin (/cdn-cgi).
#
# Inline <script> blocks are allowed only through a per-response nonce that is
# injected into every script tag. Inline event attributes (onclick=...,
# onsubmit=...) are explicitly confined to script-src-attr because the frozen
# templates still use them; a script injection cannot use them to run
# arbitrary code without a matching element. frame-ancestors 'none' is the
# clickjacking protection.
# --------------------------------------------------------------------------
def csp(nonce):
    return '; '.join([
        "default-src 'self'",
        f"script-src 'self' 'nonce-{nonce}' https://cdnjs.cloudflare.com https://s3.tradingview.com",
        "script-src-attr 'unsafe-inline'",
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
        "font-src 'self' https://fonts.gstatic.com data:",
        "img-src 'self' data: blob:",
        "connect-src 'self'",
        "frame-src https://*.tradingview.com",
        "frame-ancestors 'none'",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
    ])


# Static policy string for callers/tests that need the configured origins.
CSP = csp('__nonce__')


def _nonce_html(resp, nonce):
    """Add the response nonce to every <script> tag that does not have one."""
    import re
    if resp.mimetype != 'text/html' or resp.direct_passthrough:
        return resp
    body = resp.get_data(as_text=True)
    if '<script' not in body:
        return resp
    body = re.sub(r'<script(?![^>]*\bnonce=)',
                  f'<script nonce="{nonce}"', body, flags=re.IGNORECASE)
    resp.set_data(body)
    return resp

HSTS = 'max-age=31536000'          # one year; no includeSubDomains (other hosts on the domain)


def _https_request(app):
    """True when the browser reached us over HTTPS: directly, or via
    Cloudflare/nginx (X-Forwarded-Proto), or the deployment says it is HTTPS
    (SESSION_COOKIE_SECURE=1, which production sets)."""
    return bool(request.is_secure
                or request.headers.get('X-Forwarded-Proto', '').split(',')[0].strip() == 'https'
                or app.config.get('SESSION_COOKIE_SECURE'))


def _set_headers(app, resp):
    h = resp.headers
    nonce = secrets.token_urlsafe(18)
    resp = _nonce_html(resp, nonce)
    csp_header = ('Content-Security-Policy-Report-Only'
                  if os.environ.get('CSP_REPORT_ONLY') == '1' else 'Content-Security-Policy')
    h.setdefault(csp_header, csp(nonce))
    h.setdefault('X-Frame-Options', 'DENY')
    h.setdefault('X-Content-Type-Options', 'nosniff')
    h.setdefault('Referrer-Policy', 'same-origin')
    h.setdefault('Permissions-Policy', 'camera=(), microphone=(), geolocation=(), payment=()')
    h.setdefault('Cross-Origin-Opener-Policy', 'same-origin')
    if _https_request(app):
        h.setdefault('Strict-Transport-Security', HSTS)
    return resp


# --------------------------------------------------------------------------
# Public static files
#
# Only files this release ships are served from /static. Anything else in the
# static folder on a server (old builds, editor backups, files left behind by
# earlier deploys) returns 404 without having to delete it from disk.
# --------------------------------------------------------------------------
STATIC_FILES = frozenset({
    'style-tw.css',
    'manifest.json',
    'vendor/lightweight-charts.standalone.production.js',   # UI V2 charts
    'js/ve-core.js',
    'js/dashboard.js',
})
STATIC_DIRS = ('icons/', 'brand/', 'social/')
STATIC_EXT = ('.png', '.svg', '.ico', '.jpg', '.jpeg', '.webp')


def static_allowed(rel):
    rel = (rel or '').replace('\\', '/')
    if '..' in rel.split('/'):
        return False
    if rel in STATIC_FILES:
        return True
    return rel.startswith(STATIC_DIRS) and rel.lower().endswith(STATIC_EXT)


def _guard_static():
    path = request.path or ''
    if path.startswith('/static/') and not static_allowed(path[len('/static/'):]):
        abort(404)


def install(app):
    app.before_request(_guard_static)
    app.after_request(lambda resp: _set_headers(app, resp))


# --------------------------------------------------------------------------
# User-safe errors
# --------------------------------------------------------------------------
def public_error(e, *, context, uid=None, exchange='Binance'):
    """A sentence safe to show the account holder. The exception itself (which
    can carry request details, order ids or other internals) goes only to the
    server log, tagged with a short reference the user can quote to support."""
    ref = secrets.token_hex(3)
    logger.warning(f"[user {uid}] {context} failed (ref {ref}): {type(e).__name__}: {e}")
    tail = f' (ref {ref})'
    text = str(e)
    if isinstance(e, ccxt_errors.PermissionDenied):
        msg = (f'{exchange} refused this request for your API key — check that the key has the '
               f'needed permissions and allows this server\'s IP address.')
    elif isinstance(e, ccxt_errors.AccountSuspended):         # subclass of AuthenticationError
        msg = f'{exchange} reports that this account is restricted.'
    elif isinstance(e, ccxt_errors.AuthenticationError) or '-2015' in text or '-2014' in text:
        msg = (f'{exchange} rejected the API key. Check that the key and secret are correct and '
               f'active, Futures is enabled, and the key allows this server\'s IP address.')
    elif isinstance(e, ccxt_errors.InsufficientFunds):
        msg = f'{exchange} reports insufficient funds for this action.'
    elif isinstance(e, (ccxt_errors.RateLimitExceeded, ccxt_errors.DDoSProtection)):
        msg = f'{exchange} is limiting requests right now. Try again in a minute.'
    elif isinstance(e, ccxt_errors.InvalidNonce):
        msg = f'{exchange} rejected the request time. Try again shortly.'
    elif (isinstance(e, (ccxt_errors.NetworkError, TimeoutError, ConnectionError))
          or 'timed out' in text.lower() or 'timeout' in text.lower()):
        # also plain exceptions: the exchange handler re-raises some as RuntimeError
        msg = f'{exchange} could not be reached. Try again shortly.'
    elif isinstance(e, ccxt_errors.BaseError):
        msg = f'{exchange} returned an error. It has been logged for support.'
    else:
        msg = 'Something went wrong. It has been logged for support.'
    return msg + tail


def public_base_url():
    """The dashboard's own address for links sent by email or Telegram
    (password reset, email verification).

    PUBLIC_URL (e.g. https://app.vizhi.me) when it is set. Never the request's
    Host header when it is: that header is chosen by whoever sends the request,
    so a reset asked for with `Host: evil.example` would mail the victim a
    working token on the attacker's domain. Without PUBLIC_URL the request
    host is used, as before, and a warning is logged once.
    """
    import os
    from flask import request
    base = (os.environ.get('PUBLIC_URL') or '').strip().rstrip('/')
    if base.startswith(('https://', 'http://')):
        return base
    global _PUBLIC_URL_WARNED
    if not _PUBLIC_URL_WARNED:
        _PUBLIC_URL_WARNED = True
        logging.getLogger(__name__).warning(
            'PUBLIC_URL is not set - emailed links use the request Host header. '
            'Set PUBLIC_URL=https://<dashboard host> in .env.')
    return request.host_url.rstrip('/')


_PUBLIC_URL_WARNED = False


def client_ip():
    """The visitor's IP, for throttles and the audit log.

    Only X-Real-IP is read: nginx sets it on every request from its own
    $remote_addr, overwriting anything the client sent. Behind Cloudflare,
    nginx's real-IP module (deploy/nginx.conf + install.sh) turns
    $remote_addr into the visitor's address, and only for connections that
    really come from Cloudflare. CF-Connecting-IP and X-Forwarded-For are NOT
    read here: anyone can send them straight to the server, and they made
    every per-IP limit bypassable.
    """
    val = (request.headers.get('X-Real-IP') or '').strip()
    return val or request.remote_addr or 'unknown'


def safe_next(target, default='/'):
    """A post-login redirect target that stays on this site.

    Only a path on this host: it must start with one '/', and may not hold a
    backslash or a control character. Browsers read '/\\evil.com' (and
    '/\t/evil.com') as '//evil.com', so a plain startswith('/') and not '//'
    check sent people to another site after they signed in.
    """
    from urllib.parse import urlsplit
    t = target or ''
    if (not t.startswith('/') or t.startswith('//') or '\\' in t
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in t)):
        return default
    parts = urlsplit(t)
    if parts.scheme or parts.netloc:
        return default
    return t
