"""Connect ONE Gate.io APIv4 key to ONE existing account, as an admin.

The deployed dashboard still has the Binance-only connection page: it stores a
key but writes no per-user exchange registry, so every account reads back as
the platform exchange. Until the account-system UI ships, a Gate.io user can
only be onboarded by hand - which means editing the database and encrypting a
secret by hand, with no verification and no guard. This tool is that step,
done once, reviewably:

    verify the key against Gate.io  ->  store it encrypted  ->  point the
    user's ONE connection slot at Gate.io

and nothing else. It never enables Gate.io LIVE, never grants Live permission,
never touches config.yaml, .env, the strategy, the margin caps or another
account, and never writes while real money is at stake.

    # what is connected today (read-only, no credentials needed)
    python tools/gateio_admin_connect.py --status --user-id 23

    # full preflight: every guard, plus the real Gate.io key check. Writes NOTHING.
    python tools/gateio_admin_connect.py --connect --user-id 23 --email trader@example.com

    # the same checks, then store (the only writing invocation)
    python tools/gateio_admin_connect.py --connect --user-id 23 --email trader@example.com \
        --apply --confirmed CONNECT

    # remove the connection (refused while real positions are open)
    python tools/gateio_admin_connect.py --disconnect --user-id 23 --email trader@example.com \
        --apply --confirmed DISCONNECT

SAFETY
  * READ-ONLY by default. Nothing is written without --apply AND the typed
    --confirmed word, and --email must match the account being changed.
  * The key and secret are read ONLY from the environment
    (GATEIO_API_KEY / GATEIO_API_SECRET), never from the command line, where
    they would land in the shell history and the process list. They are never
    printed, logged or stored in the clear: only a SHA-256 fingerprint is
    reported, and the output is scanned for them before it is shown.
  * Verification is GET-only (`GateioHandler.verify_connection`, the same
    check the dashboard uses). No order is placed, cancelled or modified, and
    no account setting on the exchange is changed.
  * ONE active exchange connection per user, as the engine assumes: another
    exchange already connected is refused, never silently replaced, and a new
    key for Gate.io needs --replace.
  * Any credential write is refused while the account has an OPEN or PENDING
    real-money row, and refused when that count cannot be read - the same
    fail-closed guard the production dashboard enforces.
  * Live permission and paper/real mode are never touched; the tool asserts
    afterwards that they did not move.
  * Gate.io LIVE stays globally disabled: switching it on means
    `live_enabled_exchanges` in config.yaml or LIVE_ENABLED_EXCHANGES, which
    this tool neither reads for permission nor writes.
"""
import argparse
import hashlib
import json
import os
import pathlib
import sys
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

EXCHANGE = 'gateio'
LABEL = 'Gate.io'
KEY_ENV = 'GATEIO_API_KEY'
SECRET_ENV = 'GATEIO_API_SECRET'
DEFAULT_DB = 'sqlite:///database/tradingbot.db'
PLATFORM_EXCHANGE = 'binance'       # core.exchange_factory.user_exchange_id's default
MIN_CREDENTIAL_LEN = 16             # a Gate.io APIv4 key/secret is far longer


# ── the account registry ────────────────────────────────
# ONE implementation, in core, shared with the dashboard's connect routes and
# read by the engine (core.exchange_factory.user_exchange_id). Re-exported here
# under the names this tool and its tests use.
from core.exchange_credentials import (          # noqa: E402
    key_fingerprint, key_slot, cred_slot, sel_slot, claim_key, credential_holder,
    active_connection, open_real_money_trades, connect_blocker, disconnect_blocker,
    store, clear)


# ── results ─────────────────────────────────────────────────────────
class Result:
    """What the operation decided, with the reason trail that produced it."""

    def __init__(self):
        self.ok = False
        self.applied = False
        self.code = None
        self.error = None
        self.checks = []            # (name, 'PASS' | 'FAIL' | 'INFO', detail)
        self.report = {}

    def check(self, name, state, detail=''):
        self.checks.append((name, state, str(detail)))
        return self

    def refuse(self, code, error, name=None):
        self.ok, self.code, self.error = False, code, error
        self.check(name or code, 'FAIL', error)
        return self

    def accept(self, **report):
        self.ok, self.code, self.error = True, None, None
        self.report.update(report)
        return self

    def __repr__(self):
        return f'<Result ok={self.ok} applied={self.applied} code={self.code}>'


