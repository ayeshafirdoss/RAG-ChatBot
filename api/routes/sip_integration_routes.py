import logging

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse

from api.dependencies.tenant_dependencies import get_tenant_context, tenant_id_from_context
from api.models.sip_integration_models import (
    SipContextSaveRequest,
    SipCustomerUpdateRequest,
    SipDialplanSaveRequest,
    SipOperationRequest,
)
from api.models.user_context import UserContext
from repositories.sip_integration_repository import SipIntegrationRepository

logger = logging.getLogger(__name__)
router = APIRouter(dependencies=[Depends(get_tenant_context)])
sip_repo = SipIntegrationRepository()


def _client_id_from_context(user_context: UserContext) -> str:
    client_id = (user_context.client_id or "").strip()
    if not client_id:
        raise HTTPException(status_code=403, detail="Client context is required for SIP operations.")
    return client_id


def _format_status(value: str | None) -> str:
    raw = str(value or "active").strip()
    if not raw:
        return "Active"
    return raw[0].upper() + raw[1:].lower()


@router.get("/api/v1/sip/customers", tags=["SIP Integration"])
async def list_sip_customers(user_context: UserContext = Depends(get_tenant_context)):
    tenant_id = tenant_id_from_context(user_context)
    client_id = _client_id_from_context(user_context)
    rows = await sip_repo.list_customers(tenant_id, client_id)
    customers = [
        {
            "id": row["id"],
            "name": row["customer_name"],
            "serverIp": row.get("server_ip") or "-",
            "protocol": row.get("protocol") or "SIP",
            "status": _format_status(row.get("status")),
            "serverType": row.get("server_type"),
        }
        for row in rows
    ]
    return JSONResponse(
        status_code=200,
        content={"status_code": 200, "customers": customers, "count": len(customers)},
    )


@router.get("/api/v1/sip/customers/{context_id}", tags=["SIP Integration"])
async def get_sip_customer(
    context_id: int,
    user_context: UserContext = Depends(get_tenant_context),
):
    tenant_id = tenant_id_from_context(user_context)
    client_id = _client_id_from_context(user_context)
    customer = await sip_repo.get_customer(context_id, tenant_id, client_id)
    if not customer:
        raise HTTPException(status_code=404, detail="Customer not found.")
    return JSONResponse(
        status_code=200,
        content={
            "status_code": 200,
            "customer": {
                "id": customer["id"],
                "name": customer["customer_name"],
                "serverType": customer.get("server_type"),
                "serverIp": customer.get("server_ip"),
                "status": _format_status(customer.get("status")),
                "protocol": customer.get("protocol") or "SIP",
                "context": customer.get("context"),
                "dialplan": customer.get("dialplan"),
            },
        },
    )


@router.post("/api/v1/sip/customers/context", tags=["SIP Integration"])
async def save_sip_context(
    payload: SipContextSaveRequest,
    user_context: UserContext = Depends(get_tenant_context),
):
    tenant_id = tenant_id_from_context(user_context)
    client_id = _client_id_from_context(user_context)
    customer_name = payload.customer_name.strip()
    if not customer_name:
        raise HTTPException(status_code=400, detail="customer_name is required.")

    context_id = await sip_repo.upsert_context(
        customer_name=customer_name,
        context=payload.context.model_dump(),
        tenant_id=tenant_id,
        client_id=client_id,
        server_type=payload.server_type,
        server_ip=payload.server_ip,
        status=payload.status,
    )
    if not context_id:
        raise HTTPException(status_code=500, detail="Failed to save SIP context.")

    return JSONResponse(
        status_code=200,
        content={
            "status_code": 200,
            "message": "SIP context saved successfully",
            "context_id": context_id,
        },
    )


@router.post("/api/v1/sip/customers/dialplan", tags=["SIP Integration"])
async def save_sip_dialplan(
    payload: SipDialplanSaveRequest,
    user_context: UserContext = Depends(get_tenant_context),
):
    tenant_id = tenant_id_from_context(user_context)
    client_id = _client_id_from_context(user_context)
    customer_name = payload.customer_name.strip()
    if not customer_name:
        raise HTTPException(status_code=400, detail="customer_name is required.")

    saved = await sip_repo.upsert_dialplan(
        customer_name=customer_name,
        dialplan=payload.dialplan.model_dump(),
        tenant_id=tenant_id,
        client_id=client_id,
        server_type=payload.server_type,
        server_ip=payload.server_ip,
        status=payload.status,
    )
    if not saved:
        raise HTTPException(status_code=500, detail="Failed to save SIP dialplan.")

    return JSONResponse(
        status_code=200,
        content={"status_code": 200, "message": "SIP dialplan saved successfully"},
    )


@router.put("/api/v1/sip/customers/{context_id}", tags=["SIP Integration"])
async def update_sip_customer(
    context_id: int,
    payload: SipCustomerUpdateRequest,
    user_context: UserContext = Depends(get_tenant_context),
):
    tenant_id = tenant_id_from_context(user_context)
    client_id = _client_id_from_context(user_context)
    existing = await sip_repo.get_customer(context_id, tenant_id, client_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Customer not found.")

    customer_name = (payload.customer_name or existing["customer_name"]).strip()
    server_type = payload.server_type if payload.server_type is not None else existing.get("server_type")
    server_ip = payload.server_ip if payload.server_ip is not None else existing.get("server_ip")
    status = payload.status if payload.status is not None else existing.get("status")

    if payload.context:
        updated = await sip_repo.update_context(
            context_id=context_id,
            context=payload.context.model_dump(),
            tenant_id=tenant_id,
            client_id=client_id,
            customer_name=customer_name,
            server_type=server_type,
            server_ip=server_ip,
            status=status,
        )
        if not updated:
            raise HTTPException(status_code=500, detail="Failed to update SIP context.")

    if payload.dialplan:
        saved = await sip_repo.upsert_dialplan(
            customer_name=customer_name,
            dialplan=payload.dialplan.model_dump(),
            tenant_id=tenant_id,
            client_id=client_id,
            server_type=server_type,
            server_ip=server_ip,
            status=status,
        )
        if not saved:
            raise HTTPException(status_code=500, detail="Failed to update SIP dialplan.")

    return JSONResponse(
        status_code=200,
        content={"status_code": 200, "message": "Customer provisioning updated successfully"},
    )


@router.post("/api/v1/sip/operations", tags=["SIP Integration"])
async def record_sip_operation(
    payload: SipOperationRequest,
    user_context: UserContext = Depends(get_tenant_context),
):
    tenant_id = tenant_id_from_context(user_context)
    client_id = _client_id_from_context(user_context)
    audit_id = await sip_repo.record_operation(
        operation=payload.operation,
        tenant_id=tenant_id,
        client_id=client_id,
        customer_name=payload.customer_name,
        request_payload=payload.payload,
    )
    if not audit_id:
        raise HTTPException(status_code=500, detail="Failed to record SIP operation.")

    return JSONResponse(
        status_code=200,
        content={
            "status_code": 200,
            "message": f"{payload.operation} queued",
            "audit_id": audit_id,
        },
    )
