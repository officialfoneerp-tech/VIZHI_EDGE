# SECURITY AUDIT — VIZHI EDGE

Scope: authentication, authorisation, account isolation, credential storage,
web protections, SQL, dependency advisories, logging, backup handling and the
deployment surface. Method: manual route-by-route review, targeted tests,
`bandit`, `pyflakes`, OSV advisory queries, and browser/HTTP rendering.
No production data or keys were used.

## 1. Authentication & session
- Passwords: `werkzeug.security.generate_password_hash` / `check_password_hash`
  (salted, adaptive). No plaintext, no reversible storage.
- Session: signed Flask cookie, `HttpOnly`, `SameSite=Lax`, 14-day lifetime,
  `Secure` when `SESSION_COOKIE_SECURE=1` (documented production setting).
  `start_session` clears the session first (fixation defence) and stamps a
  per-account `session_version`; password reset/change bumps it, invalidating
  every older session.
- Login throttling: per-email 6 tries / 15 min, per-IP 30 / 15 min, 15-min
  lockout; failed attempts written to the audit log. In-memory by design
  (single worker) — resets on restart, documented residual risk.
- Password reset: 32-byte token, stored only as SHA-256, 15-minute expiry,
  single use, request throttled per email/IP, reset link host pinned
  (`PUBLIC_URL`, never the request Host header).
- Email verification: one-time token, single use; `SIGNUPS_CLOSED` and admin
  decisions enforced server-side.

## 2. Authorisation & account isolation
- `login_required`, `admin_required`, `subscription_required` wrap every
  sensitive route; the active strategy plan is checked server-side
  (`core/strategy_access.is_pro` fails closed).
- Data scoping: `_scope_uid()` returns the session user unless the caller is an
  admin; every user query is `WHERE user_id = :uid`; admin-only routes are
  decorated. Cross-user tests (`tests/test_security_scoping.py`,
  `tests/test_accounts_integration.py`) pass.
- Admin safety: an admin cannot suspend/delete/revoke the owner; only the owner
  manages another admin (`test_an_admin_cannot_act_on_the_owner`,
  `test_only_the_owner_manages_another_admin`).
- Real-money Live access needs admin / confirmed payment / approved request;
  the engine re-checks it every cycle and fails closed.

## 3. Credential storage
- API keys/secrets are Fernet-encrypted (`core/config_writer.py`); key file is
  `/etc/tradingbot/encryption.key` or `.encryption.key`, chmod 600. A token
  that cannot decrypt returns `None` (never the ciphertext as a key).
- `bot_state` stores only `excred:<uid>`, `exkey:<sha256>`, `exsel:<uid>` — no
  secret ever.
- Error text is user-safe (`public_error`) and redacts secrets; Gate adapter
  strips its own key/secret from exception text.
- `.env` is 0600 (preflight enforces); deploy scripts create it with umask 077.
- Backup dumps contain encrypted keys and account data, gzip, 0600 under a 0700
  directory; they do **not** contain the encryption key. Keep the key separate.

## 4. Web protections
- CSRF: Flask-WTF `CSRFProtect` on the app; every form/JS POST carries a token
  (verified across templates).
- Headers: CSP, `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy`,
  `Permissions-Policy`, COOP, HSTS over HTTPS.
- CSP currently allows `'unsafe-inline'` for scripts because templates use
  inline blocks. Residual risk: an injected inline script would run. All
  dynamic HTML goes through `esc()`/textContent; no `eval`, `exec`, `pickle` or
  shell interpolation of user input. Removing `unsafe-inline` (nonces) is a
  follow-up, not done here to avoid a UI rewrite.
- Static files: strict allowlist by exact name/prefix/extension; `..` rejected;
  anything else 404s.
- Client IP: Cloudflare/nginx headers are only trusted behind those proxies
  (documented in `dashboard/security.py`); tests pin the behaviour.
