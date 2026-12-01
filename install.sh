#!/bin/bash

# LiveKit Server and SIP Installation Script
# This script installs LiveKit server and LiveKit SIP server natively (without Docker)

set -e

echo "=========================================="
echo "LiveKit Server & SIP Installation Script"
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

# Detect OS
if [ -f /etc/os-release ]; then
    . /etc/os-release
    OS=$ID
    VER=$VERSION_ID
else
    echo -e "${RED}Cannot detect OS. Please install manually.${NC}"
    exit 1
fi

echo -e "${GREEN}Detected OS: $OS $VER${NC}"
echo ""

# Function to install dependencies
install_dependencies() {
    echo -e "${YELLOW}Installing dependencies...${NC}"
    
    if [ "$OS" == "ubuntu" ] || [ "$OS" == "debian" ]; then
        apt-get update
        apt-get install -y \
            wget \
            curl \
            git \
            build-essential \
            redis-server \
            ca-certificates \
            gnupg \
            lsb-release \
            pkg-config \
            libopus-dev \
            libopusfile-dev \
            libsoxr-dev \
            gstreamer1.0-tools \
            gstreamer1.0-plugins-base \
            gstreamer1.0-plugins-good \
            gstreamer1.0-plugins-bad \
            gstreamer1.0-plugins-ugly \
            gstreamer1.0-libav
    elif [ "$OS" == "centos" ] || [ "$OS" == "rhel" ] || [ "$OS" == "fedora" ]; then
        yum install -y \
            wget \
            curl \
            git \
            gcc \
            gcc-c++ \
            make \
            redis \
            golang \
            ca-certificates \
            gnupg \
            pkgconfig \
            opus-devel \
            libopusfile-devel \
            libsoxr-devel \
            gstreamer1 \
            gstreamer1-plugins-base \
            gstreamer1-plugins-good \
            gstreamer1-plugins-bad-free \
            gstreamer1-plugins-ugly \
            gstreamer1-libav
    else
        echo -e "${RED}Unsupported OS. Please install dependencies manually.${NC}"
        exit 1
    fi
    
    echo -e "${GREEN}Dependencies installed successfully${NC}"
}

# Function to install Go (newer version required for LiveKit SIP)
install_go() {
    echo -e "${YELLOW}Installing Go (required version 1.21+ for LiveKit SIP)...${NC}"
    
    # Check if Go is already installed and version is sufficient
    if command -v go &> /dev/null; then
        GO_VERSION=$(go version | awk '{print $3}' | sed 's/go//')
        GO_MAJOR=$(echo $GO_VERSION | cut -d. -f1)
        GO_MINOR=$(echo $GO_VERSION | cut -d. -f2)
        
        if [ "$GO_MAJOR" -gt 1 ] || ([ "$GO_MAJOR" -eq 1 ] && [ "$GO_MINOR" -ge 21 ]); then
            echo -e "${GREEN}Go version $GO_VERSION is sufficient${NC}"
            return 0
        else
            echo -e "${YELLOW}Existing Go version $GO_VERSION is too old, installing newer version...${NC}"
        fi
    fi
    
    # Install Go 1.24.1 (required for LiveKit SIP which needs Go 1.24+)
    GO_VERSION="1.24.1"
    ARCH=$(uname -m)
    if [ "$ARCH" == "x86_64" ]; then
        GO_ARCH="amd64"
    elif [ "$ARCH" == "aarch64" ]; then
        GO_ARCH="arm64"
    else
        echo -e "${RED}Unsupported architecture for Go: $ARCH${NC}"
        exit 1
    fi
    
    cd /tmp
    wget -O go.tar.gz "https://go.dev/dl/go${GO_VERSION}.linux-${GO_ARCH}.tar.gz"
    
    # Remove old Go installation if it exists
    if [ -d "/usr/local/go" ]; then
        rm -rf /usr/local/go
    fi
    
    tar -C /usr/local -xzf go.tar.gz
    rm go.tar.gz
    
    # Update PATH for current session
    export PATH=$PATH:/usr/local/go/bin
    
    # Update PATH in profile for future sessions
    if ! grep -q "/usr/local/go/bin" /etc/profile; then
        echo 'export PATH=$PATH:/usr/local/go/bin' >> /etc/profile
    fi
    
    # Verify installation
    if /usr/local/go/bin/go version &> /dev/null; then
        INSTALLED_VERSION=$(/usr/local/go/bin/go version | awk '{print $3}' | sed 's/go//')
        echo -e "${GREEN}Go $INSTALLED_VERSION installed successfully${NC}"
    else
        echo -e "${RED}Go installation failed${NC}"
        exit 1
    fi
}

