# LiveKit Server & SIP Setup for Outbound Calls

This setup enables you to make outbound calls from LiveKit SIP to your SIP median server, which then routes calls to customers.

## Architecture

```
LiveKit SIP Server → Median Server (IP Whitelisted) → Customer
```

- **LiveKit SIP Server**: Handles SIP signaling and media
- **Median Server**: Your SIP media server (IP whitelisted, no username/password)
- **Customer**: Final destination phone number

## Bulk Calling Queue (RabbitMQ)

Bulk dialing (campaign `mobile_numbers`) can be implemented using the DB-backed `dial_queue` + Redis `active_campaigns`.

## DB-backed outbound dialer (dial_queue)

This repo also supports a **DB-backed outbound queue** model (no RabbitMQ required for dialing):

- **Service 1: Queue Refiller** (`services/campaign_queue_refiller.py`)
  - Reads active campaign IDs from Redis set `active_campaigns`
  - Moves numbers from `mobile_numbers` → `dial_queue` in batches
  - Flips `mobile_numbers.to_be_dialed = 0` and sets status to `queued` to prevent duplicates

- **Service 2: Dialer Tick** (`services/dialer_tick_service.py`)
  - Runs every 1 second
  - Enforces **global CPS=4** using Redis token bucket (`dialer:cps:global`)
  - Calculates free channels per campaign (`campaigns.channels - in-progress live_calls`)
  - Pops only the allowed count from `dial_queue` and initiates calls via `CallService`

### Required DB schema

- `mobile_numbers.to_be_dialed` (see `database/livekit_operational.sql`)
- `dial_queue` table (see `database/livekit_operational.sql`)

### systemd services

See:
- `systemd/livekit-queue-refiller.service`
- `systemd/livekit-dialer-tick.service`

- Per-campaign queue name: `campaign.<slug>-<campaign_id>.numbers` (derived from `campaign_name`)
- NULL campaign queue: `campaign.null.numbers`

Environment:
- (RabbitMQ is not used in the DB-backed dialer design.)

## Prerequisites

- Linux server (Ubuntu/Debian/CentOS/RHEL)
- Root or sudo access
- Internet connection
- **DID number** mapped to your median server (required)
- **Server IP whitelisted** on your median server (required)
- Your median server IP address
- **Go 1.21+** (automatically installed by the script)

## Installation

### Step 1: Run Installation Script

```bash
cd /var/www/html/livekit
chmod +x install.sh
sudo ./install.sh
```

The script will:
- Install dependencies (Redis, build tools, audio codec libraries)
- Check if Redis is installed and verify it's running on port 6379 (auto-fixes if on different port)
- Install Go 1.24.1 (required for LiveKit SIP - supports toolchain directive)
- Install LiveKit server **version 1.9.1** (fixed version)
- Install LiveKit SIP server (built from latest source)
- Check for port conflicts (5060, 7880, 7881) and warn if ports are in use
- Create symlinks in `/usr/local/bin` for easy command access
- Set up systemd services with API keys file configuration
- Generate API keys and create `/var/www/html/livekit/api-keys.txt`

**Note**: The script automatically installs a compatible Go version (1.24.1) as LiveKit SIP requires Go 1.24+ with support for the `toolchain` directive.

**Build Dependencies**: The script also installs required audio codec libraries:
- `libopus-dev` / `opus-devel` - Opus audio codec
- `libopusfile-dev` / `libopusfile-devel` - Opus file format support
- `libsoxr-dev` / `libsoxr-devel` - Sample rate conversion library
- `pkg-config` / `pkgconfig` - For locating library dependencies

### Step 2: Configure LiveKit Server

**IMPORTANT: API Key Configuration for LiveKit Server v1.9.1**

LiveKit Server v1.9.1 **does NOT accept API keys in the config file**. The installation script automatically creates an API keys file and configures the systemd service to use it.

**Automatic Configuration (Recommended)**:
The installation script automatically:
1. Generates API keys using `/opt/livekit/livekit-server generate-keys`
2. Creates `/var/www/html/livekit/api-keys.txt` with format: `key: secret`
3. Configures systemd service to use `--key-file /var/www/html/livekit/api-keys.txt`
4. Updates `livekit-sip.yaml` with the generated keys

