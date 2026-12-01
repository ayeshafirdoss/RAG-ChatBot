import logging
import asyncio
import csv
import io
import uuid
import mimetypes
import json
from collections import deque
from datetime import datetime, timedelta
from utils.datetime_utc import utc_now
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from typing import List, Optional
from fastapi import APIRouter, HTTPException, Depends, Query, Header, Request
from fastapi.responses import JSONResponse, FileResponse, StreamingResponse
from sqlalchemy import bindparam, text

from api.models.request_models import CallConnectRequest, BulkCallConnectRequest
from api.models.response_models import (
    CallConnectResponse,
    BulkCallConnectResponse,
    BulkSingleCallConnectResponse,
    CallInfo,
    ErrorResponse,
)
from api.dependencies.service_dependencies import get_call_service
from api.dependencies.tenant_dependencies import get_tenant_context, require_tenant_id, tenant_id_from_context
from api.dependencies.user_dependencies import (
    get_authenticated_user,
    get_authenticated_user_with_query_token,
)
from api.dependencies.auth_dependencies import get_authenticated_client
from api.models.user_context import UserContext
from services.auth_service import get_auth_service
from services.bulk_call_connect_service import get_bulk_call_connect_service
from repositories.call_history_repository import CallHistoryRepository
from repositories.tenant_repository import TenantRepository
from repositories.query_builder import get_sqlalchemy_engine
from clients.livekit_client import LiveKitClient
from utils.config import (
    get_egress_recording_output_dir,
    get_env_data_value,
    set_env_data_value,
    get_call_recording_enabled,
    set_servers_recording_enabled,
    get_livekit_api_key,
    get_livekit_api_secret,
    get_livekit_ws_url,
    get_recording_public_base_url,
)
from repositories.db_helper import update_live_call, move_live_call_to_call_details
from services.hls_monitor_service import get_hls_monitor_service, is_hls_monitor_enabled
from livekit.api.access_token import AccessToken, VideoGrants
from repositories.metrics_repository import MetricsRepository
from api.constants.status_codes import (
    LK001, LK002, LK104, LK300
)
from decimal import Decimal
from services.secure_wallet_service import SecureWalletService
from services.redis_service import get_redis_service

secure_wallet = SecureWalletService()

logger = logging.getLogger(__name__)

router = APIRouter()
call_history_repo = CallHistoryRepository()
tenant_repo = TenantRepository()
sqlalchemy_engine = get_sqlalchemy_engine()
PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Ensure .webm serves with an audio media type (mimetypes may default to video/webm).
mimetypes.add_type("audio/webm", ".webm")
mimetypes.add_type("application/vnd.apple.mpegurl", ".m3u8")
mimetypes.add_type("video/mp2t", ".ts")


def _custom_field_as_dict(custom_field) -> dict:
    if not custom_field:
        return {}
    if isinstance(custom_field, dict):
        return dict(custom_field)
    if hasattr(custom_field, "model_dump"):
        return custom_field.model_dump(exclude_none=False) or {}
    if hasattr(custom_field, "dict"):
        return custom_field.dict() or {}
    return {}


def _validate_bot_dynamic_variables(custom_field) -> None:
    """Block call start when required dynamic variables are missing."""
    cf = _custom_field_as_dict(custom_field)
    bot_id_raw = cf.get("bot_id") or cf.get("botId")
    if bot_id_raw in (None, ""):
        return
    try:
        bot_id = int(str(bot_id_raw).strip())
    except (TypeError, ValueError):
        return
    try:
        from bot_core.dynamic_variables import (
            extract_definitions_from_bot,
            extract_runtime_values,
            validate_required_variables,
        )
        from repositories.bot_repository import BotRepository
    except Exception as exc:
        logger.warning("Dynamic variable validation skipped: %s", exc)
        return

    bot = BotRepository().get_bot(bot_id)
    if not bot:
        return
    definitions = extract_definitions_from_bot(bot)
    if not definitions:
        return
    runtime = extract_runtime_values(cf, definitions)
    missing = validate_required_variables(definitions, runtime)
    if missing:
        raise HTTPException(
            status_code=400,
            detail={
                "success": False,
                "message": "Missing required variables.",
                "missing": missing,
            },
        )


def _ensure_call_access(call_sid: str, tenant_id: str) -> None:
    if not tenant_repo.call_belongs_to_tenant(call_sid, tenant_id):
        raise HTTPException(status_code=404, detail="Call not found")


def _safe_call_sid(call_sid: str) -> str:
    call_sid = (call_sid or "").strip()
    if not call_sid:
        raise ValueError("call_sid is required")
    allowed = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")
    if any(ch not in allowed for ch in call_sid):
        raise ValueError("invalid call_sid")
    return call_sid


def _resolve_hls_monitor_path(call_sid: str, file_path: str) -> Path:
    call_sid = _safe_call_sid(call_sid)
    rel = (file_path or "").lstrip("/")
    if not rel:
        raise ValueError("file_path is required")
    root = (Path(get_egress_recording_output_dir()).resolve() / "hls_monitor" / call_sid).resolve()
    path = (root / rel).resolve()
    path.relative_to(root)
    return path


def _get_live_call(call_sid: str) -> dict | None:
    try:
        with sqlalchemy_engine.connect() as conn:
            row = conn.execute(
                text("SELECT room_name, call_status FROM convoxccs_live_calls WHERE call_sid = :call_sid LIMIT 1"),
                {"call_sid": call_sid},
            ).fetchone()
        if not row:
            return None
        return {
            "room_name": str(row._mapping.get("room_name") or "").strip() or None,
            "call_status": str(row._mapping.get("call_status") or "").strip().lower() or None,
        }
    except Exception:
        return None


@router.get("/api/v1/monitor/hls/{call_sid}/{token}/{file_path:path}", tags=["Monitoring"])
async def serve_hls_monitor_file(call_sid: str, token: str, file_path: str):
    """
    Serve HLS monitor playlist + segment files generated by the adapter.

    Note: HLS players typically can't send custom headers for segment fetches. This route is
    intended for internal/admin use on a trusted network.
    """
    svc = get_hls_monitor_service()
    ok = await svc.validate_token(call_sid=call_sid, token=token)
    if not ok:
        raise HTTPException(status_code=403, detail="Invalid/expired token")

    try:
        path = _resolve_hls_monitor_path(call_sid, file_path)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid path")

    if not path.exists() or not path.is_file():
        raise HTTPException(status_code=404, detail="Not found")

    media_type, _ = mimetypes.guess_type(str(path))
    headers = {
        "Cache-Control": "no-store",
        "Access-Control-Allow-Origin": "*",
    }
    return FileResponse(str(path), media_type=media_type or "application/octet-stream", headers=headers)


