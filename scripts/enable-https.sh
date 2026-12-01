#!/usr/bin/env bash
set -euo pipefail

SSL_DIR="/etc/nginx/ssl"
CERT="$SSL_DIR/livekit.crt"
KEY="$SSL_DIR/livekit.key"
NGINX_SITE="/etc/nginx/sites-available/default"
BACKUP="/etc/nginx/sites-available/default.pre-https-$(date +%Y%m%d%H%M%S)"
SOURCE="/var/www/html/livekit/deploy/nginx/default-with-https.conf"

if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
  echo "Run with sudo: sudo bash $0"
  exit 1
fi

mkdir -p "$SSL_DIR"

if [[ ! -f "$CERT" || ! -f "$KEY" ]]; then
  echo "Creating self-signed certificate for localhost and convoxbots.deepijatel.in ..."
  openssl req -x509 -nodes -days 825 -newkey rsa:2048 \
    -keyout "$KEY" \
    -out "$CERT" \
    -subj "/CN=convoxbots.deepijatel.in/O=Deepija/C=IN" \
    -addext "subjectAltName=DNS:convoxbots.deepijatel.in,IP:localhost"
  chmod 600 "$KEY"
  chmod 644 "$CERT"
fi

cp "$NGINX_SITE" "$BACKUP"
cp "$SOURCE" "$NGINX_SITE"

nginx -t
systemctl reload nginx

echo
echo "HTTPS enabled."
echo "Open: https://localhost/chatbot/"
echo "Accept the browser certificate warning once (self-signed cert)."
echo
echo "For public domain https://convoxbots.deepijatel.in/, the load balancer at 14.195.251.142"
echo "must still route this host to localhost:443 (or :80 if LB terminates SSL)."
