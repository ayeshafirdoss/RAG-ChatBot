#!/bin/bash

# LiveKit Uninstall Script
# This script removes LiveKit server, SIP server, and related files
# Python files (*.py, __pycache__, venv/) are preserved

set -e

echo "=========================================="
echo "LiveKit Uninstall Script"
echo "=========================================="
echo ""

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Check if running as root
if [ "$EUID" -ne 0 ]; then 
    echo -e "${RED}Please run as root or with sudo${NC}"
    exit 1
fi

echo -e "${YELLOW}Stopping LiveKit services...${NC}"
systemctl stop livekit-server.service livekit-sip.service livekit-egress.service 2>/dev/null || true
systemctl disable livekit-server.service livekit-sip.service livekit-egress.service 2>/dev/null || true
systemctl daemon-reload

echo -e "${YELLOW}Removing systemd service files...${NC}"
rm -f /etc/systemd/system/livekit-server.service
rm -f /etc/systemd/system/livekit-server.service.backup
rm -f /etc/systemd/system/livekit-sip.service
rm -f /etc/systemd/system/livekit-sip.service.backup
rm -f /etc/systemd/system/livekit-egress.service
rm -f /etc/systemd/system/livekit-egress.service.backup
systemctl daemon-reload

echo -e "${YELLOW}Removing binaries and symlinks...${NC}"
rm -f /opt/livekit/livekit-server
rm -f /opt/livekit/livekit-sip
rm -f /usr/local/bin/livekit-server
rm -f /usr/local/bin/livekit-sip
rm -f /usr/local/bin/livekit-egress
rm -f /usr/local/bin/run-livekit.sh
rm -f /usr/local/bin/.run-livekit.sh.swp

echo -e "${YELLOW}Removing configuration files...${NC}"
rm -f /opt/livekit/livekit.yaml
rm -f /opt/livekit/livekit-sip.yaml
rm -rf /etc/livekit
rm -f /etc/livekit-egress.yaml

echo -e "${YELLOW}Removing source code directory...${NC}"
rm -rf /opt/livekit/sip
rm -rf /opt/egress

echo -e "${YELLOW}Removing archives and other files...${NC}"
rm -f /opt/livekit/livekit_*.tar.gz
rm -f /opt/livekit/install.sh
rm -f /opt/livekit/README.md
rm -f /opt/livekit/INSTALLATION_STATUS.md
rm -f /opt/livekit/README-TWILIO-SETUP.md
rm -f /opt/livekit/LICENSE

echo -e "${YELLOW}Removing logs directory...${NC}"
rm -rf /opt/livekit/logs

echo ""
echo "=========================================="
echo -e "${GREEN}Uninstallation completed!${NC}"
echo "=========================================="
echo ""
echo -e "${YELLOW}Note:${NC} Python files (*.py, __pycache__, venv/) have been preserved."
echo ""
echo "Remaining files in /opt/livekit:"
ls -la /opt/livekit/ 2>/dev/null | grep -v "^total" || echo "Directory is empty or only contains Python files"
echo ""