def _snapshot(db, uid):
    """The fields this tool must leave exactly as they were."""
    st = db.get_user_settings(uid) or {}
    return {'live': db.get_meta(f'live:{int(uid)}'),
            'paper_mode': bool(st.get('paper_mode')),
            'health_status': st.get('health_status'),
            'strategy_mode': st.get('strategy_mode')}


def _assert_untouched(db, uid, before, result):
    """Live permission and paper/real mode are not ours to change (req 7)."""
    after = _snapshot(db, uid)
    moved = [k for k in ('live', 'paper_mode', 'health_status', 'strategy_mode')
             if before.get(k) != after.get(k)]
    if moved:
        result.check('live/mode untouched', 'FAIL', f"changed: {', '.join(moved)}")
    else:
        result.check('live/mode untouched', 'PASS',
                     f"live={before['live'] or 'none'} paper_mode={before['paper_mode']}")
    return not moved


# ── verification against Gate.io itself ─────────────────────────────
def verify_credentials(config, user_id, api_key, api_secret, handler_factory=None):
    """GET-only check of a key against Gate.io: futures account access, one-way
    mode, market access and trading scope. Raises GateVerificationError with a
    message that is safe to repeat; places nothing."""
    from core.gateio_handler import GateioHandler, gate_client_class
    factory = handler_factory
    if factory is None:
        def factory(cfg, **kw):
            return GateioHandler(cfg, client_class=gate_client_class(), **kw)
    probe = None
    try:
        # dry_run is forced OFF for the check itself (it must reach Gate), and
        # the handler is discarded immediately: it is never used to trade.
        probe = factory(dict(config or {}, dry_run=False), api_key=api_key,
                        api_secret=api_secret, user_id=user_id)
        return probe.verify_connection()
    finally:
        if probe is not None:
            try:
                probe.close()
            except Exception:
                pass


