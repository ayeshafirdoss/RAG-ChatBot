from dataclasses import dataclass
from typing import Optional


@dataclass
class UserContext:
    """Identity resolved from ConVox token-status-org response."""

    user_id: str
    module_id: str
    tenant_id: Optional[str] = None
    client_id: Optional[str] = None
    calling_feature: Optional[str] = None
    user_email: Optional[str] = None
    active: Optional[bool] = None
    access_token: Optional[str] = None
