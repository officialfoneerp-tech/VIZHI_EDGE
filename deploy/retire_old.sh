#!/usr/bin/env bash
# Retire the previous SignalDeck / VIZHI EDGE install on this server so the
# new one can run. Run it BEFORE deploy/install.sh on a server that ran the
# old bot.
#
#   bash deploy/retire_old.sh            # report only: changes nothing
#   bash deploy/retire_old.sh --apply    # stop and switch off the old install
#
# It never deletes anything: the old folder, its database, certificates and
# logs stay where they are. What --apply does:
#   - stops and disables the old services (old engine, old dashboard on port
#     5000, the file watcher that restarted the old engine, the shadow tracker)
#   - removes the old nginx site from sites-enabled (the file in
#     sites-available is kept)
#   - comments out old crontab lines that point at the old folder
# It refuses to --apply while the old database still holds real-money
# positions or resting orders: stop those on the old dashboard first, or they
# would be left with nothing managing them.
set -uo pipefail

APPLY=0; FORCE=0
for a in "$@"; do
    case "$a" in --apply) APPLY=1 ;; --force) FORCE=1 ;; *) echo "unknown option $a"; exit 2 ;; esac
done
OLD_DIR="${OLD_DIR:-/home/ubuntu/trading-bot}"
NEW_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
NGINX_DIR="${NGINX_DIR:-/etc/nginx}"
SUDO="${SUDO-sudo}"
OLD_UNITS="signaldeck-web tradingbot-watcher shadow-batch"
found=0
say() { printf '%s\n' "$*"; }
act() { if [ "$APPLY" = 1 ]; then say "  DO   $*"; else say "  WOULD $*"; fi; }

say "== Old install folder"
if [ -d "$OLD_DIR" ]; then say "  found $OLD_DIR (kept as it is)"; found=1; else say "  none at $OLD_DIR"; fi

say "== Real-money positions in the old database"
live_rows=""
if [ -x "$OLD_DIR/venv/bin/python" ] && [ -f "$OLD_DIR/.env" ]; then
    live_rows="$("$OLD_DIR/venv/bin/python" - "$OLD_DIR/.env" <<'PY' 2>/dev/null
import sys
from dotenv import dotenv_values
from sqlalchemy import create_engine, text
url = dotenv_values(sys.argv[1]).get('DATABASE_URL')
if not url:
    print('unknown: no DATABASE_URL in the old .env'); sys.exit()
e = create_engine(url)
with e.connect() as c:
    rows = c.execute(text("SELECT user_id, pair, side, status FROM trades WHERE status IN ('OPEN','PENDING') "
                          "AND (is_paper = 0 OR is_paper IS NULL)")).fetchall()
print(len(rows))
for r in rows[:20]:
    print('   user %s %s %s %s' % tuple(r))
PY
)"
    [ -n "$live_rows" ] || live_rows="unknown: the old database could not be read"
else
    live_rows="0"
    say "  no old database to check"
fi
first="$(printf '%s\n' "$live_rows" | head -1)"
if [ "$first" != "0" ]; then
    if [[ "$first" =~ ^[0-9]+$ ]]; then
        say "  WARNING: $first real-money OPEN/PENDING row(s) in the old database:"
        printf '%s\n' "$live_rows" | tail -n +2
    else
        say "  WARNING: could not check the old database ($first)."
    fi
    say "  Close them from the old dashboard (or on the exchange) first. The new"
    say "  install starts with an empty database and would treat them as orphans."
    if [ "$APPLY" = 1 ] && [ "$FORCE" != 1 ]; then
        say "STOP: nothing was changed. Re-run with --apply --force only if you accept that."
        exit 1
    fi
else
    say "  none"
fi

say "== Old services"
for unit in $OLD_UNITS tradingbot; do
    # Only units that exist on this server; anything else says nothing.
    [ "$(systemctl show -p LoadState --value "$unit" 2>/dev/null)" = loaded ] || continue
    state="$(systemctl is-active "$unit" 2>/dev/null || true)"
    enabled="$(systemctl is-enabled "$unit" 2>/dev/null || true)"
    [ -z "$state$enabled" ] && continue
    [ "$state" = "unknown" ] && [ -z "$enabled" ] && continue
    if [ "$unit" = tradingbot ]; then
        wd="$(systemctl show -p WorkingDirectory --value tradingbot 2>/dev/null || true)"
        if [ "$wd" = "$NEW_DIR" ]; then say "  tradingbot already runs the new install ($wd)"; continue; fi
        [ -z "$wd" ] && [ "$enabled" = "" ] && continue
        say "  tradingbot ($state, $enabled) runs from ${wd:-?} - the OLD engine"
    else
        say "  $unit ($state, $enabled)"
    fi
    case "$enabled$state" in *not-found*|"inactive"|"") continue ;; esac
    found=1
    act "stop and disable $unit"
    [ "$APPLY" = 1 ] && $SUDO systemctl disable --now "$unit" >/dev/null 2>&1
done

say "== nginx sites that would clash with the new one"
if [ -d "$NGINX_DIR/sites-enabled" ]; then
    for f in "$NGINX_DIR"/sites-enabled/*; do
        [ -e "$f" ] || continue
        case "$(basename "$f")" in vizhi-edge|vizhi-edge.conf) continue ;; esac
        if grep -qE "blackmonster|signaldeck|127\.0\.0\.1:5000" "$f" 2>/dev/null; then
            found=1
            say "  $(basename "$f"): $(grep -oE 'server_name[^;]*' "$f" | head -1)"
            act "remove $f from sites-enabled (sites-available copy kept)"
            [ "$APPLY" = 1 ] && $SUDO rm -f "$f"
        fi
    done
else
    say "  nginx not installed"
fi

say "== Old crontab lines"
if crontab -l >/dev/null 2>&1; then
    old_lines="$(crontab -l | grep -F "$OLD_DIR" | grep -v '^#' || true)"
    if [ -n "$old_lines" ]; then
        found=1
        printf '%s\n' "$old_lines" | sed 's/^/  /'
        act "comment those lines out"
        if [ "$APPLY" = 1 ]; then
            crontab -l | sed "\\|$OLD_DIR|{/^#/!s|^|# retired by vizhi-edge: |}" | crontab -
        fi
    else
        say "  none"
    fi
fi

say "== Port 5000 (the new dashboard needs it)"
holder="$(ss -ltnp 2>/dev/null | awk '$4 ~ /:5000$/ {print $NF}' | head -1)"
if [ -n "$holder" ]; then say "  in use by $holder"; else say "  free"; fi

[ "$APPLY" = 1 ] && [ -d "$NGINX_DIR" ] && { $SUDO nginx -t >/dev/null 2>&1 && $SUDO systemctl reload nginx 2>/dev/null; }
echo
if [ "$found" = 0 ]; then
    say "Nothing of the old install is active. Go on with: bash deploy/install.sh"
elif [ "$APPLY" = 1 ]; then
    say "Old install switched off (nothing deleted). Go on with: bash deploy/install.sh"
else
    say "Report only. To switch the old install off: bash deploy/retire_old.sh --apply"
fi
