
import asyncio
import logging
import time
from typing import Optional, Dict, Any, Tuple
from clients.livekit_client import LiveKitClient
from repositories.call_repository import CallRepository
from services.status_service import StatusService
from services.sip_logging_service import SipLoggingService
from utils.datetime_utc import utc_now
from utils.config import (
    get_sip_trunk_address,
    get_sip_trunk_name,
    get_outbound_trunk_allowed_numbers,
    is_sip_transfer_enabled,
    get_sip_transfer_to,
    get_sip_transfer_trigger_from_did,
    get_sip_transfer_mode,
    get_sip_bridge_destination_did,
    get_sip_bridge_trunk_address,
    get_sip_bridge_trunk_name,
    get_sip_transfer_delay_seconds,
    get_env_data_value,
)
logger = logging.getLogger(__name__)


class SipService:
    
    def __init__(self):
        self.livekit_client = LiveKitClient()
        self.sip_logging_service = SipLoggingService()
        self.sip_trunk_address = get_sip_trunk_address()
        self.sip_trunk_name = get_sip_trunk_name()
        self.sip_trunk_numbers = get_outbound_trunk_allowed_numbers()
        self.call_repository = CallRepository()
        self.status_service = StatusService()
    
    async def find_or_create_trunk(self, address: Optional[str] = None, name: Optional[str] = None) -> Optional[str]:
        """
        Find a trunk matching the requested address/name or create it.
        IMPORTANT: When an explicit address is provided, prefer matching by address first.
        This avoids reusing an existing trunk by name that points to a different address.
        """
        explicit_address = address
        address = address or self.sip_trunk_address
        name = name or self.sip_trunk_name
        
        try:
            logger.info("Checking for existing SIP trunk...")
            trunks = await self.livekit_client.list_sip_trunks()
            
            def _addr_matches(trunk_addr: str, wanted: str) -> bool:
                trunk_addr = (trunk_addr or "").strip()
                wanted = (wanted or "").strip()
                if not wanted:
                    return False
                return trunk_addr == wanted or trunk_addr.startswith(f"{wanted}:")

            # 1) If caller provided an explicit address, match by address only.
            # Do not fall back to name — that reuses median-server-trunk on another IP.
            if explicit_address:
                for trunk in trunks:
                    if _addr_matches(trunk.get("address") or "", address):
                        trunk_id = trunk.get("sip_trunk_id")
                        logger.info(
                            "Found trunk by address %s: %s",
                            address,
                            trunk_id,
                        )
                        return trunk_id
            else:
                for trunk in trunks:
                    if trunk.get("name") == name:
                        trunk_id = trunk.get("sip_trunk_id")
                        logger.info(f"Found trunk by name: {trunk_id}")
                        return trunk_id

                for trunk in trunks:
                    if _addr_matches(trunk.get("address") or "", address):
                        trunk_id = trunk.get("sip_trunk_id")
                        logger.info(f"Found trunk: {trunk_id}")
                        return trunk_id
            
            logger.info(f"No existing trunk found, creating new one...")
            # NOTE: Some LiveKit server versions REQUIRE trunk numbers.
            # Use allowed numbers from config (defaults to ['*']).
            try:
                trunk_result = await self.livekit_client.create_sip_trunk(
                    name=name,
                    address=address,
                    auth_username="",
                    auth_password="",
                    numbers=self.sip_trunk_numbers
                )
            except Exception as create_error:
                logger.warning(f"Could not create trunk: {create_error}")
                return None
            
            trunk_id = trunk_result.get("sip_trunk_id")
            if trunk_id:
                logger.info(f"Created trunk: {trunk_id}")
                return trunk_id
            else:
                raise Exception("Failed to create trunk")
        
        except Exception as e:
            logger.warning(f"Error managing trunk: {e}")
            return None

    async def _delete_room(self, room_name: str):
        try:
            from livekit.api import room_service
            from livekit.protocol.room import DeleteRoomRequest

            session = await self.livekit_client._get_session()

            room_svc = room_service.RoomService(
                session=session,
                url=self.livekit_client.http_url,
                api_key=self.livekit_client.api_key,
                api_secret=self.livekit_client.api_secret,
            )

            req = DeleteRoomRequest(room=room_name)
            await room_svc.delete_room(req)

            logger.warning(f"Room deleted successfully: {room_name}")

        except Exception as e:
            logger.warning(f"Room deletion failed (may already be deleted): {e}")


    async def force_end_call(self, call_sid: str, room_name: str, reason: str = "failed"):
        logger.warning(f"Force ending call {call_sid}, reason={reason}")

        try:
            participants = await self.livekit_client.list_participants(room_name)

            for p in participants:
                identity = p.get("identity")
                if identity:
                    logger.info(f"Removing participant: {identity}")
                    await self.livekit_client.remove_participant(room_name, identity)

            await self._delete_room(room_name)

            logger.warning(f"Call {call_sid} force ended successfully.")

        except Exception as e:
            logger.error(f"Force end call failed for {call_sid}: {e}", exc_info=True)


    async def _sip_guard_timer(self, call_sid, room_name, timeout=5):
        await asyncio.sleep(timeout)

        participants = await self.livekit_client.list_participants(room_name)

        sip_participants = [
            p for p in participants
            if p["identity"].startswith("sip-")
        ]

        if not sip_participants:
            logger.warning("+++++++++++++++ No SIP participant joined within guard timeout +++++++++++++++")
            await self._handle_guard_timeout(call_sid, room_name, reason="no-answer")
    
    async def _handle_guard_timeout(self, call_sid: str, room_name: str, reason: str = "no-answer"):
        await self.force_end_call(call_sid, room_name, reason)
        sip_response_code, sip_response_message, hangup_cause = self._guard_reason_to_sip_response(reason)
        hangup_disposition = self.sip_logging_service.map_sip_response_to_hangup_disposition(
            sip_response_code, sip_response_message
        )
        live_call = await self.call_repository.get_live_call(call_sid)
        participant_identity = None
        if live_call and live_call.get("to_number"):
            participant_identity = f"sip-outbound-{live_call['to_number']}"
        self.sip_logging_service.log_sip_interaction(
            call_sid=call_sid,
            event_type="sip_response_received",
            direction="inbound",
            sip_response_code=sip_response_code,
            sip_response_message=sip_response_message,
            sip_status=reason,
            participant_identity=participant_identity,
            room_name=room_name,
            hangup_disposition=hangup_disposition,
            reason="sip_guard_timeout"
        )
        if hangup_cause:
            await self.status_service.update_call_status(
                call_sid,
                status="failed",
                hangup_cause=hangup_cause
            )
        else:
            await self.status_service.update_call_status(
                call_sid,
                status="failed"
            )
        await self.status_service.move_call_to_completed(call_sid, status="failed")

    def _guard_reason_to_sip_response(self, reason: str) -> Tuple[str, str, str]:
        reason_map = {
            "no-answer": ("408", "Request Timeout", "NO_USER_RESPONSE"),
            "busy": ("486", "Busy Here", "USER_BUSY"),
            "failed": ("500", "Server Error", "SERVER_ERROR"),
            "service_unavailable": ("503", "Service Unavailable", "SERVICE_UNAVAILABLE")
        }
        return reason_map.get(reason, ("408", "Request Timeout", "NO_USER_RESPONSE"))
    
    async def _resolve_outbound_trunk_from_route(
        self,
        caller_id: str,
        tenant_id: Optional[str] = None,
    ) -> Tuple[str, str]:
        """Use the matching route's mediant_server_ip. Never use static config.yaml."""
        from repositories.trunk_repository import TrunkRepository

        repo = TrunkRepository()
        route = await repo.find_route_by_did(caller_id, tenant_id=tenant_id)
        if not route or not str(route.get("mediant_server_ip") or "").strip():
            route = await repo.find_outbound_route_by_did(caller_id)
        if not route:
            raise Exception(
                f"No active outbound route found for caller ID {caller_id}. "
                "Configure the From number on a Routes outbound record."
            )
        route_ip = str(route.get("mediant_server_ip") or "").strip()
        if not route_ip:
            raise Exception(
                f"Outbound route {route.get('trunk_id')} has no Mediant server IP. "
                "Set Mediant IP on that route."
            )
        route_id = route.get("trunk_id")
        trunk_name = f"route-{route_id}-{route_ip}"
        logger.info(
            "Outbound SIP from route trunk_id=%s mediant_server_ip=%s caller=%s",
            route_id,
            route_ip,
            caller_id,
        )
        return route_ip, trunk_name

    async def create_sip_call(
        self,
        destination: str,
        caller_id: str,
        room_name: str,
        call_sid: Optional[str] = None,
        monitor: bool = True,
        tenant_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        logger.info(f"Creating SIP call: {destination} from DID {caller_id} in room {room_name}")

        trunk_address, trunk_name = await self._resolve_outbound_trunk_from_route(
            caller_id,
            tenant_id=tenant_id,
        )
        trunk_id = await self.find_or_create_trunk(address=trunk_address, name=trunk_name)
        
        request_details = {
            "destination": destination,
            "caller_id": caller_id,
            "did_number": caller_id,
            "participant_identity": f"sip-outbound-{destination}",
            "trunk_id": trunk_id,
            "trunk_address": trunk_address,
            "trunk_name": trunk_name,
            "play_ringtone": True,
        }
        
        if call_sid:
            self.sip_logging_service.log_sip_interaction(
                call_sid=call_sid,
                event_type="sip_request_sent",
                direction="outbound",
                sip_method="INVITE",
                room_name=room_name,
                participant_identity=f"sip-outbound-{destination}",
                request_details=request_details,
                livekit_api_request={
                    "room_name": room_name,
                    "participant_identity": f"sip-outbound-{destination}",
                    "participant_name": caller_id,
                    "sip_number": caller_id,
                    "sip_trunk_id": trunk_id,
                    "sip_call_to": destination,
                    "play_ringtone": True
                }
            )
            asyncio.create_task(
                self._sip_guard_timer(call_sid, room_name, 45)
            )
        
        try:
            if not trunk_id:
                # Avoid calling create_sip_participant without a valid outbound trunk_id.
                # On your LiveKit version this results in a 404 "requested sip trunk does not exist".
                raise Exception(
                    "Outbound SIP trunk not available. "
                    "LiveKit requires an outbound trunk with numbers (e.g. ['*']). "
                    "Fix trunk creation and retry."
                )

            request_details["trunk_config"] = None
            logger.info(f"Using existing trunk_id: {trunk_id}")
            
            # Only pass trunk_id if it exists, otherwise use trunk_config
            # When trunk_id is None, we MUST use trunk_config, not pass None
            logger.info(f"Creating SIP participant with trunk_id: {trunk_id}")
            result = await self.livekit_client.create_sip_participant(
                room_name=room_name,
                participant_identity=f"sip-outbound-{destination}",
                participant_name=caller_id,
                sip_number=caller_id,
                sip_call_to=destination,
                sip_trunk_id=trunk_id,
                trunk_config=None,
                play_ringtone=True
            )
            
            sip_call_id = result.get("sip_call_id")
            participant_identity = result.get("participant_identity", f"sip-outbound-{destination}")
            
            if call_sid:
                livekit_response = {
                    "participant_identity": participant_identity,
                    "sip_call_id": sip_call_id,
                }
                
                self.sip_logging_service.log_sip_interaction(
                    call_sid=call_sid,
                    event_type="sip_response_received",
                    direction="inbound",
                    sip_method="INVITE",
                    sip_response_code="100",
                    sip_response_message="Trying",
                    sip_call_id=sip_call_id,
                    room_name=room_name,
                    participant_identity=participant_identity,
                    livekit_response=livekit_response
                )
            
            call_info = {
                "room_name": room_name,
                "participant_identity": participant_identity,
                "sip_call_id": sip_call_id or room_name,
            }
            
            logger.info(f"SIP call created: {call_info}")
            
            if call_sid and monitor:
                asyncio.create_task(
                    self.monitor_sip_call_status(
                        room_name=room_name,
                        participant_identity=participant_identity,
                        call_sid=call_sid,
                        destination=destination,
                        caller_id=caller_id
                    )
                )
            
            return call_info
        
        except Exception as e:
            if call_sid:
                self.sip_logging_service.log_sip_interaction(
                    call_sid=call_sid,
                    event_type="sip_request_failed",
                    direction="outbound",
                    sip_method="INVITE",
                    room_name=room_name,
                    participant_identity=f"sip-outbound-{destination}",
                    error_type="SIP_CALL_CREATION_FAILED",
                    error_message=str(e),
                    error_details={"exception_type": type(e).__name__},
                    request_details=request_details
                )
            
            error_msg = str(e)
            logger.error(f"SIP participant creation failed: {error_msg}")
            if "401" in error_msg or "unauthenticated" in error_msg.lower() or "invalid API key" in error_msg.lower():
                logger.error("Authentication failed. Please verify:")
                logger.error(f"  1. API keys in config.yaml match")
                logger.error(f"  2. LiveKit server has been restarted after key changes")
            
            raise

    async def _wait_for_participant_status(
        self,
        room_name: str,
        participant_identity: str,
        desired_status: str,
        timeout_seconds: int = 60,
        poll_interval: float = 1.0,
    ) -> None:
        """Wait until a participant reaches desired_status (best-effort)."""
        start = time.time()
        while True:
            if time.time() - start >= timeout_seconds:
                raise Exception(f"Timeout waiting for {participant_identity} to reach {desired_status}")
            participants = await self.livekit_client.list_participants(room_name)
            for p in participants:
                if p.get("identity") == participant_identity:
                    status = p.get("call_status")
                    if status == desired_status:
                        return
            await asyncio.sleep(poll_interval)
    
    async def monitor_sip_call_status(
        self,
        room_name: str,
        participant_identity: str,
        call_sid: str,
        destination: str,
        caller_id: str,
        timeout_seconds: int = 60,
        check_interval: int = 5
    ):
        logger.info(f"Starting SIP call monitoring for {participant_identity} in room {room_name}")
        
        start_time = time.time()
        checks_performed = 0
        max_checks = timeout_seconds // check_interval
        transfer_triggered = False
        participant_seen_once = False
        participant_missing_after_seen = 0
        last_persisted_status: Optional[str] = None
        ivr_mode_raw = (get_env_data_value("IVR_MODE", "0") or "0").strip()
        ivr_mode_enabled = ivr_mode_raw in ("1", "true", "True", "yes", "Y", "on")
        transfer_skip_logged = False
        
        while True:
            elapsed_time = time.time() - start_time
            
            if elapsed_time >= timeout_seconds:
                if not participant_seen_once:
                    logger.warning(
                        f"SIP call monitoring timeout: {participant_identity} never joined room "
                        f"{room_name} after {timeout_seconds}s"
                    )
                    self.sip_logging_service.log_sip_interaction(
                        call_sid=call_sid,
                        event_type="sip_response_received",
                        direction="inbound",
                        sip_method="INVITE",
                        sip_response_code="408",
                        sip_response_message="Request Timeout",
                        room_name=room_name,
                        participant_identity=participant_identity,
                        hangup_disposition=self.sip_logging_service.map_sip_response_to_hangup_disposition(
                            "408", "Request Timeout"
                        ),
                    )
                else:
                    logger.info(
                        f"SIP call monitoring reached timeout window for {participant_identity} in room "
                        f"{room_name}, but participant had already joined earlier; skipping timeout error."
                    )
                break
            
            try:
                participants = await self.livekit_client.list_participants(room_name)
                
                participant_found = False
                participant_status = None
                sip_attributes = {}
                
                for participant in participants:
                    if participant.get("identity") == participant_identity:
                        participant_found = True
                        participant_status = participant.get("call_status")
                        sip_attributes = participant.get("attributes", {})
                        break
                
                if participant_found:
                    participant_seen_once = True
                    participant_missing_after_seen = 0
                    normalized_status = str(participant_status or "").strip().lower()
                    logger.info(
                        f"SIP status poll: participant={participant_identity} status={participant_status} room={room_name}"
                    )

                    # Keep live_calls status aligned with SIP poll state so frontend does not stay at "dialing".
                    # We only persist transitions to avoid writing the same state every poll.
                    if normalized_status in ("dialing", "ringing"):
                        if last_persisted_status not in ("ringing", "answered"):
                            try:
                                await self.status_service.update_status_for_ringing(call_sid)
                                last_persisted_status = "ringing"
                            except Exception as e:
                                logger.warning(f"Failed to persist ringing status for {call_sid}: {e}")
                    elif normalized_status == "active":
                        if last_persisted_status != "answered":
                            try:
                                updated = await self.status_service.update_status_for_answered(call_sid)
                                if not updated:
                                    await self.status_service.update_call_status(
                                        call_sid,
                                        status="answered",
                                        call_answer=utc_now(),
                                    )
                                last_persisted_status = "answered"
                            except Exception as e:
                                logger.warning(f"Failed to persist answered status for {call_sid}: {e}")
                    elif normalized_status == "failed":
                        if last_persisted_status != "failed":
                            try:
                                hangup = (
                                    sip_attributes.get("sip.hangupCause")
                                    or sip_attributes.get("sip.disposition")
                                    or sip_attributes.get("sip.errorCode")
                                    or "CALL_REJECTED"
                                )
                                await self.status_service.update_call_status(
                                    call_sid,
                                    status="failed",
                                    hangup_cause=str(hangup),
                                )
                                last_persisted_status = "failed"
                            except Exception as e:
                                logger.warning(f"Failed to persist failed status for {call_sid}: {e}")
                    elif normalized_status in ("ended", "disconnected", "completed", "hangup", "hangup_complete"):
                        if last_persisted_status not in ("completed", "failed"):
                            try:
                                existing = await self.status_service.call_repository.get_live_call(call_sid)
                                existing_cause = str((existing or {}).get("hangup_cause") or "").strip().lower()
                                party_causes = {
                                    "caller_disconnected",
                                    "customer_disconnected",
                                    "bot_requested_stop",
                                    "bot_disconnected",
                                    "agent_disconnected",
                                }
                                answered = bool((existing or {}).get("call_answer")) or last_persisted_status == "answered"
                                if existing_cause in party_causes:
                                    hangup_cause = str(existing.get("hangup_cause"))
                                elif answered:
                                    hangup_cause = "caller_disconnected"
                                else:
                                    hangup_cause = str(
                                        sip_attributes.get("sip.hangupCause")
                                        or sip_attributes.get("sip.disposition")
                                        or "NORMAL_CLEARING"
                                    )
                                await self.status_service.update_status_for_completed(
                                    call_sid,
                                    hangup_cause=hangup_cause,
                                    preserve_ringing_duration=True,
                                )
                                moved = await self.status_service.move_call_to_completed(
                                    call_sid,
                                    status="completed",
                                )
                                if not moved:
                                    logger.warning(f"Completed call {call_sid} was not moved to call_details")
                                last_persisted_status = "completed"
                            except Exception as e:
                                logger.warning(f"Failed to persist completed status for {call_sid}: {e}")

                    # Auto-transfer on active (answered) if enabled
                    if (
                        (not transfer_triggered)
                        and is_sip_transfer_enabled()
                        and participant_status == "active"
                        and (not ivr_mode_enabled)
                    ):
                        trigger_from = get_sip_transfer_trigger_from_did()
                        if trigger_from and str(caller_id).strip() != trigger_from:
                            logger.info(
                                f"SIP transfer enabled but skipped (caller_id={caller_id} != trigger_from_did={trigger_from})"
                            )
                            transfer_triggered = True  # don't re-check every poll
                        else:
                            mode = get_sip_transfer_mode()
                            delay = get_sip_transfer_delay_seconds()
                            transfer_triggered = True

                            if mode == "bridge":
                                bridge_did = get_sip_bridge_destination_did()
                                if not bridge_did:
                                    logger.error("bridge_destination_did is required for bridge mode")
                                    break

                                target = bridge_did   # NUMBER ONLY

                                if not target:
                                    logger.error("sip_transfer.mode=bridge but bridge_destination_uri/bridge_destination_did is empty")
                                else:
                                    bridge_trunk_address = get_sip_bridge_trunk_address()
                                    bridge_trunk_name = get_sip_bridge_trunk_name()
                                    logger.info(
                                        f"Call is active; creating 2nd SIP leg to {target} in same room after {delay}s "
                                        f"(no REFER)"
                                    )

                                    async def _do_bridge_call():
                                        try:
                                            if delay > 0:
                                                await asyncio.sleep(delay)
                                            # Use Mediant-B trunk for the second leg if configured.
                                            if bridge_trunk_address or bridge_trunk_name:
                                                trunk_id_b = await self.find_or_create_trunk(
                                                    address=bridge_trunk_address or None,
                                                    name=bridge_trunk_name or None,
                                                )
                                            else:
                                                trunk_id_b = await self.find_or_create_trunk()

                                            if not trunk_id_b:
                                                raise Exception("No SIP trunk available for bridge second leg")

                                            second_identity  = f"sip-bridge-{bridge_did}-{int(time.time())}"
                                            # Ensure the second leg uses the original outbound DID as caller-id.
                                            second_leg_from = get_sip_transfer_trigger_from_did() or caller_id
                                            await self.livekit_client.create_sip_participant(
                                                room_name=room_name,
                                                participant_identity=second_identity,
                                                participant_name=second_leg_from,
                                                sip_number="7780158135",
                                                sip_call_to=target,
                                                sip_trunk_id=trunk_id_b,
                                                trunk_config=None,
                                                play_ringtone=True,
                                            )
                                            logger.info(
                                                f"Second SIP leg created in room={room_name}: destination={target}"
                                            )

                                            # Wait for second leg to become active, then remove original leg (optional)
                                            try:
                                                original_identity = participant_identity
                                                await self._wait_for_participant_status(room_name, second_identity, "active", timeout_seconds=60)
                                                logger.info(f"Second leg is active; removing original leg {original_identity}")
                                                await self.livekit_client.remove_participant(room_name, original_identity)
                                            except Exception as e:
                                                logger.warning(f"Second leg did not reach active or could not remove original: {e}")
                                        except Exception as e:
                                            logger.error(f"Failed to create second SIP leg to {bridge_did}: {e}", exc_info=True)

                                    asyncio.create_task(_do_bridge_call())

                            else:
                                transfer_to = get_sip_transfer_to()
                                if not transfer_to:
                                    logger.error("sip_transfer.mode=refer but transfer_to is empty")
                                else:
                                    logger.info(
                                        f"Call is active; scheduling SIP transfer (REFER) for {participant_identity} "
                                        f"to {transfer_to} after {delay}s"
                                    )

                                    async def _do_transfer():
                                        try:
                                            if delay > 0:
                                                await asyncio.sleep(delay)
                                            await self.livekit_client.transfer_sip_participant(
                                                room_name=room_name,
                                                participant_identity=participant_identity,
                                                transfer_to=transfer_to,
                                                play_dialtone=False,
                                            )
                                            logger.info(f"SIP transfer requested: {participant_identity} -> {transfer_to}")
                                        except Exception as e:
                                            logger.error(f"SIP transfer failed for {participant_identity} -> {transfer_to}: {e}", exc_info=True)

                                    asyncio.create_task(_do_transfer())
                    elif (
                        participant_status == "active"
                        and is_sip_transfer_enabled()
                        and ivr_mode_enabled
                        and not transfer_skip_logged
                    ):
                        logger.info(
                            "SIP transfer is enabled in config but skipped because IVR_MODE=1. "
                            "Keeping single leg active for IVR playback."
                        )
                        transfer_skip_logged = True

                    if participant_status == "failed":
                        sip_response_code = sip_attributes.get("sip.responseCode", "500")
                        sip_response_message = sip_attributes.get("sip.responseMessage", "Server Internal Error")
                        sip_hangup_cause = sip_attributes.get("sip.hangupCause", "")
                        sip_error_code = sip_attributes.get("sip.errorCode", "")
                        sip_error_message = sip_attributes.get("sip.errorMessage", "")
                        
                        logger.warning(f"SIP participant {participant_identity} joined with failed status: {sip_response_code} {sip_response_message}")
                        
                        hangup_disposition = self.sip_logging_service.map_sip_response_to_hangup_disposition(
                            sip_response_code, sip_response_message
                        )
                        
                        if sip_hangup_cause:
                            hangup_disposition["hangup_cause"] = str(sip_hangup_cause)
                        if sip_error_code:
                            hangup_disposition["hangup_cause"] = str(sip_error_code)
                        if sip_error_message:
                            hangup_disposition["hangup_reason"] = str(sip_error_message)
                        
                        self.sip_logging_service.log_sip_interaction(
                            call_sid=call_sid,
                            event_type="sip_response_received",
                            direction="inbound",
                            sip_method="INVITE",
                            sip_response_code=sip_response_code,
                            sip_response_message=sip_response_message,
                            room_name=room_name,
                            participant_identity=participant_identity,
                            hangup_disposition=hangup_disposition,
                            all_sip_attributes=sip_attributes
                        )
                        break
                    else:
                        # Keep monitoring; early statuses like dialing/ringing happen before "active".
                        # We only break on terminal states or timeout above.
                        logger.debug(f"SIP participant {participant_identity} status={participant_status}")
                        # If the call has ended (provider-specific), stop monitoring.
                        if participant_status in ("ended", "disconnected", "completed", "hangup", "hangup_complete"):
                            break
                else:
                    checks_performed += 1
                    if participant_seen_once:
                        participant_missing_after_seen += 1
                        # If participant was already observed and then disappears from room for consecutive polls,
                        # end monitor early instead of waiting full timeout.
                        if participant_missing_after_seen >= 2:
                            logger.info(
                                f"SIP participant {participant_identity} no longer present in room {room_name}; "
                                "ending monitor."
                            )
                            break
                    if checks_performed % 3 == 0:
                        logger.debug(f"SIP participant {participant_identity} not found yet in room {room_name} (check {checks_performed}/{max_checks}, elapsed: {elapsed_time:.1f}s)")
            
            except Exception as e:
                logger.error(f"Error monitoring SIP call status: {e}", exc_info=True)
                pass
            
            await asyncio.sleep(check_interval)
        
        logger.info(f"SIP call monitoring completed for {participant_identity} in room {room_name}")
