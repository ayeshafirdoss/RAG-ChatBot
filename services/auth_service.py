"""
Authentication Service
Static API key authentication using client_details table
+ external vendor Basic Auth login for /Calls/bulk-connect
"""

import base64
import hmac
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Dict, Any, Tuple

import jwt
from sqlalchemy import text

from repositories.query_builder import get_query_builder, get_sqlalchemy_engine
from services.redis_service import get_redis_service

logger = logging.getLogger(__name__)

# Default 7 days so external API clients are not forced through CPaaS refresh.
ACCESS_TOKEN_TTL_SECONDS = int(os.getenv("ACCESS_TOKEN_TTL", str(7 * 24 * 3600)))
# Vendor external login token TTL (24h by default).
try:
    from utils.config import get_env_data_value as _get_env_data_value
except Exception:  # pragma: no cover
    def _get_env_data_value(key, default=None):
        return os.environ.get(key, default)

EXTERNAL_TOKEN_TTL_SECONDS = int(
    _get_env_data_value("BULK_EXTERNAL_TOKEN_TTL_SEC", str(24 * 3600)) or str(24 * 3600)
)
EXTERNAL_TOKEN_TYPE = "bulk_external"
_BULK_API_CLIENTS_TABLE = "convoxccs_bulk_api_clients"

JWT_ISSUE_ALGORITHM = os.getenv("JWT_ISSUE_ALGORITHM", "HS256").strip() or "HS256"
JWT_ALLOWED_ALGORITHMS = [
    alg.strip()
    for alg in os.getenv("JWT_ALLOWED_ALGORITHMS", JWT_ISSUE_ALGORITHM).split(",")
    if alg.strip()
]
_jwt_secret: Optional[str] = None
_jwt_public_key: Optional[str] = None
_ROOT_DIR = Path(__file__).resolve().parent.parent
_SECRET_FILE = _ROOT_DIR / "secret.key"
_PUBLIC_KEY_FILE = _ROOT_DIR / "public.key"
_bulk_api_schema_ensured = False


