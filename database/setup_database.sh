#!/bin/bash
# Database Setup Script for Call Management System
# This script creates the database, user, and imports the schema

set -e

echo "=========================================="
echo "Call Management Database Setup"
echo "=========================================="

# Database configuration
DB_NAME="convoxcces_atp"
DB_USER="dtel"
DB_PASSWORD="Dtel@123"
DB_HOST="localhost"
DB_ROOT_PASSWORD=""

# Function to run MySQL command (with sudo for root access)
run_mysql() {
    sudo mysql "$@"
}

echo ""
echo "Step 1: Creating database '$DB_NAME'..."
run_mysql <<EOF
CREATE DATABASE IF NOT EXISTS ${DB_NAME} CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
EOF

if [ $? -eq 0 ]; then
    echo "✓ Database created successfully"
else
    echo "✗ Failed to create database"
    exit 1
fi

echo ""
echo "Step 2: Creating user '$DB_USER'..."
run_mysql <<EOF
CREATE USER IF NOT EXISTS '${DB_USER}'@'localhost' IDENTIFIED BY '${DB_PASSWORD}';
GRANT ALL PRIVILEGES ON ${DB_NAME}.* TO '${DB_USER}'@'localhost';
FLUSH PRIVILEGES;
EOF

if [ $? -eq 0 ]; then
    echo "✓ User created and privileges granted"
else
    echo "✗ Failed to create user"
    exit 1
fi

echo ""
echo "Step 3: Importing database schema..."
SCHEMA_FILE="/var/www/html/livekit/database/livekit_operational.sql"

if [ ! -f "$SCHEMA_FILE" ]; then
    echo "✗ Schema file not found: $SCHEMA_FILE"
    exit 1
fi

run_mysql ${DB_NAME} < "$SCHEMA_FILE"

if [ $? -eq 0 ]; then
    echo "✓ Schema imported successfully"
else
    echo "✗ Failed to import schema"
    exit 1
fi

echo ""
echo "Step 4: Verifying tables..."
TABLE_COUNT=$(run_mysql ${DB_NAME} -e "SHOW TABLES;" | wc -l)
echo "✓ Found $TABLE_COUNT tables in database"

echo ""
echo "=========================================="
echo "Database setup completed successfully!"
echo "=========================================="
echo "Database: $DB_NAME"
echo "User: $DB_USER"
echo "Host: $DB_HOST"
echo ""
echo "You can now update config.yaml with these credentials:"
echo "  database:"
echo "    host: \"$DB_HOST\""
echo "    user: \"$DB_USER\""
echo "    password: \"$DB_PASSWORD\""
echo "    database: \"$DB_NAME\""
echo "=========================================="

