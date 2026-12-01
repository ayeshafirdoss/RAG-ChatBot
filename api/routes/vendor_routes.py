import logging
from enum import Enum
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qsl, urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from api.constants.status_codes import LK001, LK002, LK003, LK005, LK300
from api.dependencies.service_dependencies import get_call_service
from api.dependencies.tenant_dependencies import get_tenant_context, tenant_id_from_context
from api.dependencies.user_dependencies import get_authenticated_user
from api.models.request_models import (
    VendorCallConnectRequest,
    VendorCallSendOtpRequest,
    VendorCreateRequest,
    VendorMandatoryParam,
    VendorNameCallConnectRequest,
    VendorUpdateRequest,
)
from api.models.response_models import CallConnectResponse, CallInfo, ErrorResponse
from api.models.user_context import UserContext
from repositories.vendor_repository import VendorRepository
from services.redis_service import get_redis_service
from services.sms_service import get_sms_service
from services.vendor_did_service import get_vendor_did_service
from services.vendor_websocket_service import (
    VendorWebSocketService,
    _append_query_params,
    build_connection_preview,
    build_vendor_call_context,
)
from repositories.trunk_repository import TrunkRepository
from utils.dial_prefix import apply_add_digits
from services.website_api_log_service import write_website_api_log
from utils.config import get_env_data_value
import hashlib
import secrets
import uuid

logger = logging.getLogger(__name__)
router = APIRouter(dependencies=[Depends(get_tenant_context)])
public_router = APIRouter()


def _vendor_callback_enabled(vendor: Optional[Dict[str, Any]]) -> bool:
    if not vendor:
        return False
    value = vendor.get("callback_enabled")
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value or "").strip().lower() in {"1", "true", "yes", "y", "on"}


def _resolve_vendor_status_callback(
    vendor: Optional[Dict[str, Any]],
    override: Optional[str] = None,
) -> Optional[str]:
    """
    Return webhook URL only when vendor.callback_enabled is true.
    Prefer request override, else vendor.callback_url.
    """
    if not _vendor_callback_enabled(vendor):
        return None
    url = (override or (vendor or {}).get("callback_url") or "").strip()
    return url or None
vendor_repo = VendorRepository()
vendor_ws_service = VendorWebSocketService()
trunk_repo = TrunkRepository()

# Website test-call credentials + per-number dial cap (connect-by-name only).
_CONNECT_BY_NAME_MAX_CALLS_DEFAULT = 5

_CONNECT_BY_NAME_API = "/api/v1/Accounts/{account_id}/VendorCalls/connect-by-name"

########## otp verification start ##########
def _otp_enabled() -> bool:
    return (get_env_data_value("CONNECT_BY_NAME_OTP_DISABLED") or "0").strip() != "1"


def _otp_ttl_seconds() -> int:
    try:
        return max(60, int((get_env_data_value("CONNECT_BY_NAME_OTP_TTL_SECONDS") or "300").strip()))
    except ValueError:
        return 300


def _otp_max_attempts() -> int:
    try:
        return max(1, int((get_env_data_value("CONNECT_BY_NAME_OTP_MAX_ATTEMPTS") or "5").strip()))
    except ValueError:
        return 5


def _otp_resend_cooldown() -> int:
    try:
        return max(1, int((get_env_data_value("CONNECT_BY_NAME_OTP_RESEND_COOLDOWN_SECONDS") or "60").strip()))
    except ValueError:
        return 60


def _otp_length() -> int:
    try:
        return max(4, min(8, int((get_env_data_value("CONNECT_BY_NAME_OTP_LENGTH") or "5").strip())))
    except ValueError:
        return 5


def _hash_otp(otp_code: str) -> str:
    return hashlib.sha256(str(otp_code).encode("utf-8")).hexdigest()


def _generate_otp(length: int = 6) -> str:
    # numeric OTP, no leading-zero loss as string
    upper = 10 ** length
    return str(secrets.randbelow(upper)).zfill(length)

def _otp_verified_ttl_seconds() -> int:
    try:
        return max(
            60,
            int((get_env_data_value("CONNECT_BY_NAME_OTP_VERIFIED_TTL_SECONDS") or "86400").strip()),
        )
    except ValueError:
        return 86400  # 24 hours

########## otp verification end ##########


def _website_api_request_payload(payload: VendorNameCallConnectRequest) -> Dict[str, Any]:
    return {
        "vendor_name": payload.vendor_name,
        "customer_number": payload.customer_number,
        "websocket_url": payload.websocket_url,
        "user_key": payload.user_key,
        "StatusCallback": payload.StatusCallback,
        "Mode": getattr(payload, "Mode", None) or "livekit",
    }


