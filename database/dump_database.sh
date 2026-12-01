#!/bin/bash
# Database Dump Script for Call Management System
# This script creates a SQL dump of all tables with data

set -e

# Database configuration (from config.yaml)
DB_NAME="convoxcces_atp"
DB_USER="convox"
DB_PASSWORD="convox"
DB_HOST="localhost"
DB_PORT="3306"

# Output file with timestamp
TIMESTAMP=$(date +"%Y%m%d_%H%M%S")
OUTPUT_FILE="/var/www/html/livekit/database/dump_${DB_NAME}_${TIMESTAMP}.sql"

echo "=========================================="
echo "Database Dump Script"
echo "=========================================="
echo "Database: $DB_NAME"
echo "Host: $DB_HOST:$DB_PORT"
echo "User: $DB_USER"
echo "Output: $OUTPUT_FILE"
echo ""

# Dump database with structure and data
echo "Dumping database (structure + data)..."
mysqldump -h "$DB_HOST" -P "$DB_PORT" -u "$DB_USER" -p"$DB_PASSWORD" \
    --single-transaction \
    --routines \
    --triggers \
    --events \
    --add-drop-database \
    --databases "$DB_NAME" > "$OUTPUT_FILE"

if [ $? -eq 0 ]; then
    echo "✓ Database dumped successfully"
    echo "✓ Output file: $OUTPUT_FILE"
    
    # Get file size
    FILE_SIZE=$(du -h "$OUTPUT_FILE" | cut -f1)
    echo "✓ File size: $FILE_SIZE"
    
    # Count tables
    TABLE_COUNT=$(grep -c "^CREATE TABLE" "$OUTPUT_FILE" 2>/dev/null || echo "0")
    echo "✓ Tables found: $TABLE_COUNT"
else
    echo "✗ Failed to dump database"
    exit 1
fi

echo ""
echo "=========================================="
echo "Dump completed successfully!"
echo "=========================================="
echo ""
echo "To restore this dump, use:"
echo "  mysql -h $DB_HOST -P $DB_PORT -u $DB_USER -p < $OUTPUT_FILE"
echo ""
