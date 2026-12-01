"""
Scoped talk keys for external websites (multi-user fraud controls).

Admin (Bearer JWT):
  POST/GET/PATCH/DELETE /api/v1/ws-talk-embed/keys

Public:
  POST /api/public/ws-talk/{public_key}/session
    Requires user_id + short-lived ticket (HMAC), OR X-Talk-Server-Secret from website backend.
"""

from __future__ import annotations

import logging
import time
from typing import Any, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from api.dependencies.tenant_dependencies import require_tenant_id
from repositories.vendor_repository import VendorRepository
from services.vendor_websocket_service import VendorWebSocketService
from services.vendor_ws_talk_service import (
    get_vendor_ws_talk_service,
    infer_protocol_from_hints,
    session_public_dict,
)
from services.ws_talk_embed_service import (
    get_ws_talk_embed_service,
    sign_user_ticket,
)

logger = logging.getLogger(__name__)

admin_router = APIRouter(dependencies=[Depends(require_tenant_id)], tags=["WS Talk Embed"])
public_router = APIRouter(tags=["Public WS Talk"])

embed_service = get_ws_talk_embed_service()
talk_service = get_vendor_ws_talk_service()
vendor_repo = VendorRepository()
vendor_ws_service = VendorWebSocketService()


class TalkKeyCreateRequest(BaseModel):
    vendor_id: Optional[int] = Field(None, description="Lock key to one vendor (recommended)")
    label: str = Field("", max_length=128)
    allowed_origins: List[str] = Field(..., min_length=1)
    rate_limit_per_minute: int = Field(5, ge=1, le=60)
    max_concurrent: int = Field(2, ge=1, le=50)
    daily_quota: int = Field(50, ge=1, le=10000)
    max_duration_sec: int = Field(300, ge=30, le=3600)
    require_user_ticket: bool = Field(
        True, description="Require HMAC user ticket (recommended for multi-user sites)"
    )
    per_user_daily_quota: int = Field(5, ge=1, le=1000)
    per_user_concurrent: int = Field(1, ge=1, le=5)


class TalkKeyUpdateRequest(BaseModel):
    label: Optional[str] = Field(None, max_length=128)
    allowed_origins: Optional[List[str]] = None
    enabled: Optional[bool] = None
    rate_limit_per_minute: Optional[int] = Field(None, ge=1, le=60)
    max_concurrent: Optional[int] = Field(None, ge=1, le=50)
    daily_quota: Optional[int] = Field(None, ge=1, le=10000)
    max_duration_sec: Optional[int] = Field(None, ge=30, le=3600)
    vendor_id: Optional[int] = None
    clear_vendor: bool = False
    require_user_ticket: Optional[bool] = None
    per_user_daily_quota: Optional[int] = Field(None, ge=1, le=1000)
    per_user_concurrent: Optional[int] = Field(None, ge=1, le=5)


class PublicTalkSessionRequest(BaseModel):
    user_id: str = Field(..., min_length=1, max_length=128, description="Your website's logged-in user id")
    From: Optional[str] = "1000"
    To: Optional[str] = "2000"
    websocket_url: Optional[str] = Field(
        None,
        description="Only when talk key has no vendor_id lock",
    )
    ticket_exp: Optional[int] = Field(None, description="Unix expiry for user ticket (<= 120s ahead)")
    ticket_sig: Optional[str] = Field(None, description="HMAC-SHA256(signing_secret, user_id|exp)")


