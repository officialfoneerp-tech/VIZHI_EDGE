#!/usr/bin/env bash
# Put this server's public IP everywhere users are shown it (they whitelist
# it on their exchange API key): config.yaml and the public API guide.
#   bash deploy/set_server_ip.sh 203.0.113.10
# Safe to run again with a new IP.
set -euo pipefail
cd "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
IP="${1:-}"
if ! [[ "$IP" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]]; then
    echo "usage: bash deploy/set_server_ip.sh <public IPv4 of this server>"
    echo "this machine's addresses: $(hostname -I 2>/dev/null || true)"
    exit 1
fi
OLD="$(grep -E '^server_ip:' config.yaml | head -1 | sed -E 's/^server_ip:[[:space:]]*//; s/[[:space:]]+$//')"
[ -n "$OLD" ] || { echo "config.yaml has no server_ip line"; exit 1; }
sed -i -E "s|^server_ip:.*|server_ip: $IP|" config.yaml
# the guide's source page; build.sh regenerates site/api-guide.html from it
# The guide may hold the previous IP or, after a reset or an update, the
# placeholder again: both become this server's IP.
sed -i -e "s|$OLD|$IP|g" -e "s|NEW_VPS_IP|$IP|g" site/body/api-guide.html
[ -f tools/pull_db_backup.ps1 ] && sed -i "s|ubuntu@$OLD|ubuntu@$IP|" tools/pull_db_backup.ps1
bash site/build.sh >/dev/null
echo "server_ip: $OLD -> $IP"
grep -c "$IP" config.yaml site/api-guide.html | sed 's/^/  /'
if systemctl is-active --quiet vizhi-edge-web 2>/dev/null; then
    echo "restart to apply: sudo systemctl restart vizhi-edge-web tradingbot"
fi
