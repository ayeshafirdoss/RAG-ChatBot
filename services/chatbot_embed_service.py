"""Security checks for website chatbot embed keys."""
from __future__ import annotations

import hashlib
import logging
import secrets
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from fastapi import HTTPException, Request, status

from repositories.bot_repository import BotRepository
from repositories.chatbot_embed_repository import ChatbotEmbedRepository
from repositories.tenant_repository import TenantRepository
from services.redis_service import get_redis_service

logger = logging.getLogger(__name__)

_PUBLIC_UNAVAILABLE = "Chat is not available"
_MAX_ORIGINS = 10
_MAX_MESSAGE_CHARS = 2000
_MAX_AUDIO_BYTES = 4 * 1024 * 1024
_DEFAULT_RATE_LIMIT = 30
_KEY_RATE_MULTIPLIER = 10


def hash_public_key(public_key: str) -> str:
    return hashlib.sha256(public_key.encode("utf-8")).hexdigest()


def generate_public_key() -> str:
    return f"pk_{secrets.token_urlsafe(32)}"


def normalize_origin(value: str) -> Optional[str]:
    text = str(value or "").strip()
    if not text or text == "*" or any(ch.isspace() for ch in text):
        return None
    parsed = urlparse(text)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return None
    if parsed.username or parsed.password or parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        return None
    host = parsed.hostname.lower()
    port = parsed.port
    default_port = 443 if parsed.scheme == "https" else 80
    if port and port != default_port:
        return f"{parsed.scheme}://{host}:{port}"
    return f"{parsed.scheme}://{host}"


def normalize_origin_list(values: List[str]) -> List[str]:
    origins: List[str] = []
    for value in values or []:
        origin = normalize_origin(value)
        if not origin or origin in origins:
            continue
        origins.append(origin)
    if not origins:
        raise ValueError("At least one website origin is required, such as https://customer.com")
    if len(origins) > _MAX_ORIGINS:
        raise ValueError(f"At most {_MAX_ORIGINS} website origins are allowed")
    return origins


def request_origin(request: Request) -> Optional[str]:
    origin = normalize_origin(request.headers.get("origin") or "")
    if origin:
        return origin
    referer = str(request.headers.get("referer") or "").strip()
    if not referer:
        return None
    parsed = urlparse(referer)
    if not parsed.scheme or not parsed.hostname:
        return None
    return normalize_origin(f"{parsed.scheme}://{parsed.netloc}")


