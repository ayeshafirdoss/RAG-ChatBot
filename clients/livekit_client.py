"""
LiveKit API Client
Handles all interactions with LiveKit API
"""

import logging
import aiohttp
from typing import Optional, Dict, Any, List
from livekit.api import sip_service, room_service
from utils.config import (
    get_livekit_http_url,
    get_livekit_api_key,
    get_livekit_api_secret
)

logger = logging.getLogger(__name__)


class LiveKitClient:
    """Client for LiveKit API operations"""
    
    def __init__(self):
        self.http_url = get_livekit_http_url()
        self.api_key = get_livekit_api_key()
        self.api_secret = get_livekit_api_secret()
        self._session: Optional[aiohttp.ClientSession] = None
    
    async def _get_session(self) -> aiohttp.ClientSession:
        """Get or create aiohttp session"""
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
        return self._session
    
    async def close(self):
        """Close the session"""
        if self._session and not self._session.closed:
            await self._session.close()
    
    async def create_sip_participant(
        self,
        room_name: str,
        participant_identity: str,
        participant_name: str,
        sip_number: str,
        sip_call_to: str,
        sip_trunk_id: Optional[str] = None,
        trunk_config: Optional[sip_service.SIPOutboundConfig] = None,
        play_ringtone: bool = True
    ) -> Dict[str, Any]:
        """Create a SIP participant via LiveKit API"""
        session = await self._get_session()
        sip_svc = sip_service.SipService(
            session=session,
            url=self.http_url,
            api_key=self.api_key,
            api_secret=self.api_secret
        )
        
        # Create base request
        request = sip_service.CreateSIPParticipantRequest(
            room_name=room_name,
            participant_identity=participant_identity,
            participant_name=participant_name,
            sip_number=sip_number,
            sip_call_to=sip_call_to,
            play_ringtone=play_ringtone,
        )
        
        # Set trunk fields directly in request object to avoid SDK's buggy assignment
        # The SDK tries to assign directly which violates protobuf immutability
        if sip_trunk_id and isinstance(sip_trunk_id, str) and sip_trunk_id.strip():
            # Use existing trunk by ID
            request.sip_trunk_id = sip_trunk_id
            logger.info(f"Using existing trunk: {sip_trunk_id}")
        elif trunk_config:
            # Use trunk_config - set using CopyFrom to avoid protobuf assignment error
            request.trunk.CopyFrom(trunk_config)
            logger.info(f"Using trunk_config: hostname={trunk_config.hostname if hasattr(trunk_config, 'hostname') else 'N/A'}")
        else:
            # Fallback: create without trunk (will use default config from livekit-sip.yaml)
            logger.info("Creating SIP participant without trunk (using default config)")
        
        # Pass request WITHOUT separate trunk parameters to avoid SDK bug
        result = await sip_svc.create_sip_participant(request)
        
        return {
            "room_name": room_name,
            "participant_identity": result.participant_identity if hasattr(result, 'participant_identity') else participant_identity,
            "sip_call_id": result.sip_call_id if hasattr(result, 'sip_call_id') else None
        }
    
    async def list_sip_trunks(self) -> List[Dict[str, Any]]:
        """List all SIP trunks"""
        session = await self._get_session()
        sip_svc = sip_service.SipService(
            session=session,
            url=self.http_url,
            api_key=self.api_key,
            api_secret=self.api_secret
        )
        
        list_req = sip_service.ListSIPOutboundTrunkRequest()
        trunks_result = await sip_svc.list_outbound_trunk(list_req)
        
        trunks = []
        if hasattr(trunks_result, 'items') and trunks_result.items:
            for trunk in trunks_result.items:
                trunks.append({
                    "sip_trunk_id": trunk.sip_trunk_id if hasattr(trunk, 'sip_trunk_id') else None,
                    "address": trunk.address if hasattr(trunk, 'address') else None,
                    "name": trunk.name if hasattr(trunk, 'name') else None
                })
        
        return trunks
    
    async def create_sip_trunk(
        self,
        name: str,
        address: str,
        auth_username: str = "",
        auth_password: str = "",
        numbers: Optional[List[str]] = None
    ) -> Dict[str, Any]:
        """Create a SIP trunk"""
        session = await self._get_session()
        sip_svc = sip_service.SipService(
            session=session,
            url=self.http_url,
            api_key=self.api_key,
            api_secret=self.api_secret
        )
        
        # For outbound trunks, numbers are optional - only include if provided
        trunk_info = sip_service.SIPOutboundTrunkInfo(
            name=name,
            address=address,
            auth_username=auth_username,
            auth_password=auth_password,
        )
        # Only set numbers if explicitly provided (not empty list)
        if numbers:
            # protobuf repeated fields don't allow direct assignment
            trunk_info.numbers.extend(numbers)
        create_req = sip_service.CreateSIPOutboundTrunkRequest(trunk=trunk_info)
        trunk_result = await sip_svc.create_outbound_trunk(create_req)
        
        return {
            "sip_trunk_id": trunk_result.sip_trunk_id if hasattr(trunk_result, 'sip_trunk_id') else None
        }

    async def transfer_sip_participant(
        self,
        room_name: str,
        participant_identity: str,
        transfer_to: str,
        play_dialtone: bool = False,
    ) -> Dict[str, Any]:
        """Transfer a SIP participant (SIP REFER) to a DID/SIP URI."""
        session = await self._get_session()
        sip_svc = sip_service.SipService(
            session=session,
            url=self.http_url,
            api_key=self.api_key,
            api_secret=self.api_secret,
        )

        req = sip_service.TransferSIPParticipantRequest(
            room_name=room_name,
            participant_identity=participant_identity,
            transfer_to=transfer_to,
            play_dialtone=play_dialtone,
        )

        # SDK returns Empty; treat success as no exception
        await sip_svc.transfer_sip_participant(req)
        return {"status": "ok"}
    
    async def list_participants(self, room_name: str) -> List[Dict[str, Any]]:
        """List participants in a room"""
        session = await self._get_session()
        room_svc = room_service.RoomService(
            session=session,
            url=self.http_url,
            api_key=self.api_key,
            api_secret=self.api_secret
        )
        
        from livekit.protocol.room import ListParticipantsRequest
        participants_req = ListParticipantsRequest(room=room_name)
        participants_info = await room_svc.list_participants(participants_req)
        
        participants = []
        if hasattr(participants_info, 'participants') and participants_info.participants:
            for participant in participants_info.participants:
                attrs = {}
                if hasattr(participant, 'attributes') and participant.attributes:
                    for key, value in participant.attributes.items():
                        if key.startswith("sip."):
                            attrs[key] = value
                
                participants.append({
                    "identity": participant.identity,
                    "attributes": attrs,
                    "call_status": attrs.get("sip.callStatus") if attrs else None
                })
        
        return participants

    async def remove_participant(self, room_name: str, identity: str) -> Dict[str, Any]:
        """Remove a participant from a room (can be used to hang up a SIP leg)."""
        session = await self._get_session()
        room_svc = room_service.RoomService(
            session=session,
            url=self.http_url,
            api_key=self.api_key,
            api_secret=self.api_secret,
        )
        from livekit.protocol.room import RoomParticipantIdentity
        req = RoomParticipantIdentity(room=room_name, identity=identity)
        await room_svc.remove_participant(req)
        return {"status": "ok"}
