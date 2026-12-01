import logging
from datetime import datetime
from typing import Optional, Dict, Any
from repositories.db_helper import (
    get_db_connection,
    return_db_connection,
    _insert_live_call_sync,
    update_live_call,
    get_live_call,
    move_live_call_to_call_details,
    ClientNotFoundError
)
import asyncio

logger = logging.getLogger(__name__)


class CallRepository:
    
    async def create_live_call(
        self,
        call_sid: str,
        client_id: str,
        campaign_id: Optional[int],
        from_number: str,
        to_number: str,
        websocket_url: str,
        status_callback_url: Optional[str] = None,
        custom_fields: Optional[Dict[str, Any]] = None,
        call_status: str = "initiated",
        room_name: Optional[str] = None,
        trunk_id: Optional[int] = None,
        server_id: Optional[int] = None,
        tenant_id: Optional[str] = None,
        user_id: Optional[int] = None,
        website_call: bool = False,
    ) -> bool:
        loop = asyncio.get_event_loop()
        try:
            return await loop.run_in_executor(
                None,
                _insert_live_call_sync,
                call_sid, client_id, from_number, to_number,
                websocket_url, campaign_id, status_callback_url, custom_fields, call_status,
                room_name, trunk_id, server_id, tenant_id, user_id, website_call,
            )
        except ClientNotFoundError:
            # Re-raise ClientNotFoundError so call_service can handle it
            raise
    
    async def get_live_call(self, call_sid: str) -> Optional[Dict[str, Any]]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, get_live_call, call_sid)
    
    async def update_live_call(
        self,
        call_sid: str,
        call_status: Optional[str] = None,
        hangup_cause: Optional[str] = None,
        call_start: Optional[datetime] = None,
        call_answer: Optional[datetime] = None,
        ringing_duration: Optional[int] = None,
        answer_duration: Optional[int] = None,
        sip_call_id: Optional[str] = None,
        room_name: Optional[str] = None
    ) -> bool:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            update_live_call,
            call_sid, call_status, hangup_cause, call_start, call_answer,
            ringing_duration, answer_duration, sip_call_id, room_name
        )
    
    async def move_to_call_details(
        self,
        call_sid: str,
        call_end: Optional[datetime] = None,
        total_duration: Optional[int] = None
    ) -> bool:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            move_live_call_to_call_details,
            call_sid,
            call_end,
            total_duration
        )