def _website_api_log_error(
    *,
    account_id: str,
    payload: VendorNameCallConnectRequest,
    http_status: int,
    error_message: Any,
    from_number: Optional[str] = None,
    websocket_url: Optional[str] = None,
    vendor_name: Optional[str] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> None:
    write_website_api_log(
        success=False,
        phone_number=payload.customer_number,
        api=_CONNECT_BY_NAME_API.format(account_id=account_id),
        http_status=http_status,
        account_id=(account_id or "").strip() or "convox",
        request_payload=_website_api_request_payload(payload),
        response_payload=None,
        error_message=error_message,
        from_number=from_number,
        websocket_url=websocket_url,
        vendor_name=vendor_name or payload.vendor_name,
        user_key=(payload.user_key or "").strip(),
        extra=extra,
    )
def _is_unlimited_connect_by_name_user(user_key: str) -> bool:
    """
    Unlimited dials when user_key matches CONNECT_BY_NAME_UNLIMITED_USER_KEY.
    Everyone else gets the per-number call cap.
    OTP is still required for unlimited users.
    """
    unlimited_key = (get_env_data_value("CONNECT_BY_NAME_UNLIMITED_USER_KEY") or "").strip()
    if not unlimited_key:
        return False
    return (user_key or "").strip() == unlimited_key


def _unlimited_user_static_otp() -> str:
    """Fixed OTP accepted for CONNECT_BY_NAME_UNLIMITED_USER_KEY (default 9876)."""
    return (get_env_data_value("CONNECT_BY_NAME_UNLIMITED_USER_OTP") or "9876").strip()


def _connect_by_name_max_calls() -> int:
    """Max connect-by-name dials per destination for limited users."""
    raw = (get_env_data_value("CONNECT_BY_NAME_MAX_CALLS_PER_NUMBER") or "").strip()
    try:
        value = int(raw) if raw else _CONNECT_BY_NAME_MAX_CALLS_DEFAULT
    except ValueError:
        value = _CONNECT_BY_NAME_MAX_CALLS_DEFAULT
    return max(1, value)


def _resolve_connect_by_name_tenant_id() -> Optional[str]:
    tenant_id = (get_env_data_value("CONNECT_BY_NAME_TENANT_ID") or "").strip()
    return tenant_id or None


class Status(str, Enum):
    active = "active"
    inactive = "inactive"


def _params_to_list(params: Optional[List[VendorMandatoryParam]]) -> List[Dict[str, str]]:
    if not params:
        return []
    return [
        {
            "key": str(item.key).strip(),
            "location": str(item.location or "query").strip().lower(),
            "value_type": str(item.value_type or "static").strip().lower(),
            "value": str(item.value).strip() if item.value else "",
            "resolve_api_url": str(item.resolve_api_url).strip() if item.resolve_api_url else "",
            "resolve_api_method": str(item.resolve_api_method or "GET").strip().upper(),
            "resolve_value_key": str(item.resolve_value_key).strip() if item.resolve_value_key else "",
        }
        for item in params
        if str(item.key).strip()
        and (
            str(item.value_type or "static").strip().lower() == "auto"
            or (str(item.value_type or "static").strip().lower() == "dynamic" and item.resolve_api_url)
            or (str(item.value or "").strip())
        )
    ]


def _validate_vendor_payload(
    url_type: str,
    websocket_url: Optional[str],
    resolve_api_url: Optional[str],
) -> None:
    normalized_type = (url_type or "direct").strip().lower()
    if normalized_type == "direct" and not (websocket_url or "").strip():
        raise HTTPException(
            status_code=400,
            detail={"status_code": LK003, "message": "websocket_url is required for direct vendors"},
        )
    if normalized_type == "dynamic" and not (resolve_api_url or "").strip():
        raise HTTPException(
            status_code=400,
            detail={"status_code": LK003, "message": "resolve_api_url is required for dynamic vendors"},
        )


def _build_extra_fields(payload: Dict[str, Any]) -> Dict[str, Any]:
    extra: Dict[str, Any] = {}
    for key in (
        "url_type",
        "resolve_api_url",
        "resolve_api_method",
        "mandatory_params",
        "callback_enabled",
        "call_end_api_enabled",
        "call_end_api_url",
        "call_end_api_method",
        "call_end_api_timeout_ms",
        "call_end_api_params",
        "transfer_notify_api_enabled",
        "transfer_notify_api_url",
        "transfer_notify_api_method",
        "transfer_notify_api_timeout_ms",
        "transfer_notify_api_params",
        "ws_failover_enabled",
        "ws_failover_transfer_to",
        "ws_failover_mode",
        "ws_failover_mediantip",
        "ws_failover_on",
    ):
        if key in payload and payload[key] is not None:
            extra[key] = payload[key]
    return extra


def _assert_call_end_api_config(merged: Dict[str, Any]) -> None:
    enabled = merged.get("call_end_api_enabled") in (1, True, "1", "true", "True")
    url = str(merged.get("call_end_api_url") or "").strip()
    if enabled and not url:
        raise HTTPException(
            status_code=400,
            detail={
                "status_code": LK003,
                "message": "call_end_api_url is required when call_end_api_enabled is true",
            },
        )
    if url and not url.lower().startswith(("http://", "https://")):
        raise HTTPException(
            status_code=400,
            detail={
                "status_code": LK003,
                "message": "call_end_api_url must start with http:// or https://",
            },
        )


def _assert_transfer_notify_api_config(merged: Dict[str, Any]) -> None:
    enabled = merged.get("transfer_notify_api_enabled") in (1, True, "1", "true", "True")
    url = str(merged.get("transfer_notify_api_url") or "").strip()
    if enabled and not url:
        raise HTTPException(
            status_code=400,
            detail={
                "status_code": LK003,
                "message": (
                    "transfer_notify_api_url is required when "
                    "transfer_notify_api_enabled is true"
                ),
            },
        )
    if url and not url.lower().startswith(("http://", "https://")):
        raise HTTPException(
            status_code=400,
            detail={
                "status_code": LK003,
                "message": "transfer_notify_api_url must start with http:// or https://",
            },
        )


def _assert_ws_failover_config(merged: Dict[str, Any]) -> None:
    enabled = merged.get("ws_failover_enabled") in (1, True, "1", "true", "True")
    transfer_to = str(merged.get("ws_failover_transfer_to") or "").strip()
    if enabled and not transfer_to:
        raise HTTPException(
            status_code=400,
            detail={
                "status_code": LK003,
                "message": (
                    "ws_failover_transfer_to is required when "
                    "ws_failover_enabled is true"
                ),
            },
        )
    mode = str(merged.get("ws_failover_mode") or "cold").strip().lower()
    if mode not in {"cold", "warm", "soft", "auto", "refer"}:
        raise HTTPException(
            status_code=400,
            detail={
                "status_code": LK003,
                "message": "ws_failover_mode must be cold, warm, soft, auto, or refer",
            },
        )
    on_val = str(merged.get("ws_failover_on") or "both").strip().lower()
    if on_val not in {"connect_fail", "mid_call_drop", "both"}:
        raise HTTPException(
            status_code=400,
            detail={
                "status_code": LK003,
                "message": (
                    "ws_failover_on must be connect_fail, mid_call_drop, or both"
                ),
            },
        )


def _is_webrtc_mode(mode: Optional[str]) -> bool:
    raw = str(mode or "").strip().lower()
    return raw in {"webrtc", "web_rtc", "browser", "ws-talk", "ws_talk", "websocket"}


def _public_ws_url(request: Optional[Request], ws_path: str) -> str:
    """Build browser WebSocket URL from the incoming HTTP request host."""
    path = ws_path if str(ws_path).startswith("/") else f"/{ws_path}"
    if request is not None:
        proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "http").lower()
        host = (
            request.headers.get("x-forwarded-host")
            or request.headers.get("host")
            or request.url.netloc
        )
        ws_proto = "wss" if proto in {"https", "wss"} else "ws"
        return f"{ws_proto}://{host}{path}"
    return path


