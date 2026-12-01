#!/usr/bin/env bash
# Add admission control: reject NEW calls when CPU/memory/concurrent hit limits.
# Config: config/servers.yaml → admission.*
# G.711 bridge: G711_MAX_CPU_PERCENT / G711_MAX_CONCURRENT in systemd.
# Run: sudo bash /var/www/html/livekit/config/patch-admission-control.sh
set -euo pipefail

if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
  echo "Run with sudo: sudo bash $0"
  exit 1
fi

REPO=/var/www/html/livekit
LOAD="$REPO/services/system_load_service.py"
CALL="$REPO/services/call_service.py"
G711="$REPO/Incoming/g711_ws_bridge.py"
UNIT=/etc/systemd/system/g711-bridge.service

python3 - <<'PY'
from pathlib import Path

# --- system_load_service.py ---
load = Path("/var/www/html/livekit/services/system_load_service.py")
text = load.read_text()
if "def check_admission" in text:
    print("system_load_service: already patched")
else:
    # Extend get_metrics + add helpers at end before get_system_load_service
    helper = r'''
def _admission_config() -> dict:
    """Read admission.* from servers.yaml (with env overrides)."""
    cfg = {
        "enabled": True,
        "max_cpu_percent": float(os.getenv("ADMISSION_MAX_CPU_PERCENT", "80") or 80),
        "max_memory_percent": float(os.getenv("ADMISSION_MAX_MEMORY_PERCENT", "90") or 90),
        "max_concurrent_calls": int(os.getenv("ADMISSION_MAX_CONCURRENT_CALLS", "50") or 50),
        "reject_at_ratio": float(os.getenv("ADMISSION_REJECT_AT_RATIO", "0.80") or 0.80),
    }
    try:
        from utils.config import get_servers_config
        block = (get_servers_config() or {}).get("admission") or {}
        if isinstance(block, dict):
            if "enabled" in block:
                cfg["enabled"] = str(block.get("enabled")).strip().lower() in {"1", "true", "yes", "y", "on"}
            for key, cast in (
                ("max_cpu_percent", float),
                ("max_memory_percent", float),
                ("max_concurrent_calls", int),
                ("reject_at_ratio", float),
            ):
                if block.get(key) is not None and str(block.get(key)).strip() != "":
                    cfg[key] = cast(block[key])
    except Exception:
        pass
    return cfg


def _count_live_calls() -> int:
    try:
        from sqlalchemy import bindparam, text
        from repositories.query_builder import get_sqlalchemy_engine
        statuses = [
            "initiated", "ringing", "in-progress", "answered", "bridged", "active", "connected",
        ]
        q = text(
            """
            SELECT COUNT(*) AS cnt FROM convoxccs_live_calls
            WHERE LOWER(COALESCE(call_status, '')) IN :statuses
            """
        ).bindparams(bindparam("statuses", expanding=True))
        with get_sqlalchemy_engine().connect() as conn:
            row = conn.execute(q, {"statuses": statuses}).fetchone()
            return int((row._mapping if row else {}).get("cnt") or 0)
    except Exception as exc:
        logger.warning("admission live-call count failed: %s", exc)
        return 0


def check_admission(*, live_calls: int | None = None) -> tuple[bool, str]:
    """
    Return (allowed, reason). When not allowed, reason explains which limit hit.
    Existing calls are never torn down by this check — only NEW originates.
    """
    cfg = _admission_config()
    if not cfg.get("enabled", True):
        return True, ""

    svc = get_system_load_service()
    metrics = dict(svc._metrics)  # sync snapshot; start() keeps it fresh
    cpu = metrics.get("cpu_percent")
    mem = metrics.get("memory_percent")
    max_cpu = float(cfg.get("max_cpu_percent") or 0)
    max_mem = float(cfg.get("max_memory_percent") or 0)
    max_conc = int(cfg.get("max_concurrent_calls") or 0)
    ratio = float(cfg.get("reject_at_ratio") or 0.8)

    if max_cpu > 0 and cpu is not None and float(cpu) >= max_cpu:
        return False, f"cpu_percent {cpu:.1f} >= {max_cpu}"
    if max_mem > 0 and mem is not None and float(mem) >= max_mem:
        return False, f"memory_percent {mem:.1f} >= {max_mem}"

    if max_conc > 0:
        n = _count_live_calls() if live_calls is None else int(live_calls)
        soft = int(max_conc * ratio) if ratio > 0 else max_conc
        limit = soft if soft > 0 else max_conc
        if n >= limit:
            return False, f"concurrent_calls {n} >= {limit} (max={max_conc})"
    return True, ""

'''
    # Insert before get_system_load_service
    anchor = "\ndef get_system_load_service() -> SystemLoadService:"
    if anchor not in text:
        raise SystemExit("anchor get_system_load_service not found")
    # Warm CPU on start so first sample is not 0.0
    text = text.replace(
        "self._task = asyncio.create_task(self._run())\n        logger.info",
        "psutil.cpu_percent(interval=None)  # prime\n"
        "        self._task = asyncio.create_task(self._run())\n        logger.info",
    )
    load.write_text(text.replace(anchor, "\n" + helper + anchor, 1))
    print("Patched system_load_service.py")
# --- call_service.py ---
call = Path("/var/www/html/livekit/services/call_service.py")
ct = call.read_text()
if "check_admission" in ct and "admission_rejected" in ct:
    print("call_service: already patched")
