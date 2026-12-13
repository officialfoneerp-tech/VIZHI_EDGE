#!/usr/bin/env bash
# Fresh-server install for VIZHI EDGE (Ubuntu 22.04 / 24.04).
#
#   git clone <repo> ~/vizhi-edge && cd ~/vizhi-edge
#   bash deploy/install.sh          # 1st run: packages, venv, database, .env
#   nano .env                       # optional: Telegram token etc. (admin login is generated if empty)
#   bash deploy/set_server_ip.sh <this server's public IP>
#   bash deploy/install.sh          # 2nd run: preflight, services, nginx, start, health check
#
# Safe to re-run: it never overwrites .env, config.yaml or the database.
# Hosts can be overridden: APP_HOST=app.example.com SITE_HOST=example.com bash deploy/install.sh
# (WWW_HOST defaults to www.$SITE_HOST - it redirects to $SITE_HOST)
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN_USER="$(id -un)"
APP_HOST="${APP_HOST:-app.vizhi.me}"
SITE_HOST="${SITE_HOST:-vizhi.me}"
DB_NAME="vizhi_edge"
DB_USER="vizhi_edge"

[ "$RUN_USER" != "root" ] || { echo "Run as the normal login user (it uses sudo where needed), not root."; exit 1; }
cd "$APP_DIR"
say() { printf '\n== %s\n' "$*"; }
env_value() { grep -E "^$1=" .env 2>/dev/null | tail -1 | cut -d= -f2- | sed -e 's/^"//' -e 's/"$//'; }

say "System packages"
sudo apt-get update -y
sudo apt-get install -y python3-venv python3-pip mariadb-server nginx openssl curl cron

say "Server basics"
# Exchanges reject signed requests from a drifting clock.
sudo timedatectl set-ntp true || echo "WARN: could not switch on NTP time sync"
# A 2 GB server runs the engine, the dashboard and MariaDB; without swap one
# memory spike gets a process killed. Added once, only when there is none.
if [ "$(swapon --noheadings | wc -l)" = 0 ] && [ ! -f /swapfile ]; then
    mem_mb="$(awk '/MemTotal/ {print int($2/1024)}' /proc/meminfo)"
    if [ "$mem_mb" -lt 4096 ]; then
        sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile \
            && sudo mkswap /swapfile >/dev/null && sudo swapon /swapfile \
            && echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null \
            && echo "2 GB swap file added (${mem_mb} MB RAM)"
    fi
fi

say "Python environment"
[ -d venv ] || python3 -m venv venv
venv/bin/pip install --upgrade pip
venv/bin/pip install -r requirements.txt

say "Encryption key"
# One key decrypts every stored exchange secret. Create it once, outside the
# web root, readable only by the service user (never a umask-derived 0664).
sudo install -d -m 0750 -o "$RUN_USER" -g "$RUN_USER" /etc/tradingbot
if [ ! -s /etc/tradingbot/encryption.key ]; then
    sudo -u "$RUN_USER" venv/bin/python - <<'PY'
import os
from cryptography.fernet import Fernet
path = '/etc/tradingbot/encryption.key'
fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
try:
    os.write(fd, Fernet.generate_key())
finally:
    os.close(fd)
os.chmod(path, 0o600)
PY
    echo "Created /etc/tradingbot/encryption.key (0600, $RUN_USER)"
else
    echo "Keeping existing /etc/tradingbot/encryption.key"
fi

say "Environment file"
# .env may already exist (filled in by hand from .env.example) - it is never
# overwritten. Only its database line is completed when it still holds the
# example value: the database and its password are made here, on the server.
if [ ! -f .env ]; then
    ( umask 077; cp .env.example .env )
    echo "Created .env from .env.example."
fi
chmod 600 .env
case "$(env_value DATABASE_URL)" in
    ""|*CHANGE_ME*)
        DB_PASS="$(openssl rand -hex 24)"
        sudo mysql -e "CREATE DATABASE IF NOT EXISTS \`$DB_NAME\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
        sudo mysql -e "CREATE USER IF NOT EXISTS '$DB_USER'@'localhost' IDENTIFIED BY '$DB_PASS';"
        sudo mysql -e "ALTER USER '$DB_USER'@'localhost' IDENTIFIED BY '$DB_PASS';"
        sudo mysql -e "GRANT ALL PRIVILEGES ON \`$DB_NAME\`.* TO '$DB_USER'@'localhost'; FLUSH PRIVILEGES;"
        URL="mysql+pymysql://$DB_USER:$DB_PASS@127.0.0.1:3306/$DB_NAME"
        if grep -qE '^DATABASE_URL=' .env; then
            sed -i "s|^DATABASE_URL=.*|DATABASE_URL=$URL|" .env
        else
            printf '\nDATABASE_URL=%s\n' "$URL" >> .env
        fi
        echo "Database $DB_NAME created; DATABASE_URL written to .env (password generated, not shown)."
        ;;
    *) echo "DATABASE_URL already set in .env - database left as it is." ;;
