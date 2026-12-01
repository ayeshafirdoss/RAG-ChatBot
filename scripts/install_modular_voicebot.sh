#!/bin/bash
# Outbound voicebot on 9180 = run_voicebot.py (modular package).
# Inbound optional bot on 8765 = Incoming/voicebot.py (separate service).
set -euo pipefail

ROOT="/var/www/html/livekit"

sudo cp "$ROOT/systemd/livekit-botservice.service" /etc/systemd/system/
sudo cp "$ROOT/systemd/livekit-bot.service" /etc/systemd/system/
sudo systemctl daemon-reload

# Stop monolith voicebot_service if still running on 9180
sudo systemctl stop livekit-botservice.service 2>/dev/null || true

# Inbound bot on 8765 only (not run_voicebot)
sudo systemctl enable livekit-bot.service
sudo systemctl restart livekit-bot.service

# Outbound modular voicebot on 9180
sudo systemctl enable livekit-botservice.service
sudo systemctl restart livekit-botservice.service

echo "--- Port check ---"
ss -tlnp | grep -E '9180|8765' || true
echo "--- Service status ---"
systemctl is-active livekit-botservice.service livekit-bot.service
