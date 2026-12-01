import logging

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from api.dependencies.api_key_dependencies import get_mall_api_client
from api.models.request_models import MallVendorOnboardRequest
from services.mall_vendor_onboarding_service import get_mall_vendor_onboarding_service

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/api/v1/mall/vendors/onboard", tags=["Mall"])
async def onboard_mall_vendor(
    payload: MallVendorOnboardRequest,
    request: Request,
    client: dict = Depends(get_mall_api_client),
):
    """
    Onboard a vendor from the Voicebot Mall website.

    Creates:
    1. vendor configuration
    2. outbound trunk with up to 5 DIDs and 20 channels (configurable)
    3. active bot entry for mall listing
    """
    tenant_id = getattr(request.state, "tenant_id", None) or client.get("tenant_id")
    resolved_client_id = (
        (payload.client_id or "").strip()
        or str(client.get("client_id") or "").strip()
        or None
    )

    result = await get_mall_vendor_onboarding_service().onboard_vendor(
        payload.model_dump(),
        tenant_id=tenant_id,
        client_id=resolved_client_id,
    )
    return JSONResponse(status_code=201, content=result)


@router.get("/api/v1/mall/vendors/{vendor_id}", tags=["Mall"])
async def get_mall_vendor(
    vendor_id: int,
    request: Request,
    client: dict = Depends(get_mall_api_client),
):
    """Fetch onboarded vendor details for mall website/admin."""
    from repositories.vendor_repository import VendorRepository

    tenant_id = getattr(request.state, "tenant_id", None) or client.get("tenant_id")
    vendor = await VendorRepository().get_vendor(vendor_id, tenant_id=tenant_id)
    if not vendor:
        return JSONResponse(
            status_code=404,
            content={"status_code": "LK201", "message": "Vendor not found"},
        )
    return JSONResponse(status_code=200, content={"status_code": "LK002", "vendor": vendor})