esac

# First admin login. Left empty in .env, it is made here: the owner's email
# and a random password generated on this server (never a fixed default - the
# repository is not a secret). Printed once at the end; change it later from
# the dashboard. Values already in .env are kept as they are.
set_env() {
    if grep -qE "^$1=" .env; then
        sed -i "s|^$1=.*|$1=$2|" .env
    else
        printf '\n%s=%s\n' "$1" "$2" >> .env
    fi
}
NEW_ADMIN_PASSWORD=""
if [ -z "$(env_value ADMIN_EMAIL)" ]; then
    set_env ADMIN_EMAIL "sk@vizhi.me"
    echo "ADMIN_EMAIL was empty - set to sk@vizhi.me"
fi
if [ -z "$(env_value DASHBOARD_PASSWORD)" ]; then
    NEW_ADMIN_PASSWORD="$(openssl rand -base64 18 | tr -d '/+=' | cut -c1-16)"
    set_env DASHBOARD_PASSWORD "$NEW_ADMIN_PASSWORD"
    echo
    echo "  New admin login - write it down now:"
    echo "    Email:    $(env_value ADMIN_EMAIL)"
    echo "    Password: $NEW_ADMIN_PASSWORD"
    echo "  (also saved in .env as DASHBOARD_PASSWORD)"
fi

say "Hosting facts for the Privacy Policy"
# Where the data lives is read from the server itself (AWS instance metadata),
# never guessed. Only filled when config.yaml leaves it empty.
if grep -qE '^  location: ""' config.yaml; then
    tok="$(curl -fsS -m 3 -X PUT http://169.254.169.254/latest/api/token \
           -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' 2>/dev/null || true)"
    region="$(curl -fsS -m 3 -H "X-aws-ec2-metadata-token: $tok" \
              http://169.254.169.254/latest/meta-data/placement/region 2>/dev/null || true)"
    case "$region" in
        ap-southeast-1) loc="Singapore" ;;          ap-southeast-2) loc="Australia (Sydney)" ;;
        ap-southeast-3) loc="Indonesia (Jakarta)" ;; ap-southeast-5) loc="Malaysia" ;;
        ap-northeast-1) loc="Japan (Tokyo)" ;;      ap-northeast-2) loc="South Korea (Seoul)" ;;
        ap-northeast-3) loc="Japan (Osaka)" ;;      ap-east-1) loc="Hong Kong" ;;
        ap-south-1) loc="India (Mumbai)" ;;         ap-south-2) loc="India (Hyderabad)" ;;
        me-central-1) loc="United Arab Emirates" ;; me-south-1) loc="Bahrain" ;;
        eu-central-1) loc="Germany (Frankfurt)" ;;  eu-central-2) loc="Switzerland (Zurich)" ;;
        eu-west-1) loc="Ireland" ;;                 eu-west-2) loc="United Kingdom (London)" ;;
        eu-west-3) loc="France (Paris)" ;;          eu-north-1) loc="Sweden (Stockholm)" ;;
        eu-south-1) loc="Italy (Milan)" ;;          eu-south-2) loc="Spain" ;;
        ca-central-1) loc="Canada" ;;               sa-east-1) loc="Brazil (Sao Paulo)" ;;
        us-*) loc="United States" ;;                af-south-1) loc="South Africa (Cape Town)" ;;
        *) loc="" ;;
    esac
    if [ -n "$loc" ]; then
        sed -i "s|^  location: \"\"|  location: \"$loc\"|" config.yaml
        echo "Privacy Policy hosting location: $loc (AWS region $region)"
    else
        echo "WARN: AWS region not readable${region:+ ($region)} - set hosting.location in config.yaml by hand"
    fi
    case "$region" in
        us-*) echo "WARN: AWS region $region is in the United States - Binance refuses US servers." ;;
    esac
fi

say "Preflight"
# Read-only checks: exchange reachable from here, config, .env, database.
# Any FAIL stops the install before a service is started.
if ! bash deploy/preflight.sh; then
    echo
    echo "STOP: fix the FAIL lines above, then run this script again."
    echo "      (server IP: bash deploy/set_server_ip.sh <public ip>)"
    exit 1
fi

say "Public site"
bash site/build.sh

