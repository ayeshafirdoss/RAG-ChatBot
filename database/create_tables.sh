#!/bin/bash
# Create Tables Script - Import livekit_operational.sql
# This script imports the SQL schema file to create all tables

set -e

# Database configuration (from config.yaml)
DB_NAME="convoxcces_atp"
DB_USER="convox"
DB_PASSWORD="convox"
DB_HOST="localhost"
DB_PORT="3306"

# SQL schema file
SCHEMA_FILE="/var/www/html/livekit/database/livekit_operational.sql"

echo "=========================================="
echo "Create Database Tables"
echo "=========================================="
echo "Database: $DB_NAME"
echo "Host: $DB_HOST:$DB_PORT"
echo "User: $DB_USER"
echo "Schema File: $SCHEMA_FILE"
echo ""

# Check if schema file exists
if [ ! -f "$SCHEMA_FILE" ]; then
    echo "✗ Schema file not found: $SCHEMA_FILE"
    exit 1
fi

echo "Step 1: Creating database (if not exists)..."
mysql -h "$DB_HOST" -P "$DB_PORT" -u "$DB_USER" -p"$DB_PASSWORD" <<EOF
CREATE DATABASE IF NOT EXISTS ${DB_NAME} CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
EOF

if [ $? -eq 0 ]; then
    echo "✓ Database ready"
else
    echo "✗ Failed to create database"
    exit 1
fi

echo ""
echo "Step 2: Importing schema and creating tables..."
mysql -h "$DB_HOST" -P "$DB_PORT" -u "$DB_USER" -p"$DB_PASSWORD" "$DB_NAME" < "$SCHEMA_FILE"

if [ $? -eq 0 ]; then
    echo "✓ Schema imported successfully"
else
    echo "✗ Failed to import schema"
    exit 1
fi

echo ""
echo "Step 3: Verifying tables..."
TABLE_COUNT=$(mysql -h "$DB_HOST" -P "$DB_PORT" -u "$DB_USER" -p"$DB_PASSWORD" "$DB_NAME" -e "SHOW TABLES;" 2>/dev/null | wc -l)
TABLE_COUNT=$((TABLE_COUNT - 1))  # Subtract header row
echo "✓ Found $TABLE_COUNT tables in database"

echo ""
echo "Listing tables:"
mysql -h "$DB_HOST" -P "$DB_PORT" -u "$DB_USER" -p"$DB_PASSWORD" "$DB_NAME" -e "SHOW TABLES;" 2>/dev/null

echo ""
echo "=========================================="
echo "Tables created successfully!"
echo "=========================================="