def _send_otp_to_connect_payload(payload: VendorCallSendOtpRequest) -> VendorNameCallConnectRequest:
    vendor_name = (payload.vendor_name or "").strip()
    from_number = (payload.from_number or "").strip()
    if not vendor_name:
        raise HTTPException(
            status_code=400,
            detail="vendor_name is required when placing a call for a verified number",
        )
    if not from_number:
        raise HTTPException(
            status_code=400,
            detail="from_number is required when placing a call for a verified number",
        )
    return VendorNameCallConnectRequest(
        vendor_name=vendor_name,
        customer_number=payload.customer_number,
        user_key=payload.user_key,
        from_number=from_number,
        websocket_url=payload.websocket_url,
        StatusCallback=payload.StatusCallback,
        Mode=getattr(payload, "Mode", None) or "livekit",
    )


async def _execute_connect_vendor_call_by_name(
    account_id: str,
    payload: VendorNameCallConnectRequest,
    request: Optional[Request] = None,
):
    redis_svc = get_redis_service()
    to_number = payload.customer_number.strip()
    reserved_slot = False

    resolved_client_id = (account_id or "").strip() or "convox"
    api_path = _CONNECT_BY_NAME_API.format(account_id=resolved_client_id)

    caller_did: Optional[str] = None
    final_ws_url: Optional[str] = None
    vendor_name = payload.vendor_name.strip()

    try:
        user_key = (payload.user_key or "").strip()
        from_number = (payload.from_number or "").strip()
        unlimited_user = _is_unlimited_connect_by_name_user(user_key)

        max_calls = _connect_by_name_max_calls()
        used_count = 0

        # OTP required for all users (including unlimited user_key=shruthi).
        # Unlimited user may also pass static OTP (default 9876).
        if _otp_enabled():
            already_verified = redis_svc.is_connect_by_name_otp_verified(to_number)
            if not already_verified:
                otp_code = (payload.otp_code or "").strip()
                if not otp_code:
                    raise HTTPException(
                        status_code=400,
                        detail={
                            "message": "OTP required for this number. Call /VendorCalls/send-otp first.",
                            "otp_required": True,
                        },
                    )
                static_otp = _unlimited_user_static_otp()
                if unlimited_user and static_otp and otp_code == static_otp:
                    ok, reason = True, "ok"
                else:
                    ok, reason = redis_svc.verify_connect_by_name_otp(
                        to_number,
                        otp_code,
                        max_attempts=_otp_max_attempts(),
                    )
                if not ok:
                    messages = {
                        "missing": "otp_code is required",
                        "expired": "OTP expired or not found. Request a new OTP.",
                        "invalid": "Invalid OTP",
                        "too_many_attempts": "Too many invalid OTP attempts. Request a new OTP.",
                    }
                    raise HTTPException(
                        status_code=401,
                        detail={
                            "message": messages.get(reason, "OTP validation failed"),
                            "otp_required": True,
                        },
                    )
                redis_svc.mark_connect_by_name_otp_verified(
                    to_number,
                    ttl_seconds=_otp_verified_ttl_seconds(),
                )

        if not unlimited_user:
            allowed, used_count = redis_svc.reserve_connect_by_name_test_call(
                from_number,
                to_number,
                max_calls=max_calls,
            )
            if not allowed:
                raise HTTPException(
                    status_code=429,
                    detail={
                        "message": "The limit is exceeded",
                        "customer_number": to_number,
                        "limit": max_calls,
                        "used": used_count,
                        "from_number": from_number,
                    },
                )
            reserved_slot = True
        else:
            used_count = 0
            max_calls = 0

        tenant_id = _resolve_connect_by_name_tenant_id()
        vendor = await vendor_repo.get_vendor_by_name(vendor_name, tenant_id=tenant_id)
        if not vendor:
            raise HTTPException(status_code=404, detail=f"Vendor '{vendor_name}' not found")
        if str(vendor.get("status") or "").lower() != "active":
            raise HTTPException(status_code=400, detail="Vendor is not active")

        vendor_id = int(vendor["vendor_id"])
        caller_did = payload.from_number or None
        requested = "".join(ch for ch in caller_did if ch.isdigit())
        vendor_dids = await get_vendor_did_service().list_vendor_dids(
            vendor_id, tenant_id=tenant_id
        )
        allowed_dids = {
            "".join(ch for ch in str(d) if ch.isdigit())
            for d in vendor_dids
        }
        if not requested or requested not in allowed_dids:
            raise HTTPException(
                status_code=400,
                detail=f"DID '{caller_did}' is not associated with vendor '{vendor_name}'",
            )
        if not caller_did:
            raise HTTPException(
                status_code=400,
                detail=f"No available DID associated with vendor '{vendor_name}'",
            )

        caller_ws_url = (payload.websocket_url or "").strip()
        vendor_default_ws = str(vendor.get("websocket_url") or "").strip()
        base_ws_url = caller_ws_url or vendor_default_ws
        using_caller_ws = bool(caller_ws_url)

        if not base_ws_url and str(vendor.get("url_type") or "direct").strip().lower() == "direct":
            raise HTTPException(
                status_code=400,
                detail=(
                    f"websocket_url is empty and vendor '{vendor_name}' has no "
                    "default websocket_url configured"
                ),
            )

        status_callback = _resolve_vendor_status_callback(
            vendor,
            override=payload.StatusCallback,
        )

        vendor_for_resolve = dict(vendor)
        caller_is_http_resolve = base_ws_url.lower().startswith(("http://", "https://"))
        if using_caller_ws:
            if caller_is_http_resolve:
                # Kapture-style resolve API URL is not a live socket. Resolve it
                # to a real wss:// URL before dial / validation.
                vendor_for_resolve["url_type"] = "dynamic"
                vendor_for_resolve["resolve_api_url"] = base_ws_url
                vendor_for_resolve["resolve_api_method"] = (
                    str(vendor.get("resolve_api_method") or "POST").strip().upper() or "POST"
                )
            else:
                vendor_for_resolve["websocket_url"] = base_ws_url
                vendor_for_resolve["url_type"] = "direct"

        call_sid = str(uuid.uuid4())
        resolved = await vendor_ws_service.resolve_vendor_connection(
            vendor_for_resolve,
            call_context=build_vendor_call_context(
                from_number=caller_did,
                to_number=to_number,
                tenant_id=tenant_id or "",
                account_id=resolved_client_id,
                vendor_id=str(vendor_id),
                vendor_name=vendor_name,
                direction="outbound",
                call_sid=call_sid,
            ),
        )

        final_ws_url = resolved.websocket_url
        if using_caller_ws and not caller_is_http_resolve:
            caller_query = dict(parse_qsl(urlparse(base_ws_url).query, keep_blank_values=True))
            final_ws_url = _append_query_params(resolved.websocket_url, caller_query)

        media_hints: Dict[str, str] = {}
        if resolved.protocol_mode:
            media_hints["protocol_mode"] = str(resolved.protocol_mode)
        if resolved.media_encoding:
            media_hints["encoding"] = str(resolved.media_encoding)
        if resolved.media_sample_rate:
            media_hints["sample_rate"] = str(resolved.media_sample_rate)
        if resolved.bot_media_encoding:
            media_hints["bot_audio_encoding"] = str(resolved.bot_media_encoding)
        if resolved.bot_media_sample_rate:
            media_hints["bot_sample_rate"] = str(resolved.bot_media_sample_rate)
        if media_hints:
            final_ws_url = _append_query_params(final_ws_url, media_hints)

        custom_field = dict(resolved.custom_field or {})
        custom_field["user_key"] = user_key
        custom_field["test_call"] = True
        custom_field["vendor_id"] = str(vendor_id)
        custom_field["vendor_name"] = vendor_name

        mode = getattr(payload, "Mode", None) or "livekit"
        logger.info(
            "Vendor connect-by-name vendor=%s vendor_id=%s from=%s to=%s "
            "ws=%s ws_source=%s mode=%s headers=%s test_call_count=%s/%s",
            vendor_name,
            vendor_id,
            caller_did,
            to_number,
            final_ws_url,
            "request" if using_caller_ws else "vendor_default",
            mode,
            sorted((resolved.websocket_headers or {}).keys()),
            used_count,
            max_calls,
        )

        # Mode=webrtc: same OTP/vendor resolve path, but return browser talk session
        # instead of placing a telephony (livekit/g711) call.
        if _is_webrtc_mode(mode):
            from services.vendor_ws_talk_service import (
                get_vendor_ws_talk_service,
                infer_protocol_from_hints,
                session_public_dict,
            )

            talk_service = get_vendor_ws_talk_service()
            protocol = infer_protocol_from_hints(resolved.protocol_mode, final_ws_url)
            session = talk_service.create_session(
                websocket_url=final_ws_url,
                websocket_headers=resolved.websocket_headers or {},
                protocol=protocol,
                wire_encoding=resolved.media_encoding or resolved.bot_media_encoding,
                wire_sample_rate=(
                    int(resolved.media_sample_rate)
                    if resolved.media_sample_rate
                    else None
                ),
                from_number=str(caller_did or ""),
                to_number=to_number,
                custom_parameters={
                    **custom_field,
                    "source": "vendor_calls_webrtc",
                    "call_sid": call_sid,
                    "max_duration_sec": 300,
                    "idle_timeout_sec": 45,
                },
                vendor_id=vendor_id,
                tenant_id=tenant_id or "",
            )
            # Keep website call_sid aligned with talk session for logs/recordings.
            session.call_sid = call_sid
            session.stream_sid = call_sid
            pub = session_public_dict(session)
            ws_path = pub["ws_path"]
            result = {
                "success": True,
                "status_code": LK001,
                "Mode": "webrtc",
                "action": "connect_ws",
                "message": (
                    "WebRTC talk session ready. Connect browser mic to ws_url "
                    "(no phone call is placed). Auto hangup: idle 45s / max 300s; "
                    "optional {type:hangup} or close the socket."
                ),
                "Sid": call_sid,
                "call_sid": call_sid,
                "session_id": pub["session_id"],
                "ws_path": ws_path,
                "ws_url": _public_ws_url(request, ws_path),
                "browser_sample_rate": pub.get("browser_sample_rate"),
                "wire_encoding": pub.get("wire_encoding"),
                "wire_sample_rate": pub.get("wire_sample_rate"),
                "protocol": pub.get("protocol"),
                "recording_enabled": True,
                "max_duration_sec": 300,
                "idle_timeout_sec": 45,
                "From": caller_did,
                "To": to_number,
                "VendorName": vendor_name,
                "WebsocketUrl": final_ws_url,
                "resolved_websocket_url": final_ws_url,
            }
            write_website_api_log(
                success=True,
                phone_number=to_number,
                api=api_path,
                http_status=200,
                account_id=resolved_client_id,
                request_payload=_website_api_request_payload(payload),
                response_payload=result,
                error_message=None,
                call_sid=call_sid,
                from_number=caller_did,
                websocket_url=final_ws_url,
                websocket_connected=True,
                vendor_name=vendor_name,
                user_key=payload.user_key.strip(),
                extra={
                    "vendor_id": vendor_id,
                    "test_call_count": used_count,
                    "test_call_limit": max_calls,
                    "unlimited_user": unlimited_user,
                    "mode": "webrtc",
                    "session_id": pub["session_id"],
                },
            )
            return result

        call_service = get_call_service()
        call_info_dict = await call_service.initiate_call(
            client_id=resolved_client_id,
            from_number=caller_did,
            to_number=to_number,
            websocket_url=final_ws_url,
            websocket_headers=resolved.websocket_headers or None,
            status_callback=status_callback,
            custom_field=custom_field or None,
            tenant_id=tenant_id,
            user_id=None,
            website_call=True,
            call_sid=call_sid,
            mode=mode,
        )

        response = CallConnectResponse(status_code=LK001, Calls=CallInfo(**call_info_dict))

        write_website_api_log(
            success=True,
            phone_number=to_number,
            api=api_path,
            http_status=200,
            account_id=resolved_client_id,
            request_payload=_website_api_request_payload(payload),
            response_payload=response.model_dump(),
            error_message=None,
            call_sid=call_info_dict.get("Sid"),
            from_number=caller_did,
            websocket_url=final_ws_url,
            websocket_connected=True,
            vendor_name=vendor_name,
            user_key=payload.user_key.strip(),
            extra={
                "vendor_id": vendor_id,
                "test_call_count": used_count,
                "test_call_limit": max_calls,
                "unlimited_user": unlimited_user,
            },
        )

        return response

    except HTTPException as exc:
        if reserved_slot:
            redis_svc.release_connect_by_name_test_call(to_number, from_number)
            reserved_slot = False

        _website_api_log_error(
            account_id=account_id,
            payload=payload,
            http_status=exc.status_code,
            error_message=exc.detail,
            from_number=caller_did,
            websocket_url=final_ws_url,
            vendor_name=vendor_name,
        )
        raise

    except ValueError as exc:
        if reserved_slot:
            redis_svc.release_connect_by_name_test_call(to_number, from_number)
            reserved_slot = False

        _website_api_log_error(
            account_id=account_id,
            payload=payload,
            http_status=400,
            error_message=str(exc),
            from_number=caller_did,
            websocket_url=final_ws_url,
            vendor_name=vendor_name,
        )
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    except Exception as exc:
        if reserved_slot:
            redis_svc.release_connect_by_name_test_call(to_number, from_number)
            reserved_slot = False

        logger.error("Vendor call connect-by-name failed: %s", exc, exc_info=True)

        err_text = str(exc).lower()
        websocket_connected = False if "websocket" in err_text else None

        _website_api_log_error(
            account_id=account_id,
            payload=payload,
            http_status=500,
            error_message=str(exc),
            from_number=caller_did,
            websocket_url=final_ws_url,
            vendor_name=vendor_name,
            extra={"websocket_connected": websocket_connected},
        )

        err_msg = "Call connection failed"
        exc_text = str(exc or "").strip()
        if "websocket" in err_text:
            err_msg = "websocket connection failed"
        elif "g711" in err_text or "mediant" in err_text:
            err_msg = exc_text[:240] or err_msg
        elif getattr(payload, "Mode", None) and str(payload.Mode).strip().lower() in {
            "g711", "g.711", "g711_ws", "sip_g711"
        }:
            err_msg = exc_text[:240] or err_msg

        error_detail = ErrorResponse(
            status_code=LK300,
            ClientId=resolved_client_id,
            From=caller_did or "",
            To=payload.customer_number,
            StatusCallback=payload.StatusCallback,
            WebsocketUrl=payload.websocket_url,
            custom_field=None,
            error_message=err_msg,
        )
        return JSONResponse(status_code=500, content=error_detail.model_dump())


