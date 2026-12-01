"""
Response Models
Pydantic models for API responses
"""

from typing import Optional, List
from pydantic import BaseModel
from api.models.request_models import CustomField


class CallInfo(BaseModel):
    """Call information model"""
    Sid: str
    DateCreated: str
    DateUpdated: str
    AccountSid: str
    To: str
    From: str
    Status: str
    StartTime: str
    EndTime: Optional[str] = None
    Duration: Optional[int] = None
    Direction: str
    Uri: str
    RecordingUrl: Optional[str] = None
    custom_field: Optional[CustomField] = None


class CallConnectResponse(BaseModel):
    """Response model for single call connection"""
    status_code: str
    Calls: CallInfo


class BulkCallConnectResponse(BaseModel):
    """Response model for bulk call connection"""
    status_code: str
    Calls: List[CallInfo]


class BulkSingleCallConnectResponse(BaseModel):
    """Client-facing response for POST /Calls/bulk-connect (no reserved_slots)."""
    status_code: str
    status: str
    reason: str
    message: str
    request_id: str
    did: str
    trunk_id: int
    total_channel_capacity: int
    active_calls: int
    available_channels: int
    rate_limit_cps: int
    Calls: CallInfo


class ErrorResponse(BaseModel):
    """Error response model"""
    status_code: str
    ClientId: Optional[str] = None
    From: Optional[str] = None
    To: Optional[str] = None
    StatusCallback: Optional[str] = None
    WebsocketUrl: Optional[str] = None
    custom_field: Optional[dict] = None
    error_message: str
