"""
Authentication API Routes
Endpoints for API key verification
"""

import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, Depends, Request, Query
from fastapi.responses import JSONResponse
from sqlalchemy import text
from services.auth_service import get_auth_service
from api.dependencies.user_dependencies import get_authenticated_user
from api.models.user_context import UserContext
from api.models.request_models import LoginRequest, ExternalBulkClientCreateRequest
from api.constants.status_codes import LK401
from repositories.tenant_repository import TenantRepository
from repositories.query_builder import get_sqlalchemy_engine

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/api/v1/auth/verify", tags=["Authentication"])
async def verify_api_key_endpoint(user_context: UserContext = Depends(get_authenticated_user)):
    """
    Verify org access token is valid via token-status-org.
    """
    return JSONResponse(
        status_code=200,
        content={
            "status_code": 200,
            "message": "Access token is valid",
            "user_id": user_context.user_id,
            "module_id": user_context.module_id,
            "tenant_id": user_context.tenant_id,
            "user_email": user_context.user_email,
            "active": user_context.active,
            "authenticated": True,
        }
    )


@router.post("/api/v1/auth/login", tags=["Authentication"])
async def login(payload: LoginRequest):
    auth_service = get_auth_service()
    client = auth_service.authenticate_client(payload.client_id, payload.password)
    if not client:
        raise HTTPException(
            status_code=401,
            detail="Invalid username or password"
        )

    return JSONResponse(
        status_code=200,
        content={
            "status_code": 200,
            "message": "Login successful",
            "client_id": client["client_id"],
            "client_name": client["client_name"],
            "api_key": client["api_key"],
            "access_token": client["access_token"],
            "token_expires_at": client.get("token_expires_at"),
            "token_type": "Bearer",
            "rate_limit_per_second": client.get("rate_limit_per_second"),
            "contact_email": client.get("contact_email"),
            "contact_phone": client.get("contact_phone"),
            "status": client.get("status"),
            "calling_feature": client.get("calling_feature") or client.get("callingFeature") or None,
        }
    )


@router.post("/api/v1/auth/external/login", tags=["Authentication"])
async def external_login(request: Request):
    """
    Vendor/external login for /Calls/bulk-connect.

    Auth: HTTP Basic Auth using credentials from convoxccs_bulk_api_clients.
    Returns access_token + token_expires_at only (24h reusable JWT).
    """
    from services.auth_service import get_auth_service, parse_basic_auth

    authorization = request.headers.get("Authorization") or request.headers.get("authorization")
    username, _password = parse_basic_auth(authorization)
    if not username:
        raise HTTPException(
            status_code=401,
            detail="Authorization required. Use HTTP Basic Auth: Authorization: Basic base64(username:password)",
            headers={"WWW-Authenticate": 'Basic realm="bulk-api"'},
        )

    result = get_auth_service().login_external_basic(authorization)
    if not result:
        raise HTTPException(
            status_code=401,
            detail="Invalid username or password",
            headers={"WWW-Authenticate": 'Basic realm="bulk-api"'},
        )

    return JSONResponse(
        status_code=200,
        content={
            "access_token": result["access_token"],
            "token_expires_at": result.get("token_expires_at"),
        },
    )


@router.post("/api/v1/auth/external/clients", tags=["Authentication"])
async def create_external_bulk_client(
    payload: ExternalBulkClientCreateRequest,
):
    """
    Create or update credentials in convoxccs_bulk_api_clients for external login.

    No CPASS token check. Upserts by username from the request body.
    Requires username, password, tenant_id. Login later via POST /api/v1/auth/external/login.
    """
    tenant_id = (payload.tenant_id or "").strip()
    if not tenant_id:
        raise HTTPException(status_code=400, detail="tenant_id is required")

    result = get_auth_service().upsert_bulk_api_client(
        username=payload.username,
        password=payload.password,
        tenant_id=tenant_id,
        client_id=payload.client_id,
        client_name=payload.client_name,
        status=payload.status or "active",
    )
    if not result:
        raise HTTPException(status_code=500, detail="Failed to save external client credentials")

    return JSONResponse(
        status_code=200,
        content={
            "status_code": 200,
            "message": "External client saved",
            "username": result.get("username"),
            "client_id": result.get("client_id"),
            "client_name": result.get("client_name"),
            "tenant_id": result.get("tenant_id"),
            "status": result.get("status"),
        },
    )


