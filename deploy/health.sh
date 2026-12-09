#!/usr/bin/env bash
# Are both services up and is the dashboard answering? Exit 0 only if all pass.
set -uo pipefail
cd "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
fail=0
for unit in vizhi-edge-web tradingbot; do
    state="$(systemctl is-active "$unit" 2>/dev/null || true)"
    echo "$unit: $state"
    [ "$state" = "active" ] || fail=1
done
code=000
for _ in $(seq 1 20); do
    code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:5000/login || true)"
    [ "$code" = "200" ] && break
    sleep 2
done
echo "dashboard /login: HTTP $code"
[ "$code" = "200" ] || fail=1
# `/login` proves the process serves a page; `/health` proves the database is
# readable. A dashboard that cannot read its DB must not be declared healthy.
hcode="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 http://127.0.0.1:5000/health || true)"
echo "dashboard /health: HTTP $hcode"
[ "$hcode" = "200" ] || fail=1
# Through nginx, as a visitor arrives (a 30x is the HTTPS redirect).
APP_HOST="${APP_HOST:-app.vizhi.me}"
if command -v nginx >/dev/null 2>&1 || [ -x /usr/sbin/nginx ]; then
    via="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 -H "Host: $APP_HOST" http://127.0.0.1/login || true)"
    echo "dashboard through nginx ($APP_HOST): HTTP $via"
    case "$via" in 200|301|302|307|308) ;; *) fail=1 ;; esac
fi
if [ -f logs/bot.log ]; then
    echo "engine log, last ERROR lines (if any):"
    grep -E '\[ERROR\]|\[CRITICAL\]' logs/bot.log | tail -5 || true
fi
[ "$fail" = 0 ] && echo "HEALTH: OK" || { echo "HEALTH: FAIL - see: journalctl -u vizhi-edge-web -u tradingbot -n 80 --no-pager"; exit 1; }
