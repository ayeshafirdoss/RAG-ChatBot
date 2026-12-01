"""Resolve per-vendor WebSocket-failure → live-agent transfer settings."""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from repositories.vendor_repository import VendorRepository

logger = logging.getLogger(__name__)

_ALLOWED_ON = frozenset({"connect_fail", "mid_call_drop", "both"})
_ALLOWED_MODES = frozenset({"cold", "warm", "soft", "auto", "refer"})


def _as_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def _normalize_mode(value: Any) -> str:
    mode = str(value or "cold").strip().lower()
    if mode in {"warm", "warm_transfer", "warm-transfer"}:
        return "warm"
    if mode in {"soft"}:
        return "soft"
    if mode in {"auto"}:
        return "auto"
    if mode in {"refer", "cold", "cold_transfer", "cold-transfer"}:
        return "cold"
    return "cold"


def _normalize_on(value: Any) -> str:
    on_val = str(value or "both").strip().lower()
    return on_val if on_val in _ALLOWED_ON else "both"


def _extract_vendor_id(custom_field: Optional[Dict[str, Any]], vendor_id: Optional[Any]) -> Optional[int]:
    if vendor_id is not None and str(vendor_id).strip():
        try:
            return int(vendor_id)
        except (TypeError, ValueError):
            pass
    if not isinstance(custom_field, dict):
        return None
    for key in ("vendor_id", "vendorId", "VendorId"):
        raw = custom_field.get(key)
        if raw is None or str(raw).strip() == "":
            continue
        try:
            return int(raw)
        except (TypeError, ValueError):
            continue
    return None


class WsFailoverService:
    """Load tenant/vendor WS failover transfer destination."""

    def __init__(self) -> None:
        self.vendor_repo = VendorRepository()

    async def resolve(
        self,
        *,
        trigger: str,
        custom_field: Optional[Dict[str, Any]] = None,
        vendor_id: Optional[Any] = None,
        tenant_id: Optional[str] = None,
        call_sid: str = "",
    ) -> Optional[Dict[str, str]]:
        """
        Return failover transfer settings when enabled for this trigger, else None.

        Returned keys: transfer_to, mode, mediantip, reason
        """
        original_trigger = str(trigger or "").strip().lower()
        trigger_norm = original_trigger
        # resolve_fail = bot URL never obtained (same policy bucket as connect_fail)
        if trigger_norm == "resolve_fail":
            trigger_norm = "connect_fail"
        if trigger_norm not in {"connect_fail", "mid_call_drop"}:
            return None

        cf = custom_field if isinstance(custom_field, dict) else {}
        vid = _extract_vendor_id(cf, vendor_id)
        if not vid:
            logger.debug(
                "WS failover skipped (no vendor_id) call_sid=%s trigger=%s",
                call_sid,
                trigger_norm,
            )
            return None

        vendor = await self.vendor_repo.get_vendor(int(vid), tenant_id=tenant_id)
        if not vendor and tenant_id:
            vendor = await self.vendor_repo.get_vendor(int(vid), tenant_id=None)
        if not vendor:
            logger.debug(
                "WS failover skipped (vendor not found) vendor_id=%s call_sid=%s",
                vid,
                call_sid,
            )
            return None

        if not _as_bool(vendor.get("ws_failover_enabled"), default=False):
            return None

        on_val = _normalize_on(vendor.get("ws_failover_on"))
        if on_val != "both" and on_val != trigger_norm:
            logger.info(
                "WS failover not configured for trigger=%s (on=%s) vendor_id=%s call_sid=%s",
                trigger_norm,
                on_val,
                vid,
                call_sid,
            )
            return None

        transfer_to = str(vendor.get("ws_failover_transfer_to") or "").strip()
        if not transfer_to:
            logger.warning(
                "WS failover enabled but transfer_to empty vendor_id=%s call_sid=%s",
                vid,
                call_sid,
            )
            return None

        mode = _normalize_mode(vendor.get("ws_failover_mode"))
        if mode not in _ALLOWED_MODES and mode != "cold":
            mode = "cold"
        mediantip = str(vendor.get("ws_failover_mediantip") or "").strip()

        logger.info(
            "WS failover resolved vendor_id=%s call_sid=%s trigger=%s "
            "transfer_to=%s mode=%s mediantip=%s",
            vid,
            call_sid,
            trigger_norm,
            transfer_to,
            mode,
            mediantip or "<default>",
        )
        return {
            "transfer_to": transfer_to,
            "mode": mode,
            "mediantip": mediantip,
            "reason": f"websocket_failover_{original_trigger or trigger_norm}",
        }


_ws_failover_service: Optional[WsFailoverService] = None


def get_ws_failover_service() -> WsFailoverService:
    global _ws_failover_service
    if _ws_failover_service is None:
        _ws_failover_service = WsFailoverService()
    return _ws_failover_service