@router.post("/api/v1/auth/prime-token", tags=["Authentication"])
async def prime_token(
    request: Request,
    debug: Optional[int] = Query(0, description="Set to 1 to include debug fields"),
):
    """
    Validate current access token, refresh if needed, and store identity in DB.
    Expects headers:
      - Authorization: Bearer <access_token>
      - user_refresh_token: <refresh_token>
      - module_id: <module_id>
    """
    auth_header = request.headers.get("authorization") or ""
    access_token = ""
    parts = auth_header.split()
    if len(parts) == 2 and parts[0].lower() == "bearer":
        access_token = parts[1].strip()
    if not access_token:
        access_token = request.headers.get("user_access_token", "")

    refresh_token = request.headers.get("user_refresh_token", "")
    module_id = request.headers.get("module_id", "1")

    if not access_token:
        raise HTTPException(status_code=401, detail="Access token required")

    from services.token_service import TokenService
    svc = TokenService()
    result = await svc.validate_and_store(module_id, access_token, refresh_token)
    if not result.get("valid"):
        raise HTTPException(status_code=401, detail="Invalid or expired access token")

    tenant_id = result.get("tenant_id")
    client_id = None
    calling_feature = None
    if tenant_id:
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

    response = JSONResponse(status_code=200, content={
        "status_code": 200,
        "tenant_id": tenant_id,
        "client_id": client_id,
        "user_id": result.get("user_id"),
        "user_email": result.get("user_email"),
        "active": result.get("active"),
        "module_id": str(module_id),
        "calling_feature": calling_feature,
    })
    if debug:
        # Debug payload to prove which DB + table/column is being read at runtime.
        try:
            engine = get_sqlalchemy_engine()
            db_name = None
            with engine.connect() as conn:
                db_name = conn.execute(text("SELECT DATABASE()")).scalar()
                has_cf_col = conn.execute(
                    text(
                        """
                        SELECT 1
                        FROM information_schema.columns
                        WHERE table_schema = DATABASE()
                          AND table_name = 'convoxccs_tenant_provider_config'
                          AND column_name = 'calling_feature'
                        LIMIT 1
                        """
                    )
                ).fetchone() is not None
                tpc_row = conn.execute(
                    text(
                        """
                        SELECT tenant_id, client_id, status,
                               calling_feature
                        FROM convoxccs_tenant_provider_config
                        WHERE tenant_id = :tenant_id
                        LIMIT 1
                        """
                    ),
                    {"tenant_id": tenant_id},
                ).fetchone()
            response_body = response.body
            # response.body is bytes; patch JSONResponse content safely
            import json as _json
            parsed = _json.loads(response_body.decode("utf-8"))
            parsed["_debug"] = {
                "db": str(db_name),
                "tpc_has_calling_feature_column": bool(has_cf_col),
                "tpc_row": dict(tpc_row._mapping) if tpc_row else None,
            }
            response = JSONResponse(status_code=200, content=parsed)
        except Exception as exc:
            import json as _json
            try:
                parsed = _json.loads(response.body.decode("utf-8"))
            except Exception:
                parsed = {"status_code": 200}
            parsed["_debug_error"] = str(exc)
            response = JSONResponse(status_code=200, content=parsed)
    if result.get("access_token") and result.get("access_token") != access_token:
        response.headers["x-new-access-token"] = result.get("access_token")
    return response

@router.post("/api/v1/auth/logout", tags=["Authentication"])
async def logout(request: Request, user_context: UserContext = Depends(get_authenticated_user)):
    token = getattr(request.state, "access_token", None)
    auth_service = get_auth_service()
    if token:
        try:
            auth_service.revoke_access_token(token)
        except Exception as e:
            logger.warning("Failed to revoke access token for user %s: %s", user_context.user_id, e)

    module_id = request.headers.get("module_id") or request.cookies.get("module_id") or ""
    try:
        from services.token_service import TokenService
        TokenService().delete_tokens(module_id)
    except Exception as e:
        logger.warning("Failed to delete token store for module_id %s: %s", module_id, e)

    return JSONResponse(
        status_code=200,
        content={
            "status_code": 200,
            "message": "Logout successful",
            "user_id": user_context.user_id,
            "tenant_id": user_context.tenant_id,
        },
    )
