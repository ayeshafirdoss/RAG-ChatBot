#!/usr/bin/env bash
set -euo pipefail

# Installs LiveKit Egress as a systemd service using Docker.
# This script must be run as root (or via sudo).
#
# What it does:
# - Writes /etc/livekit-egress.yaml using values from /var/www/html/livekit/livekit-sip.yaml
# - Installs /etc/systemd/system/livekit-egress.service from this repo's systemd/livekit-egress.service
# - Enables + starts the service
#
# Notes for high concurrency:
# - Prefer OGG/MP3 (audio-only) in your app config to reduce CPU and IO
# - Scale by running multiple egress workers (clone the unit as livekit-egress@.service if needed)

REPO_ROOT="/var/www/html/livekit"
LK_SIP_YAML="${REPO_ROOT}/livekit-sip.yaml"
UNIT_SRC="${REPO_ROOT}/systemd/livekit-egress.service"
UNIT_DST="/etc/systemd/system/livekit-egress.service"
CFG_DST="/etc/livekit-egress.yaml"

PY_BIN=""
if [[ -x "${REPO_ROOT}/venv/bin/python3" ]]; then
  PY_BIN="${REPO_ROOT}/venv/bin/python3"
elif [[ -x "${REPO_ROOT}/venv-user/bin/python" ]]; then
  PY_BIN="${REPO_ROOT}/venv-user/bin/python"
elif command -v python3 >/dev/null 2>&1; then
  PY_BIN="$(command -v python3)"
fi

if [[ -z "${PY_BIN}" ]]; then
  echo "ERROR: could not find python3 to parse YAML (expected venv/bin/python3 or system python3)" >&2
  exit 1
fi

if [[ "$(id -u)" -ne 0 ]]; then
  echo "ERROR: run as root (e.g. sudo bash $0)" >&2
  exit 1
fi

if [[ ! -f "${LK_SIP_YAML}" ]]; then
  echo "ERROR: missing ${LK_SIP_YAML} (expected LiveKit SIP config)" >&2
  exit 1
fi

if [[ ! -f "${UNIT_SRC}" ]]; then
  echo "ERROR: missing ${UNIT_SRC} (expected repo systemd unit)" >&2
  exit 1
fi

if ! command -v docker >/dev/null 2>&1; then
  echo "ERROR: docker not found. Install docker first, then re-run." >&2
  exit 1
fi

if ! command -v systemctl >/dev/null 2>&1; then
  echo "ERROR: systemctl not found (systemd required)." >&2
  exit 1
fi

echo "Reading api_key/api_secret/ws_url/redis.address from: ${LK_SIP_YAML}"
API_KEY="$("${PY_BIN}" - <<PY
import yaml
cfg = yaml.safe_load(open("${LK_SIP_YAML}", "r"))
print(cfg.get("api_key","") or "")
PY
)"
API_SECRET="$("${PY_BIN}" - <<PY
import yaml
cfg = yaml.safe_load(open("${LK_SIP_YAML}", "r"))
print(cfg.get("api_secret","") or "")
PY
)"
WS_URL="$("${PY_BIN}" - <<PY
import yaml
cfg = yaml.safe_load(open("${LK_SIP_YAML}", "r"))
print(cfg.get("ws_url","") or "")
PY
)"
REDIS_ADDR="$("${PY_BIN}" - <<PY
import yaml
cfg = yaml.safe_load(open("${LK_SIP_YAML}", "r"))
redis = cfg.get("redis") or {}
print(redis.get("address","localhost:6379") or "localhost:6379")
PY
)"

if [[ -z "${API_KEY}" || -z "${API_SECRET}" || -z "${WS_URL}" ]]; then
  echo "ERROR: Could not read api_key/api_secret/ws_url from ${LK_SIP_YAML}" >&2
  echo "api_key='${API_KEY}' ws_url='${WS_URL}'" >&2
  exit 1
fi

echo "Writing ${CFG_DST}"
cat > "${CFG_DST}" <<YAML
api_key: "${API_KEY}"
api_secret: "${API_SECRET}"
ws_url: "${WS_URL}"

redis:
  address: "${REDIS_ADDR}"

logging:
  level: "info"
YAML

# Egress container runs as a non-root user; it must be able to read the config.
# This file contains API credentials; if you need tighter security, we can move it
# out of /etc and manage permissions via a dedicated group + matching container UID.
chmod 644 "${CFG_DST}"

# Ensure recordings directory is writable by the egress container user (uid 1001 in official images).
mkdir -p /var/www/html/livekit/recordings
chown -R 1001:1001 /var/www/html/livekit/recordings || true

echo "Installing systemd unit: ${UNIT_DST}"
cp -f "${UNIT_SRC}" "${UNIT_DST}"
chmod 644 "${UNIT_DST}"

echo "Reloading systemd + enabling/starting livekit-egress.service"
systemctl daemon-reload
systemctl enable livekit-egress.service

echo "Pre-pulling Docker image (avoids systemd startup timeout on slow pulls)"
EGRESS_IMAGE="$(awk -F'EGRESS_IMAGE=' '/^Environment=\"EGRESS_IMAGE=/{print $2}' "${UNIT_DST}" | tr -d '"' | head -n1 || true)"
if [[ -z "${EGRESS_IMAGE}" ]]; then
  # Must align with LiveKit server version on this host (currently v1.9.1).
  EGRESS_IMAGE="livekit/egress:v1.9.1"
fi
echo "Pulling: ${EGRESS_IMAGE}"
docker pull "${EGRESS_IMAGE}"

echo "Restarting livekit-egress.service"
# In case an old container is stuck (name conflict), remove it before restart.
docker rm -f livekit-egress >/dev/null 2>&1 || true
systemctl restart livekit-egress.service

echo
systemctl status livekit-egress.service --no-pager

