"""
Campaign Management API Routes
Endpoints for starting/stopping campaigns and checking queue status
"""

import logging
import re

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import text
from services.campaign_manager import CampaignManager
from services.redis_service import get_redis_service
from repositories.campaign_repository import CampaignRepository
from api.constants.status_codes import LK003, LK004
from api.models.request_models import CampaignCreateRequest, CampaignUpdateRequest
from api.dependencies.tenant_dependencies import get_tenant_context, require_tenant_id
from repositories.tenant_repository import TenantRepository
from repositories.client_repository import ClientRepository
from repositories.vendor_repository import VendorRepository
from api.routes.trunk_routes import _resolve_vendor_fields
from repositories.campaign_did_repository import CampaignDidRepository
from services.tenant_did_service import get_tenant_did_service
from repositories.db_helper import ClientNotFoundError
from repositories.query_builder import get_sqlalchemy_engine
from utils.datetime_utc import to_utc_iso

logger = logging.getLogger(__name__)

router = APIRouter(dependencies=[Depends(get_tenant_context)])

campaign_manager = CampaignManager()
redis_service = get_redis_service()
campaign_repo = CampaignRepository()
campaign_did_repo = CampaignDidRepository()
client_repo = ClientRepository()
vendor_repo = VendorRepository()
tenant_repo = TenantRepository()
sqlalchemy_engine = get_sqlalchemy_engine()


def _did_lookup_keys(value: str) -> set[str]:
    digits = re.sub(r"\D", "", str(value or "").strip())
    keys: set[str] = set()
    if digits:
        keys.add(digits)
        if len(digits) >= 10:
            keys.add(digits[-10:])
    return keys


def _did_in_allowed_list(value: str, allowed: list[str]) -> bool:
    keys = _did_lookup_keys(value)
    if not keys:
        return False
    for candidate in allowed:
        if keys & _did_lookup_keys(candidate):
            return True
    return False


async def _validate_did_management_payload(
    payload_dict: dict,
    tenant_id: str,
    existing: dict | None = None,
) -> str | None:
    enabled = payload_dict.get("did_management_enabled")
    if enabled is None and existing is not None:
        enabled = existing.get("did_management_enabled")
    selected = payload_dict.get("selected_dids")
    from_number = payload_dict.get("from_number")
    vendor_id = payload_dict.get("vendor_id")
    if vendor_id is None and existing is not None:
        vendor_id = existing.get("vendor_id")

    if enabled is None and selected is None and from_number is None:
        return None

    allowed_list: list[str] | None = None
    if selected or (from_number and not enabled):
        allowed_list = await get_tenant_did_service().list_tenant_dids(
            tenant_id=tenant_id,
            vendor_id=vendor_id,
        )

    if enabled and (selected is None or len(selected) == 0):
        return "At least one DID must be selected when DID Management is enabled"

    if selected and allowed_list is not None:
        invalid = [did for did in selected if not _did_in_allowed_list(did, allowed_list)]
        if invalid:
            return f"DIDs not available for vendor: {', '.join(invalid)}"

    if from_number and not enabled and allowed_list is not None:
        if not _did_in_allowed_list(from_number, allowed_list):
            return f"From number {from_number} is not assigned to the selected vendor"

    return None


async def _persist_campaign_dids(
    campaign_id: int,
    payload_dict: dict,
    tenant_id: str,
) -> None:
    if "selected_dids" not in payload_dict:
        return
    await campaign_did_repo.replace_campaign_dids(
        campaign_id,
        payload_dict.get("selected_dids") or [],
        tenant_id=tenant_id,
    )


async def _lookup_vendor_name(vendor_id: int | None, tenant_id: str) -> str | None:
    if vendor_id is None:
        return None
    vendor = await vendor_repo.get_vendor(int(vendor_id), tenant_id=tenant_id)
    if not vendor:
        return None
    return vendor.get("vendor_name") or f"Vendor #{vendor_id}"


async def _attach_vendor_name(campaign: dict | None, tenant_id: str) -> dict | None:
    if not campaign:
        return campaign
    enriched = dict(campaign)
    enriched["vendor_name"] = await _lookup_vendor_name(enriched.get("vendor_id"), tenant_id)
    return enriched