say "Services"
mkdir -p logs
# ONE renderer. `tools/v14_deploy_check.py` resolves the interpreter that
# actually exists (venv or .venv), substitutes every placeholder and refuses a
# unit whose ExecStart binary is missing. install.sh used to do its own sed and
# wrote a dead `venv/bin/python` path on hosts that use `.venv` (V16.5 round-2
# audit N1).
RENDER_DIR="$(mktemp -d)"
python3 tools/v14_deploy_check.py --render-dir "$RENDER_DIR" \
    --app-dir "$APP_DIR" --user "$RUN_USER" \
    --env-file "${VIZHI_ENV_FILE:-/etc/tradingbot/.env}" >/dev/null || {
    echo "STOP: a unit failed to render (see tools/v14_deploy_check.py --render-dir)."
    exit 1
}
# The paper-research units (collector, boot verification, stability monitor)
# are staging/paper infrastructure, so they are installed only when asked for.
INSTALL_UNITS="tradingbot.service vizhi-edge-web.service"
if [ "${VIZHI_PAPER_UNITS:-0}" = "1" ]; then
    INSTALL_UNITS="$INSTALL_UNITS vizhi-collector.service vizhi-boot-verify.service vizhi-stability-monitor.service vizhi-stability-monitor-check.service vizhi-stability-monitor-check.timer"
fi
for unit in $INSTALL_UNITS; do
    # Fail before installing, not at boot: the interpreter must run.
    exec_bin="$(sed -n 's|^ExecStart=||p' "$RENDER_DIR/$unit" | head -1 | awk '{print $1}')"
    if [ -n "$exec_bin" ] && [ ! -x "$exec_bin" ]; then
        echo "STOP: $unit would start a missing binary: $exec_bin"
        exit 1
    fi
    sudo install -m 644 "$RENDER_DIR/$unit" "/etc/systemd/system/$unit"
done
sed -e "s|__APP_DIR__|$APP_DIR|g" -e "s|__USER__|$RUN_USER|g" deploy/logrotate \
    | sudo tee /etc/logrotate.d/vizhi-edge >/dev/null
# nginx. /etc/nginx may be closed to this user (it is on the live server),
# so every look inside goes through sudo. The site file ends in .conf: some
# servers load only sites-enabled/*.conf, and a file without it is ignored.
NGX_SITE=/etc/nginx/sites-available/vizhi-edge.conf
NGX_LINK=/etc/nginx/sites-enabled/vizhi-edge.conf
CF_CONF=/etc/nginx/snippets/vizhi-cloudflare-ip.conf
# Everything of ours nginx may hold (with names earlier installs used), and
# the stock default site we remove: saved first, put back if nginx says no.
NGX_OURS="$NGX_SITE $NGX_LINK $CF_CONF /etc/nginx/sites-available/vizhi-edge /etc/nginx/sites-enabled/vizhi-edge
          /etc/nginx/conf.d/vizhi-cloudflare-ip.conf /etc/nginx/sites-enabled/default"
NGX_SNAP=""
ngx_have="$(for f in $NGX_OURS; do if sudo test -e "$f" -o -L "$f"; then echo "$f"; fi; done)"
# Through a pipe: root may not open a file another user owns in /tmp
# (fs.protected_regular), so this user's shell writes and reads the copy.
if [ -n "$ngx_have" ]; then NGX_SNAP="$(mktemp)"; sudo tar -cPf - $ngx_have > "$NGX_SNAP"; fi
ngx_restore() {
    sudo rm -f $NGX_OURS
    if [ -n "$NGX_SNAP" ]; then sudo tar -xPf - < "$NGX_SNAP"; fi
}
ngx_give_up() {
    # Never leave nginx unable to reload: other sites on this server depend on it.
    echo "FAIL: $1 - putting nginx back as it was."
    ngx_restore
    sudo nginx -t && echo "nginx config is valid again; nothing was reloaded."
    exit 1
}
# Old names and the old global Cloudflare file (it changed every site's visitor IP).
sudo rm -f /etc/nginx/sites-available/vizhi-edge /etc/nginx/sites-enabled/vizhi-edge \
           /etc/nginx/conf.d/vizhi-cloudflare-ip.conf
# The stock site is a default server that would clash with ours.
sudo rm -f /etc/nginx/sites-enabled/default

NGX_NEW="$(mktemp)"
sed -e "s|__APP_DIR__|$APP_DIR|g" -e "s|__APP_HOST__|$APP_HOST|g" -e "s|__SITE_HOST__|$SITE_HOST|g" \
    -e "s|__WWW_HOST__|${WWW_HOST:-www.$SITE_HOST}|g" deploy/nginx.conf > "$NGX_NEW"