@router.post("/api/v1/live-calls/{call_sid}/monitor/hls", tags=["Monitoring"])
async def start_live_call_hls_monitor(
    call_sid: str,
    _: UserContext = Depends(get_authenticated_user),
):
    if not is_hls_monitor_enabled():
        raise HTTPException(status_code=503, detail="HLS monitoring disabled by configuration")

    live = _get_live_call(call_sid)
    if not live or not live.get("room_name"):
        raise HTTPException(status_code=404, detail="Active call not found")
    status = live.get("call_status")
    if status not in ("answered",):
        raise HTTPException(status_code=409, detail=f"Call not answered yet (status={status or '-'})")

    svc = get_hls_monitor_service()
    try:
        monitor = await svc.ensure_monitor(call_sid=call_sid, room_name=live["room_name"])
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error("Failed to start HLS monitor for %s: %s", call_sid, e, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to start monitor")

    token_data = await svc.create_token(call_sid=call_sid)
    playlist_url = f"/api/v1/monitor/hls/{call_sid}/{token_data['token']}/{monitor.playlist_name}"
    playlist_path = Path(monitor.output_dir) / monitor.playlist_name

    return JSONResponse(
        status_code=200,
        content={
            "status_code": 200,
            "call_sid": call_sid,
            "room_name": monitor.room_name,
            "egress_id": monitor.egress_id,
            "playlist_url": playlist_url,
            "playlist_ready": playlist_path.exists(),
            "output_dir": monitor.output_dir,
            "token_expires_at": token_data["expires_at"],
        },
    )


@router.post("/api/v1/live-calls/{call_sid}/monitor/hls/stop", tags=["Monitoring"])
async def stop_live_call_hls_monitor(
    call_sid: str,
    _: UserContext = Depends(get_authenticated_user),
):
    if not is_hls_monitor_enabled():
        return JSONResponse(status_code=200, content={"status_code": 200, "status": "disabled"})

    svc = get_hls_monitor_service()
    try:
        result = await svc.stop_monitor(call_sid)
        return JSONResponse(status_code=200, content={"status_code": 200, **result})
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error("Failed to stop HLS monitor for %s: %s", call_sid, e, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to stop monitor")


@router.get("/api/v1/live-calls/{call_sid}/monitor/livekit", tags=["Monitoring"])
async def get_livekit_monitor_token(
    call_sid: str,
    _: UserContext = Depends(get_authenticated_user),
):
    live = _get_live_call(call_sid)
    if not live or not live.get("room_name"):
        raise HTTPException(status_code=404, detail="Active call not found")
    status = live.get("call_status")
    if status in ("hangup", "failed", "completed", "ended", "cancelled"):
        raise HTTPException(status_code=409, detail=f"Call not available for monitoring (status={status or '-'})")

    room_name = live["room_name"]
    ttl = timedelta(minutes=15)
    try:
        token = AccessToken(
            api_key=get_livekit_api_key(),
            api_secret=get_livekit_api_secret(),
        ).with_ttl(ttl)
        token.with_identity(f"admin-monitor-{call_sid}")
        grants = VideoGrants(
            room_join=True,
            room=room_name,
            can_publish=False,
            can_subscribe=True,
        )
        token.with_grants(grants)
        jwt = token.to_jwt()
    except Exception as e:
        logger.error("Failed to generate LiveKit monitor token for %s: %s", call_sid, e, exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to create monitor token")

    expires_at = (datetime.utcnow() + ttl).isoformat() + "Z"
    ws_url = get_livekit_ws_url()
    return JSONResponse(
        status_code=200,
        content={
            "status_code": 200,
            "call_sid": call_sid,
            "room_name": room_name,
            "ws_url": ws_url,
            "token": jwt,
            "expires_at": expires_at,
        },
    )


def _recording_allowed_roots() -> list[Path]:
    """Local dirs the call-history player is allowed to read from."""
    roots: list[Path] = []
    seen: set[str] = set()

    def _add(path_value: str | Path) -> None:
        try:
            resolved = Path(path_value).resolve()
        except Exception:
            return
        key = str(resolved)
        if key in seen:
            return
        seen.add(key)
        roots.append(resolved)

    _add(get_egress_recording_output_dir())
    _add(PROJECT_ROOT / "recordings")
    incoming_root = PROJECT_ROOT / "Incoming"
    _add(incoming_root / "recordings")
    if incoming_root.is_dir():
        for child in incoming_root.iterdir():
            if child.is_dir() and (
                child.name == "recordings" or child.name.startswith("recordings-")
            ):
                _add(child)
    return roots


def _is_allowed_recording_file(path_obj: Path, allowed_roots: list[Path], allowed_ext: set[str]) -> bool:
    for root in allowed_roots:
        try:
            path_obj.relative_to(root)
        except Exception:
            continue
        return (
            path_obj.exists()
            and path_obj.is_file()
            and path_obj.suffix.lower() in allowed_ext
        )
    return False


def _resolve_call_recording_path(call_sid: str) -> Path | None:
    """
    Resolve best available recording for a call.
    Preference: combined > sip > bot > any.
    """
    allowed_ext = {".ogg", ".webm", ".mp3", ".mp4", ".wav"}
    candidates = []
    for base_dir in _recording_allowed_roots():
        if not base_dir.exists():
            continue
        for p in base_dir.rglob(f"{call_sid}*"):
            if not p.is_file():
                continue
            suffix = p.suffix.lower()
            # Handles names like *_sip.mp3.ogg where suffix is .ogg
            if suffix not in allowed_ext:
                continue
            name = p.name.lower()
            if call_sid.lower() not in name:
                continue
            candidates.append(p)

    if not candidates:
        return None

    def score(path: Path) -> tuple[int, float]:
        name = path.name.lower()
        if "_combined." in name:
            prio = 4
        elif "_sip." in name:
            prio = 3
        elif "_bot." in name:
            prio = 2
        else:
            prio = 1
        return prio, path.stat().st_mtime

    candidates.sort(key=score, reverse=True)
    return candidates[0]


def _normalize_recording_raw(recording_url: str) -> str:
    """Turn a stored path or browser path into a project-relative recording path."""
    raw = str(recording_url or "").strip()
    if not raw:
        return ""
    if raw.startswith("http://") or raw.startswith("https://"):
        parsed = urlparse(raw)
        stored = (parse_qs(parsed.query).get("path") or [""])[0].strip()
        raw = stored or parsed.path
    prefix = "/var/www/html/livekit/"
    if raw.startswith(prefix):
        raw = raw[len(prefix):]
    raw = raw.lstrip("/")
    if raw.startswith("livekit/"):
        raw = raw[len("livekit/"):]
    return raw


def _resolve_recording_path_from_db_url(recording_url: str) -> Path | None:
    if not recording_url:
        return None
    raw = _normalize_recording_raw(recording_url)
    if not raw:
        return None

    allowed_roots = _recording_allowed_roots()
    allowed_ext = {".ogg", ".webm", ".mp3", ".wav", ".mp4"}

    def _is_allowed_file(path_obj: Path) -> bool:
        return _is_allowed_recording_file(path_obj, allowed_roots, allowed_ext)

    # Candidate 1: still an absolute path after normalize (outside the project prefix).
    direct_path = Path(recording_url.strip())
    if direct_path.is_absolute():
        resolved = direct_path.resolve()
        if _is_allowed_file(resolved):
            return resolved

    # Candidate 2: project-relative path, including Incoming/recordings and recordings.
    rel = raw[1:] if raw.startswith("/") else raw
    candidate = (PROJECT_ROOT / rel).resolve()
    if _is_allowed_file(candidate):
        return candidate

    # Extension fallback (common case: DB says .mp3 but egress wrote .ogg).
    parent = candidate.parent
    stem = candidate.stem
    if parent.exists() and parent.is_dir():
        fallback_ext_order = [".webm", ".ogg", ".mp3", ".wav", ".mp4"]
        for ext in fallback_ext_order:
            alt = (parent / f"{stem}{ext}").resolve()
            if _is_allowed_file(alt):
                return alt

    return None


def _resolve_sip_log_path(call_sid: str) -> Path | None:
    sip_root = PROJECT_ROOT / "logs" / "sip"
    if not sip_root.exists():
        return None
    for p in sip_root.rglob(f"{call_sid}.json"):
        if p.is_file():
            return p
    return None


def _resolve_transcript_path(call_sid: str) -> Path | None:
    transcript_root = PROJECT_ROOT / "logs" / "transcript"
    if not transcript_root.exists():
        return None
    # Adapter writes: transcription_{call_sid}.json under YYYY-MM-DD folder
    for p in transcript_root.rglob(f"transcription_{call_sid}.json"):
        if p.is_file():
            return p
    return None


@router.post(
    "/api/v1/Accounts/{account_id}/Calls/connect",
    response_model=CallConnectResponse,
    tags=["Calls"]
)
async def connect_call(
    account_id: str,
    payload: CallConnectRequest,
    request: Request,
    _: UserContext = Depends(get_authenticated_user)
):
    resolved_client_id = (account_id or "").strip() or "convox"

    # Optional wallet balance check — never blocks the call
    try:
        auth_header = request.headers.get("Authorization")
        if auth_header:
            token = auth_header.replace("Bearer ", "")
            import jwt
            decoded = jwt.decode(token, options={"verify_signature": False})
            tenant_id = decoded.get("tenant_id")

            if tenant_id:
                balance_data = await secure_wallet.get_wallet_balance(tenant_id)
                balance = Decimal(balance_data.get("balance", "0"))
                logger.info(f"✅ Wallet balance for call: {balance} (tenant: {tenant_id})")
            else:
                logger.warning("⚠️ Could not extract tenant_id, skipping balance check")
        else:
            logger.warning("⚠️ No Authorization header, skipping balance check")
    except Exception as e:
        logger.error(f"❌ Balance check failed, continuing call anyway: {e}")

    # # Always initiate the call after the optional balance check
    try:
        _validate_bot_dynamic_variables(payload.custom_field)
        call_service = get_call_service()
        tenant_id = getattr(request.state, 'tenant_id', None)
        auth_header = request.headers.get("Authorization")

        # Prefer tenant_id from JWT if request.state does not have it
        if not tenant_id and auth_header:
            try:
                import jwt
                token = auth_header.replace("Bearer ", "").strip()
                tenant_id = jwt.decode(token, options={"verify_signature": False}).get("tenant_id")
            except Exception:
                pass

        # Optional SIP peer override only — leave custom_field untouched otherwise.
        custom_field_for_dial = payload.custom_field
        cf_dict = _custom_field_as_dict(payload.custom_field)
        mediant_override = (
            str(getattr(payload, "MediantHost", None) or "").strip()
            or str(cf_dict.get("MediantHost") or "").strip()
            or str(cf_dict.get("mediant_host") or "").strip()
            or str(cf_dict.get("sip_host") or "").strip()
            or str(cf_dict.get("gateway_ip") or "").strip()
        )
        if mediant_override:
            cf_dict["mediant_host"] = mediant_override
            custom_field_for_dial = cf_dict

        call_info_dict = await call_service.initiate_call(
            client_id=resolved_client_id,
            from_number=payload.From,
            to_number=payload.To,
            websocket_url=payload.WebsocketUrl,
            status_callback=payload.StatusCallback,
            custom_field=custom_field_for_dial,
            tenant_id=tenant_id,
            user_id=getattr(request.state, 'user_id', None),
            mode=getattr(payload, "Mode", None) or "livekit",
            auth_header=auth_header,
        )

        # Store auth for hangup-time CPASS debit + prefetch rate into Redis
        try:
            from services.voicebot_pricing import store_call_auth, fetch_and_cache_voicebot_rate
            call_sid = call_info_dict.get("Sid") or call_info_dict.get("call_sid")
            if call_sid and auth_header:
                store_call_auth(str(call_sid), auth_header)
            if tenant_id:
                fetch_and_cache_voicebot_rate(str(tenant_id))
        except Exception as billing_prep_err:
            logger.warning(f"Billing prep failed (call continues): {billing_prep_err}")

        call_info = CallInfo(**call_info_dict)
        return CallConnectResponse(
            status_code=LK001,
            Calls=call_info
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error connecting call: {e}", exc_info=True)

        error_message = "Call connection failed"
        error_str = str(e).lower()

        if "invalid client_id" in error_str or ("client id" in error_str and "not found" in error_str):
            error_message = "Invalid client_id"
        elif "websocket" in error_str or "websocket connection failed" in error_str:
            error_message = "websocket connection failed"

        error_detail = ErrorResponse(
            status_code=LK300,
            ClientId=resolved_client_id,
            From=payload.From,
            To=payload.To,
            StatusCallback=payload.StatusCallback,
            WebsocketUrl=payload.WebsocketUrl,
            custom_field=payload.custom_field.model_dump() if payload.custom_field else None,
            error_message=error_message
        )

        return JSONResponse(
            status_code=500,
            content=error_detail.model_dump()
        )


@router.post(
    "/api/v1/Accounts/{account_id}/Calls/bulk-connect",
    response_model=BulkSingleCallConnectResponse,
    tags=["Calls"],
)
async def bulk_single_call_connect(
    account_id: str,
    payload: CallConnectRequest,
    request: Request,
    client: dict = Depends(get_authenticated_client),
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
    x_idempotency_key: Optional[str] = Header(None, alias="X-Idempotency-Key"),
    x_request_id: Optional[str] = Header(None, alias="X-Request-Id"),
):
    """
    High-volume single-call initiation with CPS + trunk channel capacity guards.

    Auth: JWT from POST /api/v1/auth/external/login (Basic Auth) or
    POST /api/v1/auth/login. Not ConVox/CPaaS org SSO.
    Capacity: convoxccs_trunks.channels via From DID (not campaigns).
    """
    resolved_idem = (
        (idempotency_key or "").strip()
        or (x_idempotency_key or "").strip()
        or (x_request_id or "").strip()
        or None
    )
    request_id = (x_request_id or "").strip() or str(uuid.uuid4())

    _validate_bot_dynamic_variables(payload.custom_field)

    # Optional MediantHost only for VAD/lab. No override → existing DID route IP.
    custom_field_for_dial = payload.custom_field
    cf_dict = _custom_field_as_dict(payload.custom_field)
    mediant_override = (
        str(getattr(payload, "MediantHost", None) or "").strip()
        or str(cf_dict.get("MediantHost") or "").strip()
        or str(cf_dict.get("mediant_host") or "").strip()
        or str(cf_dict.get("sip_host") or "").strip()
        or str(cf_dict.get("gateway_ip") or "").strip()
    )
    if mediant_override:
        cf_dict["mediant_host"] = mediant_override
        custom_field_for_dial = cf_dict

    service = get_bulk_call_connect_service()
    outcome = await service.connect(
        account_id=account_id,
        client=client,
        from_number=payload.From,
        to_number=payload.To,
        websocket_url=payload.WebsocketUrl,
        status_callback=payload.StatusCallback,
        custom_field=custom_field_for_dial,
        idempotency_key=resolved_idem,
        request_id=request_id,
        tenant_id=getattr(request.state, "tenant_id", None) or client.get("tenant_id"),
        mode=getattr(payload, "Mode", None) or "livekit",
        auth_header=request.headers.get("Authorization"),
    )

    # Never leak internal reserved_slots
    if isinstance(outcome.body, dict):
        outcome.body.pop("reserved_slots", None)

    if outcome.http_status == 200:
        calls_raw = outcome.body.get("Calls") or {}
        if isinstance(calls_raw, dict):
            try:
                outcome.body["Calls"] = CallInfo(**calls_raw).model_dump()
            except Exception:
                outcome.body["Calls"] = calls_raw
        return JSONResponse(status_code=200, content=outcome.body)

    headers = outcome.headers or {}
    return JSONResponse(
        status_code=outcome.http_status,
        content=outcome.body,
        headers=headers,
    )


@router.post(
    "/api/v1/Accounts/{account_id}/MultipleCalls/connect",
    response_model=BulkCallConnectResponse,
    tags=["Calls"]
)
async def bulk_connect_calls(
    account_id: str,
    payload: BulkCallConnectRequest,
    request: Request,
    _: UserContext = Depends(get_authenticated_user),
):
    try:
        resolved_client_id = (account_id or "").strip() or "convox"
        if not payload.To or len(payload.To) == 0:
            return JSONResponse(
                status_code=400,
                content={
                    "status_code": LK104,
                    "message": "At least one phone number is required in 'To' field",
                    "error": "At least one phone number is required in 'To' field"
                }
            )

        # Guardrail: this endpoint is not meant for very large lead uploads.
        # For 10-lakh style uploads, use the campaign list upload flow.
        max_bulk_to = 5000
        if len(payload.To) > max_bulk_to:
            return JSONResponse(
                status_code=413,
                content={
                    "status_code": LK300,
                    "message": f"Payload too large: too many numbers ({len(payload.To)}). Max allowed is {max_bulk_to}.",
                    "error": "Too many numbers for bulk connect. Use List Upload for large lead files.",
                },
            )
        
        logger.info(f"Received bulk call connect request:")
        logger.info(f"  AccountId (from path): {account_id}")
        logger.info(f"  ClientId (from body): {payload.ClientId}")
        logger.info(f"  From: {payload.From}")
        logger.info(f"  To: {payload.To} ({len(payload.To)} numbers)")
        logger.info(f"  WebsocketUrl: {payload.WebsocketUrl}")
        logger.info(f"  StatusCallback: {payload.StatusCallback}")
        logger.info(f"  custom_field: {payload.custom_field}")
        
        _validate_bot_dynamic_variables(payload.custom_field)
        call_service = get_call_service()
        
        calls_list = await call_service.initiate_bulk_calls(
            client_id=resolved_client_id,
            from_number=payload.From,
            to_numbers=payload.To,
            websocket_url=payload.WebsocketUrl,
            status_callback=payload.StatusCallback,
            custom_field=payload.custom_field,
            tenant_id=getattr(request.state, 'tenant_id', None),
            user_id=getattr(request.state, 'user_id', None)
        )

        try:
            from services.voicebot_pricing import store_call_auth, fetch_and_cache_voicebot_rate
            auth_header = request.headers.get("Authorization")
            tenant_id = getattr(request.state, 'tenant_id', None)
            if not tenant_id and auth_header:
                import jwt
                token = auth_header.replace("Bearer ", "").strip()
                tenant_id = jwt.decode(token, options={"verify_signature": False}).get("tenant_id")
            if auth_header:
                for call_dict in calls_list:
                    call_sid = call_dict.get("Sid") or call_dict.get("call_sid")
                    if call_sid:
                        store_call_auth(str(call_sid), auth_header)
            if tenant_id:
                fetch_and_cache_voicebot_rate(str(tenant_id))
        except Exception as billing_prep_err:
            logger.warning(f"Bulk billing prep failed (calls continue): {billing_prep_err}")
        
        calls = [CallInfo(**call_dict) for call_dict in calls_list]
        
        response = BulkCallConnectResponse(
            status_code=LK002,
            Calls=calls
        )
        
        logger.info(f"Bulk call request processed: {len(calls)} calls queued for processing")
        return response
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error in bulk connect calls: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK300,
                "message": "Bulk call connection failed",
                "error": f"Failed to connect bulk calls: {str(e)}"
            }
        )


@router.get("/api/v1/health/status", tags=["Health"], dependencies=[Depends(get_tenant_context)])
async def health_check():
    from repositories.db_helper import get_connection_pool
    from repositories.metrics_repository import MetricsRepository

    call_service = get_call_service()
    metrics_repo = MetricsRepository()
    pool = get_connection_pool()
    pool_metrics = pool.get_pool_metrics()

    active_calls = await metrics_repo.get_active_calls_count()
    queue_size = await metrics_repo.get_queue_size()

    bulk_metrics = {}
    try:
        from services.bulk_call_capacity_service import get_bulk_call_capacity_service
        bulk_metrics = get_bulk_call_capacity_service().get_metrics()
    except Exception:
        bulk_metrics = {}

    return {
        "status": "healthy",
        "timestamp": datetime.utcnow().isoformat(),
        "active_calls": active_calls,
        "queue_size": queue_size,
        "cps_limit": call_service.CPS_LIMIT,
        "queue_processor_running": call_service.call_queue_processor_running,
        "connection_pool": pool_metrics,
        "bulk_connect": bulk_metrics,
    }


@router.get("/api/v1/call-history", tags=["Calls"], dependencies=[Depends(get_tenant_context)])
async def get_call_history(
    page: int = Query(1, ge=1),
    size: int = Query(10, ge=1, le=100),
    start_date: str | None = Query(None, description="YYYY-MM-DD"),
    end_date: str | None = Query(None, description="YYYY-MM-DD"),
    campaign_id: int | None = Query(None),
    list_id: int | None = Query(None),
    mobile_number: str | None = Query(None),
    call_sid: str | None = Query(None),
    call_type: str | None = Query(
        None,
        description="Filter by call type: OUTBOUND | INCOMING | INBOUND (aliases supported)",
    ),
    website_call: bool | None = Query(
        None,
        description="If true, only return website calls (website_call=1)",
    ),
    did_number: str | None = Query(
        None,
        description="Filter by DID / caller number",
    ),
    media_mode: str | None = Query(
        None,
        description="Filter channel: webrtc | phone (g711/livekit)",
    ),
    timezone: str | None = Query(
        None,
        description="IANA timezone for the date range. Defaults to Asia/Kolkata.",
    ),
    tenant_id: str = Depends(require_tenant_id),
):
    rows, total, billed_minutes, outbound_count, inbound_count, completed_count, unsuccessful_count, avg_duration_seconds = await call_history_repo.get_call_history(
        page=page,
        size=size,
        start_date=start_date,
        end_date=end_date,
        campaign_id=campaign_id,
        list_id=list_id,
        mobile_number=mobile_number,
        call_sid=call_sid,
        tenant_id=tenant_id,
        call_type=call_type,
        website_call=website_call,
        did_number=did_number,
        time_zone=timezone,
        media_mode=media_mode,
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
            "billed_minutes": billed_minutes,
            "outbound_count": outbound_count,
            "inbound_count": inbound_count,
            "completed_count": completed_count,
            "unsuccessful_count": unsuccessful_count,
            "avg_duration_seconds": avg_duration_seconds,
        },
    )


@router.get("/api/v1/call-history/stream", tags=["Calls"], dependencies=[Depends(get_tenant_context)])
async def stream_call_history(
    start_date: str | None = Query(None, description="YYYY-MM-DD"),
    end_date: str | None = Query(None, description="YYYY-MM-DD"),
    campaign_id: int | None = Query(None),
    list_id: int | None = Query(None),
    mobile_number: str | None = Query(None),
    call_sid: str | None = Query(None),
    call_type: str | None = Query(
        None,
        description="Filter by call type: OUTBOUND | INCOMING | INBOUND (aliases supported)",
    ),
    website_call: bool | None = Query(
        None,
        description="If true, only return website calls (website_call=1)",
    ),
    did_number: str | None = Query(
        None,
        description="Filter by DID / caller number",
    ),
    media_mode: str | None = Query(
        None,
        description="Filter channel: webrtc | phone",
    ),
    batch_size: int = Query(1000, ge=100, le=5000),
    timezone: str | None = Query(None),
    user_context: UserContext = Depends(get_authenticated_user_with_query_token),
):
    """
    Stream call history as NDJSON for very large reports.
    Each line is one JSON object (one call row).
    """
    tenant_id = tenant_id_from_context(user_context)

    def row_stream():
        for row in call_history_repo.stream_call_history_rows(
            start_date=start_date,
            end_date=end_date,
            campaign_id=campaign_id,
            list_id=list_id,
            mobile_number=mobile_number,
            call_sid=call_sid,
            tenant_id=tenant_id,
            call_type=call_type,
            website_call=website_call,
            did_number=did_number,
            time_zone=timezone,
            media_mode=media_mode,
            batch_size=batch_size,
        ):
            yield json.dumps(row, ensure_ascii=False) + "\n"

    headers = {
        "Cache-Control": "no-cache",
        "X-Content-Type-Options": "nosniff",
    }
    return StreamingResponse(row_stream(), media_type="application/x-ndjson", headers=headers)


def _csv_cell(value) -> str:
    if value is None:
        return ""
    return str(value)


def _billed_minutes(row: dict) -> int:
    answered = row.get("call_answer") not in (None, "")
    try:
        talk = int(row.get("answer_duration") or 0)
    except (TypeError, ValueError):
        talk = 0
    if answered or talk > 0:
        return (max(talk, 1) + 59) // 60
    return 0


def _recording_path(row: dict) -> str:
    """Full recording URL the customer can open. No access token."""
    raw = _normalize_recording_raw(row.get("recording_url") or row.get("call_recording") or "")
    if not raw:
        return ""
    base = (get_recording_public_base_url() or "").strip().rstrip("/")
    if base.endswith("/livekit"):
        return f"{base}/{raw}"
    if base:
        return f"{base}/livekit/{raw}"
    return f"livekit/{raw}"


def _media_mode_label(media_mode, row=None) -> str:
    raw = str(media_mode or "").strip().lower()
    if not raw and isinstance(row, dict):
        raw = str(row.get("media_mode") or "").strip().lower()
        if not raw:
            room = str(row.get("room_name") or "")
            if room.startswith("ws-talk-"):
                raw = "webrtc"
            elif room.startswith("g711-"):
                raw = "g711"
    if raw in {"webrtc", "browser_ws", "ws-talk", "ws_talk"}:
        return "WebRTC"
    if raw in {"g711", "g.711"}:
        return "Phone (G.711)"
    if raw == "livekit":
        return "Phone (LiveKit)"
    if raw in {"phone", "sip"}:
        return "Phone"
    return "Phone"


def _direction_label(call_type) -> str:
    kind = str(call_type or "").strip().upper()
    if kind == "OUTBOUND":
        return "Outbound"
    if kind in {"INCOMING", "INBOUND"}:
        return "Inbound"
    return kind


@router.get("/api/v1/call-history/export", tags=["Calls"], dependencies=[Depends(get_tenant_context)])
async def export_call_history_csv(
    start_date: str | None = Query(None, description="YYYY-MM-DD"),
    end_date: str | None = Query(None, description="YYYY-MM-DD"),
    campaign_id: int | None = Query(None),
    list_id: int | None = Query(None),
    mobile_number: str | None = Query(None),
    call_sid: str | None = Query(None),
    call_type: str | None = Query(None),
    website_call: bool | None = Query(None),
    did_number: str | None = Query(None),
    media_mode: str | None = Query(None, description="webrtc | phone"),
    timezone: str | None = Query(None),
    tenant_id: str = Depends(require_tenant_id),
):
    """Download the filtered call report as CSV. Same filters as the report table."""
    headers_row = [
        "Time",
        "Direction",
        "Channel",
        "From",
        "To",
        "Campaign",
        "List",
        "Status",
        "Hangup cause",
        "Ringing seconds",
        "Talk seconds",
        "Billed minutes",
        "Call ID",
        "Recording",
    ]

    def csv_stream():
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(headers_row)
        yield buffer.getvalue()
        buffer.seek(0)
        buffer.truncate(0)
        for row in call_history_repo.stream_call_history_rows(
            start_date=start_date,
            end_date=end_date,
            campaign_id=campaign_id,
            list_id=list_id,
            mobile_number=mobile_number,
            call_sid=call_sid,
            tenant_id=tenant_id,
            call_type=call_type,
            website_call=website_call,
            did_number=did_number,
            time_zone=timezone,
            media_mode=media_mode,
        ):
            writer.writerow([
                _csv_cell(row.get("call_start") or row.get("created_datetime")),
                _direction_label(row.get("call_type")),
                _media_mode_label(row.get("media_mode"), row),
                _csv_cell(row.get("from_number")),
                _csv_cell(row.get("to_number")),
                _csv_cell(row.get("campaign_name")),
                _csv_cell(row.get("list_name")),
                _csv_cell(row.get("call_status")),
                _csv_cell(row.get("hangup_cause")),
                _csv_cell(row.get("ringing_duration")),
                _csv_cell(row.get("answer_duration")),
                _billed_minutes(row),
                _csv_cell(row.get("call_sid")),
                _recording_path(row),
            ])
            yield buffer.getvalue()
            buffer.seek(0)
            buffer.truncate(0)

    stamp = datetime.utcnow().strftime("%Y%m%d")
    filename = f"call-report-{stamp}.csv"
    return StreamingResponse(
        csv_stream(),
        media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/api/v1/call-history/recording-file", tags=["Calls"])
async def get_call_recording_file(
    path: str = Query(..., description="Recording path stored in call_details"),
    _: UserContext = Depends(get_authenticated_user_with_query_token),
):
    recording_path = _resolve_recording_path_from_db_url(path)
    if not recording_path:
        raise HTTPException(status_code=404, detail="Recording not found")

    media_type, _ = mimetypes.guess_type(str(recording_path))
    return FileResponse(
        path=str(recording_path),
        media_type=media_type or "application/octet-stream",
        filename=recording_path.name,
    )


@router.get("/api/v1/call-history/{call_sid}/recording", tags=["Calls"])
async def get_call_recording(
    call_sid: str,
    user_context: UserContext = Depends(get_authenticated_user_with_query_token),
):
    """Serve recording by call_sid. Accepts ?access_token= for <audio src> playback."""
    tenant_id = tenant_id_from_context(user_context)
    _ensure_call_access(call_sid, tenant_id)
    recording_path = _resolve_call_recording_path(call_sid)
    if not recording_path:
        raise HTTPException(status_code=404, detail="Recording not found")

    media_type, _ = mimetypes.guess_type(str(recording_path))
    return FileResponse(
        path=str(recording_path),
        media_type=media_type or "audio/wav",
        filename=recording_path.name,
        headers={
            # Allow <audio> range requests / seeking in the browser player.
            "Accept-Ranges": "bytes",
            "Cache-Control": "private, max-age=60",
        },
    )


@router.get("/metrics", tags=["Monitoring"], dependencies=[Depends(get_tenant_context)])
async def get_metrics():
    from repositories.db_helper import get_connection_pool
    from repositories.metrics_repository import MetricsRepository

    call_service = get_call_service()
    metrics_repo = MetricsRepository()
    pool = get_connection_pool()
    pool_metrics = pool.get_pool_metrics()

    active_calls = await metrics_repo.get_active_calls_count()
    queue_size = await metrics_repo.get_queue_size()

    bulk_metrics = {}
    try:
        from services.bulk_call_capacity_service import get_bulk_call_capacity_service
        bulk_metrics = get_bulk_call_capacity_service().get_metrics()
    except Exception:
        bulk_metrics = {}

    return {
        "timestamp": datetime.utcnow().isoformat(),
        "calls": {
            "active": active_calls,
            "active_live_calls": active_calls,
            "queued": queue_size,
            "cps_limit": call_service.CPS_LIMIT,
            "queue_processor_running": call_service.call_queue_processor_running
        },
        "bulk_connect": bulk_metrics,
        "database": {
            "connection_pool": pool_metrics
        },
        "system": {
            "status": "operational" if pool_metrics["utilization_percent"] < 90 else "warning"
        }
    }


@router.get("/api/v1/live-calls/count", tags=["Monitoring"], dependencies=[Depends(get_tenant_context)])
async def get_live_calls_count(tenant_id: str = Depends(require_tenant_id)):
    """
    Return active call counts from convoxccs_live_calls (outbound + incoming).
    """
    try:
        sql = text(
            """
            SELECT
                SUM(
                    CASE
                        WHEN UPPER(COALESCE(call_type, '')) = 'OUTBOUND'
                             AND LOWER(COALESCE(call_status, '')) IN ('queued', 'initiated', 'ringing', 'answered')
                        THEN 1 ELSE 0
                    END
                ) AS outbound_count,
                SUM(
                    CASE
                        WHEN UPPER(COALESCE(call_type, '')) = 'INCOMING'
                             AND LOWER(COALESCE(call_status, '')) NOT IN (
                                 'completed', 'failed', 'no-answer', 'busy', 'disconnected',
                                 'hangup', 'ended', 'cancelled', 'queued'
                             )
                        THEN 1 ELSE 0
                    END
                ) AS incoming_count
            FROM convoxccs_live_calls
            WHERE tenant_id = :tenant_id
            """
        )
        with sqlalchemy_engine.connect() as conn:
            row = conn.execute(sql, {"tenant_id": tenant_id}).mappings().first() or {}
        outbound = int(row.get("outbound_count") or 0)
        incoming = int(row.get("incoming_count") or 0)
        active = outbound + incoming
    except Exception as e:
        logger.error(f"Error fetching live_calls count: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to fetch live calls count")

    incoming_redis_queued = 0
    outbound_redis_queued = 0
    try:
        from repositories.campaign_repository import CampaignRepository
        from services.inbound_queue_service import get_inbound_queue_service
        from services.redis_service import get_redis_service
        from services.tenant_did_service import get_tenant_did_service

        dids = await get_tenant_did_service().list_tenant_dids(tenant_id=tenant_id)
        campaign_repo = CampaignRepository()
        campaigns = await campaign_repo.get_all_campaigns(tenant_id=tenant_id)
        redis_service = get_redis_service()
        campaign_ids = []
        for campaign in campaigns or []:
            campaign_id = campaign.get("campaign_id")
            campaign_ids.append(campaign_id)
            if campaign.get("from_number"):
                dids.append(str(campaign.get("from_number")))
            outbound_redis_queued += int(
                redis_service.get_queue_length(redis_service.get_queue_key(campaign_id)) or 0
            )
        if campaign_ids:
            with sqlalchemy_engine.connect() as conn:
                rows = conn.execute(
                    text(
                        """
                        SELECT did_number
                        FROM convoxccs_campaign_dids
                        WHERE campaign_id IN :campaign_ids
                        """
                    ).bindparams(bindparam("campaign_ids", expanding=True)),
                    {"campaign_ids": campaign_ids},
                ).fetchall()
            for row in rows:
                did_number = row._mapping.get("did_number")
                if did_number:
                    dids.append(str(did_number))
        incoming_redis_queued = get_inbound_queue_service().waiting_count(dids)
    except Exception as e:
        logger.warning("Failed to read Redis queue counts: %s", e)

    return {
        "timestamp": datetime.utcnow().isoformat(),
        "active_live_calls": active,
        "outbound_live_calls": outbound,
        "incoming_live_calls": incoming,
        "incoming_redis_queued": incoming_redis_queued,
        "outbound_redis_queued": outbound_redis_queued,
    }


@router.get("/api/v1/live-calls", tags=["Monitoring"], dependencies=[Depends(get_tenant_context)])
async def get_live_calls_details(tenant_id: str = Depends(require_tenant_id)):
    """
    Return live call rows for dashboard table.
    Includes OUTBOUND and INCOMING active calls.
    """
    try:
        sql = text(
            """
            SELECT
                lc.call_sid,
                CASE
                    WHEN UPPER(COALESCE(lc.call_type, '')) = 'INCOMING' THEN lc.from_number
                    ELSE lc.to_number
                END AS caller_number,
                CASE
                    WHEN UPPER(COALESCE(lc.call_type, '')) = 'INCOMING' THEN lc.to_number
                    ELSE lc.from_number
                END AS did_number,
                COALESCE(lc.campaign_id, mm.campaign_id) AS campaign_id,
                c.campaign_name,
                mm.list_id,
                ml.list_name,
                lc.call_type,
                lc.call_status,
                lc.call_status AS sip_status,
                lc.room_name,
                lc.call_start,
                lc.created_datetime,
                -- call_start is often FROM_UNIXTIME() (session TZ); match with NOW(),
                -- not UTC_TIMESTAMP(), or live duration collapses to 0 under IST.
                GREATEST(
                    0,
                    TIMESTAMPDIFF(
                        SECOND,
                        COALESCE(lc.call_start, lc.created_datetime),
                        NOW()
                    )
                ) AS duration_seconds
            FROM convoxccs_live_calls lc
            LEFT JOIN (
                SELECT call_sid, MAX(list_id) AS list_id, MAX(campaign_id) AS campaign_id
                FROM convoxccs_mobile_numbers GROUP BY call_sid
            ) mm ON mm.call_sid = lc.call_sid
            LEFT JOIN convoxccs_campaigns c ON c.campaign_id = COALESCE(lc.campaign_id, mm.campaign_id)
            LEFT JOIN convoxccs_mobile_lists ml ON ml.list_id = mm.list_id
            WHERE lc.tenant_id = :tenant_id
              AND (
                    (
                        UPPER(COALESCE(lc.call_type, '')) = 'OUTBOUND'
                        AND LOWER(COALESCE(lc.call_status, '')) IN ('queued', 'initiated', 'ringing', 'answered')
                    )
                    OR (
                        UPPER(COALESCE(lc.call_type, '')) = 'INCOMING'
                        AND LOWER(COALESCE(lc.call_status, '')) NOT IN (
                            'completed', 'failed', 'no-answer', 'busy', 'disconnected', 'hangup', 'ended', 'cancelled'
                        )
                    )
                  )
            ORDER BY lc.created_datetime DESC
            """
        )

        with sqlalchemy_engine.connect() as conn:
            rows = conn.execute(sql, {"tenant_id": tenant_id}).fetchall()

        records = []
        for row in rows:
            item = dict(row._mapping)
            try:
                item["duration_seconds"] = max(0, int(item.get("duration_seconds") or 0))
            except Exception:
                item["duration_seconds"] = 0
            records.append(item)

        outbound = [r for r in records if str(r.get("call_type") or "").upper() == "OUTBOUND"]
        incoming = [r for r in records if str(r.get("call_type") or "").upper() == "INCOMING"]

        return {
            "timestamp": datetime.utcnow().isoformat(),
            "count": len(records),
            "outbound_count": len(outbound),
            "incoming_count": len(incoming),
            "records": records,
            "outbound_records": outbound,
            "incoming_records": incoming,
        }
    except Exception as e:
        logger.error(f"Error fetching live calls details: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to fetch live calls")



@router.get("/api/v1/live-calls/{call_sid}/sip-log", tags=["Monitoring"])
async def get_live_call_sip_log(
    call_sid: str,
    limit: int = Query(200, ge=1, le=2000),
    tenant_id: str = Depends(require_tenant_id),
):
    """
    Return parsed SIP log events for a call_sid.
    Source files: logs/sip/YYYY-MM-DD/{call_sid}.json (JSONL).
    """
    _ensure_call_access(call_sid, tenant_id)
    log_path = _resolve_sip_log_path(call_sid)
    if not log_path:
        return JSONResponse(
            status_code=200,
            content={
                "status_code": 200,
                "call_sid": call_sid,
                "count": 0,
                "records": [],
                "file_path": None,
            },
        )

    records = deque(maxlen=limit)
    try:
        with open(log_path, "r", encoding="utf-8") as f:
            for line in f:
                raw = line.strip()
                if not raw:
                    continue
                try:
                    records.append(json.loads(raw))
                except Exception:
                    records.append({"raw": raw})
    except Exception as e:
        logger.error(f"Error reading SIP log {log_path}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to read SIP log")

    return JSONResponse(
        status_code=200,
        content={
            "status_code": 200,
            "call_sid": call_sid,
            "count": len(records),
            "records": list(records),
            "file_path": str(log_path),
        },
    )


@router.get("/api/v1/live-calls/{call_sid}/transcript", tags=["Monitoring"])
async def get_live_call_transcript(
    call_sid: str,
    tenant_id: str = Depends(require_tenant_id),
):
    """
    Return transcript JSON for a call_sid.
    Source files: logs/transcript/YYYY-MM-DD/transcription_{call_sid}.json
    """
    _ensure_call_access(call_sid, tenant_id)
    log_path = _resolve_transcript_path(call_sid)
    if not log_path:
        return JSONResponse(
            status_code=200,
            content={
                "status_code": 200,
                "call_sid": call_sid,
                "transcriptions": [],
                "file_path": None,
            },
        )
    try:
        with open(log_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:
        logger.error(f"Error reading transcript log {log_path}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to read transcript log")

    # Ensure response always contains transcriptions list
    if not isinstance(data, dict):
        data = {}
    data.setdefault("transcriptions", [])
    data["file_path"] = str(log_path)
    data["call_sid"] = call_sid
    data["status_code"] = 200

    return JSONResponse(status_code=200, content=data)


@router.get("/api/v1/live-calls/{call_sid}/transcript/stream", tags=["Monitoring"])
async def stream_live_call_transcript(
    call_sid: str,
    user_context: UserContext = Depends(get_authenticated_user_with_query_token),
):
    """
    Stream transcript updates as Server-Sent Events (SSE).
    Sends only new transcript entries after the stream opens.
    """
    _ensure_call_access(call_sid, tenant_id_from_context(user_context))
    log_path = _resolve_transcript_path(call_sid)

    async def event_generator():
        last_count = 0
        while True:
            try:
                if not log_path or not log_path.exists():
                    yield ": keep-alive\n\n"
                    await asyncio.sleep(1.0)
                    continue

                with open(log_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                transcriptions = data.get("transcriptions") or []
                if last_count == 0:
                    last_count = len(transcriptions)
                elif len(transcriptions) > last_count:
                    for entry in transcriptions[last_count:]:
                        payload = json.dumps(entry, ensure_ascii=False)
                        yield f"data: {payload}\n\n"
                    last_count = len(transcriptions)
                else:
                    yield ": keep-alive\n\n"
            except Exception:
                yield ": keep-alive\n\n"
            await asyncio.sleep(1.0)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/api/v1/system/ivr-mode", tags=["Monitoring"])
async def get_ivr_mode(_: UserContext = Depends(get_authenticated_user)):
    """
    Return current runtime IVR/Bot mode.
    IVR_MODE=1 => ivr, IVR_MODE=0 => bot
    """
    raw = (get_env_data_value("IVR_MODE", "0") or "0").strip()
    enabled = raw in ("1", "true", "True", "yes", "Y", "on")
    return JSONResponse(
        status_code=200,
        content={
            "status_code": 200,
            "mode": "ivr" if enabled else "bot",
            "ivr_enabled": enabled,
            "raw_value": raw,
        },
    )


@router.post("/api/v1/system/ivr-mode", tags=["Monitoring"])
async def update_ivr_mode(payload: dict, _: UserContext = Depends(get_authenticated_user)):
    """
    Set runtime IVR/Bot mode.
    Accepted payload:
    - {"mode":"ivr"} or {"mode":"bot"}
    - {"ivr_enabled": true|false}
    """
    mode_raw = str(payload.get("mode", "") or "").strip().lower()
    ivr_enabled_raw = payload.get("ivr_enabled", None)

    if mode_raw in ("ivr", "bot"):
        ivr_enabled = mode_raw == "ivr"
    elif isinstance(ivr_enabled_raw, bool):
        ivr_enabled = ivr_enabled_raw
    else:
        return JSONResponse(
            status_code=400,
            content={
                "status_code": LK300,
                "message": "Invalid payload",
                "error": "Provide mode='ivr'|'bot' or ivr_enabled=true|false",
            },
        )

    write_ok = set_env_data_value("IVR_MODE", "1" if ivr_enabled else "0")
    if not write_ok:
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK300,
                "message": "Failed to update IVR mode",
                "error": "Could not persist IVR_MODE",
            },
        )

    return JSONResponse(
        status_code=200,
        content={
            "status_code": 200,
            "message": "IVR mode updated",
            "mode": "ivr" if ivr_enabled else "bot",
            "ivr_enabled": ivr_enabled,
            "raw_value": "1" if ivr_enabled else "0",
        },
    )


@router.get("/api/v1/system/recording-mode", tags=["Monitoring"])
async def get_recording_mode(_: UserContext = Depends(get_authenticated_user)):
    """
    Return current call recording mode from config/servers.yaml recording.enabled.
    """
    enabled = get_call_recording_enabled(True)
    raw = "1" if enabled else "0"
    return JSONResponse(
        status_code=200,
        content={
            "status_code": 200,
            "mode": "enabled" if enabled else "disabled",
            "recording_enabled": enabled,
            "raw_value": raw,
        },
    )


@router.post("/api/v1/system/recording-mode", tags=["Monitoring"])
async def update_recording_mode(payload: dict, _: UserContext = Depends(get_authenticated_user)):
    """
    Set call recording mode in config/servers.yaml (recording.enabled).
    Accepted payload:
    - {"mode":"enabled"} or {"mode":"disabled"}
    - {"recording_enabled": true|false}
    """
    mode_raw = str(payload.get("mode", "") or "").strip().lower()
    rec_enabled_raw = payload.get("recording_enabled", None)

    if mode_raw in ("enabled", "disabled"):
        recording_enabled = mode_raw == "enabled"
    elif isinstance(rec_enabled_raw, bool):
        recording_enabled = rec_enabled_raw
    else:
        return JSONResponse(
            status_code=400,
            content={
                "status_code": LK300,
                "message": "Invalid payload",
                "error": "Provide mode='enabled'|'disabled' or recording_enabled=true|false",
            },
        )

    write_ok = set_servers_recording_enabled(recording_enabled)
    if not write_ok:
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK300,
                "message": "Failed to update recording mode",
                "error": "Could not persist recording.enabled in servers.yaml",
            },
        )

    return JSONResponse(
        status_code=200,
        content={
            "status_code": 200,
            "message": "Recording mode updated",
            "mode": "enabled" if recording_enabled else "disabled",
            "recording_enabled": recording_enabled,
            "raw_value": "1" if recording_enabled else "0",
        },
    )