@public_router.post(
    "/api/v1/Accounts/{account_id}/VendorCalls/send-otp",
    tags=["Vendors"],
)
async def send_connect_by_name_otp(
    account_id: str,
    payload: VendorCallSendOtpRequest,
    request: Request,
):
    """
    If customer_number is OTP-verified (24h):
      - Mode=livekit/g711 → dial via connect-by-name
      - Mode=webrtc → return browser talk session (ws_url), no phone call
    Otherwise send SMS OTP; frontend then calls connect-by-name with otp_code.
    """
    phone = (payload.customer_number or "").strip()
    user_key = (payload.user_key or "").strip()
    if not phone or not user_key:
        raise HTTPException(status_code=400, detail="customer_number and user_key are required")

    redis_svc = get_redis_service()

    if not _otp_enabled():
        return {
            "success": True,
            "otp_panel_enabled": False,
            "message": "OTP disabled. Call connect-by-name directly.",
            "action": "call_connect_by_name",
        }

    if redis_svc.is_connect_by_name_otp_verified(phone):
        connect_payload = _send_otp_to_connect_payload(payload)
        return await _execute_connect_vendor_call_by_name(
            account_id, connect_payload, request=request
        )

    if redis_svc.is_connect_by_name_otp_cooling_down(phone):
        raise HTTPException(
            status_code=429,
            detail={
                "message": "Please wait before requesting another OTP",
                "cooldown_seconds": _otp_resend_cooldown(),
                "otp_panel_enabled": True,
            },
        )

    otp = _generate_otp(_otp_length())
    ttl = _otp_ttl_seconds()
    stored = redis_svc.store_connect_by_name_otp(phone, _hash_otp(otp), ttl_seconds=ttl)
    if not stored:
        raise HTTPException(status_code=500, detail="Failed to store OTP")

    connect_tenant = (get_env_data_value("CONNECT_BY_NAME_TENANT_ID") or "").strip() or None
    sent = get_sms_service().send_otp_sms(
        phone,
        otp,
        account_id=account_id,
        user_key=user_key,
        tenant_id=connect_tenant,
        message_type="OTP",
    )
    if not sent:
        raise HTTPException(status_code=502, detail="Failed to send OTP SMS")

    redis_svc.set_connect_by_name_otp_cooldown(phone, _otp_resend_cooldown())

    logger.info(
        "connect-by-name OTP sent account=%s phone=%s ttl=%s",
        account_id,
        "".join(ch for ch in phone if ch.isdigit()),
        ttl,
    )
    return {
        "success": True,
        "otp_panel_enabled": True,
        "message": "OTP sent",
        "expires_in": ttl,
        "action": "enter_otp_then_call",
    }
