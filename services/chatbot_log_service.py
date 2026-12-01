"""File logs for chatbot requests under /var/www/html/livekit/logs/chatbot."""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

IST = ZoneInfo("Asia/Kolkata")
BASE_DIR = Path("/var/www/html/livekit/logs/chatbot")
_MAX_TEXT = 800


def _safe_part(value: Any, fallback: str = "unknown") -> str:
    text = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value or "").strip())
    return (text[:80] or fallback)


def _clip(value: Any, limit: int = _MAX_TEXT) -> Optional[str]:
    if value is None:
        return None
    text = str(value)
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."


def chatbot_log_path(
    *,
    tenant_id: Optional[str],
    channel: str,
    success: bool,
    session_id: Optional[str] = None,
    key_prefix: Optional[str] = None,
    when: Optional[datetime] = None,
) -> Path:
    ts = when or datetime.now(IST)
    outcome = "success" if success else "error"
    name = _safe_part(session_id) if session_id else _safe_part(key_prefix or "nosession")
    return (
        BASE_DIR
        / _safe_part(tenant_id)
        / f"{ts.year:04d}"
        / f"{ts.month:02d}"
        / f"{ts.day:02d}"
        / _safe_part(channel, "public")
        / outcome
        / f"{name}.jsonl"
    )


def write_chatbot_log(
    *,
    success: bool,
    api: str,
    channel: str = "public",
    http_status: int,
    tenant_id: Optional[str] = None,
    bot_id: Optional[int] = None,
    session_id: Optional[str] = None,
    key_prefix: Optional[str] = None,
    origin: Optional[str] = None,
    client_ip: Optional[str] = None,
    request_payload: Optional[Dict[str, Any]] = None,
    response_payload: Optional[Dict[str, Any]] = None,
    error_message: Optional[Any] = None,
    metrics: Optional[Dict[str, Any]] = None,
    duration_ms: Optional[int] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    """Append one chatbot attempt as JSONL under logs/chatbot/.../success|error/."""
    try:
        now = datetime.now(IST)
        path = chatbot_log_path(
            tenant_id=tenant_id,
            channel=channel,
            success=success,
            session_id=session_id,
            key_prefix=key_prefix,
            when=now,
        )
        path.parent.mkdir(parents=True, exist_ok=True)

        req = dict(request_payload or {})
        if "message" in req:
            req["message"] = _clip(req.get("message"))
        if "public_key" in req:
            req.pop("public_key", None)

        resp = dict(response_payload or {}) if response_payload else None
        if resp and "response" in resp:
            resp["response"] = _clip(resp.get("response"))
        if resp and "audio_base64" in resp:
            resp["audio_base64"] = f"<omitted len={len(str(resp.get('audio_base64') or ''))}>"

        entry: Dict[str, Any] = {
            "timestamp": now.isoformat(),
            "api": api,
            "channel": channel,
            "http_status": http_status,
            "tenant_id": tenant_id,
            "bot_id": bot_id,
            "session_id": session_id,
            "key_prefix": key_prefix,
            "origin": origin,
            "client_ip": client_ip,
            "duration_ms": duration_ms,
            "request": req,
            "response": resp,
            "metrics": metrics or None,
            "error": _clip(error_message, 2000) if error_message is not None else None,
        }
        if extra:
            entry["extra"] = extra

        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return str(path)
    except Exception as exc:
        logger.warning("chatbot log write failed: %s", exc)
        return None
