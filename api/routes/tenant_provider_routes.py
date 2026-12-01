import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse

from api.dependencies.tenant_dependencies import get_tenant_context, require_tenant_id
from api.models.request_models import TenantProviderConfigRequest
from repositories.ai_provider_repository import AIProviderRepository
from services.tenant_provider_service import get_tenant_provider_service

logger = logging.getLogger(__name__)
router = APIRouter(dependencies=[Depends(get_tenant_context)])
ai_provider_repo = AIProviderRepository()
tenant_provider_service = get_tenant_provider_service()


@router.get("/api/v1/ai-providers", tags=["Tenant Providers"])
async def list_ai_providers(
    provider_type: Optional[str] = Query(None, description="stt | tts | llm"),
):
    providers = ai_provider_repo.list_providers(provider_type=provider_type, active_only=True)
    return JSONResponse(
        status_code=200,
        content={"status": "ok", "providers": providers, "count": len(providers)},
    )


@router.get("/api/v1/tenant/provider-config", tags=["Tenant Providers"])
async def get_tenant_provider_config(tenant_id: str = Depends(require_tenant_id)):
    config = tenant_provider_service.get_admin_config(tenant_id)
    return JSONResponse(status_code=200, content={"status": "ok", "config": config})


@router.put("/api/v1/tenant/provider-config", tags=["Tenant Providers"])
async def update_tenant_provider_config(
    payload: TenantProviderConfigRequest,
    tenant_id: str = Depends(require_tenant_id),
):
    try:
        saved = tenant_provider_service.save_config(
            tenant_id,
            payload.model_dump(exclude_unset=True),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return JSONResponse(
        status_code=200,
        content={"status": "ok", "message": "Tenant provider configuration saved", "config": saved},
    )