def parse_basic_auth(authorization: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """Parse Authorization: Basic base64(username:password)."""
    if not authorization:
        return None, None
    parts = authorization.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "basic":
        return None, None
    try:
        decoded = base64.b64decode(parts[1].strip()).decode("utf-8")
    except Exception:
        return None, None
    if ":" not in decoded:
        return None, None
    username, password = decoded.split(":", 1)
    return username.strip() or None, password


def ensure_bulk_api_clients_schema() -> None:
    """Create convoxccs_bulk_api_clients if missing (idempotent)."""
    global _bulk_api_schema_ensured
    if _bulk_api_schema_ensured:
        return
    sql = f"""
    CREATE TABLE IF NOT EXISTS {_BULK_API_CLIENTS_TABLE} (
        id INT AUTO_INCREMENT PRIMARY KEY,
        username VARCHAR(128) NOT NULL,
        password VARCHAR(255) NOT NULL,
        client_id VARCHAR(128) NOT NULL,
        client_name VARCHAR(255) NULL,
        tenant_id VARCHAR(128) NULL,
        status VARCHAR(32) NOT NULL DEFAULT 'active',
        created_datetime DATETIME NULL DEFAULT CURRENT_TIMESTAMP,
        modified_datetime DATETIME NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
        UNIQUE KEY uq_bulk_api_username (username),
        KEY idx_bulk_api_client_id (client_id),
        KEY idx_bulk_api_status (status)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """
    try:
        with get_sqlalchemy_engine().begin() as conn:
            conn.execute(text(sql))
        _bulk_api_schema_ensured = True
    except Exception as exc:
        if "already exists" in str(exc).lower():
            _bulk_api_schema_ensured = True
            return
        logger.warning("ensure_bulk_api_clients_schema failed: %s", exc)


class LocalAccessTokenExpired(Exception):
    """Raised when a locally issued JWT is validly signed but past exp."""


class AuthService:
    """Authentication service for API key-based authentication"""

    def _get_jwt_secret(self) -> str:
        global _jwt_secret
        if _jwt_secret:
            return _jwt_secret

        secret = os.getenv("JWT_SECRET")
        if secret:
            secret = secret.strip()

        if not secret:
            try:
                from utils.config import get_env_data_value

                secret = (get_env_data_value("JWT_SECRET") or "").strip() or None
            except Exception:
                secret = None

        if not secret and _SECRET_FILE.exists():
            secret = _SECRET_FILE.read_text(encoding="utf-8").strip()

        if not secret:
            # Auto-provision a local signing secret so /auth/login and
            # /auth/external/login can issue tokens without manual setup.
            import secrets as _secrets

            secret = _secrets.token_urlsafe(48)
            try:
                _SECRET_FILE.write_text(secret + "\n", encoding="utf-8")
                try:
                    _SECRET_FILE.chmod(0o600)
                except Exception:
                    pass
                logger.warning(
                    "JWT_SECRET was not configured; generated and saved to %s",
                    _SECRET_FILE,
                )
            except Exception as exc:
                logger.error("Unable to persist generated JWT secret: %s", exc)
                raise RuntimeError(
                    "JWT secret is not configured. Provide JWT_SECRET or secret.key."
                ) from exc

        _jwt_secret = secret
        return _jwt_secret

    def _get_jwt_public_key(self) -> Optional[str]:
        global _jwt_public_key
        if _jwt_public_key:
            return _jwt_public_key

        public_key = os.getenv("JWT_PUBLIC_KEY")
        if public_key:
            public_key = public_key.strip()

        if not public_key and _PUBLIC_KEY_FILE.exists():
            public_key = _PUBLIC_KEY_FILE.read_text(encoding="utf-8").strip()

        _jwt_public_key = public_key or None
        return _jwt_public_key

    def _get_access_token_key(self, token: str) -> str:
        return f"auth:token:{token}"

    def _get_client_by_id(self, client_id: str) -> Optional[Dict[str, Any]]:
        try:
            qb = get_query_builder()
            results = qb.execute_query(
                'select',
                'convoxccs_client_details',
                columns=[
                    'client_id',
                    'client_name',
                    'api_key',
                    'calling_feature',
                    'status',
                    'rate_limit_per_second',
                    'contact_email',
                    'contact_phone',
                    'tenant_id',
                ],
                where={
                    'client_id': client_id,
                    'status': 'active'
                },
                limit=1
            )
            if not results:
                return None
            client = results[0]
            return {
                "client_id": client['client_id'],
                "client_name": client['client_name'],
                "api_key": client['api_key'],
                "calling_feature": client.get('calling_feature'),
                "status": client.get('status'),
                "rate_limit_per_second": client.get('rate_limit_per_second') or 4,
                "contact_email": client.get('contact_email'),
                "contact_phone": client.get('contact_phone'),
                "tenant_id": client.get('tenant_id'),
            }
        except Exception as e:
            logger.error(f"Error loading client by id '{client_id}': {e}", exc_info=True)
            return None

    def verify_access_token(self, access_token: str) -> Optional[Dict[str, Any]]:
        """
        Verify a JWT issued by POST /api/v1/auth/login.

        Returns the client record if this is our token. Returns None if the
        token is not ours (e.g. CPaaS JWT) so the caller can fall back.
        module_id is not required for this path.
        """
        try:
            header = jwt.get_unverified_header(access_token)
        except Exception:
            return None

        token_alg = header.get("alg") if isinstance(header, dict) else None
        token_alg = token_alg or JWT_ISSUE_ALGORITHM
        if token_alg not in JWT_ALLOWED_ALGORITHMS:
            return None

        try:
            if token_alg.startswith("HS"):
                key = self._get_jwt_secret()
            else:
                key = self._get_jwt_public_key()
                if not key:
                    return None
            payload = jwt.decode(access_token, key, algorithms=[token_alg])
        except jwt.ExpiredSignatureError:
            logger.warning("Local access token expired")
            raise LocalAccessTokenExpired() from None
        except jwt.InvalidTokenError:
            return None
        except Exception as exc:
            logger.error("Unexpected error validating local access token: %s", exc, exc_info=True)
            return None

        client_id = payload.get("sub")
        if not client_id:
            return None

        client = self._get_client_by_id(client_id)
        if not client:
            logger.warning("Client %s not found while validating access token", client_id)
            return None

        exp_ts = payload.get("exp")
        client["token_expires_at"] = (
            datetime.utcfromtimestamp(exp_ts).isoformat() + "Z" if exp_ts else None
        )
        return client

    def _create_access_token(self, client_id: str, client_name: str) -> tuple[str, str]:
        # Use time.time() — datetime.utcnow().timestamp() is treated as local time (IST)
        # and made JWT exp ~5.5 hours too early, so tokens looked expired immediately.
        now_ts = int(time.time())
        exp_ts = now_ts + ACCESS_TOKEN_TTL_SECONDS
        payload = {
            "sub": client_id,
            "client_name": client_name,
            "iat": now_ts,
            "exp": exp_ts,
        }
        token = jwt.encode(payload, self._get_jwt_secret(), algorithm=JWT_ISSUE_ALGORITHM)
        if isinstance(token, bytes):
            token = token.decode("utf-8")
        expires_at = datetime.fromtimestamp(exp_ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return token, expires_at

    def _store_access_token(self, token: str, client_id: str, client_name: str) -> None:
        redis_service = get_redis_service()
        payload = {"client_id": client_id, "client_name": client_name}
        redis_key = self._get_access_token_key(token)
        try:
            redis_service.set_access_token(token, payload, ACCESS_TOKEN_TTL_SECONDS)
        except Exception as e:
            logger.error("Failed to persist access token in Redis: %s", e, exc_info=True)
            raise

    def _revoke_access_token(self, token: str) -> None:
        redis_service = get_redis_service()
        redis_service.delete_access_token(token)

    def revoke_access_token(self, token: str) -> None:
        """Public helper to remove a stored access token"""
        self._revoke_access_token(token)
    
    def verify_api_key(self, api_key: str) -> Optional[Dict[str, Any]]:
        """
        Verify API key exists and is active in database
        
        Args:
            api_key: API key from client
            
        Returns:
            Dict with client_id and client_name if valid, None if invalid
        """
        try:
            qb = get_query_builder()
            
            # Note: Only api_key is used for authentication, api_secret is not used
            results = qb.execute_query(
                'select',
                'convoxccs_client_details',
                columns=['client_id', 'client_name', 'api_key', 'status'],
                where={
                    'api_key': api_key,
                    'status': 'active'
                },
                limit=1
            )
            
            if not results:
                logger.warning(f"Invalid or inactive API key: {api_key[:10]}...")
                return None
            
            client = results[0]
            return {
                "client_id": client['client_id'],
                "client_name": client['client_name'],
                "api_key": client['api_key']
            }
            
        except Exception as e:
            logger.error(f"Error verifying API key: {e}", exc_info=True)
            return None
    
    def get_client_info(self, api_key: str) -> Optional[Dict[str, Any]]:
        """
        Get client information by API key
        
        Args:
            api_key: API key
            
        Returns:
            Dict with client details if valid
        """
        return self.get_client_by_api_key(api_key)

    def get_client_by_api_key(self, api_key: str) -> Optional[Dict[str, Any]]:
        """Load active client details for an API key."""
        try:
            if not api_key:
                return None

            columns = [
                "client_id",
                "client_name",
                "api_key",
                "status",
                "rate_limit_per_second",
                "contact_email",
                "contact_phone",
            ]
            try:
                from repositories.tenant_scope import table_has_column

                if table_has_column("convoxccs_client_details", "calling_feature"):
                    columns.append("calling_feature")
                if table_has_column("convoxccs_client_details", "tenant_id"):
                    columns.append("tenant_id")
            except Exception:
                pass

            qb = get_query_builder()
            results = qb.execute_query(
                "select",
                "convoxccs_client_details",
                columns=columns,
                where={
                    "api_key": api_key,
                    "status": "active",
                },
                limit=1,
            )
            if not results:
                logger.warning("Invalid or inactive API key: %s...", str(api_key)[:10])
                return None

            client = results[0]
            return {
                "client_id": client["client_id"],
                "client_name": client.get("client_name"),
                "api_key": client["api_key"],
                "calling_feature": client.get("calling_feature"),
                "status": client.get("status"),
                "rate_limit_per_second": client.get("rate_limit_per_second") or 4,
                "contact_email": client.get("contact_email"),
                "contact_phone": client.get("contact_phone"),
                "tenant_id": client.get("tenant_id"),
            }
        except Exception as exc:
            logger.error("Error loading client by API key: %s", exc, exc_info=True)
            return None

    def authenticate_client(self, client_id: str, password: str) -> Optional[Dict[str, Any]]:
        """
        Authenticate client by client_id + password
        """
        try:
            if not client_id or not password:
                return None

            qb = get_query_builder()
            results = qb.execute_query(
                'select',
                'convoxccs_client_details',
                columns=[
                    'client_id',
                    'client_name',
                    'api_key',
                    'calling_feature',
                    'password',
                    'status',
                    'rate_limit_per_second',
                    'contact_email',
                    'contact_phone',
                ],
                where={
                    'client_id': client_id,
                    'status': 'active'
                },
                limit=1
            )
            if not results:
                logger.warning(f"Authentication failed for client_id '{client_id}' (not found or inactive)")
                return None

            client = results[0]
            stored_password = client.get('password') or ''
            if not stored_password:
                return None

            if not hmac.compare_digest(str(stored_password), str(password)):
                logger.warning(f"Authentication failed for client_id '{client_id}' (invalid password)")
                return None

            token, expires_at = self._create_access_token(
                client_id=client['client_id'],
                client_name=client['client_name'],
            )
            self._store_access_token(token, client['client_id'], client['client_name'])

            return {
                "client_id": client['client_id'],
                "client_name": client['client_name'],
                "api_key": client['api_key'],
                "calling_feature": client.get('calling_feature'),
                "rate_limit_per_second": client.get('rate_limit_per_second') or 4,
                "contact_email": client.get('contact_email'),
                "contact_phone": client.get('contact_phone'),
                "status": client.get('status'),
                "access_token": token,
                "token_expires_at": expires_at,
            }

        except Exception as e:
            logger.error(f"Error authenticating client '{client_id}': {e}", exc_info=True)
            return None

    # ---- External vendor login (Basic Auth → 24h reusable JWT) ----

    def _external_ttl(self) -> int:
        return max(60, int(EXTERNAL_TOKEN_TTL_SECONDS))

    def _external_client_token_key(self, client_id: str) -> str:
        return f"auth:external:client:{client_id}"

    def _external_token_meta_key(self, token: str) -> str:
        return f"auth:external:token:{token}"

    def _get_bulk_api_client_by_username(self, username: str) -> Optional[Dict[str, Any]]:
        ensure_bulk_api_clients_schema()
        username = (username or "").strip()
        if not username:
            return None
        try:
            rows = get_query_builder().execute_query(
                "select",
                _BULK_API_CLIENTS_TABLE,
                columns=[
                    "id", "username", "password", "client_id",
                    "client_name", "tenant_id", "status",
                ],
                where={"username": username, "status": "active"},
                limit=1,
            )
            return rows[0] if rows else None
        except Exception as exc:
            logger.error("Error loading bulk API client username=%s: %s", username, exc, exc_info=True)
            return None

    def _get_bulk_api_client_by_client_id(self, client_id: str) -> Optional[Dict[str, Any]]:
        ensure_bulk_api_clients_schema()
        client_id = (client_id or "").strip()
        if not client_id:
            return None
        try:
            rows = get_query_builder().execute_query(
                "select",
                _BULK_API_CLIENTS_TABLE,
                columns=[
                    "id", "username", "password", "client_id",
                    "client_name", "tenant_id", "status",
                ],
                where={"client_id": client_id, "status": "active"},
                limit=1,
            )
            return rows[0] if rows else None
        except Exception as exc:
            logger.error("Error loading bulk API client_id=%s: %s", client_id, exc, exc_info=True)
            return None

    def upsert_bulk_api_client(
        self,
        *,
        username: str,
        password: str,
        tenant_id: str,
        client_id: Optional[str] = None,
        client_name: Optional[str] = None,
        status: str = "active",
    ) -> Optional[Dict[str, Any]]:
        """
        Insert or update a row in convoxccs_bulk_api_clients for external login.
        Unique on username. Returns public fields (never password).
        """
        ensure_bulk_api_clients_schema()
        username = (username or "").strip()
        password = str(password or "")
        tenant_id = (tenant_id or "").strip()
        client_id = (client_id or "").strip() or username
        client_name = (client_name or "").strip() or client_id
        status = (status or "active").strip().lower() or "active"
        if status not in {"active", "inactive"}:
            status = "active"

        if not username or not password or not tenant_id or not client_id:
            return None

        sql = text(
            f"""
            INSERT INTO {_BULK_API_CLIENTS_TABLE}
              (username, password, client_id, client_name, tenant_id, status)
            VALUES
              (:username, :password, :client_id, :client_name, :tenant_id, :status)
            ON DUPLICATE KEY UPDATE
              password = VALUES(password),
              client_id = VALUES(client_id),
              client_name = VALUES(client_name),
              tenant_id = VALUES(tenant_id),
              status = VALUES(status),
              modified_datetime = CURRENT_TIMESTAMP
            """
        )
        try:
            with get_sqlalchemy_engine().begin() as conn:
                conn.execute(
                    sql,
                    {
                        "username": username,
                        "password": password,
                        "client_id": client_id,
                        "client_name": client_name,
                        "tenant_id": tenant_id,
                        "status": status,
                    },
                )
        except Exception as exc:
            logger.error(
                "upsert_bulk_api_client failed username=%s: %s",
                username,
                exc,
                exc_info=True,
            )
            return None

        # Invalidate any reusable external token so next login mints JWT with new tenant/client.
        try:
            get_redis_service().client.delete(self._external_client_token_key(client_id))
        except Exception:
            pass

        row = self._get_bulk_api_client_by_username(username) if status == "active" else None
        if not row:
            # Inactive or select miss — still return what we wrote.
            return {
                "username": username,
                "client_id": client_id,
                "client_name": client_name,
                "tenant_id": tenant_id,
                "status": status,
            }
        return {
            "username": row.get("username") or username,
            "client_id": row.get("client_id") or client_id,
            "client_name": row.get("client_name") or client_name,
            "tenant_id": row.get("tenant_id") or tenant_id,
            "status": row.get("status") or status,
        }

    def login_external_basic(self, authorization: Optional[str]) -> Optional[Dict[str, Any]]:
        username, password = parse_basic_auth(authorization)
        if not username or password is None:
            return None
        return self.login_external(username, password)

    def login_external(self, username: str, password: str) -> Optional[Dict[str, Any]]:
        """
        Vendor login for /Calls/bulk-connect.
        Credentials from convoxccs_bulk_api_clients.
        Token valid 24h; reuse same token if login hit again within window.
        """
        row = self._get_bulk_api_client_by_username(username)
        if not row:
            logger.warning("External login failed: unknown/inactive username=%s", username)
            return None

        stored = str(row.get("password") or "")
        if not stored or not hmac.compare_digest(stored, str(password)):
            logger.warning("External login failed: bad password username=%s", username)
            return None

        client_id = str(row.get("client_id") or "").strip()
        client_name = str(row.get("client_name") or client_id).strip() or client_id
        tenant_id = str(row.get("tenant_id") or "").strip() or None
        if not client_id:
            logger.error("External login client_id missing for username=%s", username)
            return None
        if not tenant_id:
            logger.error(
                "External login tenant_id missing for username=%s — set tenant_id on convoxccs_bulk_api_clients",
                username,
            )
            return None

        reused = self._get_reusable_external_token(client_id)
        if reused:
            token, expires_at = reused
            logger.info(
                "External login reused token client_id=%s username=%s tenant_id=%s expires_at=%s",
                client_id, username, tenant_id, expires_at,
            )
        else:
            token, expires_at = self._mint_external_token(
                client_id, client_name, username, tenant_id=tenant_id
            )
            self._persist_external_token(client_id, username, token, expires_at)
            logger.info(
                "External login issued new token client_id=%s username=%s tenant_id=%s expires_at=%s",
                client_id, username, tenant_id, expires_at,
            )

        return {
            "client_id": client_id,
            "client_name": client_name,
            "username": username,
            "tenant_id": tenant_id,
            "status": row.get("status"),
            "access_token": token,
            "token_expires_at": expires_at,
            "token_type": "Bearer",
            "expires_in": self._external_ttl(),
            "auth_source": "external_bulk",
        }

    def verify_external_access_token(self, access_token: str) -> Optional[Dict[str, Any]]:
        """Verify vendor external JWT for /Calls/bulk-connect."""
        if not access_token:
            return None
        try:
            payload = jwt.decode(
                access_token,
                self._get_jwt_secret(),
                algorithms=[JWT_ISSUE_ALGORITHM],
            )
        except jwt.ExpiredSignatureError:
            logger.warning("External access token expired")
            return None
        except jwt.InvalidTokenError:
            return None
        except Exception as exc:
            logger.error("External token verify error: %s", exc, exc_info=True)
            return None

        if payload.get("token_type") != EXTERNAL_TOKEN_TYPE:
            return None

        client_id = str(payload.get("sub") or "").strip()
        if not client_id:
            return None

        try:
            meta = get_redis_service().client.get(self._external_token_meta_key(access_token))
            if meta is None:
                logger.warning("External token not found in Redis for client_id=%s", client_id)
                return None
        except Exception as exc:
            logger.error("External token Redis check failed: %s", exc)
            return None

        row = self._get_bulk_api_client_by_client_id(client_id)
        if not row:
            return None

        tenant_id = (
            str(row.get("tenant_id") or "").strip()
            or str(payload.get("tenant_id") or "").strip()
            or None
        )
        if not tenant_id:
            logger.warning(
                "External token client_id=%s has no tenant_id in DB/JWT — reject",
                client_id,
            )
            return None

        exp_ts = payload.get("exp")
        return {
            "client_id": client_id,
            "client_name": row.get("client_name") or payload.get("client_name") or client_id,
            "username": row.get("username") or payload.get("username"),
            "tenant_id": tenant_id,
            "status": row.get("status"),
            "token_expires_at": (
                datetime.fromtimestamp(exp_ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                if exp_ts else None
            ),
            "auth_source": "external_bulk",
        }

    def _get_reusable_external_token(self, client_id: str) -> Optional[Tuple[str, str]]:
        try:
            redis = get_redis_service().client
            token = redis.get(self._external_client_token_key(client_id))
            if not token:
                return None
            token = token.decode("utf-8") if isinstance(token, bytes) else str(token)
            payload = jwt.decode(token, self._get_jwt_secret(), algorithms=[JWT_ISSUE_ALGORITHM])
            if payload.get("token_type") != EXTERNAL_TOKEN_TYPE:
                return None
            if str(payload.get("sub") or "") != client_id:
                return None
            exp_ts = int(payload.get("exp") or 0)
            if exp_ts <= int(time.time()):
                return None
            expires_at = datetime.fromtimestamp(exp_ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            return token, expires_at
        except Exception:
            return None

    def _mint_external_token(
        self,
        client_id: str,
        client_name: str,
        username: str,
        tenant_id: Optional[str] = None,
    ) -> Tuple[str, str]:
        now_ts = int(time.time())
        exp_ts = now_ts + self._external_ttl()
        payload = {
            "sub": client_id,
            "client_name": client_name,
            "username": username,
            "tenant_id": tenant_id,
            "token_type": EXTERNAL_TOKEN_TYPE,
            "iat": now_ts,
            "exp": exp_ts,
        }
        token = jwt.encode(payload, self._get_jwt_secret(), algorithm=JWT_ISSUE_ALGORITHM)
        if isinstance(token, bytes):
            token = token.decode("utf-8")
        expires_at = datetime.fromtimestamp(exp_ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return token, expires_at

    def _persist_external_token(
        self, client_id: str, username: str, token: str, expires_at: str
    ) -> None:
        ttl = self._external_ttl()
        redis = get_redis_service().client
        redis.setex(self._external_client_token_key(client_id), ttl, token)
        redis.setex(
            self._external_token_meta_key(token),
            ttl,
            f"{client_id}|{username}|{expires_at}",
        )


# Global auth service instance
_auth_service: Optional[AuthService] = None


def get_auth_service() -> AuthService:
    """Get or create global auth service instance"""
    global _auth_service
    if _auth_service is None:
        _auth_service = AuthService()
    return _auth_service
