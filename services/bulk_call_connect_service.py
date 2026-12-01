"""
Orchestration for POST /Calls/bulk-connect.

Separate from /Calls/connect and /MultipleCalls/connect.
"""

from __future__ import annotations

import logging
import os
import uuid
from dataclasses import dataclass
from typing import Any, Dict, Optional
from urllib.parse import urlparse

from api.constants.status_codes import (
    LK001,
    LK106,
    LK107,
    LK108,
    LK109,
    LK300,
)
from repositories.trunk_repository import TrunkDatabaseUnavailable, TrunkRepository
from services.bulk_call_capacity_service import (
    RedisUnavailableError,
    get_bulk_call_capacity_service,
)
from services.redis_service import get_redis_service

logger = logging.getLogger(__name__)

# CPS = total trunk.channels / divisor (NOT based on active/available calls).
# Examples: 100 channels -> 5 CPS, 1000 channels -> 50 CPS.
BULK_CALL_CPS_CHANNELS_DIVISOR = int(os.environ.get("BULK_CALL_CPS_CHANNELS_DIVISOR", "20"))
BULK_CALL_CPS_MIN = int(os.environ.get("BULK_CALL_CPS_MIN", "1"))
BULK_CALL_CPS_BUCKET_KEY_PREFIX = os.environ.get(
    "BULK_CALL_CPS_BUCKET_KEY", "bulk:cps:trunk"
)


