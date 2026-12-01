"""Deprecated: disconnect events now live in logs/sip (single SIP log)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional


def disconnect_log_path(*args, **kwargs) -> Path:
    return Path("/dev/null")


def write_disconnect_log(
    *,
    call_sid: str,
    event: str,
    details: Optional[Dict[str, Any]] = None,
    **kwargs,
) -> Optional[Path]:
    return None