# Other sites on this server stay as they are. If one of them is already the
# default server for port 80, ours is left out: two would stop nginx.
other_default="$(sudo sh -c "grep -lE 'listen[[:space:]]+([^;]*:)?80[[:space:]][^;]*default_server' \
    /etc/nginx/sites-enabled/* /etc/nginx/conf.d/*.conf 2>/dev/null" | grep -vE '/vizhi-edge(\.conf)?$' || true)"
if [ -n "$other_default" ]; then
    sed -i '/^# BEGIN catch-all/,/^# END catch-all/d' "$NGX_NEW"
    echo "nginx: $(echo $other_default) is already the default server - kept; ours left out"
fi
sudo install -m 644 "$NGX_NEW" "$NGX_SITE"
rm -f "$NGX_NEW"
sudo ln -sf "$NGX_SITE" "$NGX_LINK"
# Cloudflare's published ranges: the only sources allowed to name the visitor
# IP (CF-Connecting-IP). Without them nginx uses the connection's own address,
# which nobody can forge. A snippet only our dashboard block includes.
sudo mkdir -p /etc/nginx/snippets
if v4="$(curl -fsS --max-time 15 https://www.cloudflare.com/ips-v4)" \
   && v6="$(curl -fsS --max-time 15 https://www.cloudflare.com/ips-v6)" \
   && [ -n "$v4" ] && [ -n "$v6" ]; then
    { echo "# Cloudflare ranges, fetched $(date -u +%F) by deploy/install.sh"
      for r in $v4 $v6; do
          [[ "$r" =~ ^[0-9a-fA-F:.]+/[0-9]+$ ]] && echo "set_real_ip_from $r;"
      done
      echo "real_ip_header CF-Connecting-IP;"
    } | sudo tee "$CF_CONF" >/dev/null
    echo "Cloudflare visitor-IP ranges written to $CF_CONF"
else
    echo "WARN: could not fetch Cloudflare's IP ranges - visitor IPs are the connecting address"
fi
# nginx (www-data) must be able to read the static site
chmod o+x "$HOME" "$APP_DIR" 2>/dev/null || true
sudo nginx -t || ngx_give_up "nginx rejected the new config"
# A config nginx accepts but never reads (not matched by its include line)
# would leave the site dark while every check passes.
# (Read whole first: under pipefail, grep -q closing the pipe early would fail it.)
ngx_dump="$(sudo nginx -T 2>/dev/null || true)"
grep -qF "server_name $APP_HOST;" <<<"$ngx_dump" \
    || ngx_give_up "nginx does not load $NGX_LINK (see the include lines in /etc/nginx/nginx.conf)"
[ -z "$NGX_SNAP" ] || rm -f "$NGX_SNAP"
sudo systemctl daemon-reload
sudo systemctl enable --now mariadb nginx
sudo systemctl reload nginx
sudo systemctl enable vizhi-edge-web tradingbot
sudo systemctl restart vizhi-edge-web tradingbot

say "Scheduled jobs"
# Daily database backup (kept 30 days), audit-log purge (30-day retention)
# and a watchdog that tells you on Telegram when the bot stops. Replaces only
# its own lines in the crontab, so anything else there is kept.
MARK="# vizhi-edge"
{ crontab -l 2>/dev/null | grep -v "$MARK" || true
  echo "15 3 * * * cd $APP_DIR && venv/bin/python -B tools/purge_audit_log.py >> logs/purge_audit_log.log 2>&1 $MARK"
  echo "30 3 * * * cd $APP_DIR && venv/bin/python -B tools/backup_db.py >> logs/backup_db.log 2>&1 $MARK"
  echo "*/5 * * * * cd $APP_DIR && venv/bin/python -B tools/watchdog.py >> logs/watchdog.log 2>&1 $MARK"
} | crontab -
echo "crontab: backup 03:30, audit purge 03:15, watchdog every 5 min"

say "Health check"
bash deploy/health.sh

echo
echo "================ ADMIN LOGIN ================"
echo "  URL:      $(env_value PUBLIC_URL)/login"
echo "  Email:    $(env_value ADMIN_EMAIL)"
if [ -n "$NEW_ADMIN_PASSWORD" ]; then
    echo "  Password: $NEW_ADMIN_PASSWORD"
else
    echo "  Password: the DASHBOARD_PASSWORD line in .env  (grep DASHBOARD_PASSWORD .env)"
fi
echo "  The account is created on the dashboard's first start. Change the"
echo "  password after signing in; .env is then no longer used for it."
echo "============================================="
