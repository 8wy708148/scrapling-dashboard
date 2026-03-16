#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# deploy-vps.sh — Deploy Scrapling Dashboard to a remote VPS
#
# Usage:
#   ./deploy-vps.sh user@your-vps-ip
#
# Prerequisites on VPS:
#   - Docker + Docker Compose installed
#   - SSH key access configured
#   - Port 8000 open (API) — or use a reverse proxy like Caddy
# ---------------------------------------------------------------------------

set -euo pipefail

VPS_HOST="${1:-root@187.77.204.76}"
REMOTE_DIR="/opt/scrapling-dashboard"

echo "🕷️  Deploying Scrapling Dashboard to ${VPS_HOST}..."

# 1. Create remote directory
ssh "$VPS_HOST" "mkdir -p ${REMOTE_DIR}"

# 2. Sync project files
rsync -avz --exclude '.git' --exclude 'node_modules' --exclude '__pycache__' \
    ./ "${VPS_HOST}:${REMOTE_DIR}/"

# 3. Copy .env if it exists locally
if [ -f .env ]; then
    scp .env "${VPS_HOST}:${REMOTE_DIR}/.env"
    echo "  ✓ .env copied"
else
    echo "  ⚠ No .env found — using defaults. Copy .env.example → .env and set API_TOKEN!"
fi

# 4. Build and start on VPS
ssh "$VPS_HOST" "cd ${REMOTE_DIR} && docker compose up --build -d"

echo ""
echo "✅ Deployed! Access points:"
echo "   Dashboard: http://${VPS_HOST##*@}:3000"
echo "   API:       http://${VPS_HOST##*@}:8000/api/health"
echo ""
echo "📌 Next steps:"
echo "   1. Set API_TOKEN in ${REMOTE_DIR}/.env on the VPS"
echo "   2. In the local dashboard, toggle VPS mode and enter:"
echo "      Host:  ${VPS_HOST##*@}:8000"
echo "      Token: <your API_TOKEN>"
echo "   3. Consider adding Caddy or nginx with HTTPS in front of port 8000"