@router.post("/api/v1/campaigns", tags=["Campaigns"])
async def create_campaign(
    payload: CampaignCreateRequest,
    tenant_id: str = Depends(require_tenant_id),
):
    try:
        vendor_fields = await _resolve_vendor_fields(payload.vendor_id, tenant_id=tenant_id)
    except HTTPException as exc:
        return JSONResponse(status_code=exc.status_code, content=exc.detail)

    client_id = tenant_repo.get_primary_client_id(tenant_id)
    websocket_url = (payload.websocket_url or vendor_fields.get("websocket_url") or "").strip()
    if (vendor_fields.get("url_type") or "direct").lower() != "dynamic" and not websocket_url:
        return JSONResponse(
            status_code=400,
            content={
                "status_code": LK003,
                "message": "Selected vendor has no websocket_url configured",
                "error": "websocket_url is required for direct vendors",
            },
        )
    # Explicit campaign callback wins; otherwise use vendor URL only when enabled.
    if (payload.status_callback_url or "").strip():
        status_callback_url = payload.status_callback_url.strip()
    elif vendor_fields.get("callback_enabled"):
        status_callback_url = (vendor_fields.get("callback_url") or "").strip() or None
    else:
        status_callback_url = None

    try:
        payload_dict = payload.model_dump()
        payload_dict["vendor_id"] = payload.vendor_id
        did_error = await _validate_did_management_payload(payload_dict, tenant_id)
        if did_error:
            return JSONResponse(
                status_code=400,
                content={
                    "status_code": LK003,
                    "message": did_error,
                    "error": did_error,
                },
            )

        campaign_id = await campaign_repo.create_campaign(
            campaign_name=payload.campaign_name,
            client_id=client_id,
            websocket_url=websocket_url,
            channels=payload.channels,
            status_callback_url=status_callback_url,
            from_number=payload.from_number,
            custom_fields=payload.custom_fields,
            recording_enabled=payload.recording_enabled,
            tenant_id=tenant_id,
            did_management_enabled=payload.did_management_enabled,
            did_retry_interval_minutes=payload.did_retry_interval_minutes,
            vendor_id=payload.vendor_id,
        )

        if not campaign_id:
            return JSONResponse(
                status_code=500,
                content={
                    "status_code": LK004,
                    "message": "Failed to create campaign",
                    "error": "Insert returned no campaign ID"
                }
            )

        if payload.did_management_enabled and payload.selected_dids:
            await _persist_campaign_dids(campaign_id, payload_dict, tenant_id)

        campaign = await _attach_vendor_name(
            await campaign_repo.get_campaign(campaign_id, tenant_id=tenant_id),
            tenant_id,
        )
        selected_dids = await campaign_did_repo.list_campaign_dids(campaign_id)

        return JSONResponse(
            status_code=201,
            content={
                "status_code": 201,
                "message": "Campaign created successfully",
                "campaign_id": campaign_id,
                "campaign": {
                    **(campaign or {}),
                    "selected_dids": selected_dids,
                },
            }
        )

    except Exception as e:
        logger.error(f"Error creating campaign: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK004,
                "message": "Failed to create campaign",
                "error": str(e)
            }
        )