# ── connect ─────────────────────────────────────────────────────────
def connect(db, config, user_id, api_key, api_secret, *, exchange=EXCHANGE, email=None,
            apply=False, replace=False, encrypt=None, handler_factory=None, actor=None, ip=None):
    """Make a VERIFIED Gate.io key the account's one active connection.

    Every guard runs before Gate.io is contacted and before anything is
    written; with apply=False the whole preflight runs and nothing is stored.
    """
    r = Result()
    uid = int(user_id)

    # 1. this tool onboards Gate.io and nothing else.
    if str(exchange or '').lower() != EXCHANGE:
        return r.refuse('exchange_not_supported',
                        f"This tool connects {LABEL} only (asked for {exchange!r}).")
    r.check('exchange', 'PASS', EXCHANGE)

    if not api_key or not api_secret:
        return r.refuse('credentials_missing',
                        f'Set {KEY_ENV} and {SECRET_ENV} in the environment.')
    if (api_key.strip() != api_key or api_secret.strip() != api_secret
            or min(len(api_key), len(api_secret)) < MIN_CREDENTIAL_LEN):
        # Whitespace is how a copy-paste error reaches the exchange as a
        # different key; a short value is not a Gate.io APIv4 credential.
        return r.refuse('credentials_invalid',
                        f'{KEY_ENV} / {SECRET_ENV} do not look like a Gate.io APIv4 key pair '
                        f'(too short, or surrounded by whitespace).')

    # 2. the right account, named twice.
    user = db.get_user(uid)
    if not user:
        return r.refuse('user_not_found', f'No account with user id {uid}.')
    if email and str(email).strip().lower() != str(user['email']).strip().lower():
        return r.refuse('user_mismatch',
                        f'User {uid} is not {email} - refusing to touch another account.')
    r.check('account', 'PASS', f"user={uid} {user['email']} role={user.get('role')}")

    before = _snapshot(db, uid)
    fingerprint = key_fingerprint(EXCHANGE, api_key)

    # 3-5. every credential guard, from the one implementation the dashboard
    #      uses: open real-money rows (fail-closed), ONE active connection,
    #      and a key another account already holds.
    blocked = connect_blocker(db, uid, EXCHANGE, fingerprint, replace=replace)
    if blocked:
        code, message = blocked
        if code == 'credential_in_use':
            # The admin may be told WHICH account holds it; the dashboard may not.
            holder = credential_holder(db, fingerprint, exclude_uid=uid)
            message = (f'This API key is already connected to user {holder}. Create a '
                       f'separate key for user {uid}.')
        return r.refuse(code, message)
    current = active_connection(db, uid)
    r.check('open real-money rows', 'PASS', '0')
    r.check('one active connection', 'PASS',
            'replacing the existing Gate.io key' if current else 'slot is free')
    r.check('key not in use elsewhere', 'PASS', f'fingerprint {fingerprint[:12]}')

    # 6. the exchange decides whether the key is good - read-only.
    from core.gateio_handler import GateVerificationError
    try:
        info = verify_credentials(config, uid, api_key, api_secret, handler_factory)
    except GateVerificationError as ge:
        return r.refuse(f'gateio_{ge.code}', ge.message, name='Gate.io verification')
    except Exception as e:
        return r.refuse('verification_failed',
                        f'{LABEL} verification did not complete ({type(e).__name__}) - '
                        f'nothing was stored.', name='Gate.io verification')
    wallet = float(info.get('wallet') or 0)
    r.check('Gate.io verification', 'PASS',
            f"wallet {wallet:.4f} USDT, {info.get('markets')} USDT perpetual markets, "
            f"trade scope {info.get('trade_scope')}")
    if str(info.get('trade_scope')) != 'confirmed':
        r.check('trade scope', 'INFO',
                'not confirmed by the probe - the key may still be read-only')

    from core.exchange_factory import live_execution_enabled
    live_on = live_execution_enabled(EXCHANGE, config)
    r.check('Gate.io LIVE globally', 'INFO',
            'ENABLED' if live_on else 'disabled (no real Gate.io orders until an operator '
                                      'enables it)')

    base = dict(exchange=EXCHANGE, user_id=uid, email=user['email'],
                fingerprint=fingerprint[:12], wallet=round(wallet, 4),
                markets=info.get('markets'), trade_scope=info.get('trade_scope'),
                replacing=bool(current), gate_live_enabled=live_on,
                live_status=before['live'], paper_mode=before['paper_mode'])

    # 7. preflight stops here.
    if not apply:
        r.accept(**base, stored=False)
        r.check('writes', 'INFO', 'none - preflight only (--apply to store)')
        return r

    if encrypt is None:
        from core.config_writer import ConfigWriter
        encrypt = ConfigWriter().encrypt_secret

    # 8. the registry is written first and rolled back if the credential
    #    cannot be stored - core.exchange_credentials.store owns that order.
    code, previous_fp = store(db, uid, EXCHANGE, fingerprint,
                              encrypt(api_key), encrypt(api_secret), stop_bot=bool(current))
    if code:
        return r.refuse(code, previous_fp)

    r.applied = True
    detail = f'user={uid} exchange={EXCHANGE} key={fingerprint[:12]} by=admin-cli'
    if previous_fp:
        db.log_action(actor, 'replace_exchange_credential',
                      f'{detail} old={previous_fp[:12]}', ip)
    db.log_action(actor, 'connect_exchange', detail, ip)

    st = db.get_user_settings(uid) or {}
    cred = active_connection(db, uid) or {}
    r.check('stored encrypted', 'PASS' if (st.get('api_key_enc')
                                          and api_key not in str(st.get('api_key_enc'))
                                          and api_secret not in str(st.get('api_secret_enc')))
            else 'FAIL', 'key and secret are ciphertext, not plaintext')
    r.check('registry', 'PASS' if cred.get('exchange') == EXCHANGE else 'FAIL',
            f"excred:{uid} -> {cred.get('exchange')} (fingerprint only)")
    r.check('exsel', 'PASS' if db.get_meta(sel_slot(uid)) == EXCHANGE else 'FAIL', EXCHANGE)
    _assert_untouched(db, uid, before, r)
    r.accept(**base, stored=True)
    return r


