#!/usr/bin/env bash
# Install + start campaign queue refiller (moves pending numbers → Redis dial queue).
# Without this service, campaigns stay active but never dial.
# Run: sudo bash /var/www/html/livekit/config/install-queue-refiller.sh
set -euo pipefail

if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
  echo "Run with sudo: sudo bash $0"
  exit 1
fi

REPO=/var/www/html/livekit
UNIT=/etc/systemd/system/livekit-queue-refiller.service
PY="$REPO/venv/bin/python"

if [[ ! -x "$PY" ]]; then
  echo "Missing python: $PY"
  exit 1
fi

cat > "$UNIT" <<EOF
[Unit]
Description=LiveKit Campaign Queue Refiller (Redis dial queue)
After=network.target livekit-api.service
Wants=livekit-api.service

[Service]
Type=simple
WorkingDirectory=$REPO
Environment=PYTHONPATH=$REPO
Environment=PYTHONUNBUFFERED=1
Environment=LOG_LEVEL=INFO
Environment=QUEUE_REFILL_POLL_SEC=1.0
Environment=QUEUE_INITIAL_FILL=100
Environment=QUEUE_REFILL_THRESHOLD=50
Environment=QUEUE_REFILL_AMOUNT=50
ExecStart=$PY -m services.campaign_queue_refiller
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
EOF

# Also make dialer pass Mode=g711 (same as frontend)
DIALER="$REPO/services/dialer_tick_service.py"
if grep -q 'call_sid=call_sid,' "$DIALER" && ! grep -q 'mode=.*g711' "$DIALER"; then
  python3 - <<'PY'
from pathlib import Path
p = Path("/var/www/html/livekit/services/dialer_tick_service.py")
t = p.read_text()
old = """            call = await self.call_service.initiate_call(
                client_id=str(campaign["client_id"]),
                from_number=dial_from,
                to_number=str(to_number),
                websocket_url=websocket_url,
                campaign_id=campaign_id or None,
                status_callback=campaign.get("status_callback_url"),
                custom_field=dial_custom_fields,
                websocket_headers=websocket_headers,
                call_sid=call_sid,
            )"""
new = """            call = await self.call_service.initiate_call(
                client_id=str(campaign["client_id"]),
                from_number=dial_from,
                to_number=str(to_number),
                websocket_url=websocket_url,
                campaign_id=campaign_id or None,
                status_callback=campaign.get("status_callback_url"),
                custom_field=dial_custom_fields,
                websocket_headers=websocket_headers,
                call_sid=call_sid,
                mode="g711",
            )"""
if old not in t:
    raise SystemExit("dialer initiate_call block not found (already patched?)")
p.write_text(t.replace(old, new, 1))
print("Patched dialer Mode=g711")
PY
fi

systemctl daemon-reload
systemctl enable --now livekit-queue-refiller.service
systemctl restart livekit-dialer-tick.service
systemctl --no-pager --full status livekit-queue-refiller.service | head -20
echo
echo "Watch: sudo journalctl -u livekit-queue-refiller -u livekit-dialer-tick -f"
echo "Expect: campaign=68 ... claimed=N pushed=N  then dial attempts"
