#!/usr/bin/env bash
# Runs install.sh's nginx section against a throwaway nginx tree that mimics
# a real server, with the real nginx binary checking each result.
# usage: nginx_sim.sh <repo> <workdir> <scenario: live|stock|broken|noload>
#   live    the production box: include sites-enabled/*.conf, another site is
#           the default server, files from earlier installs are present
#   stock   a fresh Ubuntu nginx (include sites-enabled/*, stock default site)
#   broken  nginx -t fails: everything must be put back as it was
#   noload  nginx accepts the config but its include never reads our file
set -euo pipefail
REPO="$1"; W="$2"; SC="$3"
rm -rf "$W"; mkdir -p "$W/etc/nginx/sites-enabled" "$W/etc/nginx/sites-available" "$W/etc/nginx/conf.d" "$W/app/site"
R="$W/etc/nginx"
inc='sites-enabled/*.conf'; [ "$SC" = stock ] && inc='sites-enabled/*'; [ "$SC" = noload ] && inc='sites-enabled/*.site'
cat > "$R/nginx.conf" <<EOF
pid $W/nginx.pid; error_log $W/error.log;
events {}
http { access_log off; client_body_temp_path $W/b; proxy_temp_path $W/p; fastcgi_temp_path $W/f; uwsgi_temp_path $W/u; scgi_temp_path $W/s;
include $R/conf.d/*.conf; include $R/$inc; }
EOF
if [ "$SC" = stock ]; then
  echo 'server { listen 8099 default_server; server_name _; return 404; }' > "$R/sites-available/default"
  sed -i 's/8099/80/' "$R/sites-available/default"; ln -s "$R/sites-available/default" "$R/sites-enabled/default"
else
  printf 'server {\n    listen 80 default_server;\n    server_name _;\n    return 444;\n}\n' > "$R/sites-enabled/zz-unknown-host.conf"
  printf 'server {\n    listen 80;\n    server_name foneerp.com;\n    return 301 https://$host$request_uri;\n}\n' > "$R/sites-enabled/foneerp.conf"
  # what the earlier installs left
  echo "server { listen 80; server_name app.vizhi.me; }" > "$R/sites-available/vizhi-edge"
  ln -s "$R/sites-available/vizhi-edge" "$R/sites-enabled/vizhi-edge"
  echo "real_ip_header CF-Connecting-IP;" > "$R/conf.d/vizhi-cloudflare-ip.conf"
fi
# broken: a bad file appears just before nginx -t runs
[ "$SC" = broken ] && echo 'server { listen 80; server_name x; bogus_directive on; }' > "$R/sites-enabled/aa-broken.conf.later"
# extract the section, point it at the fake tree, no IPv6 here
sec="$(sed -n '/^# nginx. \/etc\/nginx may be closed/,/^\[ -z "\$NGX_SNAP" \] || rm -f "\$NGX_SNAP"/p' "$REPO/deploy/install.sh")"
mkdir -p "$W/deploy"; grep -v '\[::\]' "$REPO/deploy/nginx.conf" > "$W/deploy/nginx.conf"
if [ "$(id -u)" = 0 ]; then
  sudo() { "$@"; }
  nginx() { command nginx -p "$W" -c "$R/nginx.conf" "$@"; }
else
  sudo() { if [ "$1" = nginx ]; then shift; nginx "$@"; else command sudo -n "$@"; fi; }
  nginx() { command sudo -n nginx -p "$W" -c "$R/nginx.conf" "$@"; }
fi
curl() { case "$*" in *cloudflare.com/ips-v4*) echo 173.245.48.0/20 ;; *ips-v6*) echo 2400:cb00::/32 ;; *) command curl "$@" ;; esac; }
APP_DIR="$W/app"; APP_HOST=app.vizhi.me; SITE_HOST=vizhi.me; HOME="$W"
cd "$W"
sec="${sec//\/etc\/nginx/$R}"
if [ "$SC" = broken ]; then sec="${sec/sudo nginx -t ||/mv $R/sites-enabled/aa-broken.conf.later $R/sites-enabled/aa-broken.conf; rm -f $R/sites-enabled/aa-broken.conf.keep; sudo nginx -t ||}"; fi
set +e
( set -euo pipefail; eval "$sec"; echo "SECTION OK" ); rc=$?
set -e
echo "exit $rc"
echo "--- files now:"; (cd "$R" && find . -name '*vizhi*' -o -name default -o -name 'zz*' -o -name 'aa-*' | sort)
rm -f "$R/sites-enabled/aa-broken.conf"
echo "--- nginx -t after:"; nginx -t 2>&1 | tail -1
echo "--- loaded server_names:"; nginx -T 2>/dev/null | grep -oE 'server_name [^;]*;' | sort | uniq -c
