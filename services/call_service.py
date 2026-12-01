
import asyncio
import logging
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Dict, Any, List, Tuple
from repositories.call_repository import CallRepository
from repositories.api_request_repository import ApiRequestRepository
from repositories.campaign_repository import CampaignRepository
from repositories.trunk_repository import TrunkRepository
from repositories.db_helper import ClientNotFoundError
from services.webhook_service import WebhookService
from services.sip_service import SipService
from services.status_service import StatusService
from services.adapter_service import AdapterService
from utils.config import get_env_data_value
from utils.dial_prefix import apply_add_digits
from utils.datetime_utc import utc_now

logger = logging.getLogger(__name__)

_INTERNAL_BOT_WS_HOSTS = frozenset({"convoxbots.deepijatel.in", "h13141.deepijatel.in"})


def normalize_websocket_url_for_api_server(websocket_url: str) -> str:
    """Rewrite browser-facing bot WS hosts to an address reachable from livekit-api."""
    if not websocket_url:
        return websocket_url

    from urllib.parse import urlparse, urlunparse

    parsed = urlparse(websocket_url.strip())
    host = (parsed.hostname or "").lower()
    if host not in _INTERNAL_BOT_WS_HOSTS:
        return websocket_url
    if parsed.path.startswith("/dummy-ws/"):
        return websocket_url

    internal_host = (
        get_env_data_value("INTERNAL_BOT_WS_HOST")
        or ""
    ).strip()
    if not internal_host:
        try:
            from utils.config import get_internal_bot_ws_host

            internal_host = get_internal_bot_ws_host()
        except Exception:
            internal_host = "127.0.0.1"
    port = parsed.port or 9180
    normalized = urlunparse(
        parsed._replace(
            scheme="ws",
            netloc=f"{internal_host}:{port}",
        )
    )
    logger.info("Rewrote bot WebSocket URL for API server reachability: %s -> %s", websocket_url, normalized)
    return normalized