def compute_rate_limit_cps(total_channel_capacity: int) -> int:
    """
    Derive CPS limit from trunk total channel capacity (MariaDB convoxccs_trunks.channels).

    Uses total channels only — not active_calls or available_channels.
    """
    try:
        channels = int(total_channel_capacity)
    except (TypeError, ValueError):
        channels = 0
    if channels <= 0:
        return max(1, BULK_CALL_CPS_MIN)
    return max(BULK_CALL_CPS_MIN, channels // BULK_CALL_CPS_CHANNELS_DIVISOR)


def cps_bucket_key_for_trunk(trunk_id: int) -> str:
    """Per-trunk CPS bucket so DIDs/trunks do not share one global limit."""
    return f"{BULK_CALL_CPS_BUCKET_KEY_PREFIX}:{int(trunk_id)}"


async def resolve_bulk_connect_websocket(
    websocket_url: str,
    *,
    from_number: str,
    to_number: str,
    tenant_id: Optional[str],
    account_id: str,
    custom_field: Optional[Dict[str, Any]] = None,
) -> tuple:
    """
    Fill vendor {{placeholders}} before dial.

    The From DID selects the vendor. Static values (client id, config id) come
    from that vendor. unique_id is created for this call when the URL asks for it.
    """
    raw_url = (websocket_url or "").strip()
    merged = dict(custom_field or {})
    headers = None

    route = None
    try:
        route = await TrunkRepository().find_route_by_did(from_number, tenant_id=tenant_id)
    except Exception as exc:
        logger.warning("bulk-connect route lookup failed from=%s: %s", from_number, exc)

    vendor = None
    vendor_id = route.get("vendor_id") if isinstance(route, dict) else None
    if vendor_id:
        try:
            from repositories.vendor_repository import VendorRepository

            vendor = await VendorRepository().get_vendor(int(vendor_id), tenant_id=tenant_id)
        except Exception as exc:
            logger.warning("bulk-connect vendor lookup failed vendor_id=%s: %s", vendor_id, exc)

    vendor_template = str((vendor or {}).get("websocket_url") or "")
    if not vendor or ("{{" not in raw_url and "{{" not in vendor_template):
        return prepare_bulk_connect_websocket_url(raw_url), merged, headers

    from services.vendor_websocket_service import (
        VendorWebSocketService,
        build_vendor_call_context,
    )

    vendor_for_call = dict(vendor)
    if "{{" in raw_url:
        vendor_for_call["url_type"] = "direct"
        vendor_for_call["websocket_url"] = raw_url

    context = build_vendor_call_context(
        from_number=from_number,
        to_number=to_number,
        tenant_id=str(tenant_id or ""),
        account_id=str(account_id or ""),
        vendor_id=str(vendor.get("vendor_id") or vendor_id or ""),
        vendor_name=str(vendor.get("vendor_name") or ""),
        direction="outbound",
    )
    resolved = await VendorWebSocketService().resolve_vendor_connection(
        vendor_for_call,
        context,
    )
    if resolved.custom_field:
        merged.update(resolved.custom_field)
    if resolved.websocket_headers:
        headers = dict(resolved.websocket_headers)
    return resolved.websocket_url, merged, headers


def prepare_bulk_connect_websocket_url(websocket_url: str) -> str:
    """
    Ensure vendor/external bot WebSocket URLs include media params before dial.

    Matches vendor_websocket_service: non-9180 URLs get encoding=linear16&sample_rate=8000.
    Internal voicebot on port 9180 is left unchanged.
    """
    from services.vendor_websocket_service import _append_query_params, _normalize_ws_url

    ws_url = _normalize_ws_url((websocket_url or "").strip())
    if not ws_url:
        return ws_url
    parsed = urlparse(ws_url)
    if parsed.port != 9180:
        ws_url = _append_query_params(
            ws_url,
            {
                "encoding": "linear16",
                "sample_rate": "8000",
            },
        )
    return ws_url


@dataclass
class BulkConnectOutcome:
    http_status: int
    body: Dict[str, Any]
    headers: Optional[Dict[str, str]] = None


def _custom_field_as_dict(custom_field) -> Optional[Dict[str, Any]]:
    if custom_field is None:
        return None
    if isinstance(custom_field, dict):
        return dict(custom_field)
    if hasattr(custom_field, "model_dump"):
        return custom_field.model_dump(exclude_none=False) or {}
    if hasattr(custom_field, "dict"):
        return custom_field.dict() or {}
    return None


class BulkCallConnectService:
    def __init__(
        self,
        call_service=None,
        trunk_repository: Optional[TrunkRepository] = None,
        capacity_service=None,
        redis_service=None,
        cps_channels_divisor: Optional[int] = None,
        cps_bucket_key_prefix: Optional[str] = None,
    ):
        self._call_service = call_service
        self._trunks = trunk_repository or TrunkRepository()
        self._capacity = capacity_service or get_bulk_call_capacity_service()
        self._redis = redis_service or get_redis_service()
        self._cps_divisor = int(
            cps_channels_divisor
            if cps_channels_divisor is not None
            else BULK_CALL_CPS_CHANNELS_DIVISOR
        )
        self._cps_bucket_prefix = cps_bucket_key_prefix or BULK_CALL_CPS_BUCKET_KEY_PREFIX

    def _resolve_rate_limit_cps(self, total_channel_capacity: Optional[int]) -> int:
        if total_channel_capacity is None:
            return max(1, BULK_CALL_CPS_MIN)
        try:
            channels = int(total_channel_capacity)
        except (TypeError, ValueError):
            channels = 0
        if channels <= 0:
            return max(1, BULK_CALL_CPS_MIN)
        return max(BULK_CALL_CPS_MIN, channels // self._cps_divisor)

    def _error(
        self,
        http_status: int,
        status_code: str,
        reason: str,
        message: str,
        request_id: str,
        *,
        did: Optional[str] = None,
        trunk_id: Optional[int] = None,
        total_channel_capacity: Optional[int] = None,
        active_calls: Optional[int] = None,
        available_channels: Optional[int] = None,
        retry_after: Optional[int] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> BulkConnectOutcome:
        body: Dict[str, Any] = {
            "status_code": status_code,
            "status": "rejected",
            "reason": reason,
            "message": message,
            "request_id": request_id,
        }
        if did is not None:
            body["did"] = did
        if trunk_id is not None:
            body["trunk_id"] = trunk_id
        if total_channel_capacity is not None:
            body["total_channel_capacity"] = total_channel_capacity
        if active_calls is not None:
            body["active_calls"] = active_calls
        if available_channels is not None:
            body["available_channels"] = available_channels
        if total_channel_capacity is not None:
            body["rate_limit_cps"] = self._resolve_rate_limit_cps(total_channel_capacity)
        elif retry_after is not None:
            body["rate_limit_cps"] = max(1, BULK_CALL_CPS_MIN)
        if retry_after is not None:
            body["retry_after"] = retry_after
        if extra:
            body.update(extra)
        headers = {"Retry-After": str(retry_after)} if retry_after is not None else None
        return BulkConnectOutcome(http_status=http_status, body=body, headers=headers)

    async def connect(
        self,
        *,
        account_id: str,
        client: Dict[str, Any],
        from_number: str,
        to_number: str,
        websocket_url: str,
        status_callback: Optional[str],
        custom_field: Any,
        idempotency_key: Optional[str],
        request_id: Optional[str] = None,
        tenant_id: Optional[str] = None,
        mode: Optional[str] = None,
        auth_header: Optional[str] = None,
    ) -> BulkConnectOutcome:
        request_id = request_id or str(uuid.uuid4())
        did = (from_number or "").strip()
        self._capacity.incr_metric("received")

        # Path account_id must match authenticated client_id or client_name
        client_id = str(client.get("client_id") or "").strip()
        client_name = str(client.get("client_name") or "").strip()
        account = (account_id or "").strip()
        if account not in {client_id, client_name}:
            self._capacity.incr_metric("invalid")
            return self._error(
                403,
                LK300,
                "account_mismatch",
                "Path account_id does not match authenticated client.",
                request_id,
                did=did,
            )

        # Tenant from convoxccs_bulk_api_clients (via token) — required for
        # live_calls / call_details / recordings / reports (never NULL/unknown).
        tenant_id = str(tenant_id or client.get("tenant_id") or "").strip() or None
        if not tenant_id:
            self._capacity.incr_metric("invalid")
            return self._error(
                401,
                LK300,
                "tenant_required",
                "Bulk API client has no tenant_id. Set tenant_id on convoxccs_bulk_api_clients.",
                request_id,
                did=did,
            )

        # Idempotency: claim key early so concurrent duplicates cannot double-dial
        idem_claimed = False
        try:
            if idempotency_key:
                existing = self._capacity.check_idempotency(idempotency_key)
                if existing:
                    self._capacity.incr_metric("duplicate_request")
                    logger.info(
                        "bulk-connect duplicate request_id=%s idempotency_key=%s",
                        request_id,
                        idempotency_key,
                    )
                    return self._error(
                        409,
                        LK109,
                        "duplicate_request",
                        "Duplicate Idempotency-Key; request already processed successfully.",
                        request_id,
                        did=did,
                        extra={"prior_request_id": existing.get("request_id")},
                    )
                idem_claimed = self._capacity.claim_idempotency(idempotency_key, request_id)
                if not idem_claimed:
                    self._capacity.incr_metric("duplicate_request")
                    return self._error(
                        409,
                        LK109,
                        "duplicate_request",
                        "Duplicate Idempotency-Key; request already processed successfully.",
                        request_id,
                        did=did,
                    )
        except RedisUnavailableError:
            self._capacity.incr_metric("redis_unavailable")
            return self._error(
                503,
                LK300,
                "redis_unavailable",
                "Redis unavailable; cannot process bulk-connect request.",
                request_id,
                did=did,
            )

        def _fail(outcome: BulkConnectOutcome) -> BulkConnectOutcome:
            if idem_claimed and idempotency_key:
                self._capacity.clear_idempotency(idempotency_key)
            return outcome

        # DID → trunk (MariaDB convoxccs_trunks.channels)
        try:
            trunk = await self._trunks.find_trunk_by_did_any_status(
                did, tenant_id=tenant_id
            )
        except TrunkDatabaseUnavailable:
            self._capacity.incr_metric("database_unavailable")
            return _fail(
                self._error(
                    503,
                    LK108,
                    "database_unavailable",
                    "Database unavailable while resolving DID/trunk.",
                    request_id,
                    did=did,
                )
            )

        if trunk is None:
            self._capacity.incr_metric("did_not_found")
            return _fail(
                self._error(
                    404,
                    LK108,
                    "did_not_found",
                    "DID not found on any trunk.",
                    request_id,
                    did=did,
                )
            )

        trunk_id = int(trunk.get("trunk_id"))
        trunk_status = str(trunk.get("status") or "").strip().lower()
        if trunk_status != "active":
            self._capacity.incr_metric("trunk_inactive")
            return _fail(
                self._error(
                    404,
                    LK108,
                    "trunk_inactive",
                    "Trunk for DID is inactive.",
                    request_id,
                    did=did,
                    trunk_id=trunk_id,
                )
            )

        try:
            capacity = int(trunk.get("channels") or 0)
        except (TypeError, ValueError):
            capacity = 0

        logger.info(
            "bulk-connect request_id=%s did=%s trunk_id=%s channels=%s",
            request_id,
            did,
            trunk_id,
            capacity,
        )

        rate_limit_cps = self._resolve_rate_limit_cps(capacity)
        cps_bucket = f"{self._cps_bucket_prefix}:{trunk_id}"

        # CPS (separate from channel capacity; limit derived from total channels)
        try:
            cps_result = self._redis.try_acquire_cps_token(
                max_cps=rate_limit_cps, bucket_key=cps_bucket
            )
        except Exception:
            cps_result = "redis_unavailable"

        logger.info(
            "bulk-connect request_id=%s cps_decision=%s rate_limit_cps=%s trunk_id=%s bucket=%s",
            request_id,
            cps_result,
            rate_limit_cps,
            trunk_id,
            cps_bucket,
        )

        if cps_result == "redis_unavailable":
            self._capacity.incr_metric("redis_unavailable")
            return _fail(
                self._error(
                    503,
                    LK300,
                    "redis_unavailable",
                    "Redis unavailable; cannot process bulk-connect request.",
                    request_id,
                    did=did,
                    trunk_id=trunk_id,
                    total_channel_capacity=capacity,
                )
            )
        if cps_result == "rate_limited":
            self._capacity.incr_metric("rate_limited")
            return _fail(
                self._error(
                    429,
                    LK106,
                    "rate_limit_exceeded",
                    "Calls-per-second rate limit exceeded.",
                    request_id,
                    did=did,
                    trunk_id=trunk_id,
                    total_channel_capacity=capacity,
                    retry_after=1,
                )
            )

        # Atomic channel reservation
        try:
            reservation = self._capacity.reserve(trunk_id, capacity)
        except RedisUnavailableError:
            self._capacity.incr_metric("redis_unavailable")
            return _fail(
                self._error(
                    503,
                    LK300,
                    "redis_unavailable",
                    "Redis unavailable; cannot reserve channel capacity.",
                    request_id,
                    did=did,
                    trunk_id=trunk_id,
                    total_channel_capacity=capacity,
                )
            )

        logger.info(
            "bulk-connect request_id=%s reservation_ok=%s active=%s reserved=%s",
            request_id,
            reservation.success,
            reservation.active_calls,
            reservation.reserved_slots,
        )

        if not reservation.success:
            self._capacity.incr_metric("capacity_rejected")
            return _fail(
                self._error(
                    503,
                    LK107,
                    "channel_capacity_exhausted",
                    "No trunk channels available.",
                    request_id,
                    did=did,
                    trunk_id=trunk_id,
                    total_channel_capacity=capacity,
                    active_calls=reservation.active_calls,
                    available_channels=reservation.available_channels,
                )
            )

        reservation_id = reservation.reservation_id
        assert reservation_id is not None

        custom_field_dict = _custom_field_as_dict(custom_field)
        try:
            resolved_websocket_url, custom_field_dict, websocket_headers = (
                await resolve_bulk_connect_websocket(
                    websocket_url,
                    from_number=from_number,
                    to_number=to_number,
                    tenant_id=tenant_id,
                    account_id=account or client_id,
                    custom_field=custom_field_dict,
                )
            )
        except Exception as exc:
            self._capacity.release_reservation(trunk_id, reservation_id)
            logger.error(
                "bulk-connect vendor resolve failed request_id=%s: %s",
                request_id,
                exc,
                exc_info=True,
            )
            return _fail(
                self._error(
                    500,
                    LK300,
                    "vendor_resolve_failed",
                    "Could not fill the vendor WebSocket URL.",
                    request_id,
                    did=did,
                    trunk_id=trunk_id,
                    total_channel_capacity=capacity,
                )
            )
        if "{{" in (resolved_websocket_url or ""):
            self._capacity.release_reservation(trunk_id, reservation_id)
            logger.error(
                "bulk-connect request_id=%s websocket placeholders were not resolved: %s",
                request_id,
                resolved_websocket_url,
            )
            return _fail(
                self._error(
                    400,
                    LK300,
                    "vendor_params_unresolved",
                    "Vendor WebSocket variables were not filled. Check client id, config id, and unique id on the vendor.",
                    request_id,
                    did=did,
                    trunk_id=trunk_id,
                    total_channel_capacity=capacity,
                )
            )
        if resolved_websocket_url != (websocket_url or "").strip():
            logger.info(
                "bulk-connect request_id=%s websocket_url prepared: %s -> %s",
                request_id,
                websocket_url,
                resolved_websocket_url,
            )

        # Async dial path: enqueue for bulk_dial_worker (not campaign dialer).
        # API returns quickly with Status=queued; worker calls initiate_call later.
        from datetime import datetime, timezone

        from services.bulk_dial_queue_service import get_bulk_dial_queue_service

        call_sid = str(uuid.uuid4())
        resolved_client = account or client_name or client_id
        timestamp = datetime.now(timezone.utc).isoformat()
        call_info = {
            "Sid": call_sid,
            "DateCreated": timestamp,
            "DateUpdated": timestamp,
            "AccountSid": resolved_client,
            "To": to_number,
            "From": from_number,
            "Status": "queued",
            "StartTime": timestamp,
            "EndTime": None,
            "Duration": None,
            "Direction": "outbound-api",
            "Uri": f"/api/v1/Accounts/{resolved_client}/Calls/{call_sid}",
            "RecordingUrl": None,
            "custom_field": custom_field_dict,
        }

        dial_job = {
            "call_sid": call_sid,
            "client_id": resolved_client,
            "from_number": from_number,
            "to_number": to_number,
            "websocket_url": resolved_websocket_url,
            "status_callback": status_callback,
            "custom_field": custom_field_dict,
            "websocket_headers": websocket_headers,
            "tenant_id": tenant_id,
            "mode": mode or "livekit",
            "auth_header": auth_header,
            "trunk_id": trunk_id,
            "reservation_id": reservation_id,
            "request_id": request_id,
        }

        queue = get_bulk_dial_queue_service()
        if not queue.enqueue(dial_job):
            self._capacity.release_reservation(trunk_id, reservation_id)
            self._capacity.incr_metric("queue_full")
            return _fail(
                self._error(
                    503,
                    LK300,
                    "dial_queue_full",
                    "Bulk dial queue is full; try again later.",
                    request_id,
                    did=did,
                    trunk_id=trunk_id,
                    total_channel_capacity=capacity,
                    retry_after=2,
                )
            )

        # Persist queued row so Dashboard Live Calls shows Status=queued
        # before the dial worker promotes it to initiated.
        try:
            from repositories.call_repository import CallRepository

            custom_for_live = dict(custom_field_dict or {})
            if tenant_id:
                custom_for_live.setdefault("tenant_id", str(tenant_id))
            custom_for_live.setdefault("media_mode", mode or "livekit")
            await CallRepository().create_live_call(
                call_sid=call_sid,
                client_id=resolved_client,
                campaign_id=None,
                from_number=from_number,
                to_number=to_number,
                websocket_url=resolved_websocket_url,
                status_callback_url=status_callback,
                custom_fields=custom_for_live,
                call_status="queued",
                room_name=None,
                trunk_id=trunk_id,
                server_id=None,
                tenant_id=tenant_id,
                user_id=None,
                website_call=False,
            )
        except Exception as live_err:
            logger.warning(
                "bulk-connect queued live_calls insert failed call_sid=%s: %s",
                call_sid,
                live_err,
            )

        try:
            confirmed = self._capacity.confirm(trunk_id, reservation_id, call_sid)
            active = confirmed.active_calls
            reserved = confirmed.reserved_slots
            available = max(0, capacity - active - reserved)
        except RedisUnavailableError:
            # Job already queued; keep reservation best-effort and continue
            self._capacity.release_reservation(trunk_id, reservation_id)
            active = reservation.active_calls + 1
            available = max(0, capacity - active)

        # Store billing auth for hangup debit (same as sync connect path)
        if auth_header and call_sid:
            try:
                from services.voicebot_pricing import store_call_auth

                store_call_auth(call_sid, auth_header)
            except Exception as billing_err:
                logger.warning(
                    "bulk-connect store_call_auth failed call_sid=%s: %s",
                    call_sid,
                    billing_err,
                )

        # StatusCallback: notify "queued" immediately (later: initiated/answered/completed via dial path)
        if status_callback and call_sid:
            try:
                import asyncio

                from services.webhook_service import WebhookService

                asyncio.create_task(
                    WebhookService().send_webhook(
                        webhook_url=status_callback,
                        call_sid=call_sid,
                        account_sid=resolved_client,
                        from_number=from_number,
                        to_number=to_number,
                        status="queued",
                        reason="call_queued",
                        custom_field=custom_field_dict,
                        call_type="OUTBOUND",
                    )
                )
            except Exception as wh_err:
                logger.warning(
                    "bulk-connect queued webhook schedule failed call_sid=%s: %s",
                    call_sid,
                    wh_err,
                )

        self._capacity.incr_metric("accepted")
        self._capacity.incr_metric("queued")

        body = {
            "status_code": LK001,
            "status": "queued",
            "reason": "call_queued",
            "message": "Call queued for dialing.",
            "request_id": request_id,
            "did": did,
            "trunk_id": trunk_id,
            "total_channel_capacity": capacity,
            "active_calls": active,
            "available_channels": available,
            "rate_limit_cps": rate_limit_cps,
            "queue_depth": queue.depth(),
            "Calls": call_info,
        }

        if idempotency_key:
            self._capacity.complete_idempotency(
                idempotency_key,
                {"request_id": request_id, "call_sid": call_sid, "status": "queued"},
            )

        logger.info(
            "bulk-connect queued request_id=%s call_sid=%s trunk_id=%s queue_depth=%s",
            request_id,
            call_sid,
            trunk_id,
            body.get("queue_depth"),
        )
        return BulkConnectOutcome(http_status=200, body=body)


_bulk_connect_service: Optional[BulkCallConnectService] = None


def get_bulk_call_connect_service() -> BulkCallConnectService:
    global _bulk_connect_service
    if _bulk_connect_service is None:
        _bulk_connect_service = BulkCallConnectService()
    return _bulk_connect_service
