import logging
from enum import Enum
from pathlib import Path
from typing import Optional
from fastapi import APIRouter, HTTPException, Query, Depends, UploadFile, File
from fastapi.responses import JSONResponse

from repositories.trunk_repository import TrunkRepository, TrunkDidValidationError
from repositories.vendor_repository import VendorRepository
from repositories.tenant_scope import merge_tenant_values, table_has_column
from api.dependencies.tenant_dependencies import get_tenant_context, require_tenant_id
from api.constants.status_codes import LK002, LK003, LK005, LK300

logger = logging.getLogger(__name__)
router = APIRouter(dependencies=[Depends(get_tenant_context)])
trunk_repo = TrunkRepository()
vendor_repo = VendorRepository()

IVR_MEDIA_ROOT = Path(__file__).resolve().parent.parent.parent / "media" / "ivr"
ALLOWED_IVR_EXTENSIONS = {".wav", ".mp3"}
MAX_IVR_FILE_BYTES = 20 * 1024 * 1024


def _ivr_dir_for_trunk(trunk_id: int) -> Path:
    return IVR_MEDIA_ROOT / str(trunk_id)


def _unique_ivr_filename(original_name: str, suffix: str) -> str:
    ext = Path(original_name or "").suffix.lower()
    if ext not in ALLOWED_IVR_EXTENSIONS:
        ext = ".wav"
    return f"{suffix}{ext}"


async def _save_ivr_upload(trunk_id: int, upload: UploadFile, suffix: str) -> str:
    if not upload or not upload.filename:
        raise HTTPException(
            status_code=400,
            detail={"status_code": LK003, "message": "IVR file is required"},
        )

    ext = Path(upload.filename).suffix.lower()
    if ext not in ALLOWED_IVR_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail={"status_code": LK003, "message": "IVR file must be WAV or MP3"},
        )

    content = await upload.read()
    if not content:
        raise HTTPException(
            status_code=400,
            detail={"status_code": LK003, "message": "IVR file is empty"},
        )
    if len(content) > MAX_IVR_FILE_BYTES:
        raise HTTPException(
            status_code=400,
            detail={"status_code": LK003, "message": "IVR file exceeds 20MB limit"},
        )

    dest_dir = _ivr_dir_for_trunk(trunk_id)
    dest_dir.mkdir(parents=True, exist_ok=True)
    filename = _unique_ivr_filename(upload.filename, suffix)
    dest_path = dest_dir / filename
    with dest_path.open("wb") as out_file:
        out_file.write(content)
    return str(dest_path)


async def _resolve_vendor_fields(vendor_id: int, tenant_id: Optional[str] = None) -> dict:
    vendor = await vendor_repo.get_vendor(vendor_id, tenant_id=tenant_id)
    if not vendor:
        raise HTTPException(
            status_code=404,
            detail={"status_code": LK003, "message": "Vendor configuration not found"},
        )
    if vendor.get("status") != "active":
        raise HTTPException(
            status_code=400,
            detail={"status_code": LK003, "message": "Selected vendor is not active"},
        )

    url_type = str(vendor.get("url_type") or "direct").strip().lower()
    websocket_url = str(vendor.get("websocket_url") or "").strip()
    resolve_api_url = str(vendor.get("resolve_api_url") or "").strip()

    if url_type == "dynamic":
        if not resolve_api_url:
            raise HTTPException(
                status_code=400,
                detail={
                    "status_code": LK003,
                    "message": "Selected vendor is dynamic but resolve_api_url is not configured",
                },
            )
        # Dynamic vendors resolve WebSocket at call time; store empty / marker on trunk.
        stored_ws = ""
    else:
        if not websocket_url:
            raise HTTPException(
                status_code=400,
                detail={
                    "status_code": LK003,
                    "message": "Selected vendor has no websocket_url configured",
                },
            )
        stored_ws = websocket_url

    return {
        "vendor_id": vendor_id,
        "websocket_url": stored_ws,
        "callback_url": str(vendor.get("callback_url") or "").strip(),
        "callback_enabled": bool(vendor.get("callback_enabled")),
        "vendor_name": vendor.get("vendor_name"),
        "url_type": url_type,
        "resolve_api_url": resolve_api_url or None,
    }


class Transport(str, Enum):
    udp = "udp"
    tcp = "tcp"
    tls = "tls"


class Route_type(str, Enum):
    inbound = "inbound"
    outbound = "outbound"


class Status(str, Enum):
    active = "active"
    inactive = "inactive"
    maintenance = "maintenance"


