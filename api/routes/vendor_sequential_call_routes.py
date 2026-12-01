"""API: sequential outbound calls from every active vendor voicebot to one number.

New module only — does not modify vendor_routes.py.
"""

from __future__ import annotations

import logging
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from api.constants.status_codes import LK002, LK102, LK200, LK300
from api.dependencies.tenant_dependencies import get_tenant_context, tenant_id_from_context
from api.dependencies.user_dependencies import get_authenticated_user
from api.models.user_context import UserContext
from services.vendor_sequential_call_service import get_vendor_sequential_call_service

logger = logging.getLogger(__name__)

router = APIRouter(dependencies=[Depends(get_tenant_context)])


class SequentialVendorCallRequest(BaseModel):
    """Start sequential dials: vendor A → wait → vendor B → …"""

    customer_number: str = Field(
        ...,
        min_length=5,
        description="Your phone number — each vendor bot will call this number",
    )
    account_id: Optional[str] = Field(
        None,
        description="Client/account id for calls; defaults to token client_id or 'convox'",
    )
    delay_seconds: int = Field(
        60,
        ge=0,
        le=3600,
        description="Seconds to wait after each vendor call before starting the next (default 60)",
    )
    vendor_ids: Optional[List[int]] = Field(
        None,
        description="Optional subset of vendor_ids; if empty, all active vendors for the tenant",
    )
    StatusCallback: Optional[str] = Field(
        None,
        description="Optional status callback override (only used when vendor.callback_enabled)",
    )
    run_in_background: bool = Field(
        True,
        description="If true (default), return job_id immediately and dial in background",
    )


@router.post(
    "/api/v1/sequential-voicebot-calls",
    tags=["Vendors"],
)
async def start_sequential_vendor_voicebot_calls(
    payload: SequentialVendorCallRequest,
    request: Request,
    user_context: UserContext = Depends(get_authenticated_user),
):
    """
    For each active vendor (tenant-scoped):
      1. pick DID
      2. resolve websocket URL
      3. place outbound call to customer_number
      4. wait delay_seconds, then next vendor

    Response includes job_id. Poll GET .../sequential-voicebot-calls/{job_id}
    for which bots dialed (called_bots) and per-vendor results.
    """
    tenant_id = tenant_id_from_context(user_context)
    customer = (payload.customer_number or "").strip()
    if not customer:
        raise HTTPException(
            status_code=400,
            detail={"status_code": LK102, "message": "customer_number is required"},
        )

    account_id = (
        (payload.account_id or "").strip()
        or (user_context.client_id or "").strip()
        or "convox"
    )

    user_id_int: Optional[int] = None
    raw_uid = getattr(request.state, "user_id", None) or user_context.user_id
    if raw_uid is not None:
        try:
            user_id_int = int(str(raw_uid).strip())
        except (TypeError, ValueError):
            user_id_int = None

    service = get_vendor_sequential_call_service()
    job = service.start_job(
        customer_number=customer,
        account_id=account_id,
        tenant_id=tenant_id,
        delay_seconds=payload.delay_seconds,
        vendor_ids=payload.vendor_ids,
        status_callback=payload.StatusCallback,
        user_id=user_id_int,
        run_in_background=payload.run_in_background,
    )

    if not payload.run_in_background:
        try:
            job = await service.run_job(
                job["job_id"],
                vendor_ids=payload.vendor_ids,
                status_callback=payload.StatusCallback,
                user_id=user_id_int,
            )
        except Exception as exc:
            logger.error("Sequential voicebot calls failed: %s", exc, exc_info=True)
            raise HTTPException(
                status_code=500,
                detail={
                    "status_code": LK300,
                    "message": "Sequential vendor calls failed",
                    "error": str(exc),
                },
            ) from exc

    return JSONResponse(
        status_code=200,
        content={
            "status_code": LK002,
            "message": (
                "Sequential vendor voicebot calls started"
                if payload.run_in_background
                else "Sequential vendor voicebot calls finished"
            ),
            "job_id": job.get("job_id"),
            "job": job,
            "poll_url": f"/api/v1/sequential-voicebot-calls/{job.get('job_id')}",
        },
    )


@router.get(
    "/api/v1/sequential-voicebot-calls/{job_id}",
    tags=["Vendors"],
)
async def get_sequential_vendor_voicebot_call_job(
    job_id: str,
    user_context: UserContext = Depends(get_authenticated_user),
):
    """Poll job status and see which vendor bots have dialed the customer number."""
    _ = tenant_id_from_context(user_context)
    service = get_vendor_sequential_call_service()
    job = service.get_job(job_id.strip())
    if not job:
        raise HTTPException(
            status_code=404,
            detail={"status_code": LK200, "message": f"Job '{job_id}' not found"},
        )

    return JSONResponse(
        status_code=200,
        content={
            "status_code": LK002,
            "job_id": job_id,
            "status": job.get("status"),
            "summary": job.get("summary"),
            "called_bots": job.get("called_bots") or [],
            "results": job.get("results") or [],
            "job": job,
        },
    )
