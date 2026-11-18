#!/usr/bin/env bash
# Is this server ready to trade? Read-only: it changes nothing and places no
# order. FAIL items must be fixed before starting the services; WARN items are
# for you to judge.
#   bash deploy/preflight.sh            # checks
#   bash deploy/preflight.sh --tests    # checks + the full test suite
set -uo pipefail
cd "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY=venv/bin/python
fails=0; warns=0
ok()   { printf '  OK    %s\n' "$*"; }
warn() { printf '  WARN  %s\n' "$*"; warns=$((warns + 1)); }
fail() { printf '  FAIL  %s\n' "$*"; fails=$((fails + 1)); }
http() { curl -s -o /dev/null -w '%{http_code}' --max-time 15 "$1" 2>/dev/null || echo 000; }
env_value() { grep -E "^$1=" .env 2>/dev/null | tail -1 | cut -d= -f2- | sed -e 's/^"//' -e 's/"$//'; }

echo "== Python environment"
if [ -x "$PY" ]; then
    ver="$($PY -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
    case "$ver" in 3.10|3.11|3.12) ok "Python $ver" ;; *) fail "Python $ver - the pinned packages need 3.10, 3.11 or 3.12" ;; esac
    if $PY -c 'import ccxt, flask, flask_wtf, pandas, numpy, sqlalchemy, pymysql, ta, gunicorn, cryptography, ruamel.yaml, dotenv' 2>/dev/null; then
        ok "all packages import"
    else
        fail "a package is missing - run: venv/bin/pip install -r requirements.txt"
    fi
else
    fail "venv/ not found - run deploy/install.sh first"
fi

echo "== Exchanges reachable from this server"
code="$(http https://fapi.binance.com/fapi/v1/ping)"
case "$code" in
    200) ok "Binance futures API (HTTP 200)" ;;
    451|403) fail "Binance refuses this server's location (HTTP $code) - Binance accounts cannot trade from here" ;;
    *) fail "Binance futures API not reachable (HTTP $code)" ;;
esac
code="$(http https://api.gateio.ws/api/v4/futures/usdt/contracts/BTC_USDT)"
[ "$code" = 200 ] && ok "Gate.io futures API (HTTP 200)" || warn "Gate.io futures API not reachable (HTTP $code) - Gate accounts cannot trade from here"

echo "== Clock"
if [ "$(timedatectl show -p NTPSynchronized --value 2>/dev/null)" = "yes" ]; then
    ok "clock is NTP-synchronised"
else
    warn "clock sync not confirmed - exchanges reject requests from a drifting clock (sudo timedatectl set-ntp true)"
fi

echo "== config.yaml"
if [ -x "$PY" ] && [ -f config.yaml ]; then
    $PY - <<'PY'
import sys, yaml
c = yaml.safe_load(open('config.yaml'))
def ok(m): print('  OK    ' + m)
def warn(m): print('  WARN  ' + m); sys.stderr.write('W\n')
def fail(m): print('  FAIL  ' + m); sys.stderr.write('F\n')
ip = str(c.get('server_ip', ''))
(fail('server_ip is still a placeholder - run: bash deploy/set_server_ip.sh <public ip>')
 if not ip or 'NEW_VPS_IP' in ip else ok('server_ip ' + ip))
if c.get('dry_run'):
    warn('dry_run: true - NO real orders will be sent for any account')
else:
    warn('dry_run: false - REAL orders are sent for every account switched to real money')
ok('platform exchange %s, timeframe %s / %s' % (c.get('exchange'), c.get('timeframe'), c.get('htf_timeframe')))
ok('real money also allowed on: %s' % (', '.join(c.get('live_enabled_exchanges') or []) or 'none besides the platform exchange'))
r = c.get('risk') or {}
ok('risk: %s%% per trade, max %s open, daily loss limit %s%%, leverage %sx, margin %s' % (
    r.get('risk_per_trade_percent'), r.get('max_open_trades'), r.get('daily_loss_limit_percent'),
    (r.get('leverage') or {}).get('default'), r.get('margin_mode')))
h = c.get('hosting') or {}
(ok('Privacy Policy hosting: %s, %s' % (h.get('provider'), h.get('location'))) if h.get('location')
 else warn('hosting.location is empty - the Privacy Policy will not say where data is stored'))
mf = ((c.get('adaptive') or {}).get('market_filter') or {})
ok('Adaptive market filter: %s (leader %s, ADX >= %s)' % (
    'on' if mf.get('enabled', True) else 'OFF', mf.get('leader', 'BTC/USDT'), mf.get('min_leader_adx', 35)))
for k in ('dashboard_password', 'api_key', 'api_secret'):
    if (c.get('system') or {}).get(k) or c.get(k):
        fail('config.yaml holds a secret (%s) - move it to .env' % k)
PY
else
    fail "config.yaml could not be checked"
fi 2> /tmp/.vizhi_preflight_marks
fails=$((fails + $(grep -c F /tmp/.vizhi_preflight_marks 2>/dev/null || true)))
warns=$((warns + $(grep -c W /tmp/.vizhi_preflight_marks 2>/dev/null || true)))
rm -f /tmp/.vizhi_preflight_marks

