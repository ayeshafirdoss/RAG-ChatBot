"""
Request Models
Pydantic models for API request validation
"""

from typing import Optional, List, Union
from datetime import datetime
from pydantic import BaseModel, Field, ConfigDict, field_validator, model_validator


class CustomField(BaseModel):
    """Custom field model"""
    model_config = ConfigDict(extra='allow')
    
    platform_agent_id: Optional[str] = None
    public_key: Optional[str] = None


class VendorCallConnectRequest(BaseModel):
    """Request model for vendor-based outbound call."""
    vendor_id: int = Field(..., ge=1, description="Vendor ID from vendor configuration")
    From: str = Field(..., min_length=1, description="Caller ID")
    To: str = Field(..., min_length=5, description="Destination phone number")
    StatusCallback: Optional[str] = Field(None, description="Optional webhook URL override")
    Mode: Optional[str] = Field(
        "livekit",
        description="Outbound media path: livekit (default), g711, or webrtc (browser talk)",
    )


class VendorNameCallConnectRequest(BaseModel):
    """Outbound call using vendor name, optional websocket URL, and auto-selected DID."""
    vendor_name: str = Field(..., min_length=1, max_length=255, description="Vendor name")
    websocket_url: Optional[str] = Field(
        None,
        description="WebSocket URL for AI/voicebot; if empty, uses vendor table default",
    )
    customer_number: str = Field(..., min_length=5, description="Customer/destination phone number")
    user_key: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description="Website test-call user key",
    )
    from_number: Optional[str] = Field(
        None,
        description="Optional caller DID; if empty, auto-select from vendor DIDs",
    )
    otp_code: Optional[str] = Field(
        None,
        min_length=4,
        max_length=8,
        description="SMS OTP received on customer_number; required when OTP is enabled",
    )
    StatusCallback: Optional[str] = Field(None, description="Optional webhook URL override")
    Mode: Optional[str] = Field(
        "livekit",
        description="Outbound media path: livekit (default), g711 (phone), or webrtc (browser mic)",
    )


class VendorCallSendOtpRequest(BaseModel):
    """Send SMS OTP or auto-dial / open webrtc talk when number is already OTP-verified."""
    customer_number: str = Field(..., min_length=5, description="Mobile that will receive OTP")
    user_key: str = Field(..., min_length=1, max_length=255, description="Website test-call user key")
    vendor_name: Optional[str] = Field(
        None,
        min_length=1,
        max_length=255,
        description="Required when number is already verified (auto-dial / webrtc path)",
    )
    from_number: Optional[str] = Field(
        None,
        description="Caller DID; required when number is already verified (auto-dial / webrtc path)",
    )
    websocket_url: Optional[str] = Field(
        None,
        description="WebSocket URL for AI/voicebot; used when auto-dialing / webrtc for a verified number",
    )
    StatusCallback: Optional[str] = Field(None, description="Optional webhook URL override")
    Mode: Optional[str] = Field(
        "livekit",
        description=(
            "When number is verified: livekit/g711 place a phone call; "
            "webrtc returns a browser talk session (ws_path) instead of dialing"
        ),
    )


