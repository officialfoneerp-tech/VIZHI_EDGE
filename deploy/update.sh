#!/usr/bin/env bash
# Update a running server to the latest code on the current branch.
#   bash deploy/update.sh
# Keeps .env, config.yaml and the database as they are. If the health check
# fails, go back with:  git reset --hard <previous commit printed below> && bash deploy/update.sh --no-pull
set -euo pipefail
cd "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [ -d .git ]; then
    echo "current commit: $(git rev-parse --short HEAD)   <- rollback point"
fi
if [ "${1:-}" != "--no-pull" ]; then
    # This server's own values: config.yaml (server_ip, hosting location and
    # anything changed from the admin Settings page). The public site pages
    # are generated, so they are rebuilt below rather than carried across.
    OLD="$(git rev-parse HEAD)"
    IP="$(sed -nE 's/^server_ip:[[:space:]]*//p' config.yaml | head -1 | tr -d '"')"
    git checkout -q -- site/                     # generated; set_server_ip.sh rebuilds them
    stashed=0
    if ! git diff --quiet -- config.yaml; then
        git stash push -q -m "vizhi-edge config.yaml $(date -u +%F)" -- config.yaml && stashed=1
    fi
    restore_old() {
        git reset -q --hard "$OLD"
        [ "$stashed" = 1 ] && git stash pop -q
        [ -n "$IP" ] && [ "$IP" != NEW_VPS_IP ] && bash deploy/set_server_ip.sh "$IP" >/dev/null
    }
    if ! git pull --ff-only; then
        restore_old
        echo "STOP: git pull failed. The server is back on $OLD with its own values. Nothing was restarted."
        exit 1
    fi
    if [ "$stashed" = 1 ] && ! git stash pop -q; then
        # Never leave conflict markers in a file the running services read:
        # drop the half-applied pop (the stash itself is kept) and go back.
        git reset -q --hard
        restore_old
        echo "STOP: this server's config.yaml clashes with the new one. The server is back on"
        echo "      $OLD with its own values. Nothing was restarted. Merge config.yaml by hand."
        exit 1
    fi
    if [ -n "$IP" ] && [ "$IP" != NEW_VPS_IP ]; then
        bash deploy/set_server_ip.sh "$IP" >/dev/null
    fi
fi
venv/bin/pip install -q -r requirements.txt
bash site/build.sh
sudo systemctl restart vizhi-edge-web tradingbot
bash deploy/health.sh
if [ -d .git ]; then echo "now on commit: $(git rev-parse --short HEAD)"; fi