@router.post("/api/v1/live-calls/{call_sid}/hangup", tags=["Calls"])
async def hangup_live_call(
    call_sid: str,
    tenant_id: str = Depends(require_tenant_id),
    request: Request = None,  # Add this
):
    """
    Force hangup an active live call by removing SIP participant from LiveKit room.
    """
    _ensure_call_access(call_sid, tenant_id)
    auth_header = request.headers.get("Authorization") if request else None
    try:
        row_sql = text(
            """
            SELECT call_sid, room_name, to_number, call_status
            FROM convoxccs_live_calls WHERE call_sid = :call_sid
            LIMIT 1
            """
        )
        with sqlalchemy_engine.connect() as conn:
            row = conn.execute(row_sql, {"call_sid": call_sid}).fetchone()

        if not row:
            return JSONResponse(
                status_code=200,
                content={
                    "status_code": 200,
                    "message": "Call is already ended or not active",
                    "call_sid": call_sid,
                    "result": "already-ended",
                },
            )

        live = dict(row._mapping)
        room_name = live.get("room_name")
        to_number = live.get("to_number")

        if not room_name:
            raise HTTPException(status_code=400, detail="Room not found for this live call")

        lk = LiveKitClient()
        try:
            participants = await lk.list_participants(room_name)

            target_identity = None
            preferred = f"sip-outbound-{to_number}" if to_number else None

            if preferred:
                for p in participants:
                    if p.get("identity") == preferred:
                        target_identity = preferred
                        break

            if not target_identity:
                for p in participants:
                    identity = p.get("identity") or ""
                    if identity.startswith("sip-outbound-"):
                        target_identity = identity
                        break

            if not target_identity:
                for p in participants:
                    identity = p.get("identity") or ""
                    if identity.startswith("sip-") and not identity.startswith("sip-bridge-"):
                        target_identity = identity
                        break

            # Fallback for transfer/bridge call flows: if only sip-bridge-* exists,
            # still allow hangup instead of reporting false 404.
            if not target_identity:
                for p in participants:
                    identity = p.get("identity") or ""
                    if identity.startswith("sip-bridge-"):
                        target_identity = identity
                        break

            if not target_identity:
                for p in participants:
                    identity = (p.get("identity") or "").lower()
                    if "sip" in identity:
                        target_identity = p.get("identity")
                        break

            if not target_identity:
                # Idempotent behavior: if SIP participant is already gone, mark call terminal
                # and archive stale live_call row so dashboard state remains in sync.
                try:
                    await asyncio.to_thread(
                        update_live_call,
                        call_sid,
                        "completed" if live.get("call_status") == "answered" else "failed",
                        "NORMAL_CLEARING" if live.get("call_status") == "answered" else "NO_USER_RESPONSE",
                    )
                    await asyncio.to_thread(
                        move_live_call_to_call_details,
                        call_sid,
                        utc_now(),
                        None,
                        None,
                        auth_header,
                    )
                except Exception as reconcile_err:
                    logger.warning(
                        f"Hangup reconcile failed for {call_sid} when SIP participant not found: {reconcile_err}"
                    )

                return JSONResponse(
                    status_code=200,
                    content={
                        "status_code": 200,
                        "message": "No active SIP participant found; call already ended",
                        "call_sid": call_sid,
                        "room_name": room_name,
                        "result": "already-ended",
                    },
                )

            await lk.remove_participant(room_name, target_identity)
        finally:
            await lk.close()

        return JSONResponse(
            status_code=200,
            content={
                "status_code": 200,
                "message": "Hangup requested successfully",
                "call_sid": call_sid,
                "participant_identity": target_identity,
            },
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error hanging up live call {call_sid}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to hangup live call")


@router.get("/", tags=["Info"])
async def root():
    return {
        "name": "LiveKit Call API",
        "version": "1.0.0",
        "endpoints": {
            "connect": "/api/v1/Accounts/{account_id}/Calls/connect",
            "bulk_single_connect": "/api/v1/Accounts/{account_id}/Calls/bulk-connect",
            "bulk_connect": "/api/v1/Accounts/{account_id}/MultipleCalls/connect",
            "health": "/api/v1/health/status",
            "metrics": "/metrics"
        }
    }