@router.put("/api/v1/campaigns/{campaign_id}", tags=["Campaigns"])
async def update_campaign(
    campaign_id: int,
    payload: CampaignUpdateRequest,
    tenant_id: str = Depends(require_tenant_id),
):
    """Update campaign details."""
    try:
        existing = await campaign_repo.get_campaign(campaign_id, tenant_id=tenant_id)
        if not existing:
            return JSONResponse(
                status_code=404,
                content={
                    "status_code": LK003,
                    "message": f"Campaign {campaign_id} not found",
                    "error": f"Campaign {campaign_id} does not exist"
                }
            )

        payload_dict = payload.model_dump(exclude_unset=True)
        if not payload_dict:
            return JSONResponse(
                status_code=400,
                content={
                    "status_code": LK003,
                    "message": "No fields provided to update",
                    "error": "Empty update payload"
                }
            )

        did_payload = dict(payload_dict)
        if "vendor_id" not in did_payload:
            did_payload["vendor_id"] = existing.get("vendor_id")
        did_error = await _validate_did_management_payload(did_payload, tenant_id, existing=existing)
        if did_error:
            return JSONResponse(
                status_code=400,
                content={
                    "status_code": LK003,
                    "message": did_error,
                    "error": did_error,
                },
            )

        selected_dids = payload_dict.pop("selected_dids", None)

        if "vendor_id" in payload_dict and payload_dict["vendor_id"] is not None:
            try:
                vendor_fields = await _resolve_vendor_fields(
                    int(payload_dict["vendor_id"]),
                    tenant_id=tenant_id,
                )
            except HTTPException as exc:
                return JSONResponse(status_code=exc.status_code, content=exc.detail)
            if not payload_dict.get("websocket_url"):
                payload_dict["websocket_url"] = vendor_fields.get("websocket_url") or ""
            if payload_dict.get("status_callback_url") is None:
                if vendor_fields.get("callback_enabled"):
                    payload_dict["status_callback_url"] = vendor_fields.get("callback_url")
                else:
                    payload_dict["status_callback_url"] = None

        if "websocket_url" in payload_dict and not str(payload_dict.get("websocket_url") or "").strip():
            vendor_id = payload_dict.get("vendor_id") or existing.get("vendor_id")
            if vendor_id:
                try:
                    vendor_fields = await _resolve_vendor_fields(int(vendor_id), tenant_id=tenant_id)
                except HTTPException as exc:
                    return JSONResponse(status_code=exc.status_code, content=exc.detail)
                if (vendor_fields.get("url_type") or "direct").lower() != "dynamic":
                    return JSONResponse(
                        status_code=400,
                        content={
                            "status_code": LK003,
                            "message": "websocket_url is required for direct vendors",
                            "error": "websocket_url is required for direct vendors",
                        },
                    )

        success = await campaign_repo.update_campaign(campaign_id, payload_dict, tenant_id=tenant_id)
        if not success:
            return JSONResponse(
                status_code=500,
                content={
                    "status_code": LK004,
                    "message": "Failed to update campaign",
                    "error": "Update returned no rows"
                }
            )

        if selected_dids is not None:
            await _persist_campaign_dids(campaign_id, {"selected_dids": selected_dids}, tenant_id)

        campaign = await _attach_vendor_name(
            await campaign_repo.get_campaign(campaign_id, tenant_id=tenant_id),
            tenant_id,
        )
        dids = await campaign_did_repo.list_campaign_dids(campaign_id)

        return JSONResponse(
            status_code=200,
            content={
                "status_code": 200,
                "message": "Campaign updated successfully",
                "campaign_id": campaign_id,
                "campaign": {
                    **(campaign or {}),
                    "selected_dids": dids,
                },
            }
        )
    except Exception as e:
        logger.error(f"Error updating campaign {campaign_id}: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK004,
                "message": "Failed to update campaign",
                "error": str(e)
            }
        )


