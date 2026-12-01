#!/usr/bin/env bash
# Apply this-host env from a pre-pull backup, and/or build frontend/dist for nginx.
#
#   sudo bash bootstrap_host.sh          # apply env (prompts)
#   sudo bash bootstrap_host.sh build    # frontend dist only
#   sudo bash bootstrap_host.sh all      # env then dist
#
# Non-interactive:
#   sudo MYSQL_HOST=localhost HOST_IP=172.17.13.141 \
#     bash bootstrap_host.sh all
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -d "${SCRIPT_DIR}/config" ] && [ -f "${SCRIPT_DIR}/main.py" ]; then
  ROOT="${SCRIPT_DIR}"
else
  ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
fi
MODE="${1:-env}"

if [ "$(id -u)" -ne 0 ]; then
  echo "Run as root: sudo bash ${ROOT}/bootstrap_host.sh ${MODE}"
  exit 1
fi

prompt() {
  local var="$1" msg="$2" def="$3"
  local cur="${!var:-}"
  if [ -n "${cur}" ]; then
    return 0
  fi
  if [ -t 0 ]; then
    read -r -p "${msg} [${def}]: " cur
  fi
  if [ -z "${cur}" ]; then
    cur="${def}"
  fi
  printf -v "${var}" '%s' "${cur}"
}

rewrite_host_files() {
  local mysql_host="$1" redis_host="$2" host_ip="$3" mongo_host="$4"
  python3 - "${ROOT}" "${mysql_host}" "${redis_host}" "${host_ip}" "${mongo_host}" <<'PY'
import re, sys
from pathlib import Path
root, mysql, redis, host_ip, mongo = sys.argv[1:6]
files = [
    "config/config.yaml",
    "config/env_data.env",
    "config/livekit.yaml",
    "config/livekit-sip.yaml",
    "livekit.yaml",
    "livekit-sip.yaml",
    "systemd/livekit-egress.yaml",
    "Incoming/.env.local",
    "frontend/.env",
    "frontend/.env.example",
]
for rel in files:
    p = Path(root) / rel
    if not p.is_file():
        continue
    t = p.read_text()
    t = t.replace("localhost:6379", f"{redis}:6379")
    t = t.replace("localhost", host_ip)
    t = re.sub(r'(ws|http|https)://172\.17\.13\.141', rf'\1://{host_ip}', t)
    t = t.replace("172.17.13.141", host_ip)
    t = re.sub(r'(?m)^(  host: )"(localhost|127\.0\.0\.1|[\d.]+)"', rf'\1"{mysql}"', t, count=2)
    t = re.sub(r'(?m)^(  address: )"[^"]+:6379"', rf'\1"{redis}:6379"', t)
    t = re.sub(r'mongodb://[^/\s"]+', f"mongodb://{mongo}", t)
    t = re.sub(r'(?m)^QDRANT_URL=http://[^:]+:6333', f"QDRANT_URL=http://{host_ip}:6333", t)
    t = re.sub(r'(?m)^LIVEKIT_URL=.*', f"LIVEKIT_URL=ws://{host_ip}:7880", t)
    t = re.sub(r'(?m)^VITE_API_URL=.*', f"VITE_API_URL=http://{host_ip}:8002", t)
    t = re.sub(r'(?m)^VITE_WS_URL=.*', f"VITE_WS_URL=ws://{host_ip}:9180", t)
    p.write_text(t)
    print("rewrote", rel)
PY
}

