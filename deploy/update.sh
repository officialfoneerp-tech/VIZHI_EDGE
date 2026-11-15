#!/usr/bin/env bash
# Update a running server to the latest code on the current branch.
#   bash deploy/update.sh
# Keeps .env, config.yaml and the database as they are. If the health check
# fails, go back with:  git reset --hard <previous commit printed below> && bash deploy/update.sh --no-pull
set -euo pipefail
cd "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
echo "current commit: $(git rev-parse --short HEAD)   <- rollback point"
if [ "${1:-}" != "--no-pull" ]; then
    git pull --ff-only
fi
venv/bin/pip install -q -r requirements.txt
bash site/build.sh
sudo systemctl restart vizhi-edge-web tradingbot
bash deploy/health.sh
echo "now on commit: $(git rev-parse --short HEAD)"
