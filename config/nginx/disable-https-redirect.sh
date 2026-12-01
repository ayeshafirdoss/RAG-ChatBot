#!/usr/bin/env bash
# Undo HTTP→HTTPS redirect so the site works on port 80 again
# (public 443 is still closed on the router).
# Run: sudo bash /var/www/html/livekit/config/nginx/disable-https-redirect.sh
set -euo pipefail

VOICEBOT="/etc/nginx/sites-available/voicebot.conf"

if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
  echo "Run with sudo: sudo bash $0"
  exit 1
fi

python3 << 'PY'
from pathlib import Path
path = Path("/etc/nginx/sites-available/voicebot.conf")
text = path.read_text()
http_block = """server {
    listen 80;
    listen [::]:80;
    server_name 192.168.75.145 convoxbots.deepijatel.in;
    client_max_body_size 200m;
    root /var/www/html/livekit/frontend/dist;
    index index.html;

    location / {
        try_files $uri /index.html;
    }

    location /recordings/ {
        alias /var/www/html/livekit/recordings/;
        autoindex on;
        autoindex_exact_size off;
        autoindex_localtime on;
    }

    location /livekit/recordings/ {
        alias /var/www/html/livekit/recordings/;
        autoindex off;
        error_page 404 = @incoming_recordings_fallback;
        types {
            audio/wav wav;
            audio/mpeg mp3;
            audio/ogg ogg;
            audio/webm webm;
        }
        default_type application/octet-stream;
        add_header Content-Disposition "inline";
    }
    location @incoming_recordings_fallback {
        rewrite ^/livekit/recordings/(.*)$ /livekit/Incoming/recordings/$1 last;
    }
    location /Incoming/recordings/ {
        alias /var/www/html/livekit/Incoming/recordings/;
        autoindex off;
        types {
            audio/wav wav;
            audio/mpeg mp3;
            audio/ogg ogg;
            audio/webm webm;
        }
        default_type audio/wav;
        add_header Content-Disposition "inline";
        add_header Accept-Ranges bytes;
    }

    location /livekit/Incoming/recordings/ {
        alias /var/www/html/livekit/Incoming/recordings/;
        autoindex off;
        types {
            audio/wav wav;
            audio/mpeg mp3;
            audio/ogg ogg;
            audio/webm webm;
        }
        default_type audio/wav;
        add_header Content-Disposition "inline";
        add_header Accept-Ranges bytes;
    }

    location /api/ {
        proxy_pass http://127.0.0.1:8002;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location ^~ /voicebot/ {
        alias /var/www/html/voicebot_frontend/dist/;
        index index.html;
        try_files $uri $uri/ /index.html;
    }

    location /api/voicebot/ {
        proxy_pass http://127.0.0.1:9009;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Authorization $http_authorization;
    }

    location ^~ /chatbot/ {
        alias /var/www/html/voicebot_frontend/dist/;
        index index.html;
        try_files $uri $uri/ /voicebot/index.html;
    }
}
"""
idx = text.rfind("server {\n    listen 80;")
if idx < 0:
    raise SystemExit("HTTP server block not found")
path.write_text(text[:idx] + http_block)
print("Restored HTTP site (no redirect to HTTPS)")
PY

nginx -t
systemctl reload nginx

echo
echo "Use:  http://convoxbots.deepijatel.in/"
echo
echo "HTTPS will work ONLY after the router forwards:"
echo "  TCP 443 → 192.168.75.145:443"
echo "Then re-run: sudo bash /var/www/html/livekit/config/nginx/enable-https-convoxbots.sh"
curl -sI --connect-timeout 3 http://127.0.0.1/ -H 'Host: convoxbots.deepijatel.in' | head -8