apply_env() {
  prompt BACKUP_DIR "Backup livekit folder" "/var/www/html/livekit_090926_ayesha/livekit"
  prompt HOST_IP "This server IP" "172.17.13.141"
  prompt MYSQL_HOST "MariaDB/MySQL host (this server DB, not 124)" "localhost"
  prompt REDIS_HOST "Redis host" "localhost"
  prompt MONGO_HOST "MongoDB host" "localhost"
  prompt SIP_PORT "LiveKit SIP UDP port" "5060"

  if [ ! -d "${BACKUP_DIR}" ]; then
    echo "ERROR: backup folder not found: ${BACKUP_DIR}"
    exit 1
  fi
  if [ "${MYSQL_HOST}" = "localhost" ]; then
    echo "ERROR: refusing remote DB localhost — use this server (localhost)."
    exit 1
  fi

  local stamp bak
  stamp="$(date +%Y%m%d_%H%M%S)"
  bak="/root/livekit_config_bak_${stamp}"
  mkdir -p "${bak}"
  echo "==> Snapshot current configs -> ${bak}"
  for f in \
    config/config.yaml config/env_data.env config/livekit.yaml config/livekit-sip.yaml \
    Incoming/.env.local frontend/.env frontend/.env.example \
    livekit.yaml livekit-sip.yaml systemd/livekit-egress.yaml
  do
    if [ -e "${ROOT}/${f}" ]; then
      mkdir -p "${bak}/$(dirname "${f}")"
      cp -a "${ROOT}/${f}" "${bak}/${f}"
    fi
  done

  echo "==> Copy env/DB/LiveKit files from backup"
  cp -a "${BACKUP_DIR}/config/config.yaml" "${ROOT}/config/config.yaml"
  cp -a "${BACKUP_DIR}/config/env_data.env" "${ROOT}/config/env_data.env"
  cp -a "${BACKUP_DIR}/config/livekit.yaml" "${ROOT}/config/livekit.yaml"
  cp -a "${BACKUP_DIR}/livekit.yaml" "${ROOT}/livekit.yaml"
  cp -a "${BACKUP_DIR}/livekit-sip.yaml" "${ROOT}/livekit-sip.yaml"
  [ -f "${BACKUP_DIR}/Incoming/.env.local" ] && cp -a "${BACKUP_DIR}/Incoming/.env.local" "${ROOT}/Incoming/.env.local"
  [ -f "${BACKUP_DIR}/frontend/.env" ] && cp -a "${BACKUP_DIR}/frontend/.env" "${ROOT}/frontend/.env"
  [ -f "${BACKUP_DIR}/frontend/.env.example" ] && cp -a "${BACKUP_DIR}/frontend/.env.example" "${ROOT}/frontend/.env.example"

  sed -i "s/port: 5080/port: ${SIP_PORT}/" "${ROOT}/livekit-sip.yaml"
  if [ -f "${ROOT}/Incoming/.env.local" ]; then
    chown dtel:dtel "${ROOT}/Incoming/.env.local"
    chmod 640 "${ROOT}/Incoming/.env.local"
  fi

  echo "==> Apply IPs (mysql=${MYSQL_HOST} redis=${REDIS_HOST} host=${HOST_IP})"
  rewrite_host_files "${MYSQL_HOST}" "${REDIS_HOST}" "${HOST_IP}" "${MONGO_HOST}"

  install -d -o dtel -g dtel -m 775 \
    "${ROOT}/Incoming/recordings" \
    "${ROOT}/Incoming/transcripts" \
    "${ROOT}/Incoming/recordings-mahalaxmi" \
    "${ROOT}/Incoming/transcripts-mahalaxmi"

  ln -sfn "${ROOT}/venv" "${ROOT}/venv-user"

  echo "==> database: in config.yaml"
  grep -A6 '^database:' "${ROOT}/config/config.yaml" || true

  prompt RESTART "Restart livekit units now? (Y/n)" "Y"
  case "${RESTART}" in
    Y|y|yes|YES)
      systemctl restart livekit-server.service livekit-sip.service || true
      sleep 2
      systemctl restart \
        livekit-api.service \
        livekit-agent.service \
        livekit-agent-mahalaxmi.service \
        livekit-bot.service \
        livekit-botservice.service \
        livekit-react.service \
        livekit-dialer-tick.service \
        livekit-queue-refiller.service \
        livekit-queue-recovery.service || true
      ;;
    *) echo "Skipping service restart" ;;
  esac
}

build_frontend() {
  echo "==> Building frontend/dist (nginx root)"
  cd "${ROOT}/frontend"
  if [ ! -d node_modules ]; then
    if [ -f package-lock.json ]; then
      npm ci --no-audit --no-fund
    else
      npm install --no-audit --no-fund
    fi
  fi
  npm run build
  test -f dist/index.html
  echo "==> nginx check"
  curl -sS -m 5 -o /dev/null -w "http://127.0.0.1/ -> %{http_code}\n" http://127.0.0.1/ || true
}

case "${MODE}" in
  env) apply_env ;;
  build) build_frontend ;;
  all) apply_env; build_frontend ;;
  *)
    echo "Usage: sudo bash $0 [env|build|all]"
    exit 1
    ;;
esac

echo "DONE (${MODE})"
