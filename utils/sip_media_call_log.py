"""Single SIP event log for inbound (and shared path layout with outbound).

One file per call:

  {sip.root}/{tenant_id}/incoming/{did}/{year}/{month}/{day}/{phone}/{call_sid}.json

(JSONL — one event object per line.)

Former sip_media + classic sip mirror + disconnect files are consolidated here.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

IST = ZoneInfo("Asia/Kolkata")

SIP_LOG_DIR = Path(os.getenv("SIP_LOG_DIR", "/var/www/html/livekit/logs/sip"))


def _digits(value: Optional[str]) -> str:
    raw = "".join(ch for ch in str(value or "") if ch.isdigit())
    return raw or "unknown"


def _safe_sid(call_sid: str) -> str:
    return "".join(
        ch for ch in str(call_sid or "unknown") if ch.isalnum() or ch in "-_"
    )


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v) for v in value]
    return str(value)


def sip_log_path(
    *,
    call_sid: str,
    phone: Optional[str] = None,
    did: Optional[str] = None,
    tenant_id: Optional[str] = None,
    when: Optional[datetime] = None,
) -> Path:
    now = when or datetime.now(IST)
    try:
        from utils.config import build_sip_log_dir

        directory = Path(
            build_sip_log_dir(
                tenant_id=tenant_id or "unknown",
                direction="incoming",
                did=_digits(did) if did else _digits(phone),
                phone=_digits(phone),
                when=now,
            )
        )
    except Exception:
        directory = (
            SIP_LOG_DIR
            / str(tenant_id or "unknown")
            / "incoming"
            / _digits(did or phone)
            / f"{now.year:04d}"
            / f"{now.month:02d}"
            / f"{now.day:02d}"
            / _digits(phone)
        )
    return directory / f"{_safe_sid(call_sid)}.json"


# Back-compat aliases used by older call sites / imports.
def sip_media_log_path(**kwargs) -> Path:
    return sip_log_path(
        call_sid=kwargs.get("call_sid") or "unknown",
        phone=kwargs.get("phone"),
        did=kwargs.get("did"),
        tenant_id=kwargs.get("tenant_id"),
        when=kwargs.get("when"),
    )


def append_sip_media_event(
    *,
    call_sid: str,
    phone: Optional[str],
    event: str,
    details: Optional[Dict[str, Any]] = None,
    did: Optional[str] = None,
    tenant_id: Optional[str] = None,
) -> Optional[Path]:
    """Append one SIP/media event line to the single scoped SIP log file."""
    if not call_sid:
        return None

    path = sip_log_path(
        call_sid=call_sid, phone=phone, did=did, tenant_id=tenant_id
    )
    now = datetime.now(IST)
    stamp = now.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
    details_safe = _json_safe(details or {})
    record = {
        "timestamp": stamp,
        "event": event,
        "event_type": event,
        "direction": "inbound",
        "call_sid": str(call_sid),
        "phone": _digits(phone),
        "did": _digits(did) if did else None,
        "tenant_id": tenant_id or details_safe.get("tenant_id"),
        "details": details_safe,
        "sip_call_id": details_safe.get("sip_call_id"),
        "room_name": details_safe.get("room_name"),
        "all_sip_attributes": details_safe.get("sip_attrs"),
    }

    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o777)
        try:
            os.chmod(path.parent, 0o777)
        except OSError:
            pass
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        try:
            os.chmod(path, 0o666)
        except OSError:
            pass
        return path
    except Exception as exc:
        logger.warning(
            "[%s] Failed sip log path=%s error=%s",
            call_sid,
            path,
            exc,
        )
        return None