echo "== .env"
if [ -f .env ]; then
    perm="$(stat -c '%a' .env)"
    [ "$perm" = 600 ] && ok ".env is private (600)" || fail ".env permissions are $perm - run: chmod 600 .env"
    [ -n "$(env_value ADMIN_EMAIL)" ] && ok "ADMIN_EMAIL set" || fail "ADMIN_EMAIL is empty"
    pw="$(env_value DASHBOARD_PASSWORD)"
    if [ -z "$pw" ]; then fail "DASHBOARD_PASSWORD is empty (the admin would get a default password)"
    elif [ "${#pw}" -lt 10 ]; then warn "DASHBOARD_PASSWORD is shorter than 10 characters"
    else ok "DASHBOARD_PASSWORD set"; fi
    db="$(env_value DATABASE_URL)"
    case "$db" in
        "") fail "DATABASE_URL is empty" ;;
        *CHANGE_ME*) fail "DATABASE_URL still has the example password" ;;
        sqlite*) warn "DATABASE_URL is SQLite - fine for a trial, use MariaDB for real accounts" ;;
        *) ok "DATABASE_URL set" ;;
    esac
    case "$(env_value PUBLIC_URL)" in
        https://*) ok "PUBLIC_URL $(env_value PUBLIC_URL)" ;;
        http://*) warn "PUBLIC_URL is plain http - reset links travel unencrypted" ;;
        *) fail "PUBLIC_URL is not set - reset and verification links would use the request Host header" ;;
    esac
    [ -n "$(env_value TELEGRAM_BOT_TOKEN)" ] && ok "Telegram bot configured" || warn "no TELEGRAM_BOT_TOKEN - you will get no trade or SAFE-mode alerts"
    [ -z "$(env_value TELEGRAM_BOT_TOKEN)" ] || [ -n "$(env_value TELEGRAM_CHAT_ID)" ] \
        || warn "no TELEGRAM_CHAT_ID - owner alerts (engine errors, watchdog) are off: venv/bin/python tools/telegram_owner.py"
    [ "$(env_value SESSION_COOKIE_SECURE)" = 1 ] && ok "SESSION_COOKIE_SECURE=1" || warn "SESSION_COOKIE_SECURE is not 1 - set it once the dashboard is on HTTPS"
    if [ -x "$PY" ] && [ -n "$db" ]; then
        if DATABASE_URL="$db" $PY -c 'import os, sqlalchemy as sa; sa.create_engine(os.environ["DATABASE_URL"]).connect().close()' 2>/dev/null; then
            ok "database accepts the connection"
        else
            fail "database connection failed with DATABASE_URL"
        fi
    fi
else
    fail ".env not found - run deploy/install.sh first"
fi

echo "== This server (an earlier install, other web servers)"
APP_DIR="$(pwd)"
for unit in signaldeck-web tradingbot-watcher shadow-batch; do
    if [ "$(systemctl is-active "$unit" 2>/dev/null)" = active ]; then
        fail "old service $unit is running - switch the old install off: bash deploy/retire_old.sh"
    fi
done
if [ "$(systemctl is-active tradingbot 2>/dev/null)" = active ]; then
    wd="$(systemctl show -p WorkingDirectory --value tradingbot 2>/dev/null)"
    if [ -n "$wd" ] && [ "$wd" != "$APP_DIR" ]; then
        fail "an engine from $wd is running - two engines must never trade at once: bash deploy/retire_old.sh"
    fi
fi
holder="$(ss -ltnp 2>/dev/null | awk '$4 ~ /:5000$/ {print $NF}' | head -1)"
if [ -n "$holder" ] && [ "$(systemctl is-active vizhi-edge-web 2>/dev/null)" != active ]; then
    fail "port 5000 is taken ($holder) - the dashboard needs it: bash deploy/retire_old.sh"
fi
if [ "$(systemctl is-active clp-nginx 2>/dev/null)" = active ]; then
    fail "CloudPanel's web server (clp-nginx) is running and holds ports 80/443. If no other site on this server needs CloudPanel: sudo systemctl disable --now clp-nginx clp-php-fpm clp-agent"
fi
ok "no earlier install or other web server in the way"

echo "== Keys and space"
if [ -f /etc/tradingbot/encryption.key ] || [ -f .encryption.key ]; then
    # the app reads /etc/tradingbot/encryption.key first (core/config_writer.py)
    keyfile=/etc/tradingbot/encryption.key; [ -f "$keyfile" ] || keyfile="$PWD/.encryption.key"
    ok "encryption key in use: $keyfile - BACK IT UP with .env (users' API keys cannot be read without it)"
else
    warn "no encryption key yet - one is created on first start; back it up with .env straight after"
fi
free_mb="$(df -Pm . | awk 'NR==2 {print $4}')"
[ "${free_mb:-0}" -ge 2048 ] && ok "disk: ${free_mb} MB free" || warn "disk: only ${free_mb} MB free"
mem_mb="$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo 2>/dev/null || echo 0)"
[ "${mem_mb:-0}" -ge 1800 ] && ok "memory: ${mem_mb} MB" || warn "memory: ${mem_mb} MB - 2 GB or more is recommended"
grep -q "NEW_VPS_IP" site/api-guide.html 2>/dev/null && warn "the public API guide still shows a placeholder IP" || ok "public API guide shows a real IP"

if [ "${1:-}" = "--tests" ]; then
    echo "== Test suite"
    if $PY -c 'import pytest' 2>/dev/null || venv/bin/pip install -q pytest; then
        # The exit code decides: import or collection errors and "no tests
        # ran" end without the word "failed" but are not a pass.
        if PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tests $PY -m pytest tests -q -p no:cacheprovider \
                > /tmp/.vizhi_tests 2>&1; then
            ok "tests: $(tail -1 /tmp/.vizhi_tests)"
        else
            fail "tests did not pass: $(tail -1 /tmp/.vizhi_tests)"
        fi
        rm -f /tmp/.vizhi_tests
    else
        warn "pytest could not be installed - tests not run"
    fi
fi

echo
echo "PREFLIGHT: $fails FAIL, $warns WARN"
[ "$fails" = 0 ]