**Manual Configuration** (if needed):

1. **Generate API Keys**:
   ```bash
   /opt/livekit/livekit-server generate-keys
   ```
   This will output:
   ```
   API Key:  YOUR_API_KEY
   API Secret:  YOUR_API_SECRET
   ```

2. **Create API Keys File** (Recommended method):
   ```bash
   echo "YOUR_API_KEY: YOUR_API_SECRET" > /var/www/html/livekit/api-keys.txt
   chmod 600 /var/www/html/livekit/api-keys.txt
   ```
   The systemd service is already configured to use this file via `--key-file` option.

3. **Alternative: Use Environment Variable**:
   Edit `/etc/systemd/system/livekit-server.service` and:
   - Remove `--key-file /var/www/html/livekit/api-keys.txt` from ExecStart
   - Add: `Environment="LIVEKIT_KEYS=YOUR_API_KEY: YOUR_API_SECRET"`
   Format: `"key: secret"` (with space after colon)

4. **Reload and Restart**:
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl restart livekit-server
   ```

**Note**: 
- Do NOT put `api_key` or `api_secret` in `livekit.yaml` - the server will fail to start with config parsing errors.
- The API keys file method (`--key-file`) is more reliable than environment variables.
- API keys are automatically generated and configured by the installation script.

### Step 3: Configure LiveKit SIP Server

Edit `/var/www/html/livekit/livekit-sip.yaml`:

1. **Update API Keys**: Must match the keys in the API keys file
   ```yaml
   api_key: "YOUR_API_KEY_HERE"
   api_secret: "YOUR_API_SECRET_HERE"
   ```

2. **Configure Median Server Connection**:
   ```yaml
   outbound_trunk:
     name: "median-server-trunk"
     address: "YOUR_MEDIAN_SERVER_IP"  # Replace with your median server IP
     port: 5060
     transport: "udp"
   ```

3. **Configure DID Number** (required):
   ```yaml
   outbound_trunk:
     from_number: "YOUR_DID_NUMBER"  # Your DID number (required)
   ```

4. **Configure External IP** (if server has public IP):
   ```yaml
   sip:
     use_external_ip: true
     external_ip: "YOUR_PUBLIC_IP"
   ```

### Step 4: Start Services

```bash
# Start LiveKit server
sudo systemctl start livekit-server

# Start LiveKit SIP server
sudo systemctl start livekit-sip

# Enable services to start on boot
sudo systemctl enable livekit-server
sudo systemctl enable livekit-sip
```

### Step 5: Verify Services

```bash
# Check LiveKit server status
sudo systemctl status livekit-server

# Check LiveKit SIP server status
sudo systemctl status livekit-sip

# Check logs
sudo journalctl -u livekit-server -f
sudo journalctl -u livekit-sip -f
```

## Python API Server Setup

### Step 6: Install Python Dependencies

1. **Create Virtual Environment** (recommended):
   ```bash
   cd /var/www/html/livekit
   python3 -m venv venv
   source venv/bin/activate
   ```

2. **Install Required Packages**:
   ```bash
   pip install -r requirements.txt
   ```

   This installs:
   - `fastapi` - Web framework for API server
   - `uvicorn` - ASGI server
   - `pydantic` - Data validation
   - `aiohttp` - Async HTTP client
   - `livekit`, `livekit-api`, `livekit-protocol` - LiveKit Python SDK
   - `numpy` - Audio processing
   - `PyJWT` - JWT token generation
   - `requests` - HTTP client

## Call Recording (Production) - LiveKit Egress (Recommended)

This repo records calls using **LiveKit Egress** (audio-only), which is safer for **50–100+ concurrent calls** than writing WAVs inside the Python adapter.

### Important notes

- **No extra Python modules** are required for egress recording. Egress is a **separate service/binary**.
- Egress does **not** inject any sound into calls. It subscribes to room tracks and records.
- Recordings are created per call (per room) and do not mix across rooms.

### Output path

Recordings are written as:

`/var/www/html/livekit/recordings/YYYY-MM-DD/<call_uuid>.<ext>`

Where `<ext>` is:
- `ogg` (default, TrackEgress pass-through: Opus-in-Ogg)
- `webm` (set `RECORDING_OUTPUT_FORMAT=webm` to remux/encode to WebM after call ends)

### 1) Enable egress recording in config

Edit `/var/www/html/livekit/config/config.yaml`:

```yaml
egress_recording:
  enabled: true
  file_type: "MP4" # MP4/OGG/MP3
  output_dir: "/var/www/html/livekit/recordings"
