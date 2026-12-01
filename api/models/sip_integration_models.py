from typing import Any, Dict, Optional

from pydantic import BaseModel, Field


class SipContextPayload(BaseModel):
    contextName: str = "default"
    peerName: str = "AI"
    type: str = "peer"
    username: str = ""
    password: str = ""
    hostIp: str = ""
    hostPort: str = "5060"
    fromUser: str = ""
    fromDomain: str = ""
    authType: str = "userpass"
    transport: str = "udp"
    nat: bool = True
    directMedia: bool = False
    canReinvite: bool = False
    allowTransfer: bool = True
    acceptRefer: bool = True
    referContext: str = ""
    generateInviteOnRefer: bool = False
    handleReferLocally: bool = True
    promiscuousRedirect: bool = False
    allowCodecs: str = "ulaw"
    registrationRequired: bool = False


class SipDialplanPayload(BaseModel):
    inboundDid: str = ""
    inboundDestinationType: str = "SIP"
    inboundDestinationIp: str = ""
    inboundDialOptions: str = "tTo"
    inboundTimeoutSeconds: int = 30
    outboundDialPattern: str = "_X."
    outboundCallerIdNumber: str = ""
    outboundDestinationType: str = "SIP"
    outboundPublicIp: str = ""
    outboundDialOptions: str = "tTo"
    outboundTimeoutSeconds: int = 30


class SipProvisioningMeta(BaseModel):
    customer_name: str = Field(..., min_length=1)
    server_type: Optional[str] = None
    server_ip: Optional[str] = None
    status: str = "active"


class SipContextSaveRequest(SipProvisioningMeta):
    context: SipContextPayload


class SipDialplanSaveRequest(SipProvisioningMeta):
    dialplan: SipDialplanPayload


class SipCustomerUpdateRequest(BaseModel):
    customer_name: Optional[str] = None
    server_type: Optional[str] = None
    server_ip: Optional[str] = None
    status: Optional[str] = None
    context: Optional[SipContextPayload] = None
    dialplan: Optional[SipDialplanPayload] = None


class SipOperationRequest(BaseModel):
    operation: str = Field(..., min_length=1)
    customer_name: Optional[str] = None
    payload: Optional[Dict[str, Any]] = None