@router.delete("/api/v1/campaigns/{campaign_id}", tags=["Campaigns"])
async def delete_campaign(
    campaign_id: int,
    tenant_id: str = Depends(require_tenant_id),
):
    """Delete a campaign."""
    try:
        campaign = await campaign_repo.get_campaign(campaign_id, tenant_id=tenant_id)
        if not campaign:
            return JSONResponse(
                status_code=404,
                content={
                    "status_code": LK003,
                    "message": f"Campaign {campaign_id} not found",
                    "error": f"Campaign {campaign_id} does not exist"
                }
            )

        is_running_val = campaign.get("is_running")
        is_running = is_running_val in (1, True, "1", "true", "True", "yes", "Y")
        if is_running:
            return JSONResponse(
                status_code=400,
                content={
                    "status_code": LK003,
                    "message": f"Campaign {campaign_id} is running",
                    "error": "Stop the campaign before deleting"
                }
            )

        success = await campaign_repo.delete_campaign(campaign_id, tenant_id=tenant_id)
        if not success:
            return JSONResponse(
                status_code=500,
                content={
                    "status_code": LK004,
                    "message": "Failed to delete campaign",
                    "error": "Delete returned no rows"
                }
            )

        return JSONResponse(
            status_code=200,
            content={
                "status_code": 200,
                "message": "Campaign deleted successfully",
                "campaign_id": campaign_id
            }
        )
    except Exception as e:
        logger.error(f"Error deleting campaign {campaign_id}: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK004,
                "message": "Failed to delete campaign",
                "error": str(e)
            }
        )

    try:
        campaign_id = await campaign_repo.create_campaign(
            campaign_name=payload.campaign_name,
            client_id=payload.client_id,
            websocket_url=payload.websocket_url,
            channels=payload.channels,
            status_callback_url=payload.status_callback_url,
            from_number=payload.from_number,
            custom_fields=payload.custom_fields
        )

        if not campaign_id:
            return JSONResponse(
                status_code=500,
                content={
                    "status_code": LK004,
                    "message": "Failed to create campaign",
                    "error": "Insert returned no campaign ID"
                }
            )

        return JSONResponse(
            status_code=201,
            content={
                "status_code": 201,
                "message": "Campaign created successfully",
                "campaign_id": campaign_id
            }
        )

    except Exception as e:
        logger.error(f"Error creating campaign: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK004,
                "message": "Failed to create campaign",
                "error": str(e)
            }
        )


@router.post("/api/v1/campaigns/{campaign_id}/start", tags=["Campaigns"])
async def start_campaign(campaign_id: int, tenant_id: str = Depends(require_tenant_id)):
    """
    Start a campaign:
    - Sets is_running = TRUE in database
    - Adds campaign to Redis active_campaigns set
    - Loads initial batch of numbers into queue
    """
    try:
        # Check if campaign exists
        if not await campaign_repo.get_campaign(campaign_id, tenant_id=tenant_id):
            return JSONResponse(
                status_code=404,
                content={
                    "status_code": LK003,
                    "message": f"Campaign {campaign_id} not found",
                    "error": f"Campaign {campaign_id} does not exist"
                }
            )
        
        # Start campaign
        result = await campaign_manager.start_campaign(campaign_id)
        
        if not result.get("success"):
            return JSONResponse(
                status_code=500,
                content={
                    "status_code": LK004,
                    "message": "Failed to start campaign",
                    "error": result.get("error", "Unknown error")
                }
            )
        
        return JSONResponse(
            status_code=200,
            content={
                "status_code": 200,
                "message": f"Campaign {campaign_id} started successfully",
                "campaign_id": campaign_id,
                "note": "redis queue is refilled by systemd service livekit-queue-refiller"
            }
        )
        
    except Exception as e:
        logger.error(f"Error starting campaign {campaign_id}: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK004,
                "message": "Failed to start campaign",
                "error": str(e)
            }
        )


@router.post("/api/v1/campaigns/{campaign_id}/stop", tags=["Campaigns"])
async def stop_campaign(campaign_id: int, tenant_id: str = Depends(require_tenant_id)):
    """
    Stop a campaign:
    - Sets is_running = FALSE in database
    - Removes campaign from Redis active_campaigns set
    """
    try:
        # Check if campaign exists
        if not await campaign_repo.get_campaign(campaign_id, tenant_id=tenant_id):
            return JSONResponse(
                status_code=404,
                content={
                    "status_code": LK003,
                    "message": f"Campaign {campaign_id} not found",
                    "error": f"Campaign {campaign_id} does not exist"
                }
            )
        
        # Stop campaign
        result = await campaign_manager.stop_campaign(campaign_id)
        
        if not result.get("success"):
            return JSONResponse(
                status_code=500,
                content={
                    "status_code": LK004,
                    "message": "Failed to stop campaign",
                    "error": result.get("error", "Unknown error")
                }
            )
        
        return JSONResponse(
            status_code=200,
            content={
                "status_code": 200,
                "message": f"Campaign {campaign_id} stopped successfully",
                "campaign_id": campaign_id
            }
        )
        
    except Exception as e:
        logger.error(f"Error stopping campaign {campaign_id}: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK004,
                "message": "Failed to stop campaign",
                "error": str(e)
            }
        )