def client_ip(request: Request) -> str:
    forwarded = str(request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    if forwarded:
        return forwarded[:64]
    if request.client and request.client.host:
        return request.client.host[:64]
    return "unknown"


class ChatbotEmbedService:
    def __init__(self) -> None:
        self._repo = ChatbotEmbedRepository()
        self._bots = BotRepository()
        self._tenants = TenantRepository()

    def create_key(
        self,
        *,
        tenant_id: str,
        bot_id: int,
        label: str,
        allowed_origins: List[str],
        rate_limit_per_minute: int,
    ) -> Dict[str, Any]:
        self._assert_tenant_bot(bot_id, tenant_id)
        origins = normalize_origin_list(allowed_origins)
        limit = _clamp_rate(rate_limit_per_minute)
        public_key = generate_public_key()
        saved = self._repo.create(
            tenant_id=tenant_id,
            bot_id=bot_id,
            key_prefix=public_key[:12],
            key_hash=hash_public_key(public_key),
            label=(label or "").strip()[:128],
            allowed_origins=origins,
            rate_limit_per_minute=limit,
        )
        saved["public_key"] = public_key
        return saved

    def list_keys(self, tenant_id: str, bot_id: Optional[int] = None) -> List[Dict[str, Any]]:
        if bot_id is not None:
            self._assert_tenant_bot(bot_id, tenant_id)
        return self._repo.list_for_tenant(tenant_id, bot_id)

    def update_key(
        self,
        *,
        tenant_id: str,
        key_id: int,
        label: Optional[str] = None,
        allowed_origins: Optional[List[str]] = None,
        enabled: Optional[bool] = None,
        rate_limit_per_minute: Optional[int] = None,
    ) -> Dict[str, Any]:
        existing = self._repo.get_by_id(key_id, tenant_id)
        if not existing:
            raise HTTPException(status_code=404, detail="Embed key not found")
        origins = normalize_origin_list(allowed_origins) if allowed_origins is not None else None
        limit = _clamp_rate(rate_limit_per_minute) if rate_limit_per_minute is not None else None
        updated = self._repo.update(
            key_id,
            tenant_id,
            label=(label or "").strip()[:128] if label is not None else None,
            allowed_origins=origins,
            enabled=enabled,
            rate_limit_per_minute=limit,
        )
        if not updated:
            raise HTTPException(status_code=404, detail="Embed key not found")
        return updated

    def delete_key(self, *, tenant_id: str, key_id: int) -> None:
        if not self._repo.delete(key_id, tenant_id):
            raise HTTPException(status_code=404, detail="Embed key not found")

    def authorize_public(self, public_key: str, request: Request) -> Dict[str, Any]:
        token = str(public_key or "").strip()
        if not token.startswith("pk_") or len(token) < 20 or len(token) > 128:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=_PUBLIC_UNAVAILABLE)

        record = self._repo.get_by_hash(hash_public_key(token))
        if not record or not record.get("enabled"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=_PUBLIC_UNAVAILABLE)

        origin = request_origin(request)
        allowed = set(record.get("allowed_origins") or [])
        if not origin or origin not in allowed:
            logger.info(
                "Public chatbot origin rejected prefix=%s origin=%s",
                record.get("key_prefix"),
                origin or "-",
            )
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=_PUBLIC_UNAVAILABLE)

        bot_id = int(record["bot_id"])
        tenant_id = str(record["tenant_id"])
        if not self._tenants.bot_belongs_to_tenant(bot_id, tenant_id):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=_PUBLIC_UNAVAILABLE)
        bot = self._bots.get_bot(bot_id, tenant_id=tenant_id) or {}
        if str(bot.get("status") or "").strip().lower() != "active":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=_PUBLIC_UNAVAILABLE)

        self._enforce_rate_limit(record, client_ip(request))
        record["public_key"] = token
        record["bot_name"] = bot.get("bot_name") or ""
        return record

    def public_config(self, record: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "bot_name": record.get("bot_name") or "",
            "enabled": True,
        }

    def _assert_tenant_bot(self, bot_id: int, tenant_id: str) -> None:
        if not self._tenants.bot_belongs_to_tenant(bot_id, tenant_id):
            raise HTTPException(status_code=404, detail="Bot not found")

    def _enforce_rate_limit(self, record: Dict[str, Any], ip: str) -> None:
        per_minute = int(record.get("rate_limit_per_minute") or _DEFAULT_RATE_LIMIT)
        key_cap = min(per_minute * _KEY_RATE_MULTIPLIER, 1000)
        key_id = int(record["id"])
        try:
            client = get_redis_service().client
            ip_key = f"chatbot:embed:rl:{key_id}:{ip}"
            global_key = f"chatbot:embed:rl:key:{key_id}"
            ip_count = int(client.incr(ip_key))
            if ip_count == 1 or int(client.ttl(ip_key) or -1) < 0:
                client.expire(ip_key, 60)
            key_count = int(client.incr(global_key))
            if key_count == 1 or int(client.ttl(global_key) or -1) < 0:
                client.expire(global_key, 60)
        except Exception as exc:
            logger.error("Public chatbot rate limit unavailable: %s", exc)
            raise HTTPException(status_code=503, detail="Chat is temporarily unavailable") from exc

        if ip_count > per_minute or key_count > key_cap:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many chat messages. Try again in a minute.",
                headers={"Retry-After": "60"},
            )


def _clamp_rate(value: int) -> int:
    try:
        limit = int(value)
    except (TypeError, ValueError):
        limit = _DEFAULT_RATE_LIMIT
    return max(1, min(limit, 120))


def public_message_limit() -> int:
    return _MAX_MESSAGE_CHARS


def public_audio_limit() -> int:
    return _MAX_AUDIO_BYTES
