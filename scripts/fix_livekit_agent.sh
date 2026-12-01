#!/bin/bash
# Fix livekit-agent ILL crash (livekit-agents 1.6.x needs AVX CPU via livekit-local-inference).
# Pin to Incoming/requirements.txt version. Run as root:
#   sudo bash /var/www/html/livekit/scripts/fix_livekit_agent.sh

set -euo pipefail

ROOT="/var/www/html/livekit"
VENV_PIP="${ROOT}/venv/bin/pip"
VENV_PY="${ROOT}/venv/bin/python3"

if [ "$(id -u)" -ne 0 ]; then
  echo "ERROR: run as root"
  exit 1
fi

echo "==> Removing incompatible livekit-local-inference (requires AVX)..."
"${VENV_PIP}" uninstall -y livekit-local-inference 2>/dev/null || true

echo "==> Installing agent deps (livekit-agents==1.3.10 per Incoming/requirements.txt)..."
"${VENV_PIP}" install --upgrade pip
"${VENV_PIP}" install \
  python-dotenv \
  'livekit-agents==1.3.10' \
  'livekit-api==1.1.0' \
  'livekit-protocol==1.1.8' \
  aiohttp \
  httpx \
  websockets \
  PyMySQL \
  redis \
  av \
  pydantic \
  openai \
  watchfiles \
  psutil \
  prometheus-client \
  typer \
  sounddevice

echo "==> Verifying livekit.agents import (must not ILL)..."
cd "${ROOT}/Incoming"
PYTHONPATH="${ROOT}/Incoming:${ROOT}" "${VENV_PY}" - <<'PY'
from dotenv import load_dotenv
from livekit.agents import Agent
print("OK: livekit.agents")
PY

echo "==> Restarting livekit-agent..."
systemctl restart livekit-agent
sleep 5
if systemctl is-active --quiet livekit-agent; then
  echo "livekit-agent is active"
  journalctl -u livekit-agent -n 10 --no-pager
else
  echo "ERROR: agent still failing"
  journalctl -u livekit-agent -n 30 --no-pager
  exit 1
fi
