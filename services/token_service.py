import logging
from typing import Optional, Tuple

import httpx

from repositories.token_repository import TokenRepository
from utils.config import get_env_data_value

logger = logging.getLogger(__name__)

_DEFAULT_AUTH_API_BASE = "https://cpass.deepijatel.in/api/v2"


def _auth_api_base() -> str:
    base = (
        get_env_data_value("AUTH_API_BASE_URL")
        or get_env_data_value("VITE_AUTH_API_BASE_URL")
        or _DEFAULT_AUTH_API_BASE
    )
    return str(base).rstrip("/")


def _auth_url(path: str) -> str:
    """Join AUTH_API_BASE_URL with a relative API path."""
    base = _auth_api_base()
    if not path.startswith("/"):
        path = f"/{path}"
    return f"{base}{path}"


TOKEN_STATUS_URL = get_env_data_value(
    "AUTH_TOKEN_STATUS_URL",
    _auth_url("/user_mgmt/token/token-status-org"),
)
REFRESH_URL = get_env_data_value(
    "AUTH_REFRESH_URL",
    _auth_url("/user_mgmt/organizations/refresh-token"),
)
ORG_LOGIN_URL = get_env_data_value(
    "AUTH_ORG_LOGIN_URL",
    _auth_url("/user_mgmt/organizations/org-login"),
)


def _extract_access_token(payload: dict) -> Optional[str]:
    if not payload:
        return None
    return payload.get("access_token") or payload.get("data", {}).get("access_token")


def _extract_identity(payload: dict) -> dict:
    if not payload:
        return {}
    user_details = payload.get("user_details") or {}
    return {
        "tenant_id": payload.get("tenant_id") or user_details.get("tenant_id"),
        "user_id": user_details.get("user_id"),
        "user_email": payload.get("user_email") or user_details.get("user_email"),
        "active": payload.get("active"),
    }


class TokenService:
    def __init__(self) -> None:
        self.repo = TokenRepository()

    async def org_login(self, org_email: str, password: str) -> Optional[dict]:
        """
        Authenticate against CPASS org-login (same email/password as UI).

        Returns dict with access_token, refresh_token (optional), tenant_id,
        user_id, user_email — or None on failure.
        """
        email = (org_email or "").strip()
        if not email or password is None:
            return None
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    ORG_LOGIN_URL,
                    json={"org_email": email, "password": password},
                    headers={"Content-Type": "application/json"},
                )
            if resp.status_code != 200:
                logger.warning(
                    "CPASS org-login failed: %s %s -> %s",
                    ORG_LOGIN_URL,
                    resp.status_code,
                    (resp.text or "")[:200],
                )
                return None
            data = resp.json() if resp.content else {}
            if not isinstance(data, dict):
                return None
            nested = data.get("data") if isinstance(data.get("data"), dict) else {}
            access_token = (
                data.get("access_token")
                or nested.get("access_token")
                or data.get("token")
                or nested.get("token")
            )
            if not access_token:
                logger.warning("CPASS org-login response missing access_token")
                return None
            refresh_token = data.get("refresh_token") or nested.get("refresh_token")
            identity = _extract_identity(data) or _extract_identity(nested)
            # Some payloads nest identity only under user_details
            if not identity.get("tenant_id"):
                try:
                    import jwt as _jwt

                    decoded = _jwt.decode(access_token, options={"verify_signature": False})
                    identity["tenant_id"] = identity.get("tenant_id") or decoded.get("tenant_id")
                    identity["user_email"] = (
                        identity.get("user_email")
                        or decoded.get("user_email")
                        or decoded.get("email")
                        or email
                    )
                    identity["user_id"] = identity.get("user_id") or decoded.get("user_id") or decoded.get("sub")
                except Exception:
                    identity["user_email"] = identity.get("user_email") or email
            if not identity.get("user_email"):
                identity["user_email"] = email
            if not identity.get("tenant_id"):
                logger.warning("CPASS org-login succeeded but tenant_id missing for %s", email)
                return None
            return {
                "access_token": access_token,
                "refresh_token": refresh_token,
                **identity,
            }
        except Exception as e:
            logger.error("CPASS org-login error: %s", e, exc_info=True)
            return None

    async def validate_access_token(self, access_token: str, module_id: str) -> Tuple[bool, dict]:
        if not access_token:
            return False, {}
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    TOKEN_STATUS_URL,
                    headers={"Authorization": f"Bearer {access_token}"},
                    json={"module_id": str(module_id or "")},
                )
            if resp.status_code == 200:
                data = resp.json()
                return True, data
            logger.warning(
                "Token status check failed: %s %s -> %s",
                TOKEN_STATUS_URL,
                resp.status_code,
                resp.text[:200],
            )
            return False, {}
        except Exception as e:
            logger.error("Token status check failed: %s", e, exc_info=True)
            return False, {}

    async def refresh_access_token(self, refresh_token: str) -> Optional[str]:
        if not refresh_token:
            return None
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    REFRESH_URL,
                    headers={"Authorization": f"Bearer {refresh_token}"},
                )
            if resp.status_code != 200:
                logger.warning(
                    "Refresh token failed: %s %s -> %s",
                    REFRESH_URL,
                    resp.status_code,
                    resp.text[:200],
                )
                return None
            data = resp.json()
            return _extract_access_token(data)
        except Exception as e:
            logger.error("Refresh token failed: %s", e, exc_info=True)
            return None

    async def validate_and_store(self, module_id: str, access_token: str, refresh_token: Optional[str]) -> dict:
        module_id = str(module_id or "1")
        is_valid, payload = await self.validate_access_token(access_token, module_id)
        if not is_valid:
            new_token = await self.refresh_access_token(refresh_token or "")
            if not new_token:
                self.repo.upsert_tokens(module_id, access_token, refresh_token, status="invalid")
                return {"valid": False}
            access_token = new_token
            is_valid, payload = await self.validate_access_token(access_token, module_id)
            if not is_valid:
                self.repo.upsert_tokens(module_id, access_token, refresh_token, status="invalid")
                return {"valid": False}

        identity = _extract_identity(payload)
        user_details = payload.get("user_details")
        self.repo.upsert_tokens(
            module_id,
            access_token,
            refresh_token,
            status="valid",
            tenant_id=identity.get("tenant_id"),
            user_id=identity.get("user_id"),
            user_email=identity.get("user_email"),
            active=identity.get("active"),
            user_details_json=user_details,
        )
        return {"valid": True, "access_token": access_token, **identity}

    def delete_tokens(self, module_id: str) -> None:
        module_id = str(module_id or "")
        if not module_id:
            return
        self.repo.delete_by_module_id(module_id)

    async def validate_or_refresh(
        self,
        module_id: str,
        access_token: str,
        refresh_token: Optional[str],
    ) -> Tuple[bool, Optional[str]]:
        module_id = str(module_id or "1")
        is_valid, payload = await self.validate_access_token(access_token, module_id)
        if is_valid:
            identity = _extract_identity(payload)
            user_details = payload.get("user_details")
            self.repo.upsert_tokens(
                module_id,
                access_token,
                refresh_token,
                status="valid",
                tenant_id=identity.get("tenant_id"),
                user_id=identity.get("user_id"),
                user_email=identity.get("user_email"),
                active=identity.get("active"),
                user_details_json=user_details,
            )
            return True, None

        new_token = await self.refresh_access_token(refresh_token or "")
        if new_token:
            self.repo.upsert_tokens(module_id, new_token, refresh_token, status="refreshed")
            return True, new_token

        self.repo.upsert_tokens(module_id, access_token, refresh_token, status="invalid")
        return False, None
