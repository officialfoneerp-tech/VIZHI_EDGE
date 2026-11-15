#!/usr/bin/env bash
# Fresh-server install for VIZHI EDGE (Ubuntu 22.04 / 24.04).
#
#   git clone <repo> ~/vizhi-edge && cd ~/vizhi-edge
#   bash deploy/install.sh          # 1st run: packages, venv, database, .env
#   nano .env                       # set ADMIN_EMAIL and DASHBOARD_PASSWORD
#   bash deploy/install.sh          # 2nd run: services, nginx, start, health check
#
# Safe to re-run: it never overwrites .env, config.yaml or the database.
# Hosts can be overridden: APP_HOST=app.example.com SITE_HOST=example.com bash deploy/install.sh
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
sudo apt-get install -y python3-venv python3-pip mariadb-server nginx openssl curl

say "Python environment"
[ -d venv ] || python3 -m venv venv
venv/bin/pip install --upgrade pip
venv/bin/pip install -r requirements.txt

say "Environment file"
if [ ! -f .env ]; then
    DB_PASS="$(openssl rand -hex 24)"
    sudo mysql -e "CREATE DATABASE IF NOT EXISTS \`$DB_NAME\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
    sudo mysql -e "CREATE USER IF NOT EXISTS '$DB_USER'@'localhost' IDENTIFIED BY '$DB_PASS';"
    sudo mysql -e "ALTER USER '$DB_USER'@'localhost' IDENTIFIED BY '$DB_PASS';"
    sudo mysql -e "GRANT ALL PRIVILEGES ON \`$DB_NAME\`.* TO '$DB_USER'@'localhost'; FLUSH PRIVILEGES;"
    ( umask 077
      sed -e "s|^DATABASE_URL=.*|DATABASE_URL=mysql+pymysql://$DB_USER:$DB_PASS@127.0.0.1:3306/$DB_NAME|" .env.example > .env )
    echo "Created .env with a new database and a generated database password."
fi
chmod 600 .env

if [ -z "$(env_value ADMIN_EMAIL)" ] || [ -z "$(env_value DASHBOARD_PASSWORD)" ]; then
    echo
    echo "STOP: open .env and set ADMIN_EMAIL and DASHBOARD_PASSWORD (the first admin login),"
    echo "      then run this script again."
    exit 0
fi

say "Config check"
venv/bin/python - <<'PY'
import sys, yaml
c = yaml.safe_load(open('config.yaml'))
print('dry_run:', c.get('dry_run'), '| exchange:', c.get('exchange'), '| timeframe:', c.get('timeframe'))
if str(c.get('server_ip', '')).startswith('NEW_VPS_IP'):
    sys.exit("STOP: config.yaml still has server_ip: NEW_VPS_IP - put this server's public IP there "
             "(users whitelist it on their exchange API key).")
PY

say "Public site"
bash site/build.sh

say "Services"
mkdir -p logs
for unit in tradingbot vizhi-edge-web; do
    sed -e "s|__APP_DIR__|$APP_DIR|g" -e "s|__USER__|$RUN_USER|g" "deploy/$unit.service" \
        | sudo tee "/etc/systemd/system/$unit.service" >/dev/null
done
sed -e "s|__APP_DIR__|$APP_DIR|g" -e "s|__USER__|$RUN_USER|g" deploy/logrotate \
    | sudo tee /etc/logrotate.d/vizhi-edge >/dev/null
sed -e "s|__APP_DIR__|$APP_DIR|g" -e "s|__APP_HOST__|$APP_HOST|g" -e "s|__SITE_HOST__|$SITE_HOST|g" deploy/nginx.conf \
    | sudo tee /etc/nginx/sites-available/vizhi-edge >/dev/null
sudo ln -sf /etc/nginx/sites-available/vizhi-edge /etc/nginx/sites-enabled/vizhi-edge
# nginx (www-data) must be able to read the static site
chmod o+x "$HOME" "$APP_DIR" 2>/dev/null || true
sudo nginx -t
sudo systemctl daemon-reload
sudo systemctl enable --now mariadb nginx
sudo systemctl reload nginx
sudo systemctl enable vizhi-edge-web tradingbot
sudo systemctl restart vizhi-edge-web tradingbot

say "Health check"
bash deploy/health.sh
