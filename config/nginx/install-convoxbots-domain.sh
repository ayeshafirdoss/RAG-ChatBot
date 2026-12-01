#!/usr/bin/env bash
# Switch public domain to convoxbots.deepijatel.in (nginx + Python host lists).
# Run: sudo bash /var/www/html/livekit/config/nginx/install-convoxbots-domain.sh
set -euo pipefail

OLD_DOMAIN="gtbank.deepijatel.in"
NEW_DOMAIN="convoxbots.deepijatel.in"
REPO="/var/www/html/livekit"

if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
  echo "Run with sudo: sudo bash $0"
  exit 1
fi

# Update active voicebot vhost server_name (primary site on this host)
if [[ -f /etc/nginx/sites-available/voicebot.conf ]]; then
  sed -i "s/${OLD_DOMAIN}/${NEW_DOMAIN}/g" /etc/nginx/sites-available/voicebot.conf
  echo "Updated: /etc/nginx/sites-available/voicebot.conf"
fi

# Optional dedicated vhost
SRC="$REPO/config/nginx/${NEW_DOMAIN}.conf"
if [[ -f "$SRC" ]]; then
  cp "$SRC" "/etc/nginx/sites-available/${NEW_DOMAIN}.conf"
  ln -sf "/etc/nginx/sites-available/${NEW_DOMAIN}.conf" \
    "/etc/nginx/sites-enabled/${NEW_DOMAIN}.conf"
fi

# Remove empty/old gtbank site if present
rm -f /etc/nginx/sites-enabled/${OLD_DOMAIN}.conf

nginx -t
systemctl reload nginx

# Internal bot WS rewrite hosts
for f in \
  "$REPO/services/call_service.py" \
  "$REPO/scripts/ws_url_compat_check.py"
do
  if [[ -f "$f" ]]; then
    sed -i "s/${OLD_DOMAIN}/${NEW_DOMAIN}/g" "$f"
    # ensure new domain is listed even if gtbank was never patched
    if ! grep -q "${NEW_DOMAIN}" "$f"; then
      sed -i "s/frozenset({\"/frozenset({\"${NEW_DOMAIN}\", \"/" "$f" || true
    fi
    echo "Updated: $f"
  fi
done

if [[ -f "$REPO/services/webhook_service.py" ]]; then
  sed -i "s|https://${OLD_DOMAIN}/livekit|https://${NEW_DOMAIN}/livekit|g" \
    "$REPO/services/webhook_service.py" || true
fi

if [[ -f "$REPO/scripts/enable-https.sh" ]]; then
  sed -i "s/${OLD_DOMAIN}/${NEW_DOMAIN}/g" "$REPO/scripts/enable-https.sh" || true
fi

echo
echo "App config (servers.yaml) should already use ${NEW_DOMAIN}."
echo "Restart API: sudo systemctl restart livekit-api || true"
echo
echo "DNS: create A record ${NEW_DOMAIN} -> this server public IP"
echo "HTTPS: sudo certbot --nginx -d ${NEW_DOMAIN} --agree-tos --register-unsafely-without-email --non-interactive"
echo "UI:    http://${NEW_DOMAIN}/  or  http://192.168.75.145/"
