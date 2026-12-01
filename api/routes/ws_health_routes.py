"""Authenticated WebSocket health check for support."""

from fastapi import APIRouter, Depends, HTTPException
from typing import Optional

from pydantic import BaseModel, Field

from api.dependencies.tenant_dependencies import get_tenant_context

router = APIRouter(dependencies=[Depends(get_tenant_context)])


class WsHealthRequest(BaseModel):
    url: str = Field(..., min_length=8, max_length=2000)
    authorization: Optional[str] = None
    include_media: bool = True


@router.post("/api/v1/ws-health", tags=["Health"])
async def check_ws_health(body: WsHealthRequest):
    from services.ws_health_service import run_ws_health

    try:
        return await run_ws_health(
            body.url,
            authorization=body.authorization,
            include_media=body.include_media,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
