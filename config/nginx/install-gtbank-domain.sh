#!/usr/bin/env bash
# Configure nginx for gtbank.deepijatel.in and patch root-owned Python host lists.
# Run: sudo bash /var/www/html/livekit/config/nginx/install-gtbank-domain.sh
set -euo pipefail

DOMAIN="gtbank.deepijatel.in"
REPO="/var/www/html/livekit"
SRC="$REPO/config/nginx/${DOMAIN}.conf"
DEST="/etc/nginx/sites-available/${DOMAIN}.conf"

if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
  echo "Run with sudo: sudo bash $0"
  exit 1
fi

if [[ ! -f "$SRC" ]]; then
  echo "Missing nginx config: $SRC"
  exit 1
fi

cp "$SRC" "$DEST"
ln -sf "$DEST" "/etc/nginx/sites-enabled/${DOMAIN}.conf"

# Keep default site for IP access, but prefer named vhost for the domain.
nginx -t
systemctl reload nginx

# Allow API process to rewrite public bot WS host → internal
for f in \
  "$REPO/services/call_service.py" \
  "$REPO/scripts/ws_url_compat_check.py"
do
  if [[ -f "$f" ]] && grep -q 'h13141.deepijatel.in' "$f"; then
    sed -i 's/frozenset({"h13141.deepijatel.in"})/frozenset({"gtbank.deepijatel.in", "h13141.deepijatel.in"})/' "$f"
    echo "Updated: $f"
  fi
done

# Comment example in webhook_service
if [[ -f "$REPO/services/webhook_service.py" ]]; then
  sed -i 's|https://h13141.deepijatel.in/livekit|https://gtbank.deepijatel.in/livekit|g' \
    "$REPO/services/webhook_service.py" || true
fi

# HTTPS helper text
if [[ -f "$REPO/scripts/enable-https.sh" ]]; then
  sed -i 's/h13141.deepijatel.in/gtbank.deepijatel.in/g' "$REPO/scripts/enable-https.sh" || true
fi

echo
echo "Done."
echo "  HTTP:  http://${DOMAIN}/"
echo "  API:   http://${DOMAIN}/health"
echo "  Files: http://${DOMAIN}/livekit/..."
echo
echo "Enable HTTPS (Let's Encrypt):"
echo "  sudo apt-get install -y certbot python3-certbot-nginx"
echo "  sudo certbot --nginx -d ${DOMAIN}"
echo
echo "Restart API so it reloads servers.yaml:"
echo "  sudo systemctl restart livekit-api || (cd $REPO && source venv/bin/activate && python3 main.py)"