@router.get("/api/v1/campaigns/available-dids", tags=["Campaigns"])
async def list_available_dids(
    vendor_id: int | None = None,
    tenant_id: str = Depends(require_tenant_id),
):
    """List DIDs available for the tenant (or vendor) to assign to a campaign."""
    try:
        dids = await get_tenant_did_service().list_tenant_dids(
            tenant_id=tenant_id,
            vendor_id=vendor_id,
        )
        return JSONResponse(
            status_code=200,
            content={
                "status_code": 200,
                "dids": dids,
                "count": len(dids),
            },
        )
    except Exception as e:
        logger.error("Error listing available DIDs: %s", e, exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK004,
                "message": "Failed to list available DIDs",
                "error": str(e),
            },
        )


@router.get("/api/v1/campaigns/{campaign_id}/queue/status", tags=["Campaigns"])
async def get_queue_status(campaign_id: int, tenant_id: str = Depends(require_tenant_id)):
    """
    Get queue status for a campaign:
    - Queue length in Redis
    - Campaign running status
    """
    try:
        # Check if campaign exists
        if not await campaign_repo.get_campaign(campaign_id, tenant_id=tenant_id):
            return JSONResponse(
                status_code=404,
                content={
                    "status_code": LK003,
                    "message": f"Campaign {campaign_id} not found",
                    "error": f"Campaign {campaign_id} does not exist"
                }
            )
        
        campaign = await campaign_repo.get_campaign(campaign_id, tenant_id=tenant_id)
        queue_length = int(redis_service.get_queue_length(redis_service.get_queue_key(campaign_id)) or 0)
        is_active = redis_service.is_campaign_active(campaign_id)
        
        return JSONResponse(
            status_code=200,
            content={
                "status_code": 200,
                "campaign_id": campaign_id,
                "is_running": campaign.get("is_running", False) if campaign else False,
                "is_active_in_redis": is_active,
                "dial_queue_length": queue_length
            }
        )
        
    except Exception as e:
        logger.error(f"Error getting queue status for campaign {campaign_id}: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK004,
                "message": "Failed to get queue status",
                "error": str(e)
            }
        )


@router.get("/api/v1/campaigns/active", tags=["Campaigns"])
async def get_active_campaigns(tenant_id: str = Depends(require_tenant_id)):
    """Get list of all active campaigns"""
    try:
        active_campaigns = await campaign_repo.get_running_campaigns(tenant_id=tenant_id)
        campaign_ids = [campaign.get("campaign_id") for campaign in active_campaigns if campaign.get("campaign_id") is not None]
        campaigns_info = []
        for campaign in active_campaigns:
            campaign_id = campaign.get("campaign_id")
            queue_length = int(redis_service.get_queue_length(redis_service.get_queue_key(campaign_id)) or 0)
            campaigns_info.append({
                "campaign_id": campaign_id,
                "campaign_name": campaign.get("campaign_name"),
                "dial_queue_length": queue_length,
                "is_running": campaign.get("is_running", False)
            })
        
        return JSONResponse(
            status_code=200,
            content={
                "status_code": 200,
                "active_campaigns": campaigns_info,
                "count": len(campaigns_info)
            }
        )
        
    except Exception as e:
        logger.error(f"Error getting active campaigns: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK004,
                "message": "Failed to get active campaigns",
                "error": str(e)
            }
        )