# ── disconnect ──────────────────────────────────────────────────────
def disconnect(db, user_id, *, email=None, apply=False, actor=None, ip=None):
    """Remove the account's exchange connection, under the same guard."""
    r = Result()
    uid = int(user_id)
    user = db.get_user(uid)
    if not user:
        return r.refuse('user_not_found', f'No account with user id {uid}.')
    if email and str(email).strip().lower() != str(user['email']).strip().lower():
        return r.refuse('user_mismatch',
                        f'User {uid} is not {email} - refusing to touch another account.')
    r.check('account', 'PASS', f"user={uid} {user['email']}")

    current = active_connection(db, uid)
    if not current:
        return r.refuse('no_connection', f'User {uid} has no exchange connection.')
    r.check('active connection', 'PASS', f"{current['exchange']} ({current['source']})")

    before = _snapshot(db, uid)
    blocked = disconnect_blocker(db, uid)
    if blocked:
        return r.refuse(*blocked)
    r.check('open real-money rows', 'PASS', '0')

    base = dict(exchange=current['exchange'], user_id=uid, email=user['email'],
                fingerprint=(current.get('fingerprint') or '')[:12] or None)
    if not apply:
        r.accept(**base, removed=False)
        r.check('writes', 'INFO', 'none - preflight only (--apply to remove)')
        return r

    # Stops the bot before the key goes: never a running runtime without
    # credentials.
    if clear(db, uid) is False:
        return r.refuse('storage_failed', 'The credential could not be cleared.')
    r.applied = True
    db.log_action(actor, 'disconnect_exchange',
                  f"user={uid} exchange={current['exchange']} by=admin-cli", ip)
    r.check('credential cleared', 'PASS' if not (db.get_user_settings(uid) or {}).get('api_key_enc')
            else 'FAIL', 'api_key_enc, api_secret_enc, api_verified cleared; bot stopped')
    r.check('registry cleared', 'PASS' if active_connection(db, uid) is None else 'FAIL',
            f'excred:{uid} removed')
    _assert_untouched(db, uid, before, r)
    r.accept(**base, removed=True)
    return r


# ── status ──────────────────────────────────────────────────────────
def status(db, config, user_id):
    """What is connected today. Reads only; needs no credentials."""
    r = Result()
    uid = int(user_id)
    user = db.get_user(uid)
    if not user:
        return r.refuse('user_not_found', f'No account with user id {uid}.')
    from core.exchange_factory import live_execution_enabled, user_exchange_id
    st = db.get_user_settings(uid) or {}
    cred = active_connection(db, uid)
    try:
        open_rows = open_real_money_trades(db, uid)
    except Exception as e:
        open_rows = f'unreadable ({type(e).__name__})'
    r.check('account', 'INFO', f"user={uid} {user['email']} role={user.get('role')}")
    r.check('active connection', 'INFO',
            f"{cred['exchange']} ({cred['source']}, key {(cred.get('fingerprint') or '-')[:12]})"
            if cred else 'none')
    r.check('engine sees exchange', 'INFO', user_exchange_id(db, uid))
    r.check('selected exchange', 'INFO', db.get_meta(sel_slot(uid)) or 'none')
    r.check('credential stored', 'INFO',
            f"key={bool(st.get('api_key_enc'))} secret={bool(st.get('api_secret_enc'))} "
            f"verified={bool(st.get('api_verified'))}")
    r.check('mode', 'INFO', f"paper_mode={bool(st.get('paper_mode'))} "
                            f"bot_enabled={bool(st.get('bot_enabled'))} "
                            f"health={st.get('health_status')}")
    r.check('live permission', 'INFO', db.get_meta(f'live:{uid}') or 'none')
    r.check('open real-money rows', 'INFO', open_rows)
    r.check('Gate.io LIVE globally', 'INFO',
            'ENABLED' if live_execution_enabled(EXCHANGE, config) else 'disabled')
    return r.accept(user_id=uid, email=user['email'],
                    exchange=(cred or {}).get('exchange'))


# ── CLI ─────────────────────────────────────────────────────────────
class Printer:
    """Collects everything shown, so the secrets can be proved absent."""

    def __init__(self, secrets=(), stream=None):
        # Only a value long enough to be a credential is scanned for: a one or
        # two character "secret" would match ordinary words and shred the page.
        self._secrets = [s for s in secrets if s and len(s) >= 8]
        self._stream = stream or sys.stdout
        self.lines = []

    def __call__(self, text=''):
        self.lines.append(str(text))

    def flush(self):
        body = '\n'.join(self.lines)
        leaked = False
        for s in self._secrets:
            if s in body:                      # belt and braces: never reachable
                body = body.replace(s, '[REDACTED]')
                leaked = True
        if leaked:
            body = '!! a credential reached the output and was redacted\n' + body
        print(body, file=self._stream)


