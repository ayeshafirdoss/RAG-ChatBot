
import logging
import json
from typing import Optional, Dict, Any
from datetime import datetime
from pathlib import Path
from utils.config import get_sip_logs_dir

logger = logging.getLogger(__name__)

SIP_LOGS_DIR = Path(get_sip_logs_dir())


class SipLoggingService:
    
    def __init__(self, logs_dir: Optional[Path] = None):
        self.logs_dir = logs_dir or SIP_LOGS_DIR
        self.logs_dir.mkdir(parents=True, exist_ok=True)
    
    def map_sip_response_to_hangup_disposition(
        self,
        sip_response_code: Optional[str],
        sip_response_message: Optional[str] = None
    ) -> Dict[str, Any]:
        if not sip_response_code:
            return {}
        
        code = str(sip_response_code)
        message = sip_response_message or ""
        
        mapping = {
            "200": ("16", "Normal clearing", "NORMAL_CLEARING", "Normal call termination"),
            "400": ("95", "Invalid message, unspecified", "INVALID_REQUEST", "SIP request malformed"),
            "401": ("21", "Call rejected", "AUTHENTICATION_FAILED", "Authentication required or failed"),
            "403": ("21", "Call rejected", "CALL_REJECTED", "Call forbidden by SIP server"),
            "404": ("1", "Unallocated (unassigned) number", "NUMBER_NOT_FOUND", "Destination number does not exist"),
            "408": ("18", "No user responding", "NO_USER_RESPONSE", "No answer from user (timeout)"),
            "486": ("17", "User busy", "USER_BUSY", "User is busy"),
            "487": ("21", "Call rejected", "CALL_REJECTED", "Request was terminated"),
            "500": ("41", "Temporary failure", "SERVER_ERROR", "SIP server internal error"),
            "503": ("42", "Switching equipment congestion", "SERVICE_UNAVAILABLE", "SIP service unavailable"),
            "600": ("17", "User busy", "USER_BUSY", "User busy everywhere"),
            "603": ("21", "Call rejected", "CALL_REJECTED", "Call declined by user"),
            "604": ("1", "Unallocated (unassigned) number", "NUMBER_NOT_FOUND", "Number does not exist anywhere"),
        }
        
        if code in mapping:
            q850_code, q850_desc, hangup_cause, hangup_reason = mapping[code]
            return {
                "sip_response_code": code,
                "sip_response_message": message or (code + " " + ("OK" if code == "200" else "Error")),
                "q850_cause_code": q850_code,
                "q850_description": q850_desc,
                "hangup_cause": hangup_cause,
                "hangup_reason": hangup_reason
            }
        
        if code.startswith("1"):
            return {
                "sip_response_code": code,
                "sip_response_message": message or "Provisional",
                "q850_cause_code": None,
                "q850_description": None,
                "hangup_cause": None,
                "hangup_reason": None
            }
        elif code.startswith("2"):
            return {
                "sip_response_code": code,
                "sip_response_message": message or "Success",
                "q850_cause_code": "16",
                "q850_description": "Normal clearing",
                "hangup_cause": "NORMAL_CLEARING",
                "hangup_reason": "Normal call termination"
            }
        elif code.startswith("4"):
            return {
                "sip_response_code": code,
                "sip_response_message": message or "Client Error",
                "q850_cause_code": "21",
                "q850_description": "Call rejected",
                "hangup_cause": "CALL_REJECTED",
                "hangup_reason": "Client error"
            }
        elif code.startswith("5"):
            return {
                "sip_response_code": code,
                "sip_response_message": message or "Server Error",
                "q850_cause_code": "41",
                "q850_description": "Temporary failure",
                "hangup_cause": "SERVER_ERROR",
                "hangup_reason": "Server error"
            }
        elif code.startswith("6"):
            return {
                "sip_response_code": code,
                "sip_response_message": message or "Global Failure",
                "q850_cause_code": "21",
                "q850_description": "Call rejected",
                "hangup_cause": "CALL_REJECTED",
                "hangup_reason": "Global failure"
            }
        
        return {
            "sip_response_code": code,
            "sip_response_message": message or "Unknown",
            "q850_cause_code": None,
            "q850_description": None,
            "hangup_cause": None,
            "hangup_reason": None
        }
    
    def log_sip_interaction(
        self,
        call_sid: str,
        event_type: str,
        direction: str,
        sip_method: Optional[str] = None,
        sip_response_code: Optional[str] = None,
        sip_response_message: Optional[str] = None,
        sip_status: Optional[str] = None,
        previous_status: Optional[str] = None,
        participant_identity: Optional[str] = None,
        sip_call_id: Optional[str] = None,
        room_name: Optional[str] = None,
        request_details: Optional[Dict[str, Any]] = None,
        livekit_api_request: Optional[Dict[str, Any]] = None,
        livekit_response: Optional[Dict[str, Any]] = None,
        all_sip_attributes: Optional[Dict[str, Any]] = None,
        all_participant_attributes: Optional[Dict[str, Any]] = None,
        hangup_disposition: Optional[Dict[str, Any]] = None,
        call_duration: Optional[int] = None,
        error_type: Optional[str] = None,
        error_message: Optional[str] = None,
        error_details: Optional[Dict[str, Any]] = None,
        reason: Optional[str] = None,
        hangup_initiated_by: Optional[str] = None
    ):
        try:
            date_str = datetime.now().strftime("%Y-%m-%d")
            date_dir = self.logs_dir / date_str
            date_dir.mkdir(parents=True, exist_ok=True)
            log_file = date_dir / f"{call_sid}.json"
            
            log_entry = {
                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "event_type": event_type,
                "direction": direction,
            }
            
            if sip_method:
                log_entry["sip_method"] = sip_method
            if sip_response_code:
                log_entry["sip_response_code"] = sip_response_code
            if sip_response_message:
                log_entry["sip_response_message"] = sip_response_message
            
            if call_sid:
                log_entry["call_sid"] = call_sid
            if sip_call_id:
                log_entry["sip_call_id"] = sip_call_id
            if room_name:
                log_entry["room_name"] = room_name
            if participant_identity:
                log_entry["participant_identity"] = participant_identity
            
            if sip_status:
                log_entry["sip_status"] = sip_status
            if previous_status:
                log_entry["previous_status"] = previous_status
            
            if request_details:
                log_entry["request_details"] = request_details
            if livekit_api_request:
                log_entry["livekit_api_request"] = livekit_api_request
            if livekit_response:
                log_entry["livekit_response"] = livekit_response
            
            if all_sip_attributes or all_participant_attributes:
                attrs = {}
                if all_sip_attributes:
                    attrs["all_sip_attributes"] = all_sip_attributes
                if all_participant_attributes:
                    attrs["all_participant_attributes"] = all_participant_attributes
                log_entry.update(attrs)
            
            if hangup_disposition:
                log_entry["hangup_disposition"] = hangup_disposition
            elif sip_response_code and event_type in ["sip_response_received", "sip_status_changed"]:
                log_entry["hangup_disposition"] = self.map_sip_response_to_hangup_disposition(
                    sip_response_code, sip_response_message
                )
            
            if call_duration is not None:
                log_entry["call_duration"] = call_duration
            
            if error_type:
                log_entry["error_type"] = error_type
            if error_message:
                log_entry["error_message"] = error_message
            if error_details:
                log_entry["error_details"] = error_details
            
            if reason:
                log_entry["reason"] = reason
            if hangup_initiated_by:
                log_entry["hangup_initiated_by"] = hangup_initiated_by
            
            with open(log_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(log_entry, ensure_ascii=False) + "\n")
        
        except Exception as e:
            logger.error(f"Error logging SIP interaction: {e}", exc_info=True)