# Function to install Redis
setup_redis() {
    echo -e "${YELLOW}Setting up Redis...${NC}"
    
    if [ "$OS" == "ubuntu" ] || [ "$OS" == "debian" ]; then
        systemctl enable redis-server
        systemctl start redis-server
    elif [ "$OS" == "centos" ] || [ "$OS" == "rhel" ] || [ "$OS" == "fedora" ]; then
        systemctl enable redis
        systemctl start redis
    fi
    
    # Test Redis connection (don't assume default port 6379)
    redis_ping() {
        # 1) Default (127.0.0.1:6379)
        if redis-cli ping > /dev/null 2>&1; then
            return 0
        fi

        # 2) Try unix socket (common on Debian/Ubuntu)
        if [ -S "/var/run/redis/redis-server.sock" ]; then
            if redis-cli -s /var/run/redis/redis-server.sock ping > /dev/null 2>&1; then
                return 0
            fi
        fi

        # 3) Try reading configured port from common config paths
        for CONF in /etc/redis/redis.conf /etc/redis.conf /etc/redis/redis-server.conf; do
            if [ -f "$CONF" ]; then
                PORT=$(grep -E '^[[:space:]]*port[[:space:]]+[0-9]+' "$CONF" 2>/dev/null | awk '{print $2}' | tail -n1)
                if [ -n "$PORT" ]; then
                    if redis-cli -p "$PORT" ping > /dev/null 2>&1; then
                        return 0
                    fi
                fi
            fi
        done

        # 4) Last resort: discover the listening port from the running process
        if command -v ss >/dev/null 2>&1; then
            PORT=$(ss -ltnp 2>/dev/null | awk '/redis-server/ {print $4}' | awk -F: '{print $NF}' | head -n1)
            if [ -n "$PORT" ]; then
                if redis-cli -p "$PORT" ping > /dev/null 2>&1; then
                    return 0
                fi
            fi
        fi

        return 1
    }

    if redis_ping; then
        echo -e "${GREEN}Redis is running${NC}"
    else
        echo -e "${RED}Redis is running, but the script could not connect via redis-cli.${NC}"
        echo -e "${YELLOW}Tip:${NC} Your Redis may be configured to use a non-default port (not 6379) or a socket."
        echo "Check: systemctl status redis-server"
        echo "Check: ss -ltnp | grep redis"
        exit 1
    fi
}

# Function to install LiveKit Server
install_livekit_server() {
    echo -e "${YELLOW}Installing LiveKit Server...${NC}"
    
    # Create directory for LiveKit
    mkdir -p /opt/livekit
    cd /opt/livekit
    
    # Download LiveKit server binary
    echo "Downloading LiveKit server..."
    LK_VERSION_TAG="v1.9.1"
    LK_VERSION="1.9.1"
    
    ARCH=$(uname -m)
    if [ "$ARCH" == "x86_64" ]; then
        ARCH="amd64"
    elif [ "$ARCH" == "aarch64" ]; then
        ARCH="arm64"
    else
        echo -e "${RED}Unsupported architecture: $ARCH${NC}"
        exit 1
    fi
    
    OS_LOWER=$(echo $OS | tr '[:upper:]' '[:lower:]')
    if [ "$OS_LOWER" == "ubuntu" ] || [ "$OS_LOWER" == "debian" ]; then
        OS_LOWER="linux"
    fi
    
    wget -O livekit-server.tar.gz "https://github.com/livekit/livekit/releases/download/${LK_VERSION_TAG}/livekit_${LK_VERSION}_${OS_LOWER}_${ARCH}.tar.gz"
    
    tar -xzf livekit-server.tar.gz
    # The extracted binary might be named 'livekit' or 'livekit-server'
    if [ -f "livekit" ]; then
        mv livekit livekit-server
    elif [ ! -f "livekit-server" ]; then
        echo -e "${RED}Binary not found after extraction. Expected 'livekit' or 'livekit-server'${NC}"
        exit 1
    fi
    chmod +x livekit-server
    rm livekit-server.tar.gz
    
    # Create symlink in /usr/local/bin for easy access
    ln -sf /opt/livekit/livekit-server /usr/local/bin/livekit-server 2>/dev/null || true
    
    # Create systemd service
    # Note: API keys are set via LIVEKIT_KEYS environment variable
    # Format: "api_key: api_secret" (keys are generated after installation)
    cat > /etc/systemd/system/livekit-server.service <<EOF
[Unit]
Description=LiveKit Server
After=network.target redis.service

[Service]
Type=simple
User=root
WorkingDirectory=/opt/livekit
# API keys are set via LIVEKIT_KEYS environment variable (format: "key: secret")
# Keys will be configured after generation - see generate_api_keys() function
Environment="LIVEKIT_KEYS="
ExecStart=/opt/livekit/livekit-server --config /var/www/html/livekit/livekit.yaml
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
    
    systemctl daemon-reload
    echo -e "${GREEN}LiveKit Server installed${NC}"
}

