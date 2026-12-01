#!/bin/bash
# Apply dialer/refiller systemd units (venv-user) and restart services.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cp "$ROOT/systemd/livekit-dialer-tick.service" /etc/systemd/system/livekit-dialer-tick.service
cp "$ROOT/systemd/livekit-queue-refiller.service" /etc/systemd/system/livekit-queue-refiller.service
systemctl daemon-reload
systemctl restart livekit-dialer-tick livekit-queue-refiller
systemctl --no-pager status livekit-dialer-tick livekit-queue-refiller
