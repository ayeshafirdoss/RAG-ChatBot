"""Resolve inbound DID → bot WebSocket using trunk + vendor configuration."""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional, Tuple
from urllib.parse import parse_qs, urlparse

from repositories.trunk_repository import TrunkRepository
from repositories.vendor_repository import VendorRepository
from services.vendor_websocket_service import VendorWebSocketService

logger = logging.getLogger(__name__)


def _bot_id_from_websocket_url(websocket_url: Optional[str]) -> Optional[str]:
    """Extract bot_id from vendor websocket URL query (e.g. ws://host:9180?bot_id=6)."""
    url = (websocket_url or "").strip()
    if not url:
        return None
    try:
        query = parse_qs(urlparse(url).query)
        for key in ("bot_id", "botId"):
            values = query.get(key) or []
            if values and str(values[0]).strip():
                return str(values[0]).strip()
    except Exception:
        return None
    return None


class InboundRouteResolveService:
    def __init__(self):
        self.trunk_repo = TrunkRepository()
        self.vendor_repo = VendorRepository()
        self.vendor_ws_service = VendorWebSocketService()

    async def resolve_by_did(
        self,
        to_number: Optional[str],
        *,
        from_number: Optional[str] = None,
        tenant_id: Optional[str] = None,
        call_sid: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Match an inbound DID to an active inbound trunk and resolve the bot endpoint.

        For vendors with url_type=dynamic, calls the vendor resolve API at connect time.
        For url_type=direct, uses the vendor/trunk websocket_url.

        Returns dict with websocket_url, callback_url, bot_id, vendor_id, trunk_id,
        url_type, websocket_headers — or None if no trunk matched.
        """
        did = (to_number or "").strip()
        if not did:
            return None

        trunk = await self.trunk_repo.find_inbound_trunk_by_did(did)
        if not trunk:
            logger.info("No inbound trunk matched DID=%s", did)
            return None

        trunk_id = trunk.get("trunk_id")
        vendor_id = trunk.get("vendor_id")
        callback_url = str(trunk.get("callback_url") or "").strip() or None
        bot_id = trunk.get("bot_id")
        trunk_ws = str(trunk.get("websocket_url") or "").strip() or None
        # Prefer explicit resolve tenant, then trunk tenant (agent.py does the same).
        resolved_tenant = (
            str(tenant_id or "").strip()
            or str(trunk.get("tenant_id") or "").strip()
            or None
        )

        result: Dict[str, Any] = {
            "trunk_id": trunk_id,
            "vendor_id": int(vendor_id) if vendor_id else None,
            "bot_id": str(bot_id).strip() if bot_id else None,
            "callback_url": callback_url,
            "callback_enabled": False,
            "websocket_url": trunk_ws,
            "websocket_headers": {},
            "url_type": "direct",
            "source": "trunk",
            "tenant_id": resolved_tenant,
        }

        if not vendor_id:
            if not trunk_ws:
                logger.warning(
                    "Inbound trunk_id=%s DID=%s has no vendor and no websocket_url",
                    trunk_id,
                    did,
                )
                return None
            if not result.get("bot_id"):
                result["bot_id"] = _bot_id_from_websocket_url(trunk_ws)
            logger.info(
                "Resolved inbound DID=%s from trunk_id=%s (static websocket, no vendor) bot_id=%s",
                did,
                trunk_id,
                result.get("bot_id") or "none",
            )
            return result

        vendor = await self.vendor_repo.get_vendor(
            int(vendor_id), tenant_id=resolved_tenant or tenant_id
        )
        if not vendor:
            # Trunk row may have stale vendor; fall back to stored websocket if any.
            if trunk_ws:
                logger.warning(
                    "Vendor %s not found for trunk_id=%s; using trunk websocket_url",
                    vendor_id,
                    trunk_id,
                )
                if not result.get("bot_id"):
                    result["bot_id"] = _bot_id_from_websocket_url(trunk_ws)
                return result
            logger.error("Vendor %s not found for trunk_id=%s and no trunk websocket", vendor_id, trunk_id)
            return None

        if str(vendor.get("status") or "").lower() != "active":
            raise ValueError(f"Vendor '{vendor.get('vendor_name')}' is not active")

        # Vendor row can carry tenant when trunk.tenant_id was empty.
        if not result.get("tenant_id"):
            vendor_tenant = str(vendor.get("tenant_id") or "").strip()
            if vendor_tenant:
                result["tenant_id"] = vendor_tenant
                resolved_tenant = vendor_tenant

        # Always use live vendor callback config (Vendor Configuration UI).
        # trunks.callback_url is a stale copy from route save and must not win.
        callback_enabled = bool(vendor.get("callback_enabled"))
        vendor_callback_url = str(vendor.get("callback_url") or "").strip() or None
        result["callback_enabled"] = callback_enabled
        if callback_enabled:
            callback_url = vendor_callback_url
            result["callback_url"] = callback_url
        else:
            callback_url = None
            result["callback_url"] = None
        logger.info(
            "Inbound status callback DID=%s trunk_id=%s vendor_id=%s enabled=%s url=%s (ignored trunk copy=%s)",
            did,
            trunk_id,
            vendor_id,
            callback_enabled,
            callback_url or "<empty>",
            str(trunk.get("callback_url") or "").strip() or "<empty>",
        )

        url_type = str(vendor.get("url_type") or "direct").strip().lower()
        result["url_type"] = url_type
        # call_context = {
        #     "from": (from_number or "").strip(),
        #     "to": did,
        #     "tenant_id": tenant_id or str(trunk.get("tenant_id") or ""),
        #     "vendor_id": str(vendor_id),
        #     "trunk_id": str(trunk_id or ""),
        #     "call_sid": (call_sid or "").strip(),
        #     "direction": "inbound",
        # }
        call_context = {
            "from": (from_number or "").strip(),
            "to": did,
            "from_number": (from_number or "").strip(),
            "to_number": did,
            "tenant_id": tenant_id or str(trunk.get("tenant_id") or ""),
            "vendor_id": str(vendor_id),
            "trunk_id": str(trunk_id or ""),
            "call_sid": (call_sid or "").strip(),
            "call_uuid": (call_sid or "").strip(),
            "convox_call_id": (call_sid or "").strip(),
            "convox_caller_id": "".join(ch for ch in str(from_number or "") if ch.isdigit())
            or str(from_number or "").strip(),
            "convox_called_id": "".join(ch for ch in str(did or "") if ch.isdigit())
            or str(did or "").strip(),
            "customer_number": "".join(ch for ch in str(did or "") if ch.isdigit())
            or str(did or "").strip(),
            "convox_country_code": (
                "234"
                if "".join(ch for ch in str(did or "") if ch.isdigit()) == "1001"
                else "91"
            ),
            "direction": "inbound",
        }

        # ============================================================
        # KAPTURE SPECIAL HANDLING
        # ============================================================
        # Match "kapture", "kapture_India", "kapture_india", etc. Exact
        # equality misses vendor_id=17 (kapture_India) and falls into the
        # generic dynamic resolver with a broken URL (call_sid as URL).

        vendor_name_l = str(vendor.get("vendor_name") or "").strip().lower()
        if vendor_name_l == "kapture" or vendor_name_l.startswith("kapture"):
            try:
                from CUSTOM.kapture_api_service import KaptureInboundService

                kapture_service = KaptureInboundService()

                kapture_result = await kapture_service.resolve(
                    vendor_id=str(vendor_id),
                    call_sid=str(call_sid or ""),
                    from_number=from_number,
                    to_number=did,
                )

                if not kapture_result:
                    raise ValueError(
                        f"Kapture resolution returned no result for DID={did}"
                    )

                kapture_ws_url = str(
                    kapture_result.get("websocket_url") or ""
                ).strip()

                if not kapture_ws_url:
                    raise ValueError(
                        f"Kapture did not return websocket_url for DID={did}"
                    )

                result["websocket_url"] = kapture_ws_url
                result["websocket_headers"] = {}
                result["source"] = "kapture_api"

                result["resolve_raw"] = kapture_result.get("resolve_raw")

                result["vendor_call_id"] = (
                    kapture_result.get("vendor_call_id")
                )

                logger.info(
                    "Kapture inbound resolved DID=%s vendor_id=%s vendor_name=%s "
                    "ws=%s vendor_call_id=%s",
                    did,
                    vendor_id,
                    vendor.get("vendor_name"),
                    kapture_ws_url,
                    kapture_result.get("vendor_call_id") or "none",
                )

                return result

            except Exception as exc:
                logger.error(
                    "Kapture inbound resolution failed DID=%s vendor_id=%s "
                    "vendor_name=%s error=%s",
                    did,
                    vendor_id,
                    vendor.get("vendor_name"),
                    exc,
                    exc_info=True,
                )
                raise


        # # ============================================================
        # # EXISTING GENERIC VENDOR FLOW
        # # ============================================================

        # resolved = await self.vendor_ws_service.resolve_vendor_connection(
        #     vendor,
        #     call_context=call_context,
        # )

        # result["websocket_url"] = resolved.websocket_url
        # result["websocket_headers"] = dict(resolved.websocket_headers or {})
        # result["source"] = (
        #     "vendor_dynamic"
        #     if url_type == "dynamic"
        #     else "vendor_direct"
        # )
        # result["media_encoding"] = resolved.media_encoding
        # result["media_sample_rate"] = resolved.media_sample_rate
        # result["bot_media_encoding"] = resolved.bot_media_encoding
        # result["bot_media_sample_rate"] = resolved.bot_media_sample_rate
        # result["protocol_mode"] = resolved.protocol_mode

        # if not result.get("bot_id"):
        #     result["bot_id"] = _bot_id_from_websocket_url(
        #         resolved.websocket_url
        #     )

        resolved = await self.vendor_ws_service.resolve_vendor_connection(
            vendor,
            call_context=call_context,
        )
        result["websocket_url"] = resolved.websocket_url
        result["websocket_headers"] = dict(resolved.websocket_headers or {})
        result["custom_field"] = dict(resolved.custom_field or {})
        result["source"] = "vendor_dynamic" if url_type == "dynamic" else "vendor_direct"
        result["media_encoding"] = resolved.media_encoding
        result["media_sample_rate"] = resolved.media_sample_rate
        result["bot_media_encoding"] = resolved.bot_media_encoding
        result["bot_media_sample_rate"] = resolved.bot_media_sample_rate
        result["protocol_mode"] = resolved.protocol_mode
        if not result.get("bot_id"):
            result["bot_id"] = _bot_id_from_websocket_url(resolved.websocket_url)

        logger.info(
            "Resolved inbound DID=%s trunk_id=%s vendor_id=%s url_type=%s source=%s bot_id=%s "
            "ws=%s encoding=%s@%s bot_encoding=%s@%s protocol=%s",
            did,
            trunk_id,
            vendor_id,
            url_type,
            result["source"],
            result.get("bot_id") or "none",
            resolved.websocket_url,
            result.get("media_encoding") or "default",
            result.get("media_sample_rate") or "default",
            result.get("bot_media_encoding") or "default",
            result.get("bot_media_sample_rate") or "default",
            result.get("protocol_mode") or "auto",
        )
        return result


_service: Optional[InboundRouteResolveService] = None


def get_inbound_route_resolve_service() -> InboundRouteResolveService:
    global _service
    if _service is None:
        _service = InboundRouteResolveService()
    return _service


async def resolve_inbound_urls_tuple(
    to_number: Optional[str],
    *,
    from_number: Optional[str] = None,
    tenant_id: Optional[str] = None,
    call_sid: Optional[str] = None,
) -> Optional[Tuple[str, str, Optional[str]]]:
    """Compatibility helper: (websocket_url, callback_url, bot_id) or None."""
    resolved = await get_inbound_route_resolve_service().resolve_by_did(
        to_number,
        from_number=from_number,
        tenant_id=tenant_id,
        call_sid=call_sid,
    )
    if not resolved or not resolved.get("websocket_url"):
        return None
    ws_url = str(resolved["websocket_url"])
    bot_id = resolved.get("bot_id") or _bot_id_from_websocket_url(ws_url)
    return (
        ws_url,
        str(resolved.get("callback_url") or ""),
        bot_id,
    )
