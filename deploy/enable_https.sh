#!/usr/bin/env bash
# HTTPS for the dashboard and the public site.
#
#   bash deploy/enable_https.sh
#
# Run after deploy/install.sh (its nginx config includes the snippets this
# writes). For each host (app.vizhi.me, vizhi.me, and www.vizhi.me when it
# has a DNS record - it only redirects to vizhi.me):
#   1. A self-signed certificate first, so port 443 answers at once.
#      Cloudflare in "Full" mode accepts it; without it Cloudflare gets no
#      answer on 443 and shows error 520.
#   2. Then a Let's Encrypt certificate (webroot check over http), which the
#      snippet then uses - needed for Cloudflare "Full (strict)" or for
#      visitors reaching this server directly. A host whose check fails keeps
#      the self-signed one and the script says so.
#   3. Plain http is redirected to https (not the Let's Encrypt path, and not
#      when Cloudflare says the visitor already used https).
# Each host's snippet is /etc/nginx/snippets/vizhi-edge-tls-<app|site|www>.conf.
# If nginx rejects a change it is put back and nothing is reloaded. Other
# sites on the server are not touched. Renewal: certbot's timer, which then
# reloads nginx.
set -euo pipefail
cd "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_HOST="${APP_HOST:-app.vizhi.me}"
SITE_HOST="${SITE_HOST:-vizhi.me}"
WWW_HOST="${WWW_HOST:-www.$SITE_HOST}"
ACME_ROOT=/var/www/vizhi-acme
SNIP_DIR=/etc/nginx/snippets
SELF_DIR=/etc/ssl/vizhi-edge
LOG="$(mktemp)"; trap 'rm -f "$LOG"' EXIT
env_value() { grep -E "^$1=" .env 2>/dev/null | tail -1 | cut -d= -f2- | sed -e 's/^"//' -e 's/"$//'; }
set_env() {
    if grep -qE "^$1=" .env; then sed -i "s|^$1=.*|$1=$2|" .env; else printf '\n%s=%s\n' "$1" "$2" >> .env; fi
}