# Function to install LiveKit SIP
install_livekit_sip() {
    echo -e "${YELLOW}Installing LiveKit SIP Server...${NC}"
    
    cd /opt/livekit
    
    # Clone and build LiveKit SIP
    if [ -d "sip" ]; then
        echo "SIP directory exists, updating..."
        cd sip
        git pull
    else
        echo "Cloning LiveKit SIP repository..."
        git clone https://github.com/livekit/sip.git
        cd sip
    fi
    
    # Build LiveKit SIP
    echo "Building LiveKit SIP..."
    # Use the installed Go binary (ensure PATH includes /usr/local/go/bin)
    export PATH=$PATH:/usr/local/go/bin
    /usr/local/go/bin/go mod download
    /usr/local/go/bin/go build -o livekit-sip ./cmd/livekit-sip
    
    # Move binary to /opt/livekit
    cp livekit-sip /opt/livekit/
    chmod +x /opt/livekit/livekit-sip
    
    # Create symlinks in /usr/local/bin for easy access
    ln -sf /opt/livekit/livekit-sip /usr/local/bin/livekit-sip 2>/dev/null || true
    
    # Create systemd service
    cat > /etc/systemd/system/livekit-sip.service <<EOF
[Unit]
Description=LiveKit SIP Server
After=network.target redis.service livekit-server.service
Requires=livekit-server.service

[Service]
Type=simple
User=root
WorkingDirectory=/opt/livekit
ExecStart=/opt/livekit/livekit-sip --config /var/www/html/livekit/livekit-sip.yaml
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
    
    systemctl daemon-reload
    echo -e "${GREEN}LiveKit SIP Server installed${NC}"
}

# Function to install LiveKit Egress (native, no Docker)
install_livekit_egress() {
    echo -e "${YELLOW}Installing LiveKit Egress (native, no Docker)...${NC}"

    # Use compatible version
    EGRESS_TAG="v1.11.0"

    cd /opt
    rm -rf egress
    git clone https://github.com/livekit/egress.git
    cd egress
    git checkout "${EGRESS_TAG}"

    # Ensure Go path
    export PATH=/usr/local/go/bin:$PATH

    # Install Mage
    go install github.com/magefile/mage@latest
    export PATH=$PATH:$(go env GOPATH)/bin

    echo "Building LiveKit Egress using Mage..."
    mage build

    if [ ! -f "build/livekit-egress" ]; then
        echo -e "${RED}Egress binary not found after build${NC}"
        exit 1
    fi

    install -m 0755 build/livekit-egress /usr/local/bin/livekit-egress

    # Config
    cat > /etc/livekit/egress.yaml <<EOF
api_key: "${API_KEY}"
api_secret: "${API_SECRET}"
ws_url: "ws://127.0.0.1:7880"
redis:
  address: "127.0.0.1:6379"
file_outputs:
  - type: local
    path: /var/www/html/livekit/recordings
EOF

    mkdir -p /var/www/html/livekit/recordings

    cat > /etc/systemd/system/livekit-egress.service <<EOF
[Unit]
Description=LiveKit Egress
After=network.target redis.service livekit-server.service
Requires=livekit-server.service

[Service]
Type=simple
User=root
ExecStart=/usr/local/bin/livekit-egress --config /etc/livekit/egress.yaml
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

    systemctl daemon-reload
    systemctl enable livekit-egress
    systemctl restart livekit-egress

    echo -e "${GREEN}LiveKit Egress installed successfully${NC}"
}


