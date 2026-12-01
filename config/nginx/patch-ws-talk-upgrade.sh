#!/usr/bin/env bash
# Enable WebSocket upgrades for /api/v1/ws-talk/ in voicebot.conf
# Run: sudo bash /var/www/html/livekit/config/nginx/patch-ws-talk-upgrade.sh

set -euo pipefail

CONF="${1:-/etc/nginx/sites-enabled/voicebot.conf}"
BACKUP="${CONF}.bak.ws-talk-$(date +%Y%m%d%H%M%S)"

if [[ ! -f "$CONF" ]]; then
  echo "ERROR: nginx conf not found: $CONF" >&2
  exit 1
fi

if grep -q 'location ^~ /api/v1/ws-talk/' "$CONF"; then
  echo "Already patched: $CONF"
  nginx -t
  systemctl reload nginx
  exit 0
fi

cp -a "$CONF" "$BACKUP"
echo "Backup: $BACKUP"

python3 - "$CONF" <<'PY'
import sys
from pathlib import Path
path = Path(sys.argv[1])
text = path.read_text()
block = """
    # Browser ↔ vendor bot talk (WebSocket upgrade)
    location ^~ /api/v1/ws-talk/ {
        proxy_pass http://127.0.0.1:8002;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 3600s;
        proxy_send_timeout 3600s;
    }

"""
marker = "    location /api/ {"
if marker not in text:
    raise SystemExit("marker 'location /api/' not found")
path.write_text(text.replace(marker, block + marker))
print(f"Patched {path}")
PY

nginx -t
systemctl reload nginx
echo "OK: reloaded nginx with /api/v1/ws-talk/ WebSocket support"
