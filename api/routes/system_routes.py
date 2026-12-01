from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from api.dependencies.tenant_dependencies import get_tenant_context
from services.system_load_service import get_system_load_service

router = APIRouter(dependencies=[Depends(get_tenant_context)])


@router.get("/api/v1/system-load", tags=["System"], summary="Cached system load metrics")
async def get_system_load():
    svc = get_system_load_service()
    metrics = await svc.get_metrics()
    if not metrics.get("updated_at"):
        return JSONResponse(
            status_code=503,
            content={"detail": "System metrics not yet initialized"},
        )
    return JSONResponse(
        status_code=200,
        content={
            "cpu_usage_percent": metrics.get("cpu_percent"),
            "memory_usage_percent": metrics.get("memory_percent"),
            "disk_usage_percent": metrics.get("disk_percent"),
            "updated_at": metrics.get("updated_at"),
        },
    )