```

### 2) Install & run LiveKit Egress (Native, no Docker)

This matches the approach used in `install.sh` (native binaries / Go builds).

#### Version compatibility (IMPORTANT)

Your `install.sh` pins **LiveKit Server v1.9.1**.

To avoid protocol mismatches, build egress from the **matching tag**:

- LiveKit Server: `v1.9.1`
- LiveKit Egress: `v1.9.1`

You can confirm the server version with:

```bash
/opt/livekit/livekit-server --version || true
```

#### Install build dependencies (Debian/Ubuntu)

```bash
apt-get update
apt-get install -y git make gcc g++ pkg-config
```

#### Install media dependencies (audio-only recording)

Egress uses GStreamer for media encoding.

```bash
apt-get install -y \\
  gstreamer1.0-tools \\
  gstreamer1.0-plugins-base \\
  gstreamer1.0-plugins-good \\
  gstreamer1.0-plugins-bad \\
  gstreamer1.0-plugins-ugly \\
  gstreamer1.0-libav
```

#### Build and install `livekit-egress`

```bash
cd /opt
rm -rf egress
git clone https://github.com/livekit/egress.git
cd egress
git checkout v1.9.1

# Build
make build

# Install
install -m 0755 ./bin/livekit-egress /usr/local/bin/livekit-egress
/usr/local/bin/livekit-egress --version || true
```

#### Create egress config

Copy the example file:

```bash
cp /var/www/html/livekit/docs/livekit-egress.example.yaml /etc/livekit-egress.yaml
chmod 600 /etc/livekit-egress.yaml
```

Update `api_key`, `api_secret`, and `ws_url` in `/etc/livekit-egress.yaml` to match your LiveKit server.

#### Install the systemd unit

```bash
cp /var/www/html/livekit/systemd/livekit-egress.service /etc/systemd/system/livekit-egress.service
systemctl daemon-reload
systemctl enable --now livekit-egress
systemctl status livekit-egress --no-pager
```

#### Verify

```bash
journalctl -u livekit-egress -f
ls -la /var/www/html/livekit/recordings || true
```

---

### (Optional) Docker-based egress

If you later decide to run egress via Docker, use the official LiveKit docs.


3. **Update API Keys** in `api_server.py`:
   ```python
   LIVEKIT_API_KEY = os.getenv("LIVEKIT_API_KEY", "YOUR_API_KEY_HERE")
   LIVEKIT_API_SECRET = os.getenv("LIVEKIT_API_SECRET", "YOUR_API_SECRET_HERE")
   ```

   Or set via environment variables:
   ```bash
   export LIVEKIT_API_KEY="YOUR_API_KEY"
   export LIVEKIT_API_SECRET="YOUR_API_SECRET"
   ```

### Step 7: Run Python API Server

1. **Start the API Server**:
   ```bash
   cd /var/www/html/livekit
   source venv/bin/activate  # If using virtual environment
   python3 main.py
   ```

   The server will start on `http://0.0.0.0:8001` by default.

2. **Verify Server is Running**:
   ```bash
   curl http://localhost:8001/health
   ```

3. **Access API Documentation**:
   - Swagger UI: `http://localhost:8001/docs`
   - ReDoc: `http://localhost:8001/redoc`

4. **Run as Systemd Service** (optional, for production):
   See the `livekit-api.service` section in "Service Files" below for the service file configuration.
   
   After creating the service file:
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable livekit-api
   sudo systemctl start livekit-api
   sudo systemctl status livekit-api
   ```

## Configuration Files

### livekit.yaml

Main LiveKit server configuration file located at `/var/www/html/livekit/livekit.yaml`:

```yaml
# LiveKit Server Configuration
port: 7880
bind_addresses:
  - "0.0.0.0"

# WebSocket configuration
rtc:
  tcp_port: 7881
  port_range_start: 50000
  port_range_end: 60000
  use_external_ip: false