class CallService:
    
    def __init__(self, logs_dir: Path):
        self.call_repository = CallRepository()
        self.api_request_repository = ApiRequestRepository()
        self.webhook_service = WebhookService()
        self.sip_service = SipService()
        self.status_service = StatusService()
        self.adapter_service = AdapterService(logs_dir)
        self.campaign_repository = CampaignRepository()
        self.trunk_repository = TrunkRepository()
        
        self.call_queue: Optional[asyncio.Queue] = asyncio.Queue()
        self.call_queue_processor_running: bool = False
        self._queue_processor_task: Optional[asyncio.Task] = None
        self.CPS_LIMIT: int = 4
        self.CALL_BATCH_INTERVAL: float = 1.0
    
    def _ensure_queue_processor_running(self):
        if self.call_queue_processor_running:
            return
        
        if self._queue_processor_task is not None and not self._queue_processor_task.done():
            logger.warning("Queue processor task exists but not marked as running, waiting...")
            return
        
        logger.info("Queue processor not running, starting it now")
        try:
            self._queue_processor_task = asyncio.create_task(self.process_call_queue())
            logger.info("Queue processor task created successfully")
        except Exception as e:
            logger.error(f"Failed to start queue processor: {e}", exc_info=True)
            raise
    
    async def validate_websocket_connection(
        self,
        websocket_url: str,
        room_name: str,
        call_sid: str,
        websocket_headers: Optional[Dict[str, str]] = None,
    ) -> Tuple[bool, Optional[str]]:
        return await self.adapter_service.validate_websocket_connection(
            websocket_url, room_name, call_sid, websocket_headers=websocket_headers
        )
    
    async def initiate_call(
        self,
        client_id: str,
        from_number: str,
        to_number: str,
        websocket_url: str,
        campaign_id: Optional[int] = None,
        status_callback: Optional[str] = None,
        custom_field: Optional[Dict[str, Any]] = None,
        websocket_headers: Optional[Dict[str, str]] = None,
        tenant_id: Optional[str] = None,
        user_id: Optional[int] = None,
        website_call: bool = False,
        call_sid: Optional[str] = None,
        mode: Optional[str] = None,
        auth_header: Optional[str] = None,
    ) -> Dict[str, Any]:
        start_time = time.time()
        call_sid = str(call_sid).strip() if call_sid else str(uuid.uuid4())
        room_name = f"call-{int(time.time())}-{uuid.uuid4().hex[:8]}"
        timestamp = datetime.now(timezone.utc).isoformat()
        live_call_created = False
        call_finalized = False
        # Default stays LiveKit so frontend / existing clients are unchanged.
        call_mode = (mode or "livekit").strip().lower()
        if call_mode in {"g711", "g.711", "g711_ws", "sip_g711"}:
            call_mode = "g711"
        else:
            call_mode = "livekit"

        dial_to_number = str(to_number)
        dial_route = None
        # Early detect SIP peer override (VAD/lab). Skip trunk add_digits so the
        # dummy To number is dialed as-is to MediantHost.
        _cf_early = custom_field if isinstance(custom_field, dict) else {}
        if custom_field and not isinstance(custom_field, dict):
            if hasattr(custom_field, "model_dump"):
                _cf_early = custom_field.model_dump() or {}
            elif hasattr(custom_field, "dict"):
                _cf_early = custom_field.dict() or {}
        mediant_override_early = (
            str(_cf_early.get("MediantHost") or "").strip()
            or str(_cf_early.get("mediant_host") or "").strip()
            or str(_cf_early.get("sip_host") or "").strip()
            or str(_cf_early.get("gateway_ip") or "").strip()
        )
        try:
            # Outbound dial must use an outbound route's add_digits / Mediant IP.
            # Inbound routes (e.g. DID 04065199626 add_digits=30) are for incoming
            # only; applying them here produced 603 Decline from Mediant.
            dial_route = await self.trunk_repository.find_outbound_route_by_did(
                from_number
            )
            if not dial_route:
                any_route = await self.trunk_repository.find_route_by_did(
                    from_number, tenant_id=tenant_id
                )
                if any_route and str(any_route.get("route_type") or "").lower() == "outbound":
                    dial_route = any_route
                elif any_route and str(any_route.get("mediant_server_ip") or "").strip():
                    # Keep Mediant IP for G.711 dial, but do not use inbound add_digits.
                    dial_route = {
                        **any_route,
                        "add_digits": None,
                        "_inbound_fallback": True,
                    }
                    logger.warning(
                        "No outbound route for From=%s; using mediant from trunk_id=%s "
                        "without inbound add_digits",
                        from_number,
                        any_route.get("trunk_id"),
                    )
            if (
                not mediant_override_early
                and dial_route
                and dial_route.get("add_digits")
            ):
                prefixed = apply_add_digits(dial_to_number, dial_route.get("add_digits"))
                if prefixed != dial_to_number:
                    logger.info(
                        "Applied route add_digits prefix from_number=%s route_id=%s route_type=%s original=%s dial=%s",
                        from_number,
                        dial_route.get("trunk_id"),
                        dial_route.get("route_type"),
                        dial_to_number,
                        prefixed,
                    )
                    dial_to_number = prefixed
            elif mediant_override_early and dial_route and dial_route.get("add_digits"):
                logger.info(
                    "Skipping add_digits for MediantHost override=%s from=%s to=%s",
                    mediant_override_early,
                    from_number,
                    dial_to_number,
                )
        except Exception as exc:
            logger.warning("Could not resolve route add_digits for from=%s: %s", from_number, exc)

        to_number = dial_to_number
        # LiveKit SIP presents caller ID without a trunk leading 0 (4065199623).
        sip_from_number = "".join(ch for ch in str(from_number) if ch.isdigit())
        if len(sip_from_number) == 11 and sip_from_number.startswith("0"):
            sip_from_number = sip_from_number[1:]
        
        logger.info(
            f"Initiate call: {to_number} (SID: {call_sid}, Room: {room_name}, Mode: {call_mode})"
        )
        
        try:
            websocket_url = normalize_websocket_url_for_api_server(websocket_url)
            custom_field_dict = custom_field
            if custom_field and not isinstance(custom_field, dict):
                if hasattr(custom_field, 'model_dump'):
                    custom_field_dict = custom_field.model_dump()
                elif hasattr(custom_field, 'dict'):
                    custom_field_dict = custom_field.dict()
            elif not custom_field:
                custom_field_dict = None

            # Ensure tenant is on custom_field so adapter logs/recordings and
            # call-history filters see the same tenant as convoxccs_live_calls.
            if tenant_id:
                custom_field_dict = dict(custom_field_dict or {})
                custom_field_dict.setdefault("tenant_id", str(tenant_id))
            custom_field_dict = dict(custom_field_dict or {})
            custom_field_dict.setdefault("media_mode", call_mode)
            # Reports: phone path vs webrtc browser talk.
            if str(call_mode or "").strip().lower() in {"g711", "g.711", "livekit", "sip"}:
                custom_field_dict.setdefault("channel", "phone")
            elif str(call_mode or "").strip().lower() in {"webrtc", "browser", "ws-talk"}:
                custom_field_dict.setdefault("channel", "webrtc")
                custom_field_dict["media_mode"] = "webrtc"
            
            request_payload = {
                "ClientId": client_id,
                "From": from_number,
                "To": to_number,
                "WebsocketUrl": websocket_url,
                "StatusCallback": status_callback,
                "custom_field": custom_field_dict,
                "Mode": call_mode,
            }
            
            step_start = time.time()
            logger.info(f"Creating API request log for call {call_sid}")
            request_id = str(uuid.uuid4())
            await self.api_request_repository.create_api_request_log(
                request_id=request_id,
                call_sid=None,
                client_id=client_id,
                endpoint="/api/v1/Accounts/vindhya/Calls/connect",
                method="POST",
                request_payload=request_payload,
                response_code=200
            )
            step_duration = time.time() - step_start
            logger.info(f"API request log created: {request_id} (took {step_duration:.3f}s)")
            
            step_start = time.time()
            logger.info(f"Creating live call record in database for {call_sid}")
            try:
                # bulk-connect may already have inserted call_status=queued;
                # promote that row instead of inserting a duplicate.
                existing_live = await self.call_repository.get_live_call(call_sid)
                if existing_live:
                    await self.call_repository.update_live_call(
                        call_sid=call_sid,
                        call_status="initiated",
                        room_name=room_name,
                    )
                    live_call_created = True
                    step_duration = time.time() - step_start
                    logger.info(
                        f"Live call record promoted queued→initiated for {call_sid} "
                        f"(took {step_duration:.3f}s)"
                    )
                else:
                    await self.call_repository.create_live_call(
                        call_sid=call_sid,
                        client_id=client_id,
                        campaign_id=campaign_id,
                        from_number=from_number,
                        to_number=to_number,
                        websocket_url=websocket_url,
                        status_callback_url=status_callback,
                        custom_fields=custom_field_dict,
                        call_status="initiated",
                        room_name=room_name,
                        trunk_id=None,
                        server_id=None,
                        tenant_id=tenant_id,
                        user_id=user_id,
                        website_call=website_call,
                    )
                    live_call_created = True
                    step_duration = time.time() - step_start
                    logger.info(f"Live call record created in database for {call_sid} (took {step_duration:.3f}s)")
            except ClientNotFoundError as e:
                error_msg = "Invalid client_id"
                logger.error(f"Client ID '{client_id}' not found. Please ensure the client exists in client_details table.")
                
                await self.api_request_repository.create_api_request_log(
                    request_id=str(uuid.uuid4()),
                    call_sid=None,
                    client_id=client_id,
                    endpoint="/api/v1/Accounts/vindhya/Calls/connect",
                    method="POST",
                    request_payload=request_payload,
                    response_code=400,
                    response_payload={"Error message": error_msg}
                )
                
                if status_callback:
                    await self.webhook_service.send_webhook(
                        webhook_url=status_callback,
                        call_sid=call_sid,
                        account_sid=client_id,
                        from_number=from_number,
                        to_number=to_number,
                        status="failed",
                        error_code="CLIENT_NOT_FOUND",
                        error_message=error_msg,
                        reason="client_not_found",
                        custom_field=custom_field
                    )
                
                raise Exception(error_msg)
            
            step_start = time.time()
            logger.info(f"Validating WebSocket connection for call {call_sid}")
            ivr_flag = (get_env_data_value("IVR_MODE", "0") or "0").strip()
            ivr_enabled = ivr_flag in ("1", "true", "True", "yes", "Y")
            # G.711 bridge opens the bot socket after the phone answers. Pre-opening
            # Kapture (and similar) one-shot URLs here would burn the session.
            skip_ws_validate = ivr_enabled or call_mode == "g711"
            if skip_ws_validate:
                if call_mode == "g711":
                    logger.info("Mode=g711: skipping early WebSocket validation (bridge connects after answer)")
                else:
                    logger.info("IVR_MODE enabled. Skipping WebSocket validation.")
            else:
                websocket_valid, websocket_error = await self.validate_websocket_connection(
                    websocket_url, room_name, call_sid, websocket_headers=websocket_headers
                )
                step_duration = time.time() - step_start
                logger.info(f"WebSocket validation result for {call_sid}: valid={websocket_valid}, error={websocket_error} (took {step_duration:.3f}s)")
                
                if not websocket_valid:
                    error_msg = f"WebSocket connection failed: {websocket_error}"
                    logger.error(error_msg)
                    
                    await self.status_service.update_call_status(
                        call_sid,
                        status="failed",
                        hangup_cause="websocket_connection_failed"
                    )

                    # WebSocket validation failed before SIP leg start:
                    # keep final failed record in call_details and remove from live_calls.
                    try:
                        await self.call_repository.move_to_call_details(
                            call_sid=call_sid,
                            call_end=utc_now(),
                            total_duration=0,
                        )
                        call_finalized = True
                    except Exception as move_err:
                        logger.warning(
                            f"Failed moving websocket-failed call {call_sid} to call_details: {move_err}"
                        )
                    
                    # Use consistent error message for websocket failures
                    websocket_error_message = "websocket connection failed"
                    
                    if status_callback:
                        await self.webhook_service.send_webhook(
                            webhook_url=status_callback,
                            call_sid=call_sid,
                            account_sid=client_id,
                            from_number=from_number,
                            to_number=to_number,
                            status="failed",
                            error_code="WEBSOCKET_CONNECTION_FAILED",
                            error_message=websocket_error_message,
                            reason="websocket_connection_closed",
                            custom_field=custom_field
                        )
                    
                    await self.api_request_repository.create_api_request_log(
                        request_id=str(uuid.uuid4()),
                        call_sid=None,
                        client_id=client_id,
                        endpoint="/api/v1/Accounts/vindhya/Calls/connect",
                        method="POST",
                        request_payload=request_payload,
                        response_code=400,
                        response_payload={"Error message": "websocket connection failed"}
                    )
                    
                    raise Exception("WebSocket connection failed")
            
            logger.info("WebSocket validation successful, proceeding with SIP call creation")

            if call_mode == "g711":
                try:
                    step_start = time.time()
                    # Prefer explicit SIP peer (VAD/lab): MediantHost or custom_field.
                    # Otherwise use From-DID outbound route mediant_server_ip.
                    cf = custom_field_dict if isinstance(custom_field_dict, dict) else {}
                    mediant_host = (
                        str(cf.get("MediantHost") or "").strip()
                        or str(cf.get("mediant_host") or "").strip()
                        or str(cf.get("sip_host") or "").strip()
                        or str(cf.get("gateway_ip") or "").strip()
                    )
                    mediant_from_override = bool(mediant_host)
                    if not mediant_host:
                        if dial_route and str(dial_route.get("mediant_server_ip") or "").strip():
                            mediant_host = str(dial_route.get("mediant_server_ip") or "").strip()
                        else:
                            route = await self.trunk_repository.find_outbound_route_by_did(from_number)
                            mediant_host = str((route or {}).get("mediant_server_ip") or "").strip()
                    if not mediant_host:
                        raise Exception(
                            f"No Mediant IP on outbound route for From={from_number}. "
                            "Set mediant_server_ip on that route, or pass MediantHost / "
                            "custom_field.mediant_host for a test SIP peer."
                        )
                    from services.g711_outbound_service import dial_outbound

                    logger.info(
                        "G.711 outbound dial call_sid=%s from=%s to=%s via=%s override=%s",
                        call_sid,
                        sip_from_number,
                        to_number,
                        mediant_host,
                        mediant_from_override,
                    )
                    await dial_outbound(
                        from_number=sip_from_number,
                        to_number=to_number,
                        websocket_url=websocket_url,
                        call_sid=call_sid,
                        mediant_host=mediant_host,
                        tenant_id=tenant_id,
                        status_callback=status_callback,
                        client_id=client_id,
                        custom_field=custom_field_dict,
                        auth_header=auth_header,
                    )
                    step_duration = time.time() - step_start
                    logger.info(
                        "G.711 outbound dial accepted call_sid=%s (took %.3fs)",
                        call_sid,
                        step_duration,
                    )
                except Exception as e:
                    logger.error(f"Failed G.711 dial for {to_number}: {e}", exc_info=True)
                    err_text = str(e or "g711_dial_failed")
                    # Persist a short, UI-friendly cause (SIP code when present).
                    hangup_cause = "g711_dial_failed"
                    call_status_failed = "failed"
                    lower = err_text.lower()
                    if "invite rejected" in lower:
                        code = "".join(ch for ch in lower.split("invite rejected")[-1] if ch.isdigit())[:3]
                        # Keep precise SIP code for Reason column (not collapsed)
                        hangup_cause = f"invite_rejected_{code}" if code else "invite_rejected"
                        if code in {"486", "603"}:
                            call_status_failed = "busy"
                        elif code in {"487", "408", "484"}:
                            call_status_failed = "no-answer"
                        else:
                            call_status_failed = "failed"
                    elif "dial_timeout" in lower or "invite failed" in lower:
                        hangup_cause = "dial_timeout"
                        call_status_failed = "no-answer"
                    elif "dial failed" in lower:
                        hangup_cause = err_text.replace("G.711 dial failed: ", "").replace(" ", "_")[:100]
                    try:
                        await self.status_service.update_call_status(
                            call_sid,
                            status=call_status_failed,
                            hangup_cause=hangup_cause,
                        )
                        await self.call_repository.move_to_call_details(
                            call_sid=call_sid,
                            call_end=utc_now(),
                            total_duration=0,
                        )
                        call_finalized = True
                    except Exception as finalize_err:
                        logger.warning(
                            f"Failed to finalize G.711-dial-failed call {call_sid}: {finalize_err}"
                        )
                    if status_callback:
                        await self.webhook_service.send_webhook(
                            webhook_url=status_callback,
                            call_sid=call_sid,
                            account_sid=client_id,
                            from_number=from_number,
                            to_number=to_number,
                            status="failed",
                            error_code="G711_DIAL_FAILED",
                            error_message=str(e),
                            reason="g711_dial_failed",
                            custom_field=custom_field,
                        )
                    await self.api_request_repository.create_api_request_log(
                        request_id=str(uuid.uuid4()),
                        call_sid=call_sid,
                        client_id=client_id,
                        endpoint="/api/v1/Accounts/vindhya/Calls/connect",
                        method="POST",
                        request_payload=request_payload,
                        response_code=500,
                        response_payload={"Error message": "Call failed"},
                    )
                    raise
            else:
                recording_flag = await self._resolve_campaign_recording_flag(campaign_id)
                logger.info(f"Starting adapter task for call {call_sid} (recording_enabled={recording_flag})")
                # Pass custom_field_dict (includes injected tenant_id) so recordings,
                # call logs, and reports are scoped under the correct tenant — not "unknown".
                asyncio.create_task(
                    self._start_adapter(
                        room_name=room_name,
                        websocket_url=websocket_url,
                        websocket_headers=websocket_headers,
                        call_sid=call_sid,
                        account_sid=client_id,
                        custom_field=custom_field_dict,
                        status_callback=status_callback,
                        from_number=from_number,
                        to_number=to_number,
                        recording_enabled=recording_flag,
                    )
                )
                # Let the adapter join the LiveKit room before the SIP leg so bot audio
                # subscription is established correctly on outbound calls.
                await asyncio.sleep(0.5)

                try:
                    step_start = time.time()
                    logger.info(f"Creating SIP call: destination={to_number}, caller_id={from_number}, room={room_name}")
                    call_info = await self.sip_service.create_sip_call(
                        destination=to_number,
                        caller_id=from_number,
                        room_name=room_name,
                        call_sid=call_sid,
                        tenant_id=tenant_id,
                    )
                    step_duration = time.time() - step_start
                    logger.info(f"SIP call created successfully: {call_info} (took {step_duration:.3f}s)")
                except Exception as e:
                    logger.error(f"Failed to create SIP call for {to_number}: {e}", exc_info=True)
                    try:
                        await self.status_service.update_call_status(
                            call_sid,
                            status="failed",
                            hangup_cause="sip_call_creation_failed"
                        )
                        await self.call_repository.move_to_call_details(
                            call_sid=call_sid,
                            call_end=utc_now(),
                            total_duration=0,
                        )
                        call_finalized = True
                    except Exception as finalize_err:
                        logger.warning(f"Failed to finalize SIP-creation-failed call {call_sid}: {finalize_err}")

                    if status_callback:
                        await self.webhook_service.send_webhook(
                            webhook_url=status_callback,
                            call_sid=call_sid,
                            account_sid=client_id,
                            from_number=from_number,
                            to_number=to_number,
                            status="failed",
                            error_code="SIP_CALL_CREATION_FAILED",
                            error_message=str(e),
                            reason="sip_call_creation_failed",
                            custom_field=custom_field
                        )

                    await self.api_request_repository.create_api_request_log(
                        request_id=str(uuid.uuid4()),
                        call_sid=call_sid,
                        client_id=client_id,
                        endpoint="/api/v1/Accounts/vindhya/Calls/connect",
                        method="POST",
                        request_payload=request_payload,
                        response_code=500,
                        response_payload={"Error message": "Call failed"}
                    )

                    raise

                logger.info(f"Adapter task already running for call {call_sid}")

            # Send webhook asynchronously (non-blocking) to improve API response time
            if status_callback:
                asyncio.create_task(
                    self.webhook_service.send_webhook(
                        webhook_url=status_callback,
                        call_sid=call_sid,
                        account_sid=client_id,
                        from_number=from_number,
                        to_number=to_number,
                        status="initiated",
                        custom_field=custom_field
                    )
                )
                logger.info(f"Webhook queued for async sending for call {call_sid}")
            
            call_info_response = {
                "Sid": call_sid,
                "DateCreated": timestamp,
                "DateUpdated": timestamp,
                "AccountSid": client_id,
                "To": to_number,
                "From": from_number,
                "Status": "initiated",
                "StartTime": timestamp,
                "EndTime": None,
                "Duration": None,
                "Direction": "outbound-api",
                "Uri": f"/api/v1/Accounts/{client_id}/Calls/{call_sid}",
                "RecordingUrl": None,
                "custom_field": custom_field_dict
            }
            
            response_payload = {
                "status_code": "SC002",
                "Calls": call_info_response
            }
            
            # Log final API request asynchronously (non-blocking) to improve API response time
            total_duration = time.time() - start_time
            logger.info(f"Call initiated successfully: {call_sid} (TOTAL TIME: {total_duration:.3f}s)")
            
            # Create final API log asynchronously to not block response
            asyncio.create_task(
                self._log_final_api_request(
                    call_sid=call_sid,
                    client_id=client_id,
                    request_payload=request_payload,
                    response_payload=response_payload
                )
            )
            
            return call_info_response
        
        except Exception as e:
            if live_call_created and not call_finalized:
                try:
                    await self.status_service.update_call_status(
                        call_sid,
                        status="failed",
                        hangup_cause="call_initiation_failed"
                    )
                    await self.call_repository.move_to_call_details(
                        call_sid=call_sid,
                        call_end=utc_now(),
                        total_duration=0,
                    )
                    call_finalized = True
                except Exception as finalize_err:
                    logger.warning(f"Failed to finalize failed call {call_sid}: {finalize_err}")
            logger.error(f"Error initiating call to {to_number}: {e}", exc_info=True)
            raise
    
    async def _log_final_api_request(
        self,
        call_sid: str,
        client_id: str,
        request_payload: Dict[str, Any],
        response_payload: Dict[str, Any]
    ):
        """Helper method to log final API request asynchronously"""
        try:
            await self.api_request_repository.create_api_request_log(
                request_id=str(uuid.uuid4()),
                call_sid=call_sid,
                client_id=client_id,
                endpoint="/api/v1/Accounts/vindhya/Calls/connect",
                method="POST",
                request_payload=request_payload,
                response_code=200,
                response_payload=response_payload
            )
            logger.debug(f"Final API request log created asynchronously for call {call_sid}")
        except Exception as e:
            logger.error(f"Error creating final API request log for call {call_sid}: {e}", exc_info=True)
    
    async def _start_adapter(
        self,
        room_name: str,
        websocket_url: str,
        call_sid: str,
        account_sid: str,
        custom_field: Optional[Dict[str, Any]] = None,
        status_callback: Optional[str] = None,
        from_number: Optional[str] = None,
        to_number: Optional[str] = None,
        recording_enabled: Optional[bool] = None,
        websocket_headers: Optional[Dict[str, str]] = None,
    ):
        logger.info(f"Starting adapter for room: {room_name}, call_sid: {call_sid}")
        
        def event_handler(event_type: str, data: dict):
            logger.info(f"Adapter event: {event_type}")
        
        try:
            adapter = self.adapter_service.create_adapter(
                room_name=room_name,
                websocket_url=websocket_url,
                websocket_headers=websocket_headers,
                call_sid=call_sid,
                account_sid=account_sid,
                custom_field=custom_field,
                status_callback=status_callback,
                from_number=from_number,
                to_number=to_number,
                recording_enabled=recording_enabled,
                event_callback=event_handler
            )
            
            log_file_path = adapter.log_file
            logger.info("=" * 70)
            logger.info(f"CALL LOG FILE CREATED")
            logger.info(f"   Call SID (UUID): {call_sid}")
            logger.info(f"   Room Name: {room_name}")
            logger.info(f"   Log File: {log_file_path.name}")
            logger.info(f"   Absolute Path: {log_file_path.resolve()}")
            logger.info("=" * 70)
            
            await self.adapter_service.start_adapter(adapter)
        
        except Exception as e:
            logger.error(f"Error in adapter task: {e}", exc_info=True)

    async def _resolve_campaign_recording_flag(self, campaign_id: Optional[int]) -> Optional[bool]:
        if not campaign_id:
            return None
        try:
            campaign = await self.campaign_repository.get_campaign(campaign_id)
            if not campaign:
                return None
            flag = campaign.get("recording_enabled")
            if flag is None:
                return None
            return bool(flag)
        except Exception as exc:
            logger.warning(f"Failed to fetch recording flag for campaign {campaign_id}: {exc}")
            return None
    
    async def initiate_bulk_calls(
        self,
        client_id: str,
        from_number: str,
        to_numbers: List[str],
        websocket_url: str,
        status_callback: Optional[str] = None,
        custom_field: Optional[Any] = None,
        tenant_id: Optional[str] = None,
        user_id: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        if self.call_queue is None:
            self.call_queue = asyncio.Queue()
        
        self._ensure_queue_processor_running()
        
        logger.info(f"Preparing to queue {len(to_numbers)} calls")
        
        timestamp = datetime.now(timezone.utc).isoformat()
        calls = []
        
        custom_field_dict = custom_field
        if custom_field and hasattr(custom_field, 'model_dump'):
            custom_field_dict = custom_field.model_dump()
        elif custom_field and hasattr(custom_field, 'dict'):
            custom_field_dict = custom_field.dict()
        
        for to_number in to_numbers:
            call_sid = str(uuid.uuid4())
            calls.append({
                "Sid": call_sid,
                "DateCreated": timestamp,
                "DateUpdated": timestamp,
                "AccountSid": client_id,
                "To": to_number,
                "From": from_number,
                "Status": "queued",
                "StartTime": timestamp,
                "EndTime": None,
                "Duration": None,
                "Direction": "outbound-api",
                "Uri": f"/api/v1/Accounts/{client_id}/Calls/{call_sid}",
                "RecordingUrl": None,
                "custom_field": custom_field_dict
            })
            
            call_item = {
                "to_number": to_number,
                "client_id": client_id,
                "from_number": from_number,
                "websocket_url": websocket_url,
                "custom_field": custom_field_dict,
                "status_callback": status_callback,
                "call_sid": call_sid,
                "tenant_id": tenant_id,
                "user_id": user_id,
            }
            await self.call_queue.put(call_item)
            logger.info(f"Queued call: {to_number} (SID: {call_sid})")
        
        queue_size = self.call_queue.qsize()
        logger.info(f"All {len(to_numbers)} calls added to queue. Queue size: {queue_size}, Processor running: {self.call_queue_processor_running}")
        if queue_size > 500:
            logger.warning(f"Queue size is high ({queue_size}). Processing at {self.CPS_LIMIT} CPS, estimated wait time: {queue_size / self.CPS_LIMIT:.1f} seconds")
        return calls
    
    async def process_call_queue(self):
        if self.call_queue is None:
            self.call_queue = asyncio.Queue()
        
        self.call_queue_processor_running = True
        logger.info(f"Call queue processor started (CPS limit: {self.CPS_LIMIT} calls/second)")
        
        try:
            last_metrics_log = time.time()
            metrics_log_interval = 60.0
            
            while True:
                try:
                    current_time = time.time()
                    queue_size = self.call_queue.qsize() if self.call_queue else 0
                    
                    if current_time - last_metrics_log >= metrics_log_interval:
                        logger.info(f"Queue metrics - Size: {queue_size}, CPS Limit: {self.CPS_LIMIT}, Processor Running: {self.call_queue_processor_running}")
                        if queue_size > 1000:
                            logger.warning(f"Queue size is high: {queue_size} calls waiting. Consider scaling or optimizing.")
                        last_metrics_log = current_time
                    
                    batch = []
                    batch_start_time = time.time()
                    
                    while len(batch) < self.CPS_LIMIT:
                        try:
                            call_item = await asyncio.wait_for(
                                self.call_queue.get(),
                                timeout=0.1
                            )
                            batch.append(call_item)
                        except asyncio.TimeoutError:
                            break
                    
                    if batch:
                        logger.info(f"Processing batch of {len(batch)} calls (Queue remaining: {self.call_queue.qsize()})")
                        
                        call_tasks = [
                            self.initiate_call(
                                client_id=item["client_id"],
                                from_number=item["from_number"],
                                to_number=item["to_number"],
                                websocket_url=item["websocket_url"],
                                status_callback=item["status_callback"],
                                custom_field=item["custom_field"],
                                tenant_id=item.get("tenant_id"),
                                user_id=item.get("user_id"),
                                call_sid=item.get("call_sid"),
                            )
                            for item in batch
                        ]
                        
                        results = await asyncio.gather(*call_tasks, return_exceptions=True)
                        
                        for i, result in enumerate(results):
                            if isinstance(result, Exception):
                                logger.error(f"Call initiation failed for batch item {i+1}: {type(result).__name__}: {result}", exc_info=result)
                                logger.error(f"Failed call details: client_id={batch[i].get('client_id')}, to={batch[i].get('to_number')}, from={batch[i].get('from_number')}")
                            elif result:
                                logger.info(f"Call {i+1} initiated successfully: SID={result.get('Sid', 'unknown')}, Status={result.get('Status', 'unknown')}")
                            else:
                                logger.warning(f"Call {i+1} returned None or empty result")
                        
                        for item in batch:
                            self.call_queue.task_done()
                        
                        elapsed_time = time.time() - batch_start_time
                        if elapsed_time < self.CALL_BATCH_INTERVAL:
                            wait_time = self.CALL_BATCH_INTERVAL - elapsed_time
                            await asyncio.sleep(wait_time)
                    else:
                        await asyncio.sleep(0.1)
                
                except Exception as e:
                    logger.error(f"Error processing call queue: {e}", exc_info=True)
                    await asyncio.sleep(1)
        except asyncio.CancelledError:
            logger.info("Call queue processor cancelled")
            self.call_queue_processor_running = False
            raise
        except Exception as e:
            logger.error(f"Fatal error in call queue processor: {e}", exc_info=True)
            self.call_queue_processor_running = False
            raise
