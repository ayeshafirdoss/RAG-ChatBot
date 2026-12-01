#!/usr/bin/env bash
# Create recording/log dirs writable by the app user (sruthi).
# Run: sudo bash /var/www/html/livekit/config/fix-writable-dirs.sh
set -euo pipefail
OWNER="${SUDO_USER:-sruthi}"
DIRS=(
  /var/www/html/livekit/logs
  /var/www/html/livekit/logs/calls
  /var/www/html/livekit/logs/sip
  /var/www/html/livekit/recordings
  /var/www/html/livekit/Incoming/recordings
  /var/www/html/livekit/Incoming/recordings_staging
  /var/www/html/livekit/Incoming/transcripts
  /var/www/html/livekit/Incoming/logs
)
mkdir -p "${DIRS[@]}"
chown -R "$OWNER:$OWNER" "${DIRS[@]}"
chmod -R u+rwX,g+rwX "${DIRS[@]}"
echo "OK — owned by $OWNER:"
ls -lad "${DIRS[@]}"
