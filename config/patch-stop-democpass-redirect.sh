#!/usr/bin/env bash
# Stop forced redirect to democpass so the LiveKit dashboard can load.
# - EXTERNAL_AUTH_ENABLED=N → in-app /login
# - Fixes App.jsx hard redirect that ignored the auth flag
# - Rebuilds frontend + restarts API
#
# Run: sudo bash /var/www/html/livekit/config/patch-stop-democpass-redirect.sh
set -euo pipefail

REPO="/var/www/html/livekit"
APP="$REPO/frontend/src/App.jsx"
YAML="$REPO/config/servers.yaml"

if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
  echo "Run with sudo: sudo bash $0"
  exit 1
fi

# Ensure local auth in servers.yaml
if grep -q 'external_auth_enabled:' "$YAML"; then
  sed -i 's/external_auth_enabled:.*/external_auth_enabled: "N"   # Y | N  (Y = democpass\/convoxauth login)/' "$YAML"
  echo "Updated: $YAML → external_auth_enabled: N"
fi

# Fix App.jsx: only redirect to democpass when external auth flag is Y
python3 << 'PY'
from pathlib import Path
path = Path("/var/www/html/livekit/frontend/src/App.jsx")
text = path.read_text()
old = """  // No session → send user to democpass org login (VITE_AUTH_UI_BASE_URL)
  if (!isAuthenticated) {
    const authUi = (import.meta.env.VITE_AUTH_UI_BASE_URL || '').replace(/\\/$/, '');
    if (authUi) {
      window.location.replace(`${authUi}/org/login`);
      return null;
    }
  }"""
new = """  // No session: external (Y) → democpass; local (N) → React /login route
  if (!isAuthenticated && getCachedExternalAuthFlag() === 'Y') {
    window.location.replace(getLoginRedirectUrl());
    return null;
  }"""
if old not in text:
    # already patched or different formatting
    if "getCachedExternalAuthFlag() === 'Y'" in text and "getLoginRedirectUrl()" in text:
        print("App.jsx already patched")
    else:
        raise SystemExit("App.jsx pattern not found — edit manually")
else:
    path.write_text(text.replace(old, new, 1))
    print("Patched App.jsx")

# Ensure imports include helpers used above
text = path.read_text()
if "getCachedExternalAuthFlag" not in text.split("from './utils/authMode'")[0][-400:]:
    # check import block
    pass
if "getCachedExternalAuthFlag" not in text or "getLoginRedirectUrl" not in text:
    raise SystemExit("App.jsx missing authMode imports")
# Expand import if getCachedExternalAuthFlag not imported
import re
m = re.search(r"import \{([^}]+)\} from '\./utils/authMode';", text)
if m and "getCachedExternalAuthFlag" not in m.group(1):
    names = m.group(1).strip()
    if "getCachedExternalAuthFlag" not in names:
        names2 = names.rstrip() + ",\n  getCachedExternalAuthFlag,\n  getLoginRedirectUrl"
        # avoid dup getLoginRedirectUrl
        if "getLoginRedirectUrl" in names:
            names2 = names.rstrip() + ",\n  getCachedExternalAuthFlag"
        text = text[: m.start(1)] + "\n  " + names2.strip() + "\n" + text[m.end(1) :]
        # cleanup duplicate getLoginRedirectUrl lines if any — leave as-is if already present
        path.write_text(text)
        print("Updated authMode imports in App.jsx")
PY

# Deduplicate imports cleanly
python3 << 'PY'
from pathlib import Path
import re
path = Path("/var/www/html/livekit/frontend/src/App.jsx")
text = path.read_text()
m = re.search(r"import \{([^}]+)\} from '\./utils/authMode';", text, re.S)
if not m:
    raise SystemExit("authMode import block missing")
parts = [p.strip() for p in m.group(1).replace("\n", " ").split(",") if p.strip()]
needed = ["cookieOptions", "getCachedExternalAuthFlag", "getLoginRedirectUrl", "loadExternalAuthFlag"]
# keep existing order, append missing
for n in needed:
    if n not in parts:
        parts.append(n)
# unique preserve order
seen = set()
uniq = []
for p in parts:
    if p not in seen:
        seen.add(p)
        uniq.append(p)
block = "import {\n  " + ",\n  ".join(uniq) + ",\n} from './utils/authMode';"
text = text[: m.start()] + block + text[m.end() :]
path.write_text(text)
print("Normalized authMode import:", ", ".join(uniq))
PY

# Rebuild frontend (preferred)
cd "$REPO/frontend"
BUILD_OK=0
if [[ -f package.json ]]; then
  echo "Building frontend..."
  if npm run build; then
    BUILD_OK=1
    chown -R sruthi:sruthi dist || true
    echo "Frontend rebuilt"
  else
    echo "WARN: npm build failed — falling back to dist JS patch"
  fi
fi

# Fallback: remove hard democpass redirect from built bundle
if [[ "$BUILD_OK" -ne 1 ]]; then
  python3 << 'PY'
from pathlib import Path
assets = Path("/var/www/html/livekit/frontend/dist/assets")
for p in assets.glob("index-*.js"):
    text = p.read_text(errors="replace")
    old = 'if(!c){const f="https://democpass.deepijatel.in".replace(/\\/$/,"");if(f)return window.location.replace(`${f}/org/login`),null}'
    # Keep local /login when no access token (external flag handled earlier in bundle)
    new = 'if(!c){/* local login — no forced democpass redirect */}'
    if old in text:
        p.write_text(text.replace(old, new, 1))
        print(f"Patched bundle: {p.name}")
    elif "no forced democpass redirect" in text:
        print(f"Already patched: {p.name}")
    else:
        print(f"WARN: pattern not found in {p.name}")
PY
fi

# Restart API so EXTERNAL_AUTH_ENABLED=N is picked up from servers.yaml
systemctl restart livekit-api || true
sleep 2
curl -s http://127.0.0.1:8002/api/v1/auth/config || true
echo

echo
echo "Done."
echo "Open: http://convoxbots.deepijatel.in/login"
echo "Create a local user (once API is N), e.g.:"
echo "  curl -s http://127.0.0.1:8002/api/v1/auth/org/users -H 'Content-Type: application/json' -d '{\"org_email\":\"admin@local\",\"password\":\"Admin@123\",\"user_id\":\"1\",\"user_name\":\"Admin\"}'"
echo
echo "To keep democpass SSO instead: set external_auth_enabled Y and set the"
echo "CPASS product module_url to http://convoxbots.deepijatel.in/ then open the"
echo "product from democpass (passes ?ref= token)."