@router.post("/api/v1/trunks", tags=["Trunks"])
async def create_trunk(
    trunk_name: str,
    mediant_server_ip: str,
    channels: int = Query(1, ge=1),
    did_numbers: str | None = None,
    add_digits: str | None = None,
    service_provider: str | None = None,
    status: Status = Status.active,
    transport: Transport = Transport.udp,
    route_type: Route_type = Route_type.inbound,
    vendor_id: int | None = None,
    queue_timeout_seconds: int | None = Query(None, ge=30, le=3600),
    tenant_id: str = Depends(require_tenant_id),
):
    vendor_fields = {}
    if vendor_id is not None:
        vendor_fields = await _resolve_vendor_fields(vendor_id, tenant_id=tenant_id)

    try:
        trunk_id = await trunk_repo.create_trunk(
            client_id=None,
            trunk_name=trunk_name.strip(),
            mediant_server_ip=mediant_server_ip.strip(),
            channels=channels,
            did_numbers=did_numbers,
            add_digits=add_digits,
            service_provider=service_provider,
            status=status.value,
            transport=transport.value,
            route_type=route_type.value,
            vendor_id=vendor_fields.get("vendor_id"),
            websocket_url=vendor_fields.get("websocket_url"),
            callback_url=vendor_fields.get("callback_url"),
            queue_timeout_seconds=queue_timeout_seconds,
            tenant_id=tenant_id,
        )
    except TrunkDidValidationError as exc:
        raise HTTPException(
            status_code=400,
            detail={"status_code": LK003, "message": str(exc)},
        ) from exc

    if not trunk_id:
        raise HTTPException(
            status_code=500,
            detail={
                "status_code": LK300,
                "message": "Failed to create trunk",
                "error": "Insert returned no trunk ID",
            },
        )

    return JSONResponse(
        status_code=201,
        content={
            "status_code": LK002,
            "message": "Trunk created successfully",
            "trunk_id": trunk_id,
            "vendor_id": vendor_fields.get("vendor_id"),
            "vendor_name": vendor_fields.get("vendor_name"),
            "url_type": vendor_fields.get("url_type") or "direct",
            "websocket_url": vendor_fields.get("websocket_url"),
            "resolve_api_url": vendor_fields.get("resolve_api_url"),
            "callback_url": vendor_fields.get("callback_url"),
        },
    )


@router.put("/api/v1/trunks/{trunk_id}", tags=["Trunks"])
async def update_trunk(
    trunk_id: int,
    trunk_name: str | None = None,
    mediant_server_ip: str | None = None,
    channels: int | None = Query(None, ge=1),
    did_numbers: str | None = None,
    add_digits: str | None = None,
    service_provider: str | None = None,
    status: Status | None = None,
    transport: Transport | None = None,
    route_type: Route_type | None = None,
    vendor_id: int | None = None,
    queue_timeout_seconds: int | None = Query(None, ge=30, le=3600),
    tenant_id: str = Depends(require_tenant_id),
):
    patch = {}
    if vendor_id is not None:
        vendor_fields = await _resolve_vendor_fields(vendor_id, tenant_id=tenant_id)
        patch["vendor_id"] = vendor_fields["vendor_id"]
        patch["websocket_url"] = vendor_fields["websocket_url"]
        patch["callback_url"] = vendor_fields["callback_url"]
    if trunk_name is not None:
        patch["trunk_name"] = trunk_name.strip()
    if mediant_server_ip is not None:
        patch["mediant_server_ip"] = mediant_server_ip.strip()
    if channels is not None:
        patch["channels"] = channels
    if did_numbers is not None:
        patch["did_numbers"] = did_numbers
    if add_digits is not None:
        patch["add_digits"] = add_digits.strip() or None
    if service_provider is not None:
        patch["service_provider"] = service_provider.strip()
    if status is not None:
        patch["status"] = status.value
    if transport is not None:
        patch["transport"] = transport.value
    if route_type is not None:
        patch["route_type"] = route_type.value
    if queue_timeout_seconds is not None:
        patch["queue_timeout_seconds"] = queue_timeout_seconds

    if not patch:
        raise HTTPException(status_code=400, detail={"status_code": LK003, "message": "No fields provided to update"})

    try:
        success = await trunk_repo.update_trunk(trunk_id, patch, client_id=None, tenant_id=tenant_id)
    except TrunkDidValidationError as exc:
        raise HTTPException(
            status_code=400,
            detail={"status_code": LK003, "message": str(exc)},
        ) from exc

    if not success:
        raise HTTPException(
            status_code=404,
            detail={
                "status_code": LK003,
                "message": "Trunk not found",
            },
        )

    return JSONResponse(
        status_code=200,
        content={
            "status_code": "LK005",
            "message": "Trunk updated successfully",
            "trunk_id": trunk_id,
        },
    )


