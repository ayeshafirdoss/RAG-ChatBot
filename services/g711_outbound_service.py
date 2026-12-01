"""Client for the G.711 bridge outbound dial HTTP API.

Used only when Calls/connect is called with Mode=g711. The LiveKit path
does not import or call this module.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, Optional

import aiohttp

logger = logging.getLogger(__name__)

DEFAULT_BRIDGE_URL = (os.environ.get("G711_BRIDGE_URL") or "http://127.0.0.1:5091").rstrip("/")
DIAL_TIMEOUT = float(os.environ.get("G711_DIAL_TIMEOUT", "45") or 45)


async def dial_outbound(
    *,
    from_number: str,
    to_number: str,
    websocket_url: str,
    call_sid: str,
    mediant_host: str,
    tenant_id: Optional[str] = None,
    status_callback: Optional[str] = None,
    client_id: Optional[str] = None,
    custom_field: Optional[Dict[str, Any]] = None,
    auth_header: Optional[str] = None,
) -> Dict[str, Any]:
    """POST /dial on the local G.711 bridge. Raises on dial failure."""
    url = f"{DEFAULT_BRIDGE_URL}/dial"
    body = {
        "from_number": from_number,
        "to_number": to_number,
        "websocket_url": websocket_url,
        "call_sid": call_sid,
        "mediant_host": mediant_host,
        "tenant_id": tenant_id or "",
        "status_callback": status_callback or "",
        "client_id": client_id or "",
        "custom_field": custom_field or {},
        "auth_header": auth_header or "",
    }
    timeout = aiohttp.ClientTimeout(total=DIAL_TIMEOUT)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(url, json=body) as resp:
            data = await resp.json(content_type=None)
            if resp.status >= 400 or not data.get("ok"):
                err = data.get("error") or f"bridge HTTP {resp.status}"
                raise Exception(f"G.711 dial failed: {err}")
            return data

