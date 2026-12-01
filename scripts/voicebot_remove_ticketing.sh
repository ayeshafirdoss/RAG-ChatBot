#!/bin/bash
# Remove ticketing integration from modular voicebot (run as dtel or root).
set -euo pipefail

VOICEBOT_DIR="/var/www/html/livekit/services/voicebot"

if [[ ! -d "$VOICEBOT_DIR" ]]; then
  echo "Missing $VOICEBOT_DIR" >&2
  exit 1
fi

cat > "$VOICEBOT_DIR/ticketing.py" <<'EOF'
"""Ticketing integration disabled — no-op stubs."""

from typing import Any, Dict, Optional


async def identify_customer(*_args, **_kwargs) -> Optional[Dict[str, Any]]:
    return None


async def get_ticket_count(*_args, **_kwargs) -> int:
    return 0


async def create_ticket(*_args, **_kwargs) -> Optional[Dict[str, Any]]:
    return None
EOF

PIPELINE="$VOICEBOT_DIR/pipeline.py"
if [[ -f "$PIPELINE" ]]; then
  python3 - "$PIPELINE" <<'PY'
import re
import sys
from pathlib import Path

path = Path(sys.argv[1])
text = path.read_text(encoding="utf-8")

# Drop ticketing import blocks.
text = re.sub(
    r"from services\.voicebot\.ticketing import \([^)]*\)\n",
    "",
    text,
    flags=re.MULTILINE | re.DOTALL,
)
text = re.sub(
    r"from services\.voicebot\.ticketing import [^\n]+\n",
    "",
    text,
)

# Remove common ticketing call lines (best-effort).
for name in ("identify_customer", "get_ticket_count", "create_ticket"):
    text = re.sub(rf"^\s*.*\b{name}\([^)]*\).*\n", "", text, flags=re.MULTILINE)

path.write_text(text, encoding="utf-8")
print(f"Patched {path}")
PY
fi

echo "Ticketing removed from modular voicebot."
echo "Restart with: sudo systemctl restart livekit-bot.service"
