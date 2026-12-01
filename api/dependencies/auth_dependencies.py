"""
Authentication Dependencies for FastAPI
Static API key authentication for protected endpoints
"""

import logging
import uuid
import json
from typing import Optional
from fastapi import Depends, HTTPException, status, Header, Request
from services.auth_service import LocalAccessTokenExpired, get_auth_service
from services.token_service import TokenService
from repositories.api_request_repository import ApiRequestRepository
from repositories.token_repository import TokenRepository

logger = logging.getLogger(__name__)


async def get_authenticated_client(
    request: Request,
    authorization: Optional[str] = Header(None, alias="Authorization"),
) -> dict:
    """
    Authenticate Bearer token for /Calls/bulk-connect.

    Accepts tokens from:
      1) POST /api/v1/auth/external/login  (vendor Basic Auth → 24h JWT)
      2) POST /api/v1/auth/login           (local client_id + password JWT)

    Does NOT accept ConVox/CPaaS org SSO tokens.
    """
    token = None
    if authorization:
        parts = authorization.split()
        if len(parts) == 2 and parts[0].lower() == "bearer":
            token = parts[1].strip() or None

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=(
                "Authorization required. Provide Authorization: Bearer <access_token> "
                "from POST /api/v1/auth/external/login (or /api/v1/auth/login)."
            ),
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Prefer external vendor token first, then local /auth/login JWT.
    client = None
    try:
        client = get_auth_service().verify_external_access_token(token)
    except Exception as exc:
        logger.debug("External token verify skipped: %s", exc)

    if not client:
        try:
            client = get_auth_service().verify_access_token(token)
        except LocalAccessTokenExpired:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Access token expired. Call POST /api/v1/auth/external/login again.",
                headers={"WWW-Authenticate": "Bearer"},
            )

    if not client:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=(
                "Invalid access token. Use a token from POST /api/v1/auth/external/login "
                "(Basic Auth) or POST /api/v1/auth/login."
            ),
            headers={"WWW-Authenticate": "Bearer"},
        )

    request.state.access_token = token
    request.state.client_id = client.get("client_id")
    request.state.client_name = client.get("client_name")
    request.state.tenant_id = client.get("tenant_id")
    return client

# Global repository instance
_api_request_repo = None

def get_api_request_repo():
    global _api_request_repo
    if _api_request_repo is None:
        _api_request_repo = ApiRequestRepository()
    return _api_request_repo


async def verify_api_key(
    request: Request,
    authorization: Optional[str] = Header(None, alias="Authorization", description="Bearer access token"),
    user_access_token: Optional[str] = Header(None, alias="user_access_token", description="Access token for authentication"),
    user_refresh_token: Optional[str] = Header(None, alias="user_refresh_token", description="Refresh token for authentication"),
    module_id: Optional[str] = Header(None, alias="module_id", description="Module id for token validation"),
) -> dict:
   
    request_id = str(uuid.uuid4())
    client_id = "unknown"
    client_name_from_url = None
    
    try:
        # Extract client_name from path if available
        # Path format: /api/v1/Accounts/{account_name}/Calls/connect
        # The account_name in URL corresponds to client_name in database
        try:
            path_parts = request.url.path.split('/')
            if 'Accounts' in path_parts:
                accounts_index = path_parts.index('Accounts')
                if accounts_index + 1 < len(path_parts):
                    client_name_from_url = path_parts[accounts_index + 1]
        except:
            pass
        
        # Also try path_params as fallback
        try:
            if hasattr(request, 'path_params') and request.path_params and 'account_id' in request.path_params:
                client_name_from_url = request.path_params.get('account_id', client_name_from_url)
        except:
            pass
        
        # Look up client_id by client_name if we extracted a name from URL
        if client_name_from_url:
            try:
                from repositories.query_builder import get_query_builder
                qb = get_query_builder()
                results = qb.execute_query(
                    'select',
                    'convoxccs_client_details',
                    columns=['client_id'],
                    where={'client_name': client_name_from_url},
                    limit=1
                )
                if results:
                    client_id = results[0]['client_id']
            except Exception as e:
                logger.debug(f"Could not lookup client by name '{client_name_from_url}': {e}")
                pass  # Keep client_id as "unknown"

        token = None
        token_source = None
        if authorization:
            parts = authorization.split()
            if len(parts) == 2 and parts[0].lower() == "bearer":
                token = parts[1].strip()
                token_source = "access_token"
        if not token and user_access_token:
            token = user_access_token
            token_source = "access_token"

        if not token:
            if client_id and client_id != "unknown":
                try:
                    await get_api_request_repo().create_api_request_log(
                        request_id=request_id,
                        call_sid=None,
                        client_id=client_id,
                        endpoint=str(request.url.path),
                        method=request.method,
                        request_payload={},
                        response_code=401
                    )
                except Exception as e:
                    logger.debug(f"Could not log API request: {e}")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authorization required. Provide Authorization Bearer token or user_access_token header.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        
        # Validate access token against auth service; refresh if invalid
        module_id_val = module_id or request.cookies.get("module_id") or "1"
        refresh_token_val = user_refresh_token or request.cookies.get("user_refresh_token")
        token_service = TokenService()
        valid, new_token = await token_service.validate_or_refresh(module_id_val, token, refresh_token_val)
        if not valid:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired access token.",
                headers={"WWW-Authenticate": "Bearer"},
            )
        if new_token:
            token = new_token
            request.state.new_access_token = new_token

        logger.info("Access token received: %s", token)
        module_id_val = module_id_val or "1"
        token_repo = TokenRepository()
        token_row = token_repo.get_by_module_id(module_id_val)
        if token_row:
            request.state.tenant_id = token_row.get("tenant_id")
            request.state.user_id = token_row.get("user_id")

        client_info = {
            "client_id": client_id if client_id and client_id != "unknown" else "unknown",
            "client_name": client_name_from_url or "unknown",
            "token_expires_at": None,
        }
        
        # Store request_id and client_id in request state for later use
        request.state.request_id = request_id
        request.state.client_id = client_info['client_id']
        request.state.access_token = token
        request.state.token_source = token_source
        
        return client_info
        
    except HTTPException:
        # Re-raise HTTP exceptions
        raise
    except Exception as e:
        # Log any unexpected errors
        logger.error(f"Error in verify_api_key: {e}", exc_info=True)
        if client_id and client_id != "unknown":
            try:
                await get_api_request_repo().create_api_request_log(
                    request_id=request_id,
                    call_sid=None,
                    client_id=client_id,
                    endpoint=request.url.path if hasattr(request, 'url') else 'unknown',
                    method=request.method if hasattr(request, 'method') else 'unknown',
                    request_payload=request_payload if 'request_payload' in locals() else {},
                    response_code=500
                )
            except Exception as log_error:
                logger.debug(f"Could not log API request: {log_error}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Internal server error during authentication"
        )