class VendorMandatoryParam(BaseModel):
    key: str = Field(..., min_length=1)
    location: str = Field(
        "query",
        pattern="^(query|header|body)$",
        description="Apply parameter as query string, HTTP header, or start-event body",
    )
    value_type: str = Field(
        "static",
        pattern="^(static|dynamic|auto)$",
        description="Static value, fetch from API, or auto-generate a new id on every call",
    )
    value: Optional[str] = Field(
        None,
        description=(
            "Static value when value_type=static; optional fallback/sample when "
            "value_type=dynamic if the API fails or returns no id. "
            "Supports {{from}}, {{to}}, {{call_sid}}, etc."
        ),
    )
    resolve_api_url: Optional[str] = Field(
        None,
        description="API URL to fetch parameter value when value_type=dynamic",
    )
    resolve_api_method: str = Field("GET", pattern="^(GET|POST)$")
    resolve_value_key: Optional[str] = Field(
        None,
        description="JSON field to read from API response (defaults to param key)",
    )

    @field_validator("value_type", mode="before")
    @classmethod
    def normalize_value_type(cls, value: Optional[str]) -> str:
        normalized = str(value or "static").strip().lower()
        if normalized in {"dynamic", "auto"}:
            return normalized
        return "static"

    @field_validator("resolve_api_method", mode="before")
    @classmethod
    def normalize_resolve_method(cls, value: Optional[str]) -> str:
        normalized = str(value or "GET").strip().upper()
        return normalized if normalized in {"GET", "POST"} else "GET"

    @field_validator("value", "resolve_api_url", "resolve_value_key", mode="before")
    @classmethod
    def strip_optional_strings(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        trimmed = str(value).strip()
        return trimmed or None

    @model_validator(mode="after")
    def validate_value_source(self):
        if self.value_type == "dynamic":
            if not self.resolve_api_url:
                raise ValueError("resolve_api_url is required for dynamic parameters")
            # `value` is optional fallback when API returns no id
        elif self.value_type == "auto":
            # A new id is created when the socket connects. No stored value.
            return self
        elif not self.value:
            raise ValueError("value is required for static parameters")
        return self


class VendorCreateRequest(BaseModel):
    vendor_name: str = Field(..., min_length=1, max_length=255)
    callback_url: Optional[str] = Field(None, description="Status callback URL")
    callback_enabled: bool = Field(
        False,
        description="When true, send call status webhooks to callback_url (incoming + outgoing)",
    )
    call_end_api_enabled: bool = Field(
        False,
        description="When true, invoke call_end_api_url once when the call ends",
    )
    call_end_api_url: Optional[str] = Field(
        None,
        description="HTTP URL for post-call API (supports {{call_sid}}, {{from}}, {{to}}, ...)",
    )
    call_end_api_method: str = Field("POST", pattern="^(GET|POST|PUT)$")
    call_end_api_timeout_ms: int = Field(10000, ge=1000, le=60000)
    call_end_api_params: Optional[List[VendorMandatoryParam]] = Field(
        None,
        description="Query/header/body params for the call-end HTTP request",
    )
    transfer_notify_api_enabled: bool = Field(
        False,
        description="When true, invoke transfer_notify_api_url after a successful transfer",
    )
    transfer_notify_api_url: Optional[str] = Field(
        None,
        description="HTTP URL for transfer notify (supports {{call_sid}}, {{transfer_to}}, {{mode}}, ...)",
    )
    transfer_notify_api_method: str = Field("POST", pattern="^(GET|POST|PUT)$")
    transfer_notify_api_timeout_ms: int = Field(10000, ge=1000, le=60000)
    transfer_notify_api_params: Optional[List[VendorMandatoryParam]] = Field(
        None,
        description="Query/header/body params for the transfer-notify HTTP request",
    )
    ws_failover_enabled: bool = Field(
        False,
        description="When true, transfer to live agent if bot WebSocket fails",
    )
    ws_failover_transfer_to: Optional[str] = Field(
        None,
        description="Live agent DID / queue / SIP URI for WS failover transfer",
    )
    ws_failover_mode: str = Field(
        "cold",
        pattern="^(cold|warm|soft|auto|refer)$",
        description="Transfer mode used for WS failover (default cold SIP REFER)",
    )
    ws_failover_mediantip: Optional[str] = Field(
        None,
        description="Optional Mediant/SIP host for failover transfer",
    )
    ws_failover_on: str = Field(
        "both",
        pattern="^(connect_fail|mid_call_drop|both)$",
        description="When to failover: connect_fail, mid_call_drop, or both",
    )
    status: str = Field("active", pattern="^(active|inactive)$")
    url_type: str = Field("direct", pattern="^(direct|dynamic)$")
    websocket_url: Optional[str] = Field(None, description="Required when url_type=direct")
    resolve_api_url: Optional[str] = Field(None, description="Required when url_type=dynamic")
    resolve_api_method: str = Field("GET", pattern="^(GET|POST)$")
    mandatory_params: Optional[List[VendorMandatoryParam]] = None

    @model_validator(mode="after")
    def _validate_callback(self):
        url = (self.callback_url or "").strip()
        self.callback_url = url
        if self.callback_enabled and not url:
            raise ValueError("callback_url is required when callback_enabled is true")
        end_url = (self.call_end_api_url or "").strip()
        self.call_end_api_url = end_url
        if self.call_end_api_enabled and not end_url:
            raise ValueError("call_end_api_url is required when call_end_api_enabled is true")
        if end_url and not end_url.lower().startswith(("http://", "https://")):
            raise ValueError("call_end_api_url must start with http:// or https://")
        method = str(self.call_end_api_method or "POST").strip().upper()
        self.call_end_api_method = method if method in {"GET", "POST", "PUT"} else "POST"
        notify_url = (self.transfer_notify_api_url or "").strip()
        self.transfer_notify_api_url = notify_url
        if self.transfer_notify_api_enabled and not notify_url:
            raise ValueError(
                "transfer_notify_api_url is required when transfer_notify_api_enabled is true"
            )
        if notify_url and not notify_url.lower().startswith(("http://", "https://")):
            raise ValueError("transfer_notify_api_url must start with http:// or https://")
        notify_method = str(self.transfer_notify_api_method or "POST").strip().upper()
        self.transfer_notify_api_method = (
            notify_method if notify_method in {"GET", "POST", "PUT"} else "POST"
        )
        transfer_to = (self.ws_failover_transfer_to or "").strip()
        self.ws_failover_transfer_to = transfer_to
        if self.ws_failover_enabled and not transfer_to:
            raise ValueError(
                "ws_failover_transfer_to is required when ws_failover_enabled is true"
            )
        mode = str(self.ws_failover_mode or "cold").strip().lower()
        if mode in {"warm", "warm_transfer", "warm-transfer"}:
            self.ws_failover_mode = "warm"
        elif mode in {"soft", "auto", "refer"}:
            self.ws_failover_mode = mode
        else:
            self.ws_failover_mode = "cold"
        on_val = str(self.ws_failover_on or "both").strip().lower()
        self.ws_failover_on = (
            on_val if on_val in {"connect_fail", "mid_call_drop", "both"} else "both"
        )
        self.ws_failover_mediantip = (self.ws_failover_mediantip or "").strip() or None
        return self


class VendorUpdateRequest(BaseModel):
    vendor_name: Optional[str] = Field(None, min_length=1, max_length=255)
    callback_url: Optional[str] = Field(None, description="Status callback URL")
    callback_enabled: Optional[bool] = Field(
        None,
        description="When true, send call status webhooks to callback_url (incoming + outgoing)",
    )
    call_end_api_enabled: Optional[bool] = Field(
        None,
        description="When true, invoke call_end_api_url once when the call ends",
    )
    call_end_api_url: Optional[str] = Field(
        None,
        description="HTTP URL for post-call API (supports {{call_sid}}, {{from}}, {{to}}, ...)",
    )
    call_end_api_method: Optional[str] = Field(None, pattern="^(GET|POST|PUT)$")
    call_end_api_timeout_ms: Optional[int] = Field(None, ge=1000, le=60000)
    call_end_api_params: Optional[List[VendorMandatoryParam]] = Field(
        None,
        description="Query/header/body params for the call-end HTTP request",
    )
    transfer_notify_api_enabled: Optional[bool] = Field(
        None,
        description="When true, invoke transfer_notify_api_url after a successful transfer",
    )
    transfer_notify_api_url: Optional[str] = Field(
        None,
        description="HTTP URL for transfer notify (supports {{call_sid}}, {{transfer_to}}, {{mode}}, ...)",
    )
    transfer_notify_api_method: Optional[str] = Field(None, pattern="^(GET|POST|PUT)$")
    transfer_notify_api_timeout_ms: Optional[int] = Field(None, ge=1000, le=60000)
    transfer_notify_api_params: Optional[List[VendorMandatoryParam]] = Field(
        None,
        description="Query/header/body params for the transfer-notify HTTP request",
    )
    ws_failover_enabled: Optional[bool] = Field(
        None,
        description="When true, transfer to live agent if bot WebSocket fails",
    )
    ws_failover_transfer_to: Optional[str] = Field(
        None,
        description="Live agent DID / queue / SIP URI for WS failover transfer",
    )
    ws_failover_mode: Optional[str] = Field(
        None,
        pattern="^(cold|warm|soft|auto|refer)$",
    )
    ws_failover_mediantip: Optional[str] = Field(
        None,
        description="Optional Mediant/SIP host for failover transfer",
    )
    ws_failover_on: Optional[str] = Field(
        None,
        pattern="^(connect_fail|mid_call_drop|both)$",
    )
    status: Optional[str] = Field(None, pattern="^(active|inactive)$")
    url_type: Optional[str] = Field(None, pattern="^(direct|dynamic)$")
    websocket_url: Optional[str] = None
    resolve_api_url: Optional[str] = None
    resolve_api_method: Optional[str] = Field(None, pattern="^(GET|POST)$")
    mandatory_params: Optional[List[VendorMandatoryParam]] = None

    @model_validator(mode="after")
    def _validate_callback(self):
        if self.callback_url is not None:
            self.callback_url = self.callback_url.strip()
        if self.callback_enabled is True:
            # URL may come from existing row on update; only enforce when provided empty.
            if self.callback_url is not None and not self.callback_url:
                raise ValueError("callback_url cannot be empty when callback_enabled is true")
        if self.call_end_api_url is not None:
            self.call_end_api_url = self.call_end_api_url.strip()
            if self.call_end_api_url and not self.call_end_api_url.lower().startswith(
                ("http://", "https://")
            ):
                raise ValueError("call_end_api_url must start with http:// or https://")
        if self.call_end_api_enabled is True:
            if self.call_end_api_url is not None and not self.call_end_api_url:
                raise ValueError(
                    "call_end_api_url cannot be empty when call_end_api_enabled is true"
                )
        if self.call_end_api_method is not None:
            method = str(self.call_end_api_method or "POST").strip().upper()
            self.call_end_api_method = method if method in {"GET", "POST", "PUT"} else "POST"
        if self.transfer_notify_api_url is not None:
            self.transfer_notify_api_url = self.transfer_notify_api_url.strip()
            if self.transfer_notify_api_url and not self.transfer_notify_api_url.lower().startswith(
                ("http://", "https://")
            ):
                raise ValueError("transfer_notify_api_url must start with http:// or https://")
        if self.transfer_notify_api_enabled is True:
            if self.transfer_notify_api_url is not None and not self.transfer_notify_api_url:
                raise ValueError(
                    "transfer_notify_api_url cannot be empty when transfer_notify_api_enabled is true"
                )
        if self.transfer_notify_api_method is not None:
            method = str(self.transfer_notify_api_method or "POST").strip().upper()
            self.transfer_notify_api_method = (
                method if method in {"GET", "POST", "PUT"} else "POST"
            )
        if self.ws_failover_transfer_to is not None:
            self.ws_failover_transfer_to = self.ws_failover_transfer_to.strip()
        if self.ws_failover_enabled is True:
            if self.ws_failover_transfer_to is not None and not self.ws_failover_transfer_to:
                raise ValueError(
                    "ws_failover_transfer_to cannot be empty when ws_failover_enabled is true"
                )
        if self.ws_failover_mode is not None:
            mode = str(self.ws_failover_mode or "cold").strip().lower()
            if mode in {"warm", "warm_transfer", "warm-transfer"}:
                self.ws_failover_mode = "warm"
            elif mode in {"soft", "auto", "refer"}:
                self.ws_failover_mode = mode
            else:
                self.ws_failover_mode = "cold"
        if self.ws_failover_on is not None:
            on_val = str(self.ws_failover_on or "both").strip().lower()
            self.ws_failover_on = (
                on_val if on_val in {"connect_fail", "mid_call_drop", "both"} else "both"
            )
        if self.ws_failover_mediantip is not None:
            self.ws_failover_mediantip = self.ws_failover_mediantip.strip() or None
        return self


class MallVendorOnboardRequest(BaseModel):
    """Request model for Voicebot Mall vendor onboarding."""
    vendor_name: str = Field(..., min_length=1, max_length=255)
    contact_email: Optional[str] = Field(None, max_length=255)
    contact_phone: Optional[str] = Field(None, max_length=50)
    websocket_url: str = Field(..., min_length=1, description="Voicebot websocket URL")
    callback_url: str = Field(..., min_length=1, description="Status callback URL")
    platform_agent_id: Optional[str] = Field(None, max_length=128)
    bot_name: Optional[str] = Field(None, max_length=255, description="Defaults to vendor_name")
    bot_provider: str = Field("groq", min_length=1, max_length=64)
    system_prompt: Optional[str] = Field(
        "You are a helpful voice assistant.",
        description="Initial bot system prompt",
    )
    bot_models: Optional[dict] = Field(
        None,
        description="Optional bot models config; defaults are applied when omitted",
    )
    did_numbers: Optional[List[str]] = Field(
        None,
        description="Optional DID list (up to max_dids). Remaining DIDs are allocated from mall pool.",
    )
    max_channels: int = Field(20, ge=1, le=500, description="Concurrent outbound channels")
    max_dids: int = Field(5, ge=1, le=20, description="Number of DIDs to assign")
    mediant_server_ip: Optional[str] = Field(None, description="SIP mediant IP for outbound trunk")
    client_id: Optional[str] = Field(None, description="Optional client_id override")


class CallConnectRequest(BaseModel):
    """Request model for single call connection"""
    ClientId: str = Field(..., description="Client identifier")
    From: str = Field(..., description="Caller phone number")
    To: str = Field(..., description="Destination phone number")
    StatusCallback: Optional[str] = Field(None, description="Webhook URL for status updates")
    WebsocketUrl: str = Field(..., description="WebSocket URL for AI service")
    custom_field: Optional[CustomField] = Field(None, description="Custom fields")
    # livekit (default) keeps the existing room + CreateSIPParticipant path.
    # g711 dials Mediant from Incoming/g711_ws_bridge.py (no LiveKit media).
    Mode: Optional[str] = Field(
        "livekit",
        description="Outbound media path: livekit (default) or g711",
    )
    # Optional SIP peer override (e.g. VAD test box). When set for Mode=g711,
    # INVITE goes to this IP instead of the From-DID trunk mediant_server_ip.
    MediantHost: Optional[str] = Field(
        None,
        description="SIP gateway IP/host for Mode=g711 (overrides DID route mediant)",
    )


class BulkCallConnectRequest(BaseModel):
    """Request model for bulk call connection"""
    ClientId: str = Field(..., description="Client identifier")
    From: str = Field(..., description="Caller phone number")
    To: List[str] = Field(..., description="List of destination phone numbers")
    StatusCallback: Optional[str] = Field(None, description="Webhook URL for status updates")
    WebsocketUrl: str = Field(..., description="WebSocket URL for AI service")
    custom_field: Optional[CustomField] = Field(None, description="Custom fields")
    Mode: Optional[str] = Field(
        "livekit",
        description="Outbound media path: livekit (default) or g711",
    )
    MediantHost: Optional[str] = Field(
        None,
        description="SIP gateway IP/host for Mode=g711 (overrides DID route mediant)",
    )


class CampaignCreateRequest(BaseModel):
    """Request model for creating a campaign"""
    campaign_name: str = Field(..., min_length=1, description="Campaign name")
    vendor_id: int = Field(..., ge=1, description="Vendor configuration ID")
    websocket_url: Optional[str] = Field(None, min_length=1, description="WebSocket URL for AI service")
    status_callback_url: Optional[str] = Field(None, description="Webhook URL for status updates")
    from_number: Optional[str] = Field(None, description="Caller phone number")
    channels: int = Field(1, ge=1, description="Concurrent channels")
    custom_fields: Optional[dict] = Field(None, description="Custom fields JSON")
    recording_enabled: bool = Field(
        True,
        description="Enable recording for calls associated with this campaign"
    )
    did_management_enabled: bool = Field(
        False,
        description="Enable sequential DID retry management for this campaign",
    )
    did_retry_interval_minutes: int = Field(
        20,
        ge=1,
        description="Minutes to wait before retrying with the next DID",
    )
    selected_dids: Optional[List[str]] = Field(
        None,
        description="Ordered list of DIDs to use when DID Management is enabled",
    )


class CampaignUpdateRequest(BaseModel):
    """Request model for updating a campaign"""
    campaign_name: Optional[str] = Field(None, min_length=1, description="Campaign name")
    vendor_id: Optional[int] = Field(None, ge=1, description="Vendor configuration ID")
    websocket_url: Optional[str] = Field(None, min_length=1, description="WebSocket URL for AI service")
    status_callback_url: Optional[str] = Field(None, description="Webhook URL for status updates")
    from_number: Optional[str] = Field(None, description="Caller phone number")
    channels: Optional[int] = Field(None, ge=1, description="Concurrent channels")
    custom_fields: Optional[dict] = Field(None, description="Custom fields JSON")
    recording_enabled: Optional[bool] = Field(
        None,
        description="Update recording flag for this campaign"
    )
    did_management_enabled: Optional[bool] = Field(
        None,
        description="Enable or disable DID Management for this campaign",
    )
    did_retry_interval_minutes: Optional[int] = Field(
        None,
        ge=1,
        description="Minutes to wait before retrying with the next DID",
    )
    selected_dids: Optional[List[str]] = Field(
        None,
        description="Replace ordered DID list when DID Management is enabled",
    )


class CRMDetailCreateRequest(BaseModel):
    """Request model for creating CRM detail"""
    crm_name: str = Field(..., min_length=1, description="CRM name")
    campaign_id: Optional[int] = Field(None, description="Campaign ID")
    no_of_fields: int = Field(0, ge=0, description="Number of fields")
    general_json_fields: Optional[dict] = Field(None, description="General fields JSON")
    crm_json_fields: Optional[dict] = Field(None, description="CRM fields JSON")


class CRMDetailUpdateRequest(BaseModel):
    """Request model for updating CRM detail"""
    crm_name: Optional[str] = Field(None, min_length=1, description="CRM name")
    campaign_id: Optional[int] = Field(None, description="Campaign ID")
    no_of_fields: Optional[int] = Field(None, ge=0, description="Number of fields")
    general_json_fields: Optional[dict] = Field(None, description="General fields JSON")
    crm_json_fields: Optional[dict] = Field(None, description="CRM fields JSON")


class LoginRequest(BaseModel):
    """Request model for client login"""
    client_id: Optional[str] = Field(None, min_length=1, description="Client identifier (username)")
    email: Optional[str] = Field(None, min_length=1, description="Client contact email")
    password: str = Field(..., min_length=1, description="Client password")


class ExternalBulkClientCreateRequest(BaseModel):
    """Create / update vendor credentials for POST /api/v1/auth/external/login."""
    username: str = Field(..., min_length=1, max_length=128, description="Basic Auth username")
    password: str = Field(..., min_length=1, max_length=255, description="Basic Auth password")
    tenant_id: str = Field(..., min_length=1, max_length=128, description="Tenant ID for calls/recordings/reports")
    client_id: Optional[str] = Field(
        None,
        min_length=1,
        max_length=128,
        description="Account/client id used in /Calls/bulk-connect path (default: username)",
    )
    client_name: Optional[str] = Field(
        None,
        max_length=255,
        description="Display name (default: client_id)",
    )
    status: Optional[str] = Field("active", description="active | inactive")


class SuperAdminUserCreateRequest(BaseModel):
    """Request model for creating a portal user/client from Super Admin."""
    name: str = Field(..., min_length=1)
    email: Optional[str] = None
    password: str = Field(..., min_length=1)
    role: Optional[str] = "USER"
    status: Optional[str] = "active"
    clientId: Optional[str] = Field(None, min_length=1)
    client_id: Optional[str] = Field(None, min_length=1)
    contact_phone: Optional[str] = None
    tenant_id: Optional[str] = None
    organization_id: Optional[str] = None
    fromDateTime: Optional[datetime] = None
    toDateTime: Optional[datetime] = None
    from_datetime: Optional[datetime] = None
    to_datetime: Optional[datetime] = None
    pageAccess: Optional[dict] = None
    components: Optional[dict] = None
    user_access_settings: Optional[dict] = None

    @field_validator("fromDateTime", "toDateTime", "from_datetime", "to_datetime", mode="before")
    @classmethod
    def _empty_datetime_to_none(cls, value):
        if value == "":
            return None
        return value


class SuperAdminUserUpdateRequest(BaseModel):
    """Request model for updating a portal user/client from Super Admin."""
    name: Optional[str] = Field(None, min_length=1)
    email: Optional[str] = None
    password: Optional[str] = Field(None, min_length=1)
    role: Optional[str] = None
    status: Optional[str] = None
    contact_phone: Optional[str] = None
    tenant_id: Optional[str] = None
    organization_id: Optional[str] = None
    fromDateTime: Optional[datetime] = None
    toDateTime: Optional[datetime] = None
    from_datetime: Optional[datetime] = None
    to_datetime: Optional[datetime] = None
    pageAccess: Optional[dict] = None
    components: Optional[dict] = None
    user_access_settings: Optional[dict] = None

    @field_validator("fromDateTime", "toDateTime", "from_datetime", "to_datetime", mode="before")
    @classmethod
    def _empty_datetime_to_none(cls, value):
        if value == "":
            return None
        return value


class BotCredits(BaseModel):
    """Per-provider credit limits/usage for a bot."""
    llm_credit_limit: Optional[float] = Field(0, ge=0)
    llm_credit_used: Optional[float] = Field(0, ge=0)
    stt_credit_limit: Optional[float] = Field(0, ge=0)
    stt_credit_used: Optional[float] = Field(0, ge=0)
    tts_credit_limit: Optional[float] = Field(0, ge=0)
    tts_credit_used: Optional[float] = Field(0, ge=0)


class BotCreateRequest(BaseModel):
    bot_name: str = Field(..., min_length=1)
    campaign_id: Optional[Union[str, int]] = None
    provider: str = Field(..., min_length=1)
    models: dict = Field(default_factory=dict)
    voice_settings: Optional[dict] = None
    system_prompt: Optional[str] = None
    runtime_prompt: Optional[str] = None
    strict_policy: Optional[str] = None
    prompt_variables: Optional[dict] = None
    dynamic_variables: Optional[List[dict]] = None
    tools: List[dict] = Field(default_factory=list)
    validations: List[dict] = Field(default_factory=list)
    rag_documents: List[str] = Field(default_factory=list)
    temperature: float = Field(0.7)
    max_tokens: int = Field(1000, ge=0)
    status: str = Field("draft")
    credits: BotCredits = Field(default_factory=BotCredits)


class BotUpdateRequest(BaseModel):
    bot_name: Optional[str] = None
    campaign_id: Optional[Union[str, int]] = None
    provider: Optional[str] = None
    models: Optional[dict] = None
    voice_settings: Optional[dict] = None
    system_prompt: Optional[str] = None
    runtime_prompt: Optional[str] = None
    strict_policy: Optional[str] = None
    prompt_variables: Optional[dict] = None
    dynamic_variables: Optional[List[dict]] = None
    tools: Optional[List[dict]] = None
    validations: Optional[List[dict]] = None
    rag_documents: Optional[List[str]] = None
    temperature: Optional[float] = None
    max_tokens: Optional[int] = Field(None, ge=0)
    status: Optional[str] = None
    credits: Optional[BotCredits] = None


class BotTestRequest(BaseModel):
    message: str = Field(..., min_length=1, description="Message sent by admin for test")
    session_id: Optional[str] = Field(None, description="Optional test session id")


class ChatbotMessageRequest(BaseModel):
    message: str = Field(..., min_length=1, description="User text message")
    session_id: Optional[str] = Field(None, description="Optional chat session id")
    include_audio: bool = Field(True, description="Include TTS audio in response")


class BotDocumentsRemoveRequest(BaseModel):
    documents: List[str] = Field(default_factory=list)


class BotWebsiteCreateRequest(BaseModel):
    url: str = Field(..., min_length=1)
    refresh_hours: int = Field(24, ge=1, le=168)


class BotWebsiteUpdateRequest(BaseModel):
    refresh_hours: Optional[int] = Field(None, ge=1, le=168)
    enabled: Optional[bool] = None


class TtsVoiceCreateRequest(BaseModel):
    voice_id: str = Field(..., min_length=1, max_length=64, description="Stable voice id stored on bots")
    provider_name: str = Field(..., min_length=1, max_length=64, description="TTS provider: sarvam, azure, etc.")
    voice_name: str = Field(..., min_length=1, max_length=128, description="Provider voice identifier")
    renamed_voice: str = Field(..., min_length=1, max_length=128, description="Display name in UI")
    language: Optional[str] = Field("en-IN", max_length=16)
    tts_model: Optional[str] = Field(None, max_length=64)
    description: Optional[str] = None
    status: Optional[str] = Field("active", pattern="^(active|disabled)$")
    sort_order: Optional[int] = 0


class TtsVoiceUpdateRequest(BaseModel):
    provider_name: Optional[str] = Field(None, max_length=64)
    voice_name: Optional[str] = Field(None, max_length=128)
    renamed_voice: Optional[str] = Field(None, max_length=128)
    language: Optional[str] = Field(None, max_length=16)
    tts_model: Optional[str] = Field(None, max_length=64)
    description: Optional[str] = None
    status: Optional[str] = Field(None, pattern="^(active|disabled)$")
    sort_order: Optional[int] = None


class TenantProviderSecretsRequest(BaseModel):
    """Provider secrets submitted from admin UI. Omit or send masked values to keep existing."""
    groq: Optional[dict] = None
    sarvam: Optional[dict] = None
    azure: Optional[dict] = None
    deepgram: Optional[dict] = None
    elevenlabs: Optional[dict] = None


class TenantProviderConfigRequest(BaseModel):
    client_id: Optional[str] = None
    calling_feature: Optional[str] = None
    stt_provider: Optional[str] = Field(None, description="sarvam | azure | deepgram | groq")
    tts_provider: Optional[str] = Field(None, description="sarvam | azure | elevenlabs")
    llm_provider: Optional[str] = Field(None, description="groq | openai | azure")
    stt_language: Optional[str] = Field("en-IN", max_length=16)
    stt_model: Optional[str] = Field(None, max_length=64)
    llm_model_default: Optional[str] = Field(None, max_length=64)
    status: Optional[str] = Field("active", pattern="^(active|inactive)$")
    enabled_voice_ids: Optional[List[str]] = None
    secrets: Optional[TenantProviderSecretsRequest] = None
