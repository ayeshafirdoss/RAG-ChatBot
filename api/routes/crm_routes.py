import logging
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from api.models.request_models import CRMDetailCreateRequest, CRMDetailUpdateRequest
from api.dependencies.tenant_dependencies import get_tenant_context, require_tenant_id
from repositories.crm_details_repository import CRMDetailsRepository
from api.constants.status_codes import LK003, LK004

logger = logging.getLogger(__name__)

router = APIRouter(dependencies=[Depends(get_tenant_context)])
crm_repo = CRMDetailsRepository()


@router.get("/api/v1/crm-details", tags=["CRM"])
async def get_crm_details(tenant_id: str = Depends(require_tenant_id)):
    try:
        rows = await crm_repo.get_crm_details(tenant_id=tenant_id)
        return JSONResponse(
            status_code=200,
            content={
                "status_code": 200,
                "crm_details": rows,
                "count": len(rows),
            },
        )
    except Exception as e:
        logger.error(f"Error fetching CRM details: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK004,
                "message": "Failed to fetch CRM details",
                "error": str(e),
            },
        )


@router.post("/api/v1/crm-details", tags=["CRM"])
async def create_crm_detail(
    payload: CRMDetailCreateRequest,
    tenant_id: str = Depends(require_tenant_id),
):
    try:
        crm_id = await crm_repo.create_crm_detail(
            crm_name=payload.crm_name,
            campaign_id=payload.campaign_id,
            no_of_fields=payload.no_of_fields,
            general_json_fields=payload.general_json_fields,
            crm_json_fields=payload.crm_json_fields,
            tenant_id=tenant_id,
        )
        if not crm_id:
            return JSONResponse(
                status_code=500,
                content={
                    "status_code": LK004,
                    "message": "Failed to create CRM detail",
                    "error": "Insert returned no ID",
                },
            )
        return JSONResponse(
            status_code=201,
            content={
                "status_code": 201,
                "message": "CRM detail created successfully",
                "crm_id": crm_id,
            },
        )
    except Exception as e:
        logger.error(f"Error creating CRM detail: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK004,
                "message": "Failed to create CRM detail",
                "error": str(e),
            },
        )


@router.put("/api/v1/crm-details/{crm_id}", tags=["CRM"])
async def update_crm_detail(
    crm_id: int,
    payload: CRMDetailUpdateRequest,
    tenant_id: str = Depends(require_tenant_id),
):
    try:
        updated = await crm_repo.update_crm_detail(
            crm_id=crm_id,
            crm_name=payload.crm_name,
            campaign_id=payload.campaign_id,
            no_of_fields=payload.no_of_fields,
            general_json_fields=payload.general_json_fields,
            crm_json_fields=payload.crm_json_fields,
            tenant_id=tenant_id,
        )
        if not updated:
            return JSONResponse(
                status_code=404,
                content={
                    "status_code": LK003,
                    "message": "CRM detail not found",
                },
            )
        return JSONResponse(
            status_code=200,
            content={
                "status_code": 200,
                "message": "CRM detail updated successfully",
            },
        )
    except Exception as e:
        logger.error(f"Error updating CRM detail {crm_id}: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK004,
                "message": "Failed to update CRM detail",
                "error": str(e),
            },
        )


@router.delete("/api/v1/crm-details/{crm_id}", tags=["CRM"])
async def delete_crm_detail(crm_id: int, tenant_id: str = Depends(require_tenant_id)):
    try:
        deleted = await crm_repo.delete_crm_detail(crm_id, tenant_id=tenant_id)
        if not deleted:
            return JSONResponse(
                status_code=404,
                content={
                    "status_code": LK003,
                    "message": "CRM detail not found",
                },
            )
        return JSONResponse(
            status_code=200,
            content={
                "status_code": 200,
                "message": "CRM detail deleted successfully",
            },
        )
    except Exception as e:
        logger.error(f"Error deleting CRM detail {crm_id}: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK004,
                "message": "Failed to delete CRM detail",
                "error": str(e),
            },
        )