@router.get("/api/v1/trunks/resolve-did", tags=["Trunks"])
async def resolve_inbound_did(
    did: str = Query(..., min_length=3, description="Called DID / To number"),
    From: str | None = Query(None, description="Optional caller number for template params"),
    tenant_id: str = Depends(require_tenant_id),
):
    """
    Preview which vendor/trunk WebSocket URL an inbound DID would use.
    For dynamic vendors this hits the vendor resolve API (same as a real inbound call).
    """
    from services.inbound_route_resolve_service import get_inbound_route_resolve_service

    try:
        resolved = await get_inbound_route_resolve_service().resolve_by_did(
            did.strip(),
            from_number=(From or "").strip() or None,
            tenant_id=tenant_id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"status_code": LK003, "message": str(exc)},
        ) from exc

    if not resolved:
        raise HTTPException(
            status_code=404,
            detail={
                "status_code": LK003,
                "message": f"No active inbound trunk matched DID '{did}'",
            },
        )

    headers = resolved.get("websocket_headers") or {}
    return JSONResponse(
        status_code=200,
        content={
            "status_code": LK002,
            "did": did.strip(),
            "trunk_id": resolved.get("trunk_id"),
            "vendor_id": resolved.get("vendor_id"),
            "bot_id": resolved.get("bot_id"),
            "url_type": resolved.get("url_type"),
            "source": resolved.get("source"),
            "websocket_url": resolved.get("websocket_url"),
            "callback_url": resolved.get("callback_url"),
            "websocket_headers": {
                key: "***" if str(key).lower() == "authorization" else value
                for key, value in headers.items()
            },
        },
    )


@router.get("/api/v1/trunks/{trunk_id}", tags=["Trunks"])
async def get_trunk(trunk_id: int, tenant_id: str = Depends(require_tenant_id)):
    trunk = await trunk_repo.get_trunk(trunk_id, client_id=None, tenant_id=tenant_id)
    if not trunk:
        raise HTTPException(status_code=404, detail={"status_code": LK003, "message": "Trunk not found"})
    return JSONResponse(status_code=200, content={"status_code": LK002, "trunk": trunk})


@router.get("/api/v1/trunks", tags=["Trunks"])
async def list_trunks(
    limit: int = Query(100, ge=1, le=1000),
    status: Status | None = None,
    transport: Transport | None = None,
    service_provider: str | None = None,
    route_type: Route_type | None = None,
    tenant_id: str = Depends(require_tenant_id),
):
    trunks = await trunk_repo.list_trunks(
        client_id=None,
        tenant_id=tenant_id,
        limit=limit,
        status=status.value if status else None,
        transport=transport.value if transport else None,
        service_provider=service_provider,
        route_type=route_type.value if route_type else None,
    )
    return JSONResponse(
        status_code=200,
        content={
            "status_code": LK002,
            "count": len(trunks),
            "trunks": trunks,
        },
    )


@router.delete("/api/v1/trunks/{trunk_id}", tags=["Trunks"])
async def delete_trunk(trunk_id: int, tenant_id: str = Depends(require_tenant_id)):
    success = await trunk_repo.delete_trunk(trunk_id, client_id=None, tenant_id=tenant_id)
    if not success:
        raise HTTPException(
            status_code=404,
            detail={
                "status_code": LK003,
                "message": "Trunk not found",
            },
        )
    return JSONResponse(
        status_code=200,
        content={
            "status_code": LK005,
            "message": "Trunk deleted successfully",
            "trunk_id": trunk_id,
        },
    )


@router.post("/api/v1/trunks/{trunk_id}/ivr/waiting", tags=["Trunks"])
async def upload_waiting_ivr(
    trunk_id: int,
    file: UploadFile = File(...),
    tenant_id: str = Depends(require_tenant_id),
):
    trunk = await trunk_repo.get_trunk(trunk_id, client_id=None, tenant_id=tenant_id)
    if not trunk:
        raise HTTPException(
            status_code=404,
            detail={"status_code": LK003, "message": "Trunk not found"},
        )

    saved_path = await _save_ivr_upload(trunk_id, file, "waiting")
    success = await trunk_repo.update_trunk(
        trunk_id,
        {"waiting_ivr_path": saved_path},
        client_id=None,
        tenant_id=tenant_id,
    )
    if not success:
        raise HTTPException(
            status_code=500,
            detail={"status_code": LK300, "message": "Failed to save waiting IVR path"},
        )

    return JSONResponse(
        status_code=200,
        content={
            "status_code": LK002,
            "message": "Waiting IVR uploaded",
            "trunk_id": trunk_id,
            "waiting_ivr_path": saved_path,
        },
    )


@router.post("/api/v1/trunks/{trunk_id}/ivr/timeout", tags=["Trunks"])
async def upload_timeout_ivr(
    trunk_id: int,
    file: UploadFile = File(...),
    tenant_id: str = Depends(require_tenant_id),
):
    trunk = await trunk_repo.get_trunk(trunk_id, client_id=None, tenant_id=tenant_id)
    if not trunk:
        raise HTTPException(
            status_code=404,
            detail={"status_code": LK003, "message": "Trunk not found"},
        )

    saved_path = await _save_ivr_upload(trunk_id, file, "timeout")
    success = await trunk_repo.update_trunk(
        trunk_id,
        {"timeout_ivr_path": saved_path},
        client_id=None,
        tenant_id=tenant_id,
    )
    if not success:
        raise HTTPException(
            status_code=500,
            detail={"status_code": LK300, "message": "Failed to save timeout IVR path"},
        )

    return JSONResponse(
        status_code=200,
        content={
            "status_code": LK002,
            "message": "Timeout IVR uploaded",
            "trunk_id": trunk_id,
            "timeout_ivr_path": saved_path,
        },
    )

