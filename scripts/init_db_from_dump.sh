#!/usr/bin/env bash
# Initialize convoxcces_atp from sql_dump_august.sql (schema only).
# For seed data, run scripts/seed_ai_catalog.sql afterward.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DUMP="${ROOT}/sql_dump_august.sql"
DB="${DB_NAME:-convoxcces_atp}"
HOST="${DB_HOST:-localhost}"
PORT="${DB_PORT:-3306}"
USER="${DB_USER:-convox}"
PASS="${DB_PASSWORD:-convox}"

if [[ ! -f "$DUMP" ]]; then
  echo "Missing dump: $DUMP" >&2
  exit 1
fi

echo "Creating database ${DB} if needed..."
mysql -h "$HOST" -P "$PORT" -u "$USER" -p"$PASS" \
  -e "CREATE DATABASE IF NOT EXISTS \`${DB}\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"

echo "Importing schema from sql_dump_august.sql..."
mysql -h "$HOST" -P "$PORT" -u "$USER" -p"$PASS" "$DB" < "$DUMP"

echo "Done. Database ${DB} initialized from August dump."
