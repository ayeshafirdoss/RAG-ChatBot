import json
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

IST = ZoneInfo("Asia/Kolkata")
BASE_DIR = Path("/var/www/html/livekit/logs/website-api")


def _normalize_phone(phone_number: str) -> str:
    digits = re.sub(r"\D", "", str(phone_number or ""))
    return digits or "unknown"


def _log_dir(
    success: bool,
    when: Optional[datetime] = None,
    *,
    tenant_id: Optional[str] = None,
    did: Optional[str] = None,
    phone: Optional[str] = None,
) -> Path:
    ts = when or datetime.now(IST)
    outcome = "success" if success else "error"
    try:
        from utils.config import build_website_api_log_dir

        base = Path(
            build_website_api_log_dir(
                tenant_id=tenant_id or "unknown",
                direction="outgoing",
                did=did or phone or "unknown",
                phone=phone or "unknown",
                when=ts,
            )
        )
        return base / outcome
    except Exception:
        return (
            BASE_DIR
            / str(tenant_id or "unknown")
            / str(ts.year)
            / f"{ts.month:02d}"
            / f"{ts.day:02d}"
            / outcome
        )


def _log_file_path(
    success: bool,
    phone_number: str,
    when: Optional[datetime] = None,
    *,
    tenant_id: Optional[str] = None,
    did: Optional[str] = None,
) -> Path:
    phone = _normalize_phone(phone_number)
    return _log_dir(
        success,
        when,
        tenant_id=tenant_id,
        did=did,
        phone=phone,
    ) / f"{phone}.json"


def _read_attempts(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
    except Exception:
        return []

    if isinstance(data, list):
        return data
    if isinstance(data, dict) and isinstance(data.get("attempts"), list):
        return data["attempts"]
    if isinstance(data, dict):
        return [data]
    return []


def write_website_api_log(
    *,
    success: bool,
    phone_number: str,
    api: str,
    http_status: int,
    account_id: str,
    request_payload: Dict[str, Any],
    response_payload: Optional[Dict[str, Any]] = None,
    error_message: Optional[Any] = None,
    call_sid: Optional[str] = None,
    from_number: Optional[str] = None,
    websocket_url: Optional[str] = None,
    websocket_connected: Optional[bool] = None,
    vendor_name: Optional[str] = None,
    user_key: Optional[str] = None,
    extra: Optional[Dict[str, Any]] = None,
    tenant_id: Optional[str] = None,
) -> Optional[str]:
    """
    Append one API attempt under:
    logs/website-api/{tenant}/.../success|error/{phone}.json
    """
    try:
        now = datetime.now(IST)
        phone = _normalize_phone(phone_number)
        did = _normalize_phone(from_number or phone_number)
        path = _log_file_path(
            success,
            phone,
            now,
            tenant_id=tenant_id or account_id or "unknown",
            did=did,
        )
        path.parent.mkdir(parents=True, exist_ok=True)

        attempts = _read_attempts(path)
        entry: Dict[str, Any] = {
            "timestamp": now.isoformat(),
            "api": api,
            "http_status": http_status,
            "account_id": account_id,
            "tenant_id": tenant_id or account_id,
            "phone_number": phone,
            "call_sid": call_sid,
            "from_number": from_number,
            "websocket_url": websocket_url,
            "websocket_connected": websocket_connected,
            "vendor_name": vendor_name,
            "user_key": user_key,
            "request": request_payload,
            "response": response_payload,
            "error": str(error_message) if error_message is not None else None,
        }
        if extra:
            entry["extra"] = extra
        attempts.append(entry)
        with path.open("w", encoding="utf-8") as handle:
            json.dump({"attempts": attempts}, handle, indent=2, ensure_ascii=False)
        return str(path)
    except Exception as exc:
        logger.warning("website api log write failed: %s", exc)
        return None