@router.get("/api/v1/getcampaigns", tags=["Campaigns"])
async def get_all_campaigns(tenant_id: str = Depends(require_tenant_id)):
    """Get list of all campaigns"""
    try:
        campaigns = await campaign_repo.get_all_campaigns(tenant_id=tenant_id)
        # Derive campaign lead metrics from mobile_numbers (source of truth).
        lead_metrics = {}
        with sqlalchemy_engine.connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT
                        campaign_id,
                        COUNT(*) AS total_leads,
                        -- Treat 'processing' as dialed immediately after origination starts.
                        SUM(CASE WHEN status IN ('processing', 'completed', 'failed', 'disconnected') THEN 1 ELSE 0 END) AS dialed_leads,
                        SUM(CASE WHEN status IN ('pending', 'queued') THEN 1 ELSE 0 END) AS leads_to_be_dialed,
                        SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS successful_calls,
                        SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS failed_calls
                    FROM convoxccs_mobile_numbers WHERE campaign_id IS NOT NULL
                    GROUP BY campaign_id
                    """
                )
            ).fetchall()
            for r in rows:
                m = r._mapping
                cid = int(m.get("campaign_id"))
                lead_metrics[cid] = {
                    "total_leads": int(m.get("total_leads") or 0),
                    "dialed_leads": int(m.get("dialed_leads") or 0),
                    "leads_to_be_dialed": int(m.get("leads_to_be_dialed") or 0),
                    "successful_calls": int(m.get("successful_calls") or 0),
                    "failed_calls": int(m.get("failed_calls") or 0),
                }
        campaign_ids = [
            campaign.get("campaign_id") for campaign in campaigns if campaign.get("campaign_id") is not None
        ]
        vendor_names: dict[int, str] = {}
        vendor_ids = {
            int(campaign.get("vendor_id"))
            for campaign in campaigns
            if campaign.get("vendor_id") is not None
        }
        for vendor_id in vendor_ids:
            vendor_name = await _lookup_vendor_name(vendor_id, tenant_id)
            if vendor_name:
                vendor_names[vendor_id] = vendor_name
        campaigns_info = []
        for campaign in campaigns:
            campaign_id = campaign.get("campaign_id")
            queue_length = int(redis_service.get_queue_length(redis_service.get_queue_key(campaign_id)) or 0)
            created_dt = campaign.get("created_datetime")
            created_dt_str = to_utc_iso(created_dt)
            metrics = lead_metrics.get(int(campaign_id), {}) if campaign_id is not None else {}
            total_leads = int(metrics.get("total_leads", 0))
            dialed_leads = int(metrics.get("dialed_leads", 0))
            leads_to_be_dialed = int(metrics.get("leads_to_be_dialed", 0))
            successful_calls = int(metrics.get("successful_calls", campaign.get("successful_calls") or 0))
            failed_calls = int(metrics.get("failed_calls", campaign.get("failed_calls") or 0))
            recording_flag = campaign.get("recording_enabled")
            if recording_flag is None:
                recording_flag = True
            selected_dids = await campaign_did_repo.list_campaign_dids(int(campaign_id)) if campaign_id else []
            campaigns_info.append({
                "campaign_id": campaign_id,
                "campaign_name": campaign.get("campaign_name"),
                "client_id": campaign.get("client_id"),
                "vendor_id": campaign.get("vendor_id"),
                "vendor_name": vendor_names.get(int(campaign.get("vendor_id"))) if campaign.get("vendor_id") else None,
                "status": campaign.get("status"),
                "is_running": campaign.get("is_running", False),
                "recording_enabled": bool(recording_flag),
                "did_management_enabled": bool(campaign.get("did_management_enabled")),
                "did_retry_interval_minutes": int(campaign.get("did_retry_interval_minutes") or 20),
                "selected_dids": selected_dids,
                "dial_queue_length": queue_length,
                "channels": campaign.get("channels"),
                "websocket_url": campaign.get("websocket_url"),
                "status_callback_url": campaign.get("status_callback_url"),
                "from_number": campaign.get("from_number"),
                "custom_fields": campaign.get("custom_fields"),
                "processed_numbers": dialed_leads,
                "successful_calls": successful_calls,
                "failed_calls": failed_calls,
                "total_leads": total_leads,
                "leads_to_be_dialed": leads_to_be_dialed,
                "created_datetime": created_dt_str
            })

        return JSONResponse(
            status_code=200,
            content={
                "status_code": 200,
                "campaigns": campaigns_info,
                "count": len(campaigns_info)
            }
        )
    except Exception as e:
        logger.error(f"Error getting all campaigns: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK004,
                "message": "Failed to get campaigns",
                "error": str(e)
            }
        )