@admin_router.post("/api/v1/ws-talk-embed/keys")
async def create_talk_key(
    payload: TalkKeyCreateRequest,
    tenant_id: str = Depends(require_tenant_id),
):
    try:
        created = await embed_service.create_key(
            tenant_id=tenant_id,
            vendor_id=payload.vendor_id,
            label=payload.label,
            allowed_origins=payload.allowed_origins,
            rate_limit_per_minute=payload.rate_limit_per_minute,
            max_concurrent=payload.max_concurrent,
            daily_quota=payload.daily_quota,
            max_duration_sec=payload.max_duration_sec,
            require_user_ticket=payload.require_user_ticket,
            per_user_daily_quota=payload.per_user_daily_quota,
            per_user_concurrent=payload.per_user_concurrent,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    public_key = created.get("public_key")
    signing_secret = created.get("signing_secret")
    return JSONResponse(
        status_code=201,
        content={
            "status": "ok",
            "result": created,
            "usage": {
                "public_session": f"/api/public/ws-talk/{public_key}/session",
                "note": (
                    "Save public_key + signing_secret ONCE on your website backend. "
                    "Never put signing_secret in browser JS. Mint a short ticket per logged-in user."
                ),
                "ticket_formula": "HMAC_SHA256(signing_secret, f'{user_id}|{exp}')",
                "ticket_example_exp": int(time.time()) + 60,
                "server_proxy_header": "X-Talk-Server-Secret: <signing_secret>",
            },
            "secrets_once": {
                "public_key": public_key,
                "signing_secret": signing_secret,
            },
        },
    )


@admin_router.get("/api/v1/ws-talk-embed/keys")
async def list_talk_keys(
    vendor_id: Optional[int] = Query(None, ge=1),
    tenant_id: str = Depends(require_tenant_id),
):
    rows = embed_service.list_keys(tenant_id, vendor_id)
    return {"status": "ok", "result": rows}


@admin_router.patch("/api/v1/ws-talk-embed/keys/{key_id}")
async def update_talk_key(
    key_id: int,
    payload: TalkKeyUpdateRequest,
    tenant_id: str = Depends(require_tenant_id),
):
    if not payload.model_fields_set:
        raise HTTPException(status_code=400, detail="No fields to update")
    try:
        updated = await embed_service.update_key(
            tenant_id=tenant_id,
            key_id=key_id,
            label=payload.label,
            allowed_origins=payload.allowed_origins,
            enabled=payload.enabled,
            rate_limit_per_minute=payload.rate_limit_per_minute,
            max_concurrent=payload.max_concurrent,
            daily_quota=payload.daily_quota,
            max_duration_sec=payload.max_duration_sec,
            vendor_id=payload.vendor_id,
            clear_vendor=payload.clear_vendor,
            require_user_ticket=payload.require_user_ticket,
            per_user_daily_quota=payload.per_user_daily_quota,
            per_user_concurrent=payload.per_user_concurrent,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": "ok", "result": updated}


@admin_router.delete("/api/v1/ws-talk-embed/keys/{key_id}")
async def delete_talk_key(
    key_id: int,
    tenant_id: str = Depends(require_tenant_id),
):
    embed_service.delete_key(tenant_id=tenant_id, key_id=key_id)
    return {"status": "ok"}


@public_router.post("/api/public/ws-talk/{public_key}/session")
async def public_create_talk_session(
    public_key: str,
    body: PublicTalkSessionRequest,
    request: Request,
):
    """
    Create a talk session for one website user.

    Fraud controls:
      - user_id required
      - HMAC ticket (minted by website backend) OR X-Talk-Server-Secret
      - per-user concurrent/daily + site/IP caps
    """
    record = await embed_service.authorize_public(
        public_key,
        request,
        user_id=body.user_id,
        ticket_exp=body.ticket_exp,
        ticket_sig=body.ticket_sig,
    )
    user_id = str(record["auth_user_id"])
    lease_id = embed_service.reserve_concurrent(record, user_id=user_id)

    tenant_id = str(record["tenant_id"])
    vendor_id = record.get("vendor_id")
    from_number = (body.From or "1000").strip() or "1000"
    to_number = (body.To or "2000").strip() or "2000"
    max_duration = int(record.get("max_duration_sec") or 300)

    try:
        if vendor_id is not None:
            vendor = await vendor_repo.get_vendor(int(vendor_id), tenant_id=tenant_id)
            if not vendor:
                raise HTTPException(status_code=404, detail="Vendor not found")
            resolved = await vendor_ws_service.resolve_vendor_connection(
                vendor,
                call_context={
                    "from": from_number,
                    "to": to_number,
                    "tenant_id": tenant_id,
                    "vendor_id": str(vendor_id),
                    "call_sid": "ws-talk-public",
                    "external_user_id": user_id,
                },
            )
            protocol = infer_protocol_from_hints(resolved.protocol_mode, resolved.websocket_url)
            session = talk_service.create_session(
                websocket_url=resolved.websocket_url,
                websocket_headers=resolved.websocket_headers or {},
                protocol=protocol,
                wire_encoding=resolved.media_encoding or resolved.bot_media_encoding,
                wire_sample_rate=None,
                from_number=from_number,
                to_number=to_number,
                custom_parameters={
                    **(resolved.custom_field or {}),
                    "embed_key_id": record["id"],
                    "embed_lease_id": lease_id,
                    "max_duration_sec": max_duration,
                    "external_user_id": user_id,
                },
                vendor_id=int(vendor_id),
                tenant_id=tenant_id,
            )
        else:
            raw_url = (body.websocket_url or "").strip()
            if not raw_url:
                raise HTTPException(
                    status_code=400,
                    detail="websocket_url required when talk key has no vendor_id",
                )
            if raw_url.lower().startswith(("http://", "https://")):
                from services.ws_health_service import _resolve_http_to_ws

                raw_url, _ = await _resolve_http_to_ws(raw_url, None)
            protocol = infer_protocol_from_hints(None, raw_url)
            session = talk_service.create_session(
                websocket_url=raw_url,
                protocol=protocol,
                from_number=from_number,
                to_number=to_number,
                custom_parameters={
                    "embed_key_id": record["id"],
                    "embed_lease_id": lease_id,
                    "max_duration_sec": max_duration,
                    "external_user_id": user_id,
                },
                tenant_id=tenant_id,
            )
    except HTTPException:
        embed_service.release_concurrent(int(record["id"]), lease_id)
        raise
    except ValueError as exc:
        embed_service.release_concurrent(int(record["id"]), lease_id)
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        embed_service.release_concurrent(int(record["id"]), lease_id)
        logger.warning("public ws-talk session failed: %s", exc)
        raise HTTPException(status_code=502, detail="Failed to open talk session") from exc

    return {
        "status": "ok",
        "message": "Talk session ready. Connect to ws_path.",
        **session_public_dict(session),
        "resolved_websocket_url": session.websocket_url,
        "recording_enabled": True,
        "max_duration_sec": max_duration,
        "user_id": user_id,
        "limits": {
            "rate_limit_per_minute": record.get("rate_limit_per_minute"),
            "max_concurrent": record.get("max_concurrent"),
            "daily_quota": record.get("daily_quota"),
            "per_user_daily_quota": record.get("per_user_daily_quota"),
            "per_user_concurrent": record.get("per_user_concurrent"),
        },
    }


# Keep sign helper import used by docs/tests
_ = sign_user_ticket
