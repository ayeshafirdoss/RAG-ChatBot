
import logging
from datetime import datetime
from typing import Optional, Dict, Any
from dateutil import parser
from repositories.call_repository import CallRepository
from utils.datetime_utc import elapsed_seconds, utc_now

logger = logging.getLogger(__name__)


class StatusService:
    
    def __init__(self):
        self.call_repository = CallRepository()
    
    async def update_call_status(
        self,
        call_sid: str,
        status: str,
        hangup_cause: Optional[str] = None,
        call_start: Optional[datetime] = None,
        call_answer: Optional[datetime] = None,
        ringing_duration: Optional[int] = None,
        answer_duration: Optional[int] = None,
        sip_call_id: Optional[str] = None,
        room_name: Optional[str] = None
    ) -> bool:
        update_data = {"call_status": status}
        
        if hangup_cause:
            update_data["hangup_cause"] = hangup_cause
        if call_start:
            update_data["call_start"] = call_start
        if call_answer:
            update_data["call_answer"] = call_answer
        if ringing_duration is not None:
            update_data["ringing_duration"] = ringing_duration
        if answer_duration is not None:
            update_data["answer_duration"] = answer_duration
        if sip_call_id:
            update_data["sip_call_id"] = sip_call_id
        if room_name:
            update_data["room_name"] = room_name
        
        return await self.call_repository.update_live_call(call_sid, **update_data)
    
    async def calculate_durations(self, call_sid: str) -> Dict[str, Optional[int]]:
        live_call = await self.call_repository.get_live_call(call_sid)
        if not live_call:
            return {
                "ringing_duration": None,
                "answer_duration": None,
                "total_duration": None
            }
        
        call_end = utc_now()
        ringing_duration = None
        answer_duration = None
        total_duration = None

        def _parse_dt(value):
            if isinstance(value, str):
                return parser.parse(value)
            return value

        call_start = _parse_dt(live_call.get("call_start")) if live_call.get("call_start") else None
        call_answer = _parse_dt(live_call.get("call_answer")) if live_call.get("call_answer") else None
        created = _parse_dt(live_call.get("created_datetime")) if live_call.get("created_datetime") else None

        if call_start and call_answer:
            ringing_duration = elapsed_seconds(call_start, call_answer, created)
        if call_answer:
            answer_duration = elapsed_seconds(call_answer, call_end, created)
        if call_start:
            total_duration = elapsed_seconds(call_start, call_end, created)
        if ringing_duration is None and total_duration is not None and not call_answer:
            ringing_duration = total_duration
        
        return {
            "ringing_duration": ringing_duration,
            "answer_duration": answer_duration,
            "total_duration": total_duration
        }
    
    async def move_call_to_completed(
        self,
        call_sid: str,
        status: str
    ) -> bool:
        durations = await self.calculate_durations(call_sid)

        duration_update = {}
        if durations.get("answer_duration") is not None:
            duration_update["answer_duration"] = durations["answer_duration"]
        if durations.get("ringing_duration") is not None:
            duration_update["ringing_duration"] = durations["ringing_duration"]
        if duration_update:
            await self.call_repository.update_live_call(call_sid, **duration_update)
        
        call_end = utc_now()
        return await self.call_repository.move_to_call_details(
            call_sid,
            call_end,
            durations.get("total_duration")
        )
    
    async def update_status_for_ringing(self, call_sid: str) -> bool:
        return await self.update_call_status(
            call_sid,
            status="ringing",
            call_start=utc_now()
        )
    
    async def update_status_for_answered(self, call_sid: str) -> bool:
        live_call = await self.call_repository.get_live_call(call_sid)
        if not live_call:
            return False
        
        call_answer = utc_now()
        ringing_duration = None
        
        if live_call.get("call_start"):
            call_start = live_call["call_start"]
            if isinstance(call_start, str):
                call_start = parser.parse(call_start)
            ringing_duration = int((call_answer - call_start).total_seconds())
        
        return await self.update_call_status(
            call_sid,
            status="answered",
            call_answer=call_answer,
            ringing_duration=ringing_duration
        )
    
    async def update_status_for_completed(
        self,
        call_sid: str,
        hangup_cause: Optional[str] = None,
        preserve_ringing_duration: bool = True
    ) -> bool:
        update_data = {"call_status": "completed"}
        
        if hangup_cause:
            update_data["hangup_cause"] = hangup_cause
        
        if preserve_ringing_duration:
            live_call = await self.call_repository.get_live_call(call_sid)
            if live_call and live_call.get("ringing_duration") is not None:
                update_data["ringing_duration"] = live_call.get("ringing_duration")
        
        return await self.call_repository.update_live_call(call_sid, **update_data)
