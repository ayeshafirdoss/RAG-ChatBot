"""API key authentication for mall/integration endpoints."""

import logging
import os
from typing import Optional

from fastapi import Header, HTTPException, Request, status

from services.auth_service import get_auth_service

logger = logging.getLogger(__name__)


def _resolve_api_key(
    x_api_key: Optional[str],
    authorization: Optional[str],
) -> str:
    api_key = (x_api_key or "").strip()
    if not api_key and authorization:
        parts = authorization.split()
        if len(parts) == 2 and parts[0].lower() in {"bearer", "apikey"}:
            api_key = parts[1].strip()
    return api_key


async def get_mall_api_client(
    request: Request,
    x_api_key: Optional[str] = Header(
        None,
        alias="X-Api-Key",
        description="Mall platform API key",
    ),
    authorization: Optional[str] = Header(
        None,
        alias="Authorization",
        description="Optional Bearer API key",
    ),
) -> dict:
    """
    Validate mall platform API key.

  Uses X-Api-Key by default. Falls back to MALL_ONBOARDING_API_KEY env when set,
  otherwise validates against convoxccs_client_details.api_key.
    """
    api_key = _resolve_api_key(x_api_key, authorization)
    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="X-Api-Key header is required.",
        )

    mall_platform_key = (os.getenv("MALL_ONBOARDING_API_KEY") or "").strip()
    if mall_platform_key and api_key == mall_platform_key:
        client = {
            "client_id": (os.getenv("MALL_DEFAULT_CLIENT_ID") or "mall").strip(),
            "client_name": "voicebot-mall",
            "tenant_id": (os.getenv("MALL_DEFAULT_TENANT_ID") or "").strip() or None,
            "api_key": api_key,
            "auth_source": "mall_platform_key",
        }
        request.state.client_id = client["client_id"]
        request.state.tenant_id = client.get("tenant_id")
        request.state.api_key_client = client
        return client

    client = get_auth_service().get_client_by_api_key(api_key)
    if not client:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or inactive API key.",
        )

    client["auth_source"] = "client_api_key"
    request.state.client_id = client.get("client_id")
    request.state.tenant_id = client.get("tenant_id")
    request.state.api_key_client = client
    return client
