#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="/var/www/html/livekit"
PYTHON="$PROJECT_ROOT/venv/bin/python"
ARCHIVE_SCRIPT="$PROJECT_ROOT/Incoming/scripts/archive_tables_to_mongodb_daily.py"
RUN_DATE="$(date -d 'yesterday' +%F)"

exec "$PYTHON" "$ARCHIVE_SCRIPT" --date "$RUN_DATE"