@router.post("/api/v1/vendors", tags=["Vendors"])
async def create_vendor(
    body: VendorCreateRequest,
    user_context: UserContext = Depends(get_tenant_context),
):
    tenant_id = tenant_id_from_context(user_context)
    _validate_vendor_payload(body.url_type, body.websocket_url, body.resolve_api_url)

    vendor_name = body.vendor_name.strip()
    # Uniqueness is per tenant (same name like "kapture" allowed for other tenants).
    existing_name = await vendor_repo.get_vendor_by_name(vendor_name, tenant_id=tenant_id)
    if existing_name:
        raise HTTPException(
            status_code=409,
            detail={
                "status_code": LK005,
                "message": f"Vendor '{vendor_name}' already exists for this tenant",
            },
        )

    extra_fields = _build_extra_fields(
        {
            "url_type": body.url_type,
            "resolve_api_url": (body.resolve_api_url or "").strip() or None,
            "resolve_api_method": body.resolve_api_method,
            "mandatory_params": _params_to_list(body.mandatory_params),
            "callback_enabled": 1 if body.callback_enabled else 0,
            "call_end_api_enabled": 1 if body.call_end_api_enabled else 0,
            "call_end_api_url": (body.call_end_api_url or "").strip() or None,
            "call_end_api_method": body.call_end_api_method or "POST",
            "call_end_api_timeout_ms": int(body.call_end_api_timeout_ms or 10000),
            "call_end_api_params": _params_to_list(body.call_end_api_params),
            "transfer_notify_api_enabled": 1 if body.transfer_notify_api_enabled else 0,
            "transfer_notify_api_url": (body.transfer_notify_api_url or "").strip() or None,
            "transfer_notify_api_method": body.transfer_notify_api_method or "POST",
            "transfer_notify_api_timeout_ms": int(
                body.transfer_notify_api_timeout_ms or 10000
            ),
            "transfer_notify_api_params": _params_to_list(body.transfer_notify_api_params),
            "ws_failover_enabled": 1 if body.ws_failover_enabled else 0,
            "ws_failover_transfer_to": (body.ws_failover_transfer_to or "").strip() or None,
            "ws_failover_mode": body.ws_failover_mode or "cold",
            "ws_failover_mediantip": (body.ws_failover_mediantip or "").strip() or None,
            "ws_failover_on": body.ws_failover_on or "both",
        }
    )

    vendor_id = await vendor_repo.create_vendor(
        vendor_name=vendor_name,
        websocket_url=(body.websocket_url or "").strip(),
        callback_url=(body.callback_url or "").strip(),
        status=body.status,
        tenant_id=tenant_id,
        extra_fields=extra_fields,
    )
    if not vendor_id:
        raise HTTPException(
            status_code=500,
            detail={
                "status_code": LK300,
                "message": "Failed to create vendor configuration",
                "error": "Insert returned no vendor ID",
            },
        )

    return JSONResponse(
        status_code=201,
        content={
            "status_code": LK002,
            "message": "Vendor configuration created successfully",
            "vendor_id": vendor_id,
        },
    )


