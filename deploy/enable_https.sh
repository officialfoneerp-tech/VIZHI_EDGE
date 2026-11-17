#!/usr/bin/env bash
# HTTPS for the dashboard and the public site with Let's Encrypt (certbot).
#
#   bash deploy/enable_https.sh
#
# Run after deploy/install.sh, once DNS for both host names points at this
# server (check: dig +short app.vizhi.me). Port 80 and 443 must be open in
# the AWS security group. Not needed if Cloudflare's proxy already serves
# HTTPS in front - then only set SESSION_COOKIE_SECURE=1 in .env.
# Certificates renew automatically (certbot's systemd timer).
set -euo pipefail
cd "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_HOST="${APP_HOST:-app.vizhi.me}"
SITE_HOST="${SITE_HOST:-vizhi.me}"
env_value() { grep -E "^$1=" .env 2>/dev/null | tail -1 | cut -d= -f2- | sed -e 's/^"//' -e 's/"$//'; }
set_env() {
    if grep -qE "^$1=" .env; then sed -i "s|^$1=.*|$1=$2|" .env; else printf '\n%s=%s\n' "$1" "$2" >> .env; fi
}

me="$(curl -fsS --max-time 10 https://checkip.amazonaws.com 2>/dev/null | tr -d '[:space:]' || true)"
for h in "$APP_HOST" "$SITE_HOST"; do
    ip="$(getent ahostsv4 "$h" | awk 'NR==1 {print $1}')"
    if [ -z "$ip" ]; then
        echo "STOP: $h does not resolve yet - add its DNS A record, wait a few minutes, run again."; exit 1
    fi
    echo "$h -> $ip"
    if [ -n "$me" ] && [ "$ip" != "$me" ]; then
        echo "  note: this server's public IP is $me. If $h is behind Cloudflare's proxy that is"
        echo "  expected; otherwise fix the DNS record before going on."
    fi
done

sudo apt-get install -y certbot python3-certbot-nginx
email="$(env_value ADMIN_EMAIL)"
sudo certbot --nginx --non-interactive --agree-tos --redirect \
    -m "${email:-sk@vizhi.me}" -d "$APP_HOST" -d "$SITE_HOST"

set_env SESSION_COOKIE_SECURE 1
set_env PUBLIC_URL "https://$APP_HOST"
sudo systemctl restart vizhi-edge-web
sudo systemctl reload nginx
bash deploy/health.sh
echo
echo "HTTPS on: https://$APP_HOST/login and https://$SITE_HOST"
