"""Structured per-call trace logs: stt_listen / llm_response / tts_spoken."""
from __future__ import annotations

import os
import re
import threading
from datetime import datetime
from typing import Optional

# Legacy fallback if utils.config is unavailable.
_DEFAULT_ROOT = "/var/www/html/livekit/voicebot_logs"


def _normalize_phone(phone: Optional[str]) -> str:
    if not phone:
        return "unknown"
    digits = re.sub(r"\D+", "", str(phone))
    return digits if len(digits) >= 7 else "unknown"


def _connection_direction(connection) -> str:
    raw = (
        getattr(connection, "call_direction", None)
        or getattr(connection, "call_type", None)
        or ""
    )
    try:
        from utils.config import normalize_call_direction

        return normalize_call_direction(raw)
    except Exception:
        text = str(raw or "").strip().lower()
        if "out" in text:
            return "outgoing"
        return "incoming"


def _connection_did(connection, phone: Optional[str] = None) -> str:
    did = getattr(connection, "did_number", None) or getattr(connection, "to_number", None)
    if did:
        return _normalize_phone(str(did))
    # Fallback: for outbound, DID is often our from-number.
    direction = _connection_direction(connection)
    if direction == "outgoing":
        return _normalize_phone(getattr(connection, "from_number", None) or phone)
    return _normalize_phone(phone)


def _build_trace_paths(connection, phone: str, started_at: datetime) -> tuple[str, str]:
    """Return (directory, base_filename_without_suffix)."""
    phone_safe = _normalize_phone(phone)
    time_part = started_at.strftime("%H%M%S")
    base_name = f"{phone_safe}_{time_part}"
    try:
        from utils.config import build_voicebot_call_log_dir

        directory = build_voicebot_call_log_dir(
            tenant_id=getattr(connection, "tenant_id", None),
            direction=_connection_direction(connection),
            did=_connection_did(connection, phone_safe),
            phone=phone_safe,
            when=started_at,
        )
    except Exception:
        year = f"{started_at.year:04d}"
        month = f"{started_at.month:02d}"
        day = f"{started_at.day:02d}"
        directory = os.path.join(
            os.getenv("VOICEBOT_LOGS_ROOT", _DEFAULT_ROOT),
            str(getattr(connection, "tenant_id", None) or "unknown"),
            _connection_direction(connection),
            _connection_did(connection, phone_safe),
            year,
            month,
            day,
            phone_safe,
        )
    return directory, base_name


def init_call_trace_log(connection, phone: Optional[str] = None) -> Optional[str]:
    """Create the call trace file and store path on the connection."""
    started_at = datetime.now()
    phone_value = phone or getattr(connection, "caller_mobile", None)
    directory, base_name = _build_trace_paths(connection, phone_value, started_at)

    try:
        os.makedirs(directory, exist_ok=True)
    except OSError as exc:
        if getattr(connection, "logger", None):
            connection.logger.warning(
                f"[{connection.uuid}] call trace log dir failed: {exc}"
            )
        return None

    log_path = os.path.join(directory, base_name)
    connection.call_trace_log_path = log_path
    connection.call_trace_log_base = base_name
    connection.call_trace_log_dir = directory
    connection.call_trace_has_error = False
    connection._call_trace_lock = threading.Lock()

    header = (
        f"call_uuid: {getattr(connection, 'uuid', '')}\n"
        f"phone: {_normalize_phone(phone_value)}\n"
        f"tenant_id: {getattr(connection, 'tenant_id', '') or 'unknown'}\n"
        f"direction: {_connection_direction(connection)}\n"
        f"did: {_connection_did(connection, phone_value)}\n"
        f"started_at: {started_at.strftime('%Y-%m-%d %H:%M:%S')}\n"
        f"bot_id: {getattr(connection, 'bot_id', '') or 'none'}\n"
        "---\n"
    )
    _write_trace_file(connection, header, mode="w")
    return log_path


def _write_trace_file(connection, text: str, *, mode: str = "a") -> None:
    path = getattr(connection, "call_trace_log_path", None)
    if not path:
        return
    lock = getattr(connection, "_call_trace_lock", None)
    try:
        if lock:
            lock.acquire()
        with open(path, mode, encoding="utf-8") as handle:
            handle.write(text)
    except OSError as exc:
        if getattr(connection, "logger", None):
            connection.logger.warning(
                f"[{connection.uuid}] call trace write failed: {exc}"
            )
    finally:
        if lock and lock.locked():
            lock.release()


def log_call_trace_stt(connection, text: str) -> None:
    if not text or not str(text).strip():
        return
    line = f"stt_listen: {str(text).strip()}\n\n"
    _write_trace_file(connection, line)


def log_call_trace_llm(connection, text: str) -> None:
    if not text or not str(text).strip():
        return
    line = f"llm_response: {str(text).strip()}\n\n"
    _write_trace_file(connection, line)


def log_call_trace_tts(connection, text: str) -> None:
    if not text or not str(text).strip():
        return
    line = f"tts_spoken: {str(text).strip()}\n\n"
    _write_trace_file(connection, line)


def mark_call_trace_error(connection, component: str, message: str) -> None:
    """Record an STT/LLM/TTS error and flag the file for _err rename."""
    if not getattr(connection, "call_trace_log_path", None):
        return
    connection.call_trace_has_error = True
    component = (component or "unknown").strip().lower()
    msg = " ".join(str(message or "unknown error").split())
    line = f"{component}_error: {msg}\n\n"
    _write_trace_file(connection, line)


def finalize_call_trace_log(connection) -> None:
    """Close out the trace log; rename to *_err if any pipeline error occurred."""
    path = getattr(connection, "call_trace_log_path", None)
    if not path or not os.path.exists(path):
        return

    ended = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    _write_trace_file(connection, f"ended_at: {ended}\n")

    if not getattr(connection, "call_trace_has_error", False):
        return

    base = getattr(connection, "call_trace_log_base", None)
    directory = getattr(connection, "call_trace_log_dir", None)
    if not base or not directory:
        return

    err_path = os.path.join(directory, f"{base}_err")
    try:
        if os.path.exists(err_path):
            os.remove(err_path)
        os.rename(path, err_path)
        connection.call_trace_log_path = err_path
        if getattr(connection, "logger", None):
            connection.logger.info(
                f"[{connection.uuid}] Call trace log saved with errors: {err_path}"
            )
    except OSError as exc:
        if getattr(connection, "logger", None):
            connection.logger.warning(
                f"[{connection.uuid}] call trace rename to _err failed: {exc}"
            )
