#!/usr/bin/env bash
# Fix broken g711_ws_bridge.py: admission patch left @dataclass on a function
# instead of class Call, so the bridge crash-loops and :5091 refuses connections.
# Run: sudo bash /var/www/html/livekit/config/fix-g711-admission-dataclass.sh
set -euo pipefail

G711=/var/www/html/livekit/Incoming/g711_ws_bridge.py

if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
  echo "Run with sudo: sudo bash $0"
  exit 1
fi

python3 << 'PY'
from pathlib import Path
path = Path("/var/www/html/livekit/Incoming/g711_ws_bridge.py")
text = path.read_text()

broken = '''@dataclass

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


class Call:
'''

fixed = '''def _admission_ok(active_calls: int) -> tuple[bool, str]:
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


@dataclass
class Call:
'''

if broken not in text:
    if "@dataclass\nclass Call:" in text and "def _admission_ok(" in text:
        print("Already fixed")
    else:
        raise SystemExit("Unexpected g711_ws_bridge.py layout — fix manually")
else:
    path.write_text(text.replace(broken, fixed, 1))
    print("Fixed: @dataclass restored on class Call")
PY

# Quick syntax/import check
/var/www/html/livekit/venv/bin/python -c \
  'import ast; ast.parse(open("/var/www/html/livekit/Incoming/g711_ws_bridge.py").read()); print("syntax OK")'

systemctl restart g711-bridge
sleep 3
systemctl is-active g711-bridge
ss -tlnp | grep -E ':5091|:5090' || true
tail -5 /var/www/html/livekit/logs/g711_bridge.log || true

echo
echo "Retry VendorCalls/connect (Mode=g711)."