# The server-block lines for one host: 443 with its certificate, and the
# redirect of plain http ($vizhi_plain_http comes from deploy/nginx.conf) -
# to the same host, or to the host given 5th (www goes straight to the site).
tls_snippet() {
    local host="$1" cert="$2" key="$3" kind="$4" to='$host'
    [ -z "${5:-}" ] || to="$5"
    cat <<EOF
# written by deploy/enable_https.sh for $host ($kind) - do not edit by hand
listen 443 ssl;
listen [::]:443 ssl;
ssl_certificate     $cert;
ssl_certificate_key $key;
set \$vizhi_redirect \$vizhi_plain_http;
if (\$uri ~ "^/\\.well-known/acme-challenge/") { set \$vizhi_redirect 0; }
if (\$vizhi_redirect) { return 301 https://$to\$request_uri; }
EOF
}

# Write a snippet, check nginx, reload - or put the old one back and stop.
apply_snippet() {
    local tag="$1" content="$2" file="$SNIP_DIR/vizhi-edge-tls-$1.conf" old=""
    if sudo test -f "$file"; then old="$(sudo cat "$file")"; fi
    printf '%s\n' "$content" | sudo tee "$file" >/dev/null
    if ! sudo nginx -t 2>"$LOG"; then
        cat "$LOG"
        if [ -n "$old" ]; then printf '%s\n' "$old" | sudo tee "$file" >/dev/null; else sudo rm -f "$file"; fi
        echo "FAIL: nginx rejected the $tag HTTPS config - put back as it was, nothing reloaded."
        sudo nginx -t >/dev/null 2>&1 && echo "nginx config is valid again."
        exit 1
    fi
    sudo systemctl reload nginx
}

# (read whole first: under pipefail, grep -q closing the pipe early would fail it)
ngx_dump="$(sudo nginx -T 2>/dev/null || true)"
grep -qF 'vizhi-edge-tls-app' <<<"$ngx_dump" \
    || { echo "STOP: the nginx config predates HTTPS support - run bash deploy/install.sh first."; exit 1; }

echo "== DNS"
for h in "$APP_HOST" "$SITE_HOST" "$WWW_HOST"; do
    ip="$(getent ahostsv4 "$h" | awk 'NR==1 {print $1}')"
    echo "  $h -> ${ip:-does not resolve yet}"
done

echo "== Packages"
command -v certbot >/dev/null || sudo apt-get install -y -q certbot >/dev/null
sudo mkdir -p "$ACME_ROOT/.well-known/acme-challenge" "$SELF_DIR" "$SNIP_DIR"
sudo chmod 755 "$ACME_ROOT" "$ACME_ROOT/.well-known" "$ACME_ROOT/.well-known/acme-challenge"

email="$(env_value ADMIN_EMAIL)"
le_ok=0; hosts=0
for pair in "app:$APP_HOST" "site:$SITE_HOST" "www:$WWW_HOST"; do
    tag="${pair%%:*}"; host="${pair#*:}"
    echo "== $host"
    # www is optional: without a DNS record there is nothing to certify
    if [ "$tag" = www ] && ! getent ahostsv4 "$host" >/dev/null; then
        echo "  no DNS record - skipped (add one to send www to $SITE_HOST)"
        continue
    fi
    hosts=$((hosts + 1)); to=""; [ "$tag" != www ] || to="$SITE_HOST"
    live="/etc/letsencrypt/live/$host"
    if ! sudo test -f "$live/fullchain.pem"; then
        if ! sudo test -f "$SELF_DIR/$host.crt"; then
            sudo openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -subj "/CN=$host" \
                -addext "subjectAltName=DNS:$host" \
                -keyout "$SELF_DIR/$host.key" -out "$SELF_DIR/$host.crt" >/dev/null 2>&1
            sudo chmod 600 "$SELF_DIR/$host.key"
        fi
        apply_snippet "$tag" "$(tls_snippet "$host" "$SELF_DIR/$host.crt" "$SELF_DIR/$host.key" self-signed "$to")"
        echo "  https on with a self-signed certificate"
    fi
    if sudo certbot certonly --webroot -w "$ACME_ROOT" -d "$host" --cert-name "$host" \
            --non-interactive --agree-tos -m "${email:-sk@vizhi.me}" --keep-until-expiring \
            --deploy-hook "systemctl reload nginx" >"$LOG" 2>&1; then
        apply_snippet "$tag" "$(tls_snippet "$host" "$live/fullchain.pem" "$live/privkey.pem" "Let's Encrypt" "$to")"
        echo "  Let's Encrypt certificate in use"
        le_ok=$((le_ok + 1))
    else
        echo "  WARN: Let's Encrypt check failed - still on the self-signed certificate:"
        grep -E "Detail|Type|Domain" "$LOG" | head -4 | sed 's/^/    /'
        echo "    (Cloudflare 'Full' works with it; 'Full (strict)' or no Cloudflare needs Let's Encrypt)"
    fi
done

echo "== Dashboard settings"
# Visitors reach the dashboard over https now: the login cookie is HTTPS-only.
set_env SESSION_COOKIE_SECURE 1
set_env PUBLIC_URL "https://$APP_HOST"
sudo systemctl restart vizhi-edge-web
bash deploy/health.sh

echo "== Checks on this server"
for h in "$APP_HOST" "$SITE_HOST" "$WWW_HOST"; do
    https="$(curl -sk -o /dev/null -w '%{http_code}' --max-time 10 --resolve "$h:443:127.0.0.1" "https://$h/" || true)"
    http="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 -H "Host: $h" http://127.0.0.1/ || true)"
    echo "  $h: https $https, plain http $http (301 = sent on to https)"
done
echo
echo "HTTPS on: https://$APP_HOST/login and https://$SITE_HOST ($le_ok of $hosts on Let's Encrypt)"