- SQL: every query is parameterised (`:uid`, `:lim`, `:d`, …). Bandit's B608
  hits are f-strings that interpolate **constants** (`REAL_ONLY`,
  `_date_trunc_sql()`), not user input.

## 5. Dependency advisories (OSV query, 2026-12-04)
Found and **bumped** in `requirements.txt`; full suite re-run afterwards:

| Package | Before | Advisory | Fixed in | Now |
|---|---|---|---|---|
| Flask | 3.0.3 | GHSA-68rp-wp8r-4726 (session `Vary: Cookie`), PYSEC-2026-2151 | 3.1.3 | **3.1.3** (0 advisories) |
| python-dotenv | 1.0.1 | GHSA-mf9w-mj56-hr94 (symlink write via `set_key`), PYSEC-2026-2270 | 1.2.2 | **1.2.4** (0) |
| cryptography | 49.0.0 | GHSA-g6cj-pr64-35w5 / PYSEC-2026-3552 (PKCS#7 oracle) | 50.0.0 | **51.0.1** (0) |

All other pinned packages queried: **0 advisories**.

## 6. Static analysis
- `bandit -r core database dashboard main.py tools`: **0 HIGH**, 15 MEDIUM
  (all reviewed false positives: parameterised SQL constants, `requests` calls
  that do carry a timeout, temp paths in research tools), 95 LOW.
- `pyflakes`: no undefined names; findings were unused imports/variables only
  (one real dead duplicate method removed, see D3).

## 7. Findings
| ID | Finding | Severity | Status |
|---|---|---|---|
| SEC1 | Three dependency advisories (Flask, dotenv, cryptography) | High | **fixed**, re-audited 0 |
| SEC2 | CSP allows inline scripts | Medium residual | accepted, documented |
| SEC3 | Login throttle is in-memory | Low | accepted (single worker) |
| SEC4 | Duplicate order-path implementation could hide a security edit | Medium | fixed (D3) |
| SEC5 | No independent penetration test / external scan | Evidence gap | **PARTIAL** |

## 8. Verdict
No confirmed unauthorised cross-account access, unprotected position risk or
secret exposure was found. Security **PASS** for the code and tests reviewed;
**PARTIAL** overall because no external pen test and no authenticated exchange
run were possible. The top release action is keeping `SESSION_COOKIE_SECURE=1`
and HTTPS in production.

## Overnight re-scan (2026-12-05)

`bandit -r core tools database dashboard main.py -ll` on the reconciled tree:

- **0 HIGH findings.**
- **41 MEDIUM**, all triaged to three benign classes:
  1. **B108 hard-coded `/tmp` paths (32)** — research/ops tool defaults
     (`/tmp/ve-extended`, `/tmp/ve-forward`, `/tmp/ve`). These are local
     research artifacts, never production paths and never executed on client
     request.
  2. **B608 string-built SQL (8)** — every flagged statement binds its values
     (`text(... {'uid': ..., 'd': ...})`); what is interpolated is a module
     constant or a dialect helper (`REAL_ONLY`,
     `_date_trunc_sql('exit_time')`, and in `purge_audit_log` an integer
     retention constant). No user input reaches the SQL string.
  3. **B113 requests without timeout (1)** — `notifier.py:529`,
     **false positive**: the call spans two lines and carries
     `timeout=int(wait) + 10` on the continuation. Bandit only inspects the
     first line of the call.
- No new secret is present in the diff (scanned for key/token/password
  assignments); the MariaDB staging credential used for the 0-skip suite run
  was generated per run, never written to disk, and its user dropped
  afterwards.
- Residual, unchanged: no external penetration test, and the CSP still allows
  inline scripts on the dashboard.

Secret hygiene note: `docs/recovery/BACKUP_RESTORE.md` and
`MODEL_REVIEW_HANDOFF.md` contain the staging URL shape with the password
redacted (`***`), which is why the suite can be re-run from the docs without
leaking a usable credential.