else:
    needle = '''        start_time = time.time()
        call_sid = str(call_sid).strip() if call_sid else str(uuid.uuid4())
'''
    insert = '''        start_time = time.time()
        try:
            from services.system_load_service import check_admission
            allowed, reason = check_admission()
            if not allowed:
                logger.warning("admission_rejected from=%s to=%s reason=%s", from_number, to_number, reason)
                raise Exception(f"Server busy — new calls rejected ({reason})")
        except Exception as _adm_exc:
            if "Server busy" in str(_adm_exc):
                raise
            logger.debug("admission check skipped: %s", _adm_exc)
        call_sid = str(call_sid).strip() if call_sid else str(uuid.uuid4())
'''
    if needle not in ct:
        raise SystemExit("call_service initiate_call anchor not found")
    call.write_text(ct.replace(needle, insert, 1))
    print("Patched call_service.py")

# --- g711_ws_bridge.py ---
g711 = Path("/var/www/html/livekit/Incoming/g711_ws_bridge.py")
gt = g711.read_text()
if "def _admission_ok" in gt:
    print("g711_ws_bridge: already patched")
else:
    helper = '''
def _admission_ok(active_calls: int) -> tuple[bool, str]:
    """Reject NEW G.711 calls when CPU or concurrent count is too high."""
    max_cpu = float(os.environ.get("G711_MAX_CPU_PERCENT", "80") or 80)
    max_conc = int(os.environ.get("G711_MAX_CONCURRENT", "50") or 50)
    ratio = float(os.environ.get("G711_ADMISSION_RATIO", "0.80") or 0.80)
    if max_conc > 0:
        limit = int(max_conc * ratio) if ratio > 0 else max_conc
        if active_calls >= max(1, limit):
            return False, f"concurrent {active_calls} >= {limit}"
    if max_cpu > 0:
        try:
            import psutil
            cpu = float(psutil.cpu_percent(interval=None))
            if cpu >= max_cpu:
                return False, f"cpu {cpu:.1f}% >= {max_cpu}%"
        except Exception:
            pass
    return True, ""

'''
    # Insert BEFORE @dataclass + class Call (never between decorator and class)
    if "@dataclass\nclass Call:" in gt:
        gt = gt.replace("@dataclass\nclass Call:", helper + "\n@dataclass\nclass Call:", 1)
    elif "class Call:" in gt:
        gt = gt.replace("class Call:", helper + "\nclass Call:", 1)
    else:
        raise SystemExit("class Call not found in g711_ws_bridge")

    invite_anchor = '''    async def _on_invite(self, lines: list[str], headers: dict, body: str, addr: tuple) -> None:
        call_id = headers.get("call-id", "")
        if not call_id or call_id in self.calls:
            return
'''
    invite_new = '''    async def _on_invite(self, lines: list[str], headers: dict, body: str, addr: tuple) -> None:
        call_id = headers.get("call-id", "")
        if not call_id or call_id in self.calls:
            return
        ok, reason = _admission_ok(len(self.calls))
        if not ok:
            log.warning("INVITE rejected admission call_id=%s reason=%s", call_id, reason)
            self._send_sip(_plain_reply(headers, "503", "Service Unavailable"), addr)
            return
'''
    if invite_anchor not in gt:
        raise SystemExit("_on_invite anchor not found")
    gt = gt.replace(invite_anchor, invite_new, 1)

    dial_anchor = '''        call_sid = str(req.get("call_sid") or uuid.uuid4())
'''
    # find dial_outbound near start after validation
    dial_mark = "async def dial_outbound(self, req: dict) -> dict:"
    if dial_mark in gt and "admission" not in gt[gt.find(dial_mark):gt.find(dial_mark)+800]:
        # insert after required field check return
        old = '''        if not from_number or not to_number or not ws_url or not mediant:
            return {"ok": False, "error": "from_number, to_number, websocket_url, mediant_host required"}
'''
        new = '''        if not from_number or not to_number or not ws_url or not mediant:
            return {"ok": False, "error": "from_number, to_number, websocket_url, mediant_host required"}
        ok, reason = _admission_ok(len(self.calls))
        if not ok:
            log.warning("outbound dial rejected admission reason=%s", reason)
            return {"ok": False, "error": f"server busy ({reason})"}
'''
        if old not in gt:
            raise SystemExit("dial_outbound validation anchor not found")
        gt = gt.replace(old, new, 1)

    g711.write_text(gt)
    print("Patched g711_ws_bridge.py")
PY

# systemd env for g711
if [[ -f "$UNIT" ]]; then
  if ! grep -q 'G711_MAX_CPU_PERCENT' "$UNIT"; then
    # append before ExecStart
    sed -i '/^ExecStart=/i Environment="G711_MAX_CPU_PERCENT=80"\nEnvironment="G711_MAX_CONCURRENT=50"\nEnvironment="G711_ADMISSION_RATIO=0.80"' "$UNIT"
    echo "Updated $UNIT with G711_MAX_*"
  else
    echo "g711-bridge unit already has G711_MAX_*"
  fi
  systemctl daemon-reload
  systemctl restart g711-bridge.service || true
fi

# API env tip — write drop-in
mkdir -p /etc/systemd/system/livekit-api.service.d
cat > /etc/systemd/system/livekit-api.service.d/admission.conf <<'EOF'
[Service]
Environment=ADMISSION_MAX_CPU_PERCENT=80
Environment=ADMISSION_MAX_MEMORY_PERCENT=90
Environment=ADMISSION_MAX_CONCURRENT_CALLS=50
Environment=ADMISSION_REJECT_AT_RATIO=0.80
EOF
systemctl daemon-reload
systemctl restart livekit-api.service || true
systemctl restart livekit-dialer-tick.service || true

echo
echo "Done. Limits from config/servers.yaml admission.* and env overrides."
echo "Raise max_concurrent_calls as you scale workers/RTP toward 500."