def redact_db_url(url):
    """A DSN can carry a password. Show where it points, not how to log in."""
    url = str(url or '')
    if '@' in url:
        scheme, _, rest = url.partition('://')
        return f"{scheme}://***@{rest.split('@', 1)[1]}"
    return url


def render(p, title, result):
    p(title)
    p('-' * len(title))
    for name, state, detail in result.checks:
        mark = {'PASS': 'ok  ', 'FAIL': 'FAIL', 'INFO': '    '}.get(state, '    ')
        p(f'  {mark} {name:30} {detail}')
    p('')
    if result.ok:
        p(f"  RESULT   {'APPLIED' if result.applied else 'PREFLIGHT PASS (nothing written)'}")
        for k in ('exchange', 'user_id', 'email', 'fingerprint', 'wallet', 'markets',
                  'trade_scope', 'gate_live_enabled', 'live_status', 'paper_mode'):
            if k in result.report:
                p(f'    {k:22} {result.report[k]}')
    else:
        p(f'  REFUSED  [{result.code}] {result.error}')
        p('           nothing was written.')
    p('')


def main(argv=None):
    ap = argparse.ArgumentParser(
        description='Connect a Gate.io APIv4 key to one account (admin, read-only by default).')
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument('--status', action='store_true', help='report what is connected')
    mode.add_argument('--connect', action='store_true', help='verify and connect Gate.io')
    mode.add_argument('--disconnect', action='store_true', help='remove the connection')
    ap.add_argument('--user-id', type=int, required=True)
    ap.add_argument('--email', help='the account\'s login email - required to write')
    ap.add_argument('--exchange', default=EXCHANGE, help='must be gateio')
    ap.add_argument('--replace', action='store_true',
                    help='replace an existing Gate.io key for this user')
    ap.add_argument('--apply', action='store_true', help='actually write (default: preflight)')
    ap.add_argument('--confirmed', default='',
                    help="type CONNECT or DISCONNECT to confirm --apply")
    ap.add_argument('--database-url', default=os.environ.get('DATABASE_URL', DEFAULT_DB))
    args = ap.parse_args(argv)

    api_key = os.environ.get(KEY_ENV, '')
    api_secret = os.environ.get(SECRET_ENV, '')
    p = Printer(secrets=(api_key, api_secret))
    try:
        from database.db_handler import DBHandler
        from core.config_writer import ConfigWriter
        db = DBHandler(args.database_url)
        config = ConfigWriter().load_config()

        p(f'VIZHI EDGE - {LABEL} admin onboarding')
        p(f'  database   {redact_db_url(args.database_url)}')
        p(f'  mode       {"APPLY (writes)" if args.apply else "preflight (read-only)"}')
        p('')

        if args.status:
            result = status(db, config, args.user_id)
            render(p, f'Account {args.user_id}', result)
            return 0 if result.ok else 2

        word = 'CONNECT' if args.connect else 'DISCONNECT'
        if args.apply and (args.confirmed != word or not args.email):
            missing = ([f'--confirmed {word}'] if args.confirmed != word else []) + \
                      (['--email <login>'] if not args.email else [])
            p(f"REFUSED  --apply also needs {' and '.join(missing)} - nothing was written.")
            return 2

        if args.connect:
            result = connect(db, config, args.user_id, api_key, api_secret,
                             exchange=args.exchange, email=args.email, apply=args.apply,
                             replace=args.replace, actor=None)
            render(p, f'Connect {LABEL} to user {args.user_id}', result)
        else:
            result = disconnect(db, args.user_id, email=args.email, apply=args.apply)
            render(p, f'Disconnect user {args.user_id}', result)
        if result.ok and not args.apply:
            p(f'  next: re-run with --apply --confirmed {word} --email <login>')
        return 0 if result.ok else 2
    finally:
        api_key = api_secret = None
        p.flush()


if __name__ == '__main__':
    sys.exit(main())
