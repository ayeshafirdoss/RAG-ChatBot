"""Admin APIs for SMS / OTP notification reports."""

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse

from api.dependencies.tenant_dependencies import get_tenant_context, require_tenant_id
from repositories.sms_log_repository import get_sms_log_repository

router = APIRouter()
sms_log_repo = get_sms_log_repository()


@router.get(
    "/api/v1/sms-reports",
    tags=["SMS Reports"],
    dependencies=[Depends(get_tenant_context)],
)
async def list_sms_reports(
    page: int = Query(1, ge=1),
    size: int = Query(10, ge=1, le=100),
    start_date: str | None = Query(None, description="YYYY-MM-DD"),
    end_date: str | None = Query(None, description="YYYY-MM-DD"),
    phone_number: str | None = Query(None),
    outcome: str | None = Query(
        None,
        description="success | error (alias: failed)",
    ),
    message_type: str | None = Query(None, description="e.g. OTP"),
    provider_code: str | None = Query(None, description="Provider response code, e.g. 6001"),
    account_id: str | None = Query(None),
    tenant_id: str = Depends(require_tenant_id),
):
    rows, total, summary = await sms_log_repo.get_sms_logs(
        page=page,
        size=size,
        start_date=start_date,
        end_date=end_date,
        phone_number=phone_number,
        outcome=outcome,
        message_type=message_type,
        provider_code=provider_code,
        account_id=account_id,
        tenant_id=tenant_id,
    )
    total_pages = (total + size - 1) // size if size > 0 else 0
    return JSONResponse(
        status_code=200,
        content={
            "status_code": 200,
            "records": rows,
            "page": page,
            "size": size,
            "total": total,
            "total_pages": total_pages,
            "summary": summary,
        },
    )


@router.get(
    "/api/v1/sms-reports/{log_id}",
    tags=["SMS Reports"],
    dependencies=[Depends(get_tenant_context)],
)
async def get_sms_report_detail(
    log_id: int,
    tenant_id: str = Depends(require_tenant_id),
):
    row = await sms_log_repo.get_log_by_id(log_id)
    if not row:
        raise HTTPException(status_code=404, detail="SMS report not found")

    # Soft tenant check when log has a tenant set
    row_tenant = (row.get("tenant_id") or "").strip()
    if row_tenant and tenant_id and row_tenant != tenant_id:
        raise HTTPException(status_code=404, detail="SMS report not found")

    return JSONResponse(
        status_code=200,
        content={"status_code": 200, "record": row},
    )