# Redis configuration (required for LiveKit SIP)
redis:
  address: "localhost:6379"

# Logging configuration
log_level: info

# Development settings
development: false
```

**Important**: Do NOT put `api_key` or `api_secret` in this file. API keys are configured via the API keys file or environment variable in the systemd service.

### livekit-sip.yaml

LiveKit SIP server configuration file located at `/var/www/html/livekit/livekit-sip.yaml`:

```yaml
# LiveKit server connection
api_key: "YOUR_API_KEY_HERE"
api_secret: "YOUR_API_SECRET_HERE"
ws_url: "ws://localhost:7880"

# Redis configuration (must match LiveKit server config)
redis:
  address: "localhost:6379"

# SIP server configuration
sip:
  port: 5060
  transport: "udp"
  bind_address: "0.0.0.0"
  rtp_port_start: 10000
  rtp_port_end: 20000
  use_external_ip: false

# Outbound trunk configuration for median server
outbound_trunk:
  name: "median-server-trunk"
  address: "YOUR_MEDIAN_SERVER_IP"  # Replace with your median server IP
  port: 5060
  transport: "udp"
  from_number: "YOUR_DID_NUMBER"  # Your DID number (required)
  allowed_numbers:
    - "*"

# Logging configuration
logging:
  level: "info"
```

## Service Files

### livekit-server.service

Systemd service file located at `/etc/systemd/system/livekit-server.service`:

```ini
[Unit]
Description=LiveKit Server
After=network.target redis.service

[Service]
Type=simple
User=root
WorkingDirectory=/opt/livekit
ExecStart=/opt/livekit/livekit-server --config /var/www/html/livekit/livekit.yaml --key-file /var/www/html/livekit/api-keys.txt
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

**Note**: The `--key-file` option points to `/var/www/html/livekit/api-keys.txt` which contains the API keys in format: `key: secret`

### livekit-sip.service

Systemd service file located at `/etc/systemd/system/livekit-sip.service`:

```ini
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
```

### livekit-api.service

Systemd service file for Python API Server located at `/etc/systemd/system/livekit-api.service`:

```ini
[Unit]
Description=LiveKit Python API Server
After=network.target livekit-server.service livekit-sip.service
Requires=livekit-server.service

[Service]
Type=simple
User=root
WorkingDirectory=/var/www/html/livekit
Environment="LIVEKIT_API_KEY=YOUR_API_KEY"
Environment="LIVEKIT_API_SECRET=YOUR_API_SECRET"
ExecStart=/var/www/html/livekit/venv/bin/python3 /var/www/html/livekit/main.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

**Note**: Replace `YOUR_API_KEY` and `YOUR_API_SECRET` with your actual API keys from `/var/www/html/livekit/api-keys.txt`

## Ports

### Required Ports

The following ports are used by LiveKit Server, SIP, and Python API:

- **SIP Signaling**: 5060 (UDP/TCP) - Used by LiveKit SIP server
- **RTP Media**: 10000-20000 (UDP) - Used for audio media
- **LiveKit Server HTTP**: 7880 (TCP) - Used for HTTP API and WebSocket
- **LiveKit Server RTC**: 7881 (TCP) - Used for RTC connections
- **LiveKit Server RTC Media**: 50000-60000 (UDP) - Used for WebRTC media
- **Python API Server**: 8001 (TCP) - Used for REST API endpoints

### Port Configuration

**In livekit.yaml**:
```yaml
port: 7880  # HTTP/WebSocket port
rtc:
  tcp_port: 7881  # RTC TCP port
  port_range_start: 50000  # RTC UDP port range start
  port_range_end: 60000  # RTC UDP port range end
```

**In livekit-sip.yaml**:
```yaml
sip:
  port: 5060  # SIP signaling port
  rtp_port_start: 10000  # RTP media port range start
  rtp_port_end: 20000  # RTP media port range end
```

### Port Conflicts

If you encounter port conflicts, check what's using the port:

```bash
# Check port 5060 (SIP)
sudo lsof -i :5060
sudo ss -tlnp | grep :5060

# Check port 7880 (LiveKit HTTP)
sudo lsof -i :7880
sudo ss -tlnp | grep :7880

