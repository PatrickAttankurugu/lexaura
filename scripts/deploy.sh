#!/bin/bash
# Deploy LEXAURA on a server that already has the repository cloned.
#
# The workflow is push, then pull: commit and push from your machine, then run
# this script on the server. Nothing is copied to the server by hand.
#
#   ssh <server> "cd /opt/lexaura && ./scripts/deploy.sh"
#
# First-time setup on the server (once):
#   sudo apt-get install -y docker.io docker-compose-v2 nginx
#   git clone https://github.com/PatrickAttankurugu/lexaura.git /opt/lexaura
#   cp /opt/lexaura/.env.example /opt/lexaura/.env   # then set ANTHROPIC_API_KEY and ADMIN_API_KEY
#   sudo cp /opt/lexaura/nginx/lexaura.conf /etc/nginx/sites-available/lexaura
#   sudo ln -sf /etc/nginx/sites-available/lexaura /etc/nginx/sites-enabled/lexaura
#   sudo nginx -t && sudo systemctl reload nginx
set -euo pipefail

cd "$(dirname "$0")/.."

if [ ! -f .env ]; then
    echo "Missing .env. Copy .env.example to .env and set ANTHROPIC_API_KEY first." >&2
    exit 1
fi

echo "[1/4] Pulling the latest code"
git pull --ff-only

echo "[2/4] Building and starting containers"
docker compose up -d --build

echo "[3/4] Waiting for the app (the first start ingests and embeds the corpus)"
status=""
for _ in $(seq 1 90); do
    status=$(curl -fsS http://127.0.0.1:8080/health 2>/dev/null | sed -n 's/.*"status":"\([a-z]*\)".*/\1/p' || true)
    if [ "$status" = "ok" ]; then
        break
    fi
    sleep 10
done

echo "[4/4] Health"
curl -fsS http://127.0.0.1:8080/health || true
echo
if [ "$status" != "ok" ]; then
    echo "The app did not report ok. Check: docker compose logs app" >&2
    exit 1
fi
echo "Deployed."