@router.put("/api/v1/vendors/{vendor_id}", tags=["Vendors"])
async def update_vendor(
    vendor_id: int,
    body: VendorUpdateRequest,
    user_context: UserContext = Depends(get_tenant_context),
):
    tenant_id = tenant_id_from_context(user_context)
    existing = await vendor_repo.get_vendor(vendor_id, tenant_id=tenant_id)
    if not existing:
        raise HTTPException(
            status_code=404,
            detail={"status_code": LK003, "message": "Vendor configuration not found"},
        )

    patch: Dict[str, Any] = {}
    if body.vendor_name is not None:
        new_name = body.vendor_name.strip()
        if new_name.lower() != str(existing.get("vendor_name") or "").strip().lower():
            name_taken = await vendor_repo.get_vendor_by_name(new_name, tenant_id=tenant_id)
            if name_taken and int(name_taken.get("vendor_id") or 0) != int(vendor_id):
                raise HTTPException(
                    status_code=409,
                    detail={
                        "status_code": LK005,
                        "message": f"Vendor '{new_name}' already exists for this tenant",
                    },
                )
        patch["vendor_name"] = new_name
    if body.callback_url is not None:
        patch["callback_url"] = body.callback_url.strip()
    if body.callback_enabled is not None:
        patch["callback_enabled"] = 1 if body.callback_enabled else 0
    if body.call_end_api_enabled is not None:
        patch["call_end_api_enabled"] = 1 if body.call_end_api_enabled else 0
    if body.call_end_api_url is not None:
        patch["call_end_api_url"] = body.call_end_api_url.strip()
    if body.call_end_api_method is not None:
        patch["call_end_api_method"] = body.call_end_api_method
    if body.call_end_api_timeout_ms is not None:
        patch["call_end_api_timeout_ms"] = int(body.call_end_api_timeout_ms)
    if body.call_end_api_params is not None:
        patch["call_end_api_params"] = _params_to_list(body.call_end_api_params)
    if body.transfer_notify_api_enabled is not None:
        patch["transfer_notify_api_enabled"] = 1 if body.transfer_notify_api_enabled else 0
    if body.transfer_notify_api_url is not None:
        patch["transfer_notify_api_url"] = body.transfer_notify_api_url.strip()
    if body.transfer_notify_api_method is not None:
        patch["transfer_notify_api_method"] = body.transfer_notify_api_method
    if body.transfer_notify_api_timeout_ms is not None:
        patch["transfer_notify_api_timeout_ms"] = int(body.transfer_notify_api_timeout_ms)
    if body.transfer_notify_api_params is not None:
        patch["transfer_notify_api_params"] = _params_to_list(body.transfer_notify_api_params)
    if body.ws_failover_enabled is not None:
        patch["ws_failover_enabled"] = 1 if body.ws_failover_enabled else 0
    if body.ws_failover_transfer_to is not None:
        patch["ws_failover_transfer_to"] = body.ws_failover_transfer_to.strip()
    if body.ws_failover_mode is not None:
        patch["ws_failover_mode"] = body.ws_failover_mode
    if body.ws_failover_mediantip is not None:
        patch["ws_failover_mediantip"] = body.ws_failover_mediantip.strip()
    if body.ws_failover_on is not None:
        patch["ws_failover_on"] = body.ws_failover_on
    if body.status is not None:
        patch["status"] = body.status
    if body.url_type is not None:
        patch["url_type"] = body.url_type
    if body.websocket_url is not None:
        patch["websocket_url"] = body.websocket_url.strip()
    if body.resolve_api_url is not None:
        patch["resolve_api_url"] = body.resolve_api_url.strip()
    if body.resolve_api_method is not None:
        patch["resolve_api_method"] = body.resolve_api_method
    if body.mandatory_params is not None:
        patch["mandatory_params"] = _params_to_list(body.mandatory_params)

    if not patch:
        raise HTTPException(
            status_code=400,
            detail={"status_code": LK003, "message": "No fields provided to update"},
        )

    merged = {**existing, **patch}
    if merged.get("callback_enabled") in (1, True, "1", "true", "True"):
        if not str(merged.get("callback_url") or "").strip():
            raise HTTPException(
                status_code=400,
                detail={
                    "status_code": LK003,
                    "message": "callback_url is required when callback_enabled is true",
                },
            )
    _assert_call_end_api_config(merged)
    _assert_transfer_notify_api_config(merged)
    _assert_ws_failover_config(merged)
    _validate_vendor_payload(
        merged.get("url_type", "direct"),
        merged.get("websocket_url"),
        merged.get("resolve_api_url"),
    )

    success = await vendor_repo.update_vendor(vendor_id, patch, tenant_id=tenant_id)
    if not success:
        raise HTTPException(
            status_code=500,
            detail={
                "status_code": LK300,
                "message": "Failed to update vendor configuration",
                "error": "Update returned no rows",
            },
        )

    return JSONResponse(
        status_code=200,
        content={
            "status_code": LK005,
            "message": "Vendor configuration updated successfully",
            "vendor_id": vendor_id,
        },
    )


