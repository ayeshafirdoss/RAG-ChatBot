"""Tenant APIs that issue website keys. These do not replace the portal chatbot routes."""
import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse

from api.dependencies.tenant_dependencies import require_tenant_id
from api.models.chatbot_embed_models import (
    ChatbotEmbedKeyCreateRequest,
    ChatbotEmbedKeyUpdateRequest,
)
from services.chatbot_embed_service import ChatbotEmbedService

logger = logging.getLogger(__name__)
router = APIRouter(dependencies=[Depends(require_tenant_id)])
embed_service = ChatbotEmbedService()


@router.post("/api/chatbot-embed/keys", tags=["Chatbot Embed"])
async def create_embed_key(
    payload: ChatbotEmbedKeyCreateRequest,
    tenant_id: str = Depends(require_tenant_id),
):
    """Create a publishable key for one bot. The full key is returned only here."""
    try:
        created = embed_service.create_key(
            tenant_id=tenant_id,
            bot_id=payload.bot_id,
            label=payload.label,
            allowed_origins=payload.allowed_origins,
            rate_limit_per_minute=payload.rate_limit_per_minute,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    public_key = created.get("public_key")
    return JSONResponse(
        status_code=201,
        content={
            "status": "ok",
            "result": created,
            "usage": {
                "config": f"/api/public/chatbot/{public_key}/config",
                "chat": f"/api/public/chatbot/{public_key}/chat",
                "voice": f"/api/public/chatbot/{public_key}/voice",
                "close": f"/api/public/chatbot/{public_key}/session/close",
            },
        },
    )


@router.get("/api/chatbot-embed/keys", tags=["Chatbot Embed"])
async def list_embed_keys(
    bot_id: Optional[int] = Query(None, ge=1),
    tenant_id: str = Depends(require_tenant_id),
):
    """List keys for this tenant. Full keys are not stored and are not returned."""
    rows = embed_service.list_keys(tenant_id, bot_id)
    return JSONResponse(status_code=200, content={"status": "ok", "result": rows})


@router.patch("/api/chatbot-embed/keys/{key_id}", tags=["Chatbot Embed"])
async def update_embed_key(
    key_id: int,
    payload: ChatbotEmbedKeyUpdateRequest,
    tenant_id: str = Depends(require_tenant_id),
):
    """Change allowed websites, the rate limit, the label, or disable the key."""
    if payload.model_fields_set == set():
        raise HTTPException(status_code=400, detail="No fields to update")
    try:
        updated = embed_service.update_key(
            tenant_id=tenant_id,
            key_id=key_id,
            label=payload.label,
            allowed_origins=payload.allowed_origins,
            enabled=payload.enabled,
            rate_limit_per_minute=payload.rate_limit_per_minute,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return JSONResponse(status_code=200, content={"status": "ok", "result": updated})


@router.delete("/api/chatbot-embed/keys/{key_id}", tags=["Chatbot Embed"])
async def delete_embed_key(
    key_id: int,
    tenant_id: str = Depends(require_tenant_id),
):
    embed_service.delete_key(tenant_id=tenant_id, key_id=key_id)
    return JSONResponse(status_code=200, content={"status": "ok"})
