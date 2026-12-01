#!/bin/bash
# Fix livekit-api startup after code/deps update.
# Run as root:
#   sudo bash /var/www/html/livekit/scripts/fix_api_dependencies.sh

set -euo pipefail

ROOT_DIR="/var/www/html/livekit"
cd "${ROOT_DIR}"

VENV_USER_PY="${ROOT_DIR}/venv-user/bin/python3"
VENV_USER_PIP="${ROOT_DIR}/venv-user/bin/pip"
SYSTEMD_UNIT="/etc/systemd/system/livekit-api.service"

if [ "$(id -u)" -ne 0 ]; then
  echo "ERROR: run as root (sudo bash $0)"
  exit 1
fi

if [ ! -x "${VENV_USER_PIP}" ]; then
  echo "Creating venv-user..."
  python3 -m venv "${ROOT_DIR}/venv-user"
fi

echo "==> Installing core API dependencies into venv-user..."
"${VENV_USER_PIP}" install --upgrade pip
"${VENV_USER_PIP}" install \
  livekit-api==1.1.0 \
  livekit-protocol==1.1.8 \
  pymongo==4.17.0 \
  python-dateutil \
  pytz \
  pika \
  pandas \
  openpyxl \
  python-multipart \
  qdrant-client==1.17.1 \
  sentence-transformers==5.3.0 \
  groq \
  fastapi \
  uvicorn \
  PyMySQL \
  redis \
  SQLAlchemy \
  PyYAML \
  requests \
  aiohttp \
  cryptography \
  httpx \
  python-dotenv

echo "==> Verifying app import..."
"${VENV_USER_PY}" - <<'PY'
from livekit.api import sip_service, room_service
from api.app import app
print("OK: livekit.api and api.app")
PY

echo "==> Pointing livekit-api.service at venv-user..."
if grep -q 'venv-user/bin/python3' "${SYSTEMD_UNIT}" 2>/dev/null; then
  echo "systemd unit already uses venv-user"
else
  sed -i 's|/var/www/html/livekit/venv/bin/python3|/var/www/html/livekit/venv-user/bin/python3|g' "${SYSTEMD_UNIT}"
fi

systemctl daemon-reload
systemctl restart livekit-api
sleep 3

if systemctl is-active --quiet livekit-api; then
  echo "livekit-api is active"
else
  echo "ERROR: livekit-api failed to start"
  journalctl -u livekit-api -n 40 --no-pager
  exit 1
fi

curl -sf "http://127.0.0.1:8002/health" && echo "" && echo "Health check passed."
