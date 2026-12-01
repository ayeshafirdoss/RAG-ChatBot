#!/usr/bin/env bash
# Enable HTTPS for convoxbots.deepijatel.in on this host.
# SSL cert already at /etc/nginx/ssl (*.deepijatel.in).
# Public https:// ONLY works after the router forwards TCP 443 → 192.168.75.145:443
#
# Run: sudo bash /var/www/html/livekit/config/nginx/enable-https-convoxbots.sh
set -euo pipefail

DOMAIN="convoxbots.deepijatel.in"
VOICEBOT="/etc/nginx/sites-available/voicebot.conf"
SSL_CERT="/etc/nginx/ssl/fullchain.pem"
SSL_KEY="/etc/nginx/ssl/deepijatel.key"

if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
  echo "Run with sudo: sudo bash $0"
  exit 1
fi

if [[ ! -f "$SSL_CERT" || ! -f "$SSL_KEY" ]]; then
  echo "Missing SSL files:"
  echo "  $SSL_CERT"
  echo "  $SSL_KEY"
  exit 1
fi

# Ensure voicebot HTTPS vhost names the domain
if ! grep -q "server_name.*${DOMAIN}" "$VOICEBOT"; then
  sed -i "s/server_name .*/server_name 192.168.75.145 ${DOMAIN};/" "$VOICEBOT"
fi

# Replace the HTTP (port 80) server block body with a redirect to HTTPS,
# keeping a tiny ACME-friendly stub if needed later.
python3 << 'PY'
from pathlib import Path
path = Path("/etc/nginx/sites-available/voicebot.conf")
text = path.read_text()
domain = "convoxbots.deepijatel.in"
redirect_block = f"""server {{
    listen 80;
    listen [::]:80;
    server_name 192.168.75.145 {domain};

    # Force HTTPS
    location /.well-known/acme-challenge/ {{
        root /var/www/html;
    }}

    location / {{
        return 301 https://$host$request_uri;
    }}
}}
"""
# Find last "server {" that has listen 80 — replace from that server to EOF
# (voicebot.conf ends with the HTTP server block)
marker = "server {\n    listen 80;"
idx = text.rfind(marker)
if idx < 0:
    marker2 = "server {\n    listen 80;\n    listen [::]:80;"
    idx = text.rfind("listen 80;")
    # walk back to server {
    if idx > 0:
        idx = text.rfind("server {", 0, idx)
if idx < 0:
    raise SystemExit("Could not find HTTP server block in voicebot.conf")
# If already redirecting, skip
tail = text[idx:]
if "return 301 https://" in tail and "listen 80" in tail:
    print("HTTP→HTTPS redirect already present in voicebot.conf")
else:
    path.write_text(text[:idx] + redirect_block)
    print("Updated voicebot.conf: HTTP → HTTPS redirect")
PY

# Drop the HTTP-only dedicated vhost so it does not steal :80 without SSL
if [[ -L /etc/nginx/sites-enabled/${DOMAIN}.conf ]] || [[ -f /etc/nginx/sites-enabled/${DOMAIN}.conf ]]; then
  rm -f "/etc/nginx/sites-enabled/${DOMAIN}.conf"
  echo "Disabled sites-enabled/${DOMAIN}.conf (HTTP-only; voicebot.conf handles SSL)"
fi

nginx -t
systemctl reload nginx

echo
echo "=== On this server ==="
echo "LAN HTTPS OK:  https://192.168.75.145/"
echo "Cert:          *.deepijatel.in → covers ${DOMAIN}"
echo
echo "=== REQUIRED on the router (public IP 182.18.131.37) ==="
echo "Forward TCP 443 → 192.168.75.145:443   (same as you did for port 80)"
echo "Allow inbound TCP 443 on the public firewall."
echo
echo "Until 443 is forwarded, https://${DOMAIN}/ will keep timing out."
echo "After forward: open https://${DOMAIN}/"
echo
# Local verify
curl -skI --connect-timeout 3 "https://127.0.0.1/" -H "Host: ${DOMAIN}" | head -5 || true
