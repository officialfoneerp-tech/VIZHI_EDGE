#!/usr/bin/env bash
# Update a running server to the latest code on the current branch.
#   bash deploy/update.sh
# Keeps .env, config.yaml and the database as they are. If the health check
# fails, go back with:  git reset --hard <previous commit printed below> && bash deploy/update.sh --no-pull
set -euo pipefail
cd "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
echo "current commit: $(git rev-parse --short HEAD)   <- rollback point"
if [ "${1:-}" != "--no-pull" ]; then
    # This server's own values live in tracked files (server_ip and the
    # hosting location in config.yaml, the IP on the API guide). Set them
    # aside for the pull and put them back on top of the new code.
    stashed=0
    if ! git diff --quiet; then
        git stash push -q -m "vizhi-edge server values $(date -u +%F)" && stashed=1
    fi
    git pull --ff-only
    if [ "$stashed" = 1 ] && ! git stash pop -q; then
        echo "STOP: this server's own values clash with the new code. Nothing was restarted."
        echo "      See: git status / git stash list   (your values are kept in the stash)"
        exit 1
    fi
fi
venv/bin/pip install -q -r requirements.txt
bash site/build.sh
sudo systemctl restart vizhi-edge-web tradingbot
bash deploy/health.sh
echo "now on commit: $(git rev-parse --short HEAD)"