@router.get("/api/v1/vendors/{vendor_id}/resolve-websocket", tags=["Vendors"])
async def resolve_vendor_websocket(
    vendor_id: int,
    From: Optional[str] = None,
    To: Optional[str] = None,
    user_context: UserContext = Depends(get_tenant_context),
):
    tenant_id = tenant_id_from_context(user_context)
    vendor = await vendor_repo.get_vendor(vendor_id, tenant_id=tenant_id)
    if not vendor:
        raise HTTPException(
            status_code=404,
            detail={"status_code": LK003, "message": "Vendor configuration not found"},
        )
    try:
        resolved = await vendor_ws_service.resolve_vendor_connection(
            vendor,
            call_context={
                "from": (From or "").strip(),
                "to": (To or "").strip(),
                "tenant_id": tenant_id or "",
                "vendor_id": str(vendor_id),
            },
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"status_code": LK003, "message": str(exc)},
        ) from exc

    return JSONResponse(
        status_code=200,
        content={
            "status_code": LK002,
            "vendor_id": vendor_id,
            "url_type": vendor.get("url_type") or "direct",
            "websocket_url": resolved.websocket_url,
            "websocket_headers": {
                key: "***" if key.lower() == "authorization" else value
                for key, value in resolved.websocket_headers.items()
            },
            "websocket_body": resolved.websocket_body,
            "connection_preview": build_connection_preview(
                vendor,
                resolved.websocket_query,
                resolved.websocket_headers,
                resolved.websocket_body,
                resolved.websocket_url,
            ),
        },
    )