# Function to generate API keys
generate_api_keys() {
    echo -e "${YELLOW}Generating API keys...${NC}"
    
    if [ -f "/opt/livekit/livekit-server" ]; then
        cd /opt/livekit
        OUTPUT=$(./livekit-server generate-keys 2>&1)
        
        # Extract API key and secret from output
        API_KEY=$(echo "$OUTPUT" | grep "API Key:" | awk '{print $3}')
        API_SECRET=$(echo "$OUTPUT" | grep "API Secret:" | awk '{print $3}')
        
        if [ -n "$API_KEY" ] && [ -n "$API_SECRET" ]; then
            echo ""
            echo -e "${GREEN}API keys generated!${NC}"
            echo "  API Key: $API_KEY"
            echo "  API Secret: $API_SECRET"
            echo ""
            
            # Update systemd service with API keys
            echo -e "${YELLOW}Configuring API keys in systemd service...${NC}"
            sed -i "s|Environment=\"LIVEKIT_KEYS=\"|Environment=\"LIVEKIT_KEYS=$API_KEY: $API_SECRET\"|" /etc/systemd/system/livekit-server.service
            systemctl daemon-reload
            echo -e "${GREEN}API keys configured in systemd service${NC}"
            
            # Update livekit-sip.yaml with API keys
            if [ -f "/var/www/html/livekit/livekit-sip.yaml" ]; then
                echo -e "${YELLOW}Updating livekit-sip.yaml with API keys...${NC}"
                sed -i "s|api_key:.*|api_key: \"$API_KEY\"|" /var/www/html/livekit/livekit-sip.yaml
                sed -i "s|api_secret:.*|api_secret: \"$API_SECRET\"|" /var/www/html/livekit/livekit-sip.yaml
                echo -e "${GREEN}livekit-sip.yaml updated${NC}"
            fi
            
            echo ""
            echo -e "${YELLOW}Important:${NC}"
            echo "  - API keys are configured in systemd service (LIVEKIT_KEYS environment variable)"
            echo "  - Do NOT put API keys in livekit.yaml config file (LiveKit Server v1.9.1 requirement)"
            echo "  - Keys are also set in livekit-sip.yaml for the SIP service"
            echo "  - Update api_server.py with these keys if using the Python API"
        else
            echo -e "${YELLOW}Could not parse API keys from output. Please set them manually:${NC}"
            echo "  1. Edit /etc/systemd/system/livekit-server.service"
            echo "     Set: Environment=\"LIVEKIT_KEYS=YOUR_KEY: YOUR_SECRET\""
            echo "  2. Edit /var/www/html/livekit/livekit-sip.yaml"
            echo "     Set api_key and api_secret"
            echo "  3. Run: sudo systemctl daemon-reload"
        fi
    else
        echo -e "${YELLOW}LiveKit server not found. Please generate keys manually using:${NC}"
        echo "  /opt/livekit/livekit-server generate-keys"
    fi
}

# Main installation
main() {
    echo "Starting installation..."
    echo ""
    
    install_dependencies
    echo ""
    
    install_go
    echo ""
    
    setup_redis
    echo ""
    
    install_livekit_server
    echo ""
    
    install_livekit_sip
    echo ""
    
    generate_api_keys
    echo ""

    install_livekit_egress
    echo ""
    
    echo "=========================================="
    echo -e "${GREEN}Installation completed!${NC}"
    echo "=========================================="
    echo ""
    echo -e "${YELLOW}Important Notes:${NC}"
    echo "- TURN/STUN servers are NOT required for outbound SIP calls"
    echo "- Direct IP connection is used (server-to-server)"
    echo "- No NAT traversal configuration needed"
    echo ""
    echo "Next steps:"
    echo "1. Update configuration files:"
    echo "   - /var/www/html/livekit/livekit.yaml"
    echo "   - /var/www/html/livekit/livekit-sip.yaml"
    echo ""
    echo "2. Update the following in livekit-sip.yaml:"
    echo "   - YOUR_MEDIAN_SERVER_IP: Replace with your median server IP"
    echo "   - YOUR_DID_NUMBER: Replace with your DID number (if needed)"
    echo ""
    echo "3. Update API keys in both YAML files"
    echo ""
    echo "4. Start services:"
    echo "   systemctl start livekit-server"
    echo "   systemctl start livekit-sip"
    echo ""
    echo "5. Enable services to start on boot:"
    echo "   systemctl enable livekit-server"
    echo "   systemctl enable livekit-sip"
    echo ""
    echo "6. Check service status:"
    echo "   systemctl status livekit-server"
    echo "   systemctl status livekit-sip"
    echo "   systemctl status livekit-egress"
    echo ""
}

# Run main function
main

