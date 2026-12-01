"""
User authentication via local login JWT or ConVox token-status-org.
Use Depends(get_authenticated_user) on routes that require a tenant identity.
"""

import logging
from typing import Optional

from fastapi import Header, HTTPException, Query, Request, status

from api.models.user_context import UserContext
from services.auth_service import LocalAccessTokenExpired, get_auth_service
from services.token_service import TokenService
from repositories.tenant_repository import TenantRepository

logger = logging.getLogger(__name__)


def _extract_bearer_token(
    authorization: Optional[str],
    user_access_token: Optional[str],
    query_access_token: Optional[str] = None,
) -> Optional[str]:
    token = None
    if authorization:
        parts = authorization.split()
        if len(parts) == 2 and parts[0].lower() == "bearer":
            token = parts[1].strip() or None
    if not token and user_access_token:
        token = user_access_token.strip() or None
    if not token and query_access_token:
        token = query_access_token.strip() or None
    return token


def _context_from_local_client(
    request: Request,
    token: str,
    module_id_val: str,
    client: dict,
) -> UserContext:
    """Build tenant context from /api/v1/auth/login JWT + client_details."""
    client_id = str(client.get("client_id") or "").strip() or None
    tenant_id = str(client.get("tenant_id") or "").strip() or None
    calling_feature = client.get("calling_feature")
    user_id = client_id or "local-client"

    request.state.access_token = token
    request.state.tenant_id = tenant_id
    request.state.user_id = user_id
    request.state.module_id = str(module_id_val)
    request.state.client_id = client_id
    request.state.calling_feature = calling_feature

    return UserContext(
        user_id=user_id,
        module_id=str(module_id_val),
        tenant_id=tenant_id,
        client_id=client_id,
        calling_feature=calling_feature,
        user_email=client.get("contact_email"),
        active=True,
        access_token=token,
    )


async def _authenticate_request(
    request: Request,
    token: str,
    module_id_val: str,
    refresh_token_val: Optional[str],
) -> UserContext:
    try:
        local_client = get_auth_service().verify_access_token(token)
    except LocalAccessTokenExpired:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Access token expired. Call POST /api/v1/auth/login again.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if local_client:
        logger.info(
            "Authenticated local client JWT client_id=%s tenant_id=%s module_id=%s",
            local_client.get("client_id"),
            local_client.get("tenant_id"),
            module_id_val,
        )
        return _context_from_local_client(request, token, module_id_val, local_client)

    token_service = TokenService()
    result = await token_service.validate_and_store(
        module_id_val,
        token,
        refresh_token_val,
    )

    if not result.get("valid"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id = result.get("user_id")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User ID not found in token response.",
        )

    access_token = result.get("access_token") or token
    if access_token != token:
        request.state.new_access_token = access_token

    request.state.access_token = access_token
    request.state.tenant_id = result.get("tenant_id")
    request.state.user_id = str(user_id)
    request.state.module_id = str(module_id_val)

    tenant_id = result.get("tenant_id")
    client_id = None
    calling_feature = None
    if tenant_id:
        try:
            # table_has_column() is memoized; clear cache so newly-added columns are recognized
            # without requiring an API restart after a DB migration.
            try:
                from repositories.tenant_scope import table_has_column
                table_has_column.cache_clear()
            except Exception:
                pass
            tenant_repo = TenantRepository()
            preferred = tenant_repo.get_primary_client_id(str(tenant_id))
            client_id, calling_feature = tenant_repo.get_client_calling_feature(str(tenant_id), preferred)
        except Exception:
            client_id = None
            calling_feature = None

    request.state.client_id = client_id
    request.state.calling_feature = calling_feature

    return UserContext(
        user_id=str(user_id),
        module_id=str(module_id_val),
        tenant_id=result.get("tenant_id"),
        client_id=client_id,
        calling_feature=calling_feature,
        user_email=result.get("user_email"),
        active=result.get("active"),
        access_token=access_token,
    )


def _resolve_module_id(request: Request, module_id: Optional[str]) -> str:
    return (
        module_id
        or request.headers.get("module_id")
        or request.cookies.get("module_id")
        or "1"
    )


def _resolve_refresh_token(request: Request, user_refresh_token: Optional[str]) -> Optional[str]:
    return (
        user_refresh_token
        or request.headers.get("user_refresh_token")
        or request.cookies.get("user_refresh_token")
    )


async def get_authenticated_user(
    request: Request,
    authorization: Optional[str] = Header(
        None,
        alias="Authorization",
        description="Bearer access token",
    ),
    user_access_token: Optional[str] = Header(
        None,
        alias="user_access_token",
        description="Access token (alternative to Authorization header)",
    ),
    user_refresh_token: Optional[str] = Header(
        None,
        alias="user_refresh_token",
        description="Refresh token when access token is expired",
    ),
    module_id: Optional[str] = Header(
        None,
        alias="module_id",
        description="ConVox module id for token-status-org",
    ),
) -> UserContext:
    """
    Accept either:
    - local JWT from POST /api/v1/auth/login (client_id + password)
    - ConVox/CPaaS access token via token-status-org
    """
    token = _extract_bearer_token(authorization, user_access_token)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authorization required. Provide Authorization Bearer token or user_access_token header.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return await _authenticate_request(
        request,
        token,
        _resolve_module_id(request, module_id),
        _resolve_refresh_token(request, user_refresh_token),
    )


async def get_authenticated_user_with_query_token(
    request: Request,
    access_token: Optional[str] = Query(
        None,
        description="Access token for browser streams that cannot send headers",
    ),
    token: Optional[str] = Query(
        None,
        description="Alias for access_token (compat)",
    ),
    authorization: Optional[str] = Header(None, alias="Authorization"),
    user_access_token: Optional[str] = Header(None, alias="user_access_token"),
    user_refresh_token: Optional[str] = Header(None, alias="user_refresh_token"),
    module_id: Optional[str] = Header(None, alias="module_id"),
) -> UserContext:
    """
    Same as get_authenticated_user but also accepts access_token as a query param.
    Used for SSE, NDJSON streams, and recording playback URLs opened directly by the browser.
    """
    resolved = _extract_bearer_token(
        authorization,
        user_access_token,
        access_token or token,
    )
    if not resolved:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authorization required. Provide Authorization Bearer token, user_access_token header, or access_token query param.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return await _authenticate_request(
        request,
        resolved,
        _resolve_module_id(request, module_id),
        _resolve_refresh_token(request, user_refresh_token),
    )