# Check port 7881 (LiveKit RTC)
sudo lsof -i :7881
sudo ss -tlnp | grep :7881

# Check port 8001 (Python API Server)
sudo lsof -i :8001
sudo ss -tlnp | grep :8001
```

To change ports, edit the respective YAML configuration files and restart the services.

## Service Management

```bash
# Start services
sudo systemctl start livekit-server
sudo systemctl start livekit-sip
sudo systemctl start livekit-api  # If using Python API server

# Stop services
sudo systemctl stop livekit-server
sudo systemctl stop livekit-sip
sudo systemctl stop livekit-api  # If using Python API server

# Restart services
sudo systemctl restart livekit-server
sudo systemctl restart livekit-sip
sudo systemctl restart livekit-api  # If using Python API server

# Check status
sudo systemctl status livekit-server
sudo systemctl status livekit-sip
sudo systemctl status livekit-api  # If using Python API server

# View logs
sudo journalctl -u livekit-server -f
sudo journalctl -u livekit-sip -f
sudo journalctl -u livekit-api -f  # If using Python API server

# Enable services to start on boot
sudo systemctl enable livekit-server
sudo systemctl enable livekit-sip
sudo systemctl enable livekit-api  # If using Python API server

# Disable services from starting on boot
sudo systemctl disable livekit-server
sudo systemctl disable livekit-sip
sudo systemctl disable livekit-api  # If using Python API server
```

## Network Configuration

### IP Whitelisting

Since your server is whitelisted with the median server:
- No username/password required
- Authentication is IP-based
- Ensure your server's IP is whitelisted on the median server


## Troubleshooting

### Service Won't Start

1. Check logs:
   ```bash
   sudo journalctl -u livekit-server -n 50
   sudo journalctl -u livekit-sip -n 50
   ```

2. Verify configuration files:
   ```bash
   /opt/livekit/livekit-server --config /var/www/html/livekit/livekit.yaml --test
   ```

3. Check Redis is running:
   ```bash
   redis-cli ping
   redis-cli CONFIG GET port  # Should return 6379
   ```

### Port Already in Use

If you see errors like:
```
listen tcp :7881: bind: address already in use
cannot listen on the UDP signaling port 5060: bind: address already in use
```

**Fix**: Check what's using the port and stop it:
```bash
# Find what's using the port
sudo lsof -i :PORT_NUMBER
# or
sudo ss -tlnp | grep :PORT_NUMBER

# Stop conflicting services
sudo systemctl stop livekit-server
sudo systemctl stop livekit-sip
# Kill any remaining processes if needed
sudo pkill -f livekit-server
sudo pkill -f livekit-sip
# Then restart
sudo systemctl start livekit-server
sudo systemctl start livekit-sip
```

### API Authentication Errors (401 Unauthorized)

**Error**: `401 Client Error: Unauthorized` or `invalid API key`

**Solution**:

1. **Verify API keys file exists**:
   ```bash
   cat /var/www/html/livekit/api-keys.txt
   ```
   Should show: `YOUR_KEY: YOUR_SECRET`

2. **Verify keys match across all files**:
   - `/var/www/html/livekit/api-keys.txt` (or systemd service LIVEKIT_KEYS)
   - `/var/www/html/livekit/livekit-sip.yaml` (api_key, api_secret)

3. **Regenerate keys if needed**:
   ```bash
   /opt/livekit/livekit-server generate-keys
   # Update api-keys.txt and livekit-sip.yaml with new keys
   sudo systemctl daemon-reload
   sudo systemctl restart livekit-server
   ```

## Installation Notes

- **Last Updated**: December 2024
- **LiveKit Server Version**: 1.9.1 (fixed version, hardcoded in install script)
- **LiveKit SIP Version**: Latest from source (built from GitHub repository)
- **Go Version**: 1.24.1 (automatically installed, required for LiveKit SIP)
- **Installation Method**: Native installation (no Docker)
- **Authentication**: IP-based (whitelisted server)
- **Network**: Direct server-to-server SIP connection
- **Binary Locations**: 
  - `/opt/livekit/livekit-server` (symlinked to `/usr/local/bin/livekit-server`)
  - `/opt/livekit/livekit-sip` (symlinked to `/usr/local/bin/livekit-sip`)