@router.post(
    "/api/v1/Accounts/{account_id}/VendorCalls/connect",
    response_model=CallConnectResponse,
    tags=["Vendors"],
)
async def connect_vendor_call(
    account_id: str,
    payload: VendorCallConnectRequest,
    request: Request,
    _: UserContext = Depends(get_authenticated_user),
):
    try:
        tenant_id = getattr(request.state, "tenant_id", None)
        vendor = await vendor_repo.get_vendor(payload.vendor_id, tenant_id=tenant_id)
        if not vendor:
            raise HTTPException(status_code=404, detail="Vendor not found")
        if str(vendor.get("status") or "").lower() != "active":
            raise HTTPException(status_code=400, detail="Vendor is not active")

        resolved_client_id = (account_id or "").strip() or "convox"
        call_sid = str(uuid.uuid4())
        dial_to = str(payload.To or "")
        try:
            dial_route = await trunk_repo.find_route_by_did(payload.From, tenant_id=tenant_id)
            if dial_route and dial_route.get("add_digits"):
                dial_to = apply_add_digits(dial_to, dial_route.get("add_digits"))
        except Exception as exc:
            logger.warning("Vendor connect could not apply add_digits from=%s: %s", payload.From, exc)

        resolved = await vendor_ws_service.resolve_vendor_connection(
            vendor,
            call_context=build_vendor_call_context(
                from_number=payload.From,
                to_number=dial_to,
                tenant_id=tenant_id or "",
                account_id=resolved_client_id,
                vendor_id=str(payload.vendor_id),
                vendor_name=str(vendor.get("vendor_name") or ""),
                direction="outbound",
                call_sid=call_sid,
                authorization=request.headers.get("Authorization") or "",
            ),
        )
        status_callback = _resolve_vendor_status_callback(
            vendor,
            override=payload.StatusCallback,
        )
        custom_field = dict(resolved.custom_field or {})
        custom_field["vendor_id"] = str(payload.vendor_id)
        if vendor.get("vendor_name"):
            custom_field["vendor_name"] = str(vendor.get("vendor_name"))

        call_service = get_call_service()
        call_info_dict = await call_service.initiate_call(
            client_id=resolved_client_id,
            from_number=payload.From,
            to_number=payload.To,
            websocket_url=resolved.websocket_url,
            websocket_headers=resolved.websocket_headers or None,
            status_callback=status_callback,
            custom_field=custom_field or None,
            tenant_id=tenant_id,
            user_id=getattr(request.state, "user_id", None),
            call_sid=call_sid,
            mode=getattr(payload, "Mode", None) or "livekit",
            auth_header=request.headers.get("Authorization"),
        )

        return CallConnectResponse(status_code=LK001, Calls=CallInfo(**call_info_dict))
    except HTTPException:
        raise
    except ValueError as exc:
        logger.warning(
            "Vendor call connect rejected vendor_id=%s from=%s to=%s: %s",
            payload.vendor_id,
            payload.From,
            payload.To,
            exc,
        )
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.error("Vendor call connect failed: %s", exc, exc_info=True)
        error_detail = ErrorResponse(
            status_code=LK300,
            ClientId=(account_id or "").strip() or "convox",
            From=payload.From,
            To=payload.To,
            StatusCallback=payload.StatusCallback,
            WebsocketUrl="",
            custom_field=None,
            error_message="Call connection failed",
        )
        return JSONResponse(status_code=500, content=error_detail.model_dump())



@public_router.post(
    "/api/v1/Accounts/{account_id}/VendorCalls/connect-by-name",
    tags=["Vendors"],
)
async def connect_vendor_call_by_name(
    account_id: str,
    payload: VendorNameCallConnectRequest,
    request: Request,
):
    """
    Public website test-call endpoint (no access token required).

    Mode=livekit|g711 → telephony call.
    Mode=webrtc → browser talk session (ws_url), no phone dial.
    """
    return await _execute_connect_vendor_call_by_name(
        account_id, payload, request=request
    )

@router.get("/api/v1/vendors/{vendor_id}", tags=["Vendors"])
async def get_vendor(
    vendor_id: int,
    user_context: UserContext = Depends(get_tenant_context),
):
    tenant_id = tenant_id_from_context(user_context)
    vendor = await vendor_repo.get_vendor(vendor_id, tenant_id=tenant_id)
    if not vendor:
        raise HTTPException(
            status_code=404,
            detail={"status_code": LK003, "message": "Vendor configuration not found"},
        )
    return JSONResponse(
        status_code=200,
        content={"status_code": LK002, "vendor": vendor},
    )


@router.get("/api/v1/vendors", tags=["Vendors"])
async def list_vendors(
    limit: int = Query(100, ge=1, le=1000),
    status: Status | None = None,
    user_context: UserContext = Depends(get_tenant_context),
):
    tenant_id = tenant_id_from_context(user_context)
    vendors = await vendor_repo.list_vendors(
        limit=limit,
        status=status.value if status else None,
        tenant_id=tenant_id,
    )
    return JSONResponse(
        status_code=200,
        content={
            "status_code": LK002,
            "count": len(vendors),
            "vendors": vendors,
        },
    )


@router.delete("/api/v1/vendors/{vendor_id}", tags=["Vendors"])
async def delete_vendor(
    vendor_id: int,
    user_context: UserContext = Depends(get_tenant_context),
):
    tenant_id = tenant_id_from_context(user_context)
    success = await vendor_repo.delete_vendor(vendor_id, tenant_id=tenant_id)
    if not success:
        raise HTTPException(
            status_code=500,
            detail={
                "status_code": LK300,
                "message": "Failed to delete vendor configuration",
                "error": "Delete returned no rows",
            },
        )
    return JSONResponse(
        status_code=200,
        content={
            "status_code": LK005,
            "message": "Vendor configuration deleted successfully",
            "vendor_id": vendor_id,
        },
    )
