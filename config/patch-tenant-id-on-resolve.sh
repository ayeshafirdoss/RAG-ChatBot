#!/usr/bin/env bash
# Fix: inbound resolve must return trunk.tenant_id (else recordings land under "unknown").
# Run: sudo bash /var/www/html/livekit/config/patch-tenant-id-on-resolve.sh
set -euo pipefail

FILE="/var/www/html/livekit/services/inbound_route_resolve_service.py"

if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
  echo "Run with sudo: sudo bash $0"
  exit 1
fi

if grep -q '"tenant_id": tenant_id or str(trunk.get("tenant_id")' "$FILE" \
  && grep -A20 'result: Dict\[str, Any\] = {' "$FILE" | grep -q 'tenant_id'; then
  echo "Already patched: $FILE"
  exit 0
fi

python3 - <<'PY'
from pathlib import Path
path = Path("/var/www/html/livekit/services/inbound_route_resolve_service.py")
text = path.read_text()
old = '''        result: Dict[str, Any] = {
            "trunk_id": trunk_id,
            "vendor_id": int(vendor_id) if vendor_id else None,
            "bot_id": str(bot_id).strip() if bot_id else None,
            "callback_url": callback_url,
            "callback_enabled": False,
            "websocket_url": trunk_ws,
            "websocket_headers": {},
            "url_type": "direct",
            "source": "trunk",
        }'''
new = '''        result: Dict[str, Any] = {
            "trunk_id": trunk_id,
            "vendor_id": int(vendor_id) if vendor_id else None,
            "bot_id": str(bot_id).strip() if bot_id else None,
            "callback_url": callback_url,
            "callback_enabled": False,
            "websocket_url": trunk_ws,
            "websocket_headers": {},
            "url_type": "direct",
            "source": "trunk",
            # Required by g711_ws_bridge recording path (else falls back to "unknown")
            "tenant_id": tenant_id or str(trunk.get("tenant_id") or ""),
        }'''
if old not in text:
    raise SystemExit("Expected result block not found — file may have changed")
path.write_text(text.replace(old, new, 1))
print("Patched:", path)
PY

echo "Restart g711 bridge to pick up the change."
