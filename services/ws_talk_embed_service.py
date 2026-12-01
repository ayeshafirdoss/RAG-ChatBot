"""
Public ws-talk embed keys — multi-user fraud controls for one website.

For one site with many users, Origin alone is not enough. Require:
  - website-minted short-lived user ticket (HMAC with signing_secret), OR
  - server-to-server call with X-Talk-Server-Secret
  - user_id on every session
  - per-user concurrent + daily quotas (plus key/IP caps)
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
import time
from datetime import datetime
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from fastapi import HTTPException, Request, status

from repositories.vendor_repository import VendorRepository
from repositories.ws_talk_embed_repository import WsTalkEmbedRepository
from services.chatbot_embed_service import (
    client_ip,
    normalize_origin_list,
    request_origin,
)
from services.redis_service import get_redis_service

logger = logging.getLogger(__name__)

_PUBLIC_UNAVAILABLE = "Talk is not available"
_DEFAULT_RATE = 5
_DEFAULT_CONCURRENT = 2
_DEFAULT_DAILY = 50
_DEFAULT_MAX_DURATION = 300
_DEFAULT_USER_DAILY = 5
_DEFAULT_USER_CONCURRENT = 1
_TICKET_MAX_AGE_SEC = 120
_IST = ZoneInfo("Asia/Kolkata")
_USER_ID_RE = re.compile(r"^[A-Za-z0-9_.:@-]{1,128}$")


def hash_talk_key(public_key: str) -> str:
    return hashlib.sha256(public_key.encode("utf-8")).hexdigest()


def generate_talk_key() -> str:
    return f"tk_{secrets.token_urlsafe(32)}"


def generate_signing_secret() -> str:
    return f"sk_{secrets.token_urlsafe(32)}"


def _clamp(value: Any, *, default: int, lo: int, hi: int) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        n = default
    return max(lo, min(n, hi))


def normalize_user_id(raw: Any) -> str:
    user_id = str(raw or "").strip()
    if not user_id or not _USER_ID_RE.match(user_id):
        raise HTTPException(
            status_code=400,
            detail="user_id is required (1-128 chars: letters, digits, _ . : @ -)",
        )
    return user_id


def sign_user_ticket(*, signing_secret: str, user_id: str, exp: int) -> str:
    payload = f"{user_id}|{int(exp)}"
    return hmac.new(
        signing_secret.encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def verify_user_ticket(
    *,
    signing_secret: str,
    user_id: str,
    exp: Any,
    signature: str,
) -> None:
    try:
        exp_i = int(exp)
    except (TypeError, ValueError):
        raise HTTPException(status_code=403, detail="Invalid talk ticket") from None
    now = int(time.time())
    if exp_i < now or exp_i > now + _TICKET_MAX_AGE_SEC + 30:
        raise HTTPException(status_code=403, detail="Talk ticket expired")
    expected = sign_user_ticket(signing_secret=signing_secret, user_id=user_id, exp=exp_i)
    if not hmac.compare_digest(expected, str(signature or "").strip().lower()):
        # also accept non-lowered hex
        if not hmac.compare_digest(expected, str(signature or "").strip()):
            raise HTTPException(status_code=403, detail="Invalid talk ticket")


class WsTalkEmbedService:
    def __init__(self) -> None:
        self._repo = WsTalkEmbedRepository()
        self._vendors = VendorRepository()

    async def create_key(
        self,
        *,
        tenant_id: str,
        vendor_id: Optional[int],
        label: str,
        allowed_origins: List[str],
        rate_limit_per_minute: int = _DEFAULT_RATE,
        max_concurrent: int = _DEFAULT_CONCURRENT,
        daily_quota: int = _DEFAULT_DAILY,
        max_duration_sec: int = _DEFAULT_MAX_DURATION,
        require_user_ticket: bool = True,
        per_user_daily_quota: int = _DEFAULT_USER_DAILY,
        per_user_concurrent: int = _DEFAULT_USER_CONCURRENT,
    ) -> Dict[str, Any]:
        if vendor_id is not None:
            await self._assert_vendor(int(vendor_id), tenant_id)
        origins = normalize_origin_list(allowed_origins)
        public_key = generate_talk_key()
        signing_secret = generate_signing_secret()
        saved = self._repo.create(
            tenant_id=tenant_id,
            vendor_id=int(vendor_id) if vendor_id is not None else None,
            key_prefix=public_key[:12],
            key_hash=hash_talk_key(public_key),
            label=(label or "").strip()[:128],
            allowed_origins=origins,
            rate_limit_per_minute=_clamp(rate_limit_per_minute, default=_DEFAULT_RATE, lo=1, hi=60),
            max_concurrent=_clamp(max_concurrent, default=_DEFAULT_CONCURRENT, lo=1, hi=50),
            daily_quota=_clamp(daily_quota, default=_DEFAULT_DAILY, lo=1, hi=10000),
            max_duration_sec=_clamp(max_duration_sec, default=_DEFAULT_MAX_DURATION, lo=30, hi=3600),
            signing_secret=signing_secret,
            require_user_ticket=bool(require_user_ticket),
            per_user_daily_quota=_clamp(
                per_user_daily_quota, default=_DEFAULT_USER_DAILY, lo=1, hi=1000
            ),
            per_user_concurrent=_clamp(
                per_user_concurrent, default=_DEFAULT_USER_CONCURRENT, lo=1, hi=5
            ),
        )
        saved["public_key"] = public_key
        saved["signing_secret"] = signing_secret  # shown once — keep on website backend only
        return saved

    def list_keys(self, tenant_id: str, vendor_id: Optional[int] = None) -> List[Dict[str, Any]]:
        return self._repo.list_for_tenant(tenant_id, vendor_id)

    async def update_key(
        self,
        *,
        tenant_id: str,
        key_id: int,
        label: Optional[str] = None,
        allowed_origins: Optional[List[str]] = None,
        enabled: Optional[bool] = None,
        rate_limit_per_minute: Optional[int] = None,
        max_concurrent: Optional[int] = None,
        daily_quota: Optional[int] = None,
        max_duration_sec: Optional[int] = None,
        vendor_id: Optional[int] = None,
        clear_vendor: bool = False,
        require_user_ticket: Optional[bool] = None,
        per_user_daily_quota: Optional[int] = None,
        per_user_concurrent: Optional[int] = None,
    ) -> Dict[str, Any]:
        existing = self._repo.get_by_id(key_id, tenant_id)
        if not existing:
            raise HTTPException(status_code=404, detail="Talk key not found")
        if vendor_id is not None and not clear_vendor:
            await self._assert_vendor(int(vendor_id), tenant_id)
        origins = normalize_origin_list(allowed_origins) if allowed_origins is not None else None
        updated = self._repo.update(
            key_id,
            tenant_id,
            label=(label or "").strip()[:128] if label is not None else None,
            allowed_origins=origins,
            enabled=enabled,
            rate_limit_per_minute=(
                _clamp(rate_limit_per_minute, default=_DEFAULT_RATE, lo=1, hi=60)
                if rate_limit_per_minute is not None
                else None
            ),
            max_concurrent=(
                _clamp(max_concurrent, default=_DEFAULT_CONCURRENT, lo=1, hi=50)
                if max_concurrent is not None
                else None
            ),
            daily_quota=(
                _clamp(daily_quota, default=_DEFAULT_DAILY, lo=1, hi=10000)
                if daily_quota is not None
                else None
            ),
            max_duration_sec=(
                _clamp(max_duration_sec, default=_DEFAULT_MAX_DURATION, lo=30, hi=3600)
                if max_duration_sec is not None
                else None
            ),
            vendor_id=vendor_id,
            clear_vendor=clear_vendor,
            require_user_ticket=require_user_ticket,
            per_user_daily_quota=(
                _clamp(per_user_daily_quota, default=_DEFAULT_USER_DAILY, lo=1, hi=1000)
                if per_user_daily_quota is not None
                else None
            ),
            per_user_concurrent=(
                _clamp(per_user_concurrent, default=_DEFAULT_USER_CONCURRENT, lo=1, hi=5)
                if per_user_concurrent is not None
                else None
            ),
        )
        if not updated:
            raise HTTPException(status_code=404, detail="Talk key not found")
        return updated

    def delete_key(self, *, tenant_id: str, key_id: int) -> None:
        if not self._repo.delete(key_id, tenant_id):
            raise HTTPException(status_code=404, detail="Talk key not found")

    async def authorize_public(
        self,
        public_key: str,
        request: Request,
        *,
        user_id: str,
        ticket_exp: Any = None,
        ticket_sig: Optional[str] = None,
    ) -> Dict[str, Any]:
        token = str(public_key or "").strip()
        if not token.startswith("tk_") or len(token) < 20 or len(token) > 128:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=_PUBLIC_UNAVAILABLE)

        record = self._repo.get_by_hash(hash_talk_key(token))
        if not record or not record.get("enabled"):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=_PUBLIC_UNAVAILABLE)

        user_id = normalize_user_id(user_id)
        signing_secret = str(record.get("signing_secret") or "")
        server_secret = str(request.headers.get("x-talk-server-secret") or "").strip()
        server_ok = bool(
            signing_secret
            and server_secret
            and hmac.compare_digest(signing_secret, server_secret)
        )

        if not server_ok:
            # Browser path: Origin must match allowlist.
            origin = request_origin(request)
            allowed = set(record.get("allowed_origins") or [])
            if not origin or origin not in allowed:
                logger.info(
                    "Public ws-talk origin rejected prefix=%s origin=%s",
                    record.get("key_prefix"),
                    origin or "-",
                )
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=_PUBLIC_UNAVAILABLE)

            if bool(record.get("require_user_ticket", True)):
                if not signing_secret:
                    raise HTTPException(
                        status_code=403,
                        detail="Talk key misconfigured (missing signing secret)",
                    )
                verify_user_ticket(
                    signing_secret=signing_secret,
                    user_id=user_id,
                    exp=ticket_exp,
                    signature=str(ticket_sig or ""),
                )

        vendor_id = record.get("vendor_id")
        if vendor_id is not None:
            try:
                await self._assert_vendor(int(vendor_id), str(record["tenant_id"]))
            except HTTPException:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=_PUBLIC_UNAVAILABLE)

        self._enforce_session_limits(record, client_ip(request), user_id=user_id)
        record["public_key"] = token
        record["auth_user_id"] = user_id
        record.pop("signing_secret", None)
        return record

    def reserve_concurrent(self, record: Dict[str, Any], *, user_id: str) -> str:
        """Reserve global + per-user concurrent slots."""
        key_id = int(record["id"])
        max_c = int(record.get("max_concurrent") or _DEFAULT_CONCURRENT)
        max_user = int(record.get("per_user_concurrent") or _DEFAULT_USER_CONCURRENT)
        lease_id = secrets.token_urlsafe(8)
        user_key = f"ws-talk:embed:conc:user:{key_id}:{user_id}"
        try:
            client = get_redis_service().client
            conc_key = f"ws-talk:embed:conc:{key_id}"
            count = int(client.incr(conc_key))
            if count == 1 or int(client.ttl(conc_key) or -1) < 0:
                client.expire(conc_key, 7200)
            if count > max_c:
                client.decr(conc_key)
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Too many active talks on this site (max {max_c}). Try again later.",
                    headers={"Retry-After": "30"},
                )

            user_count = int(client.incr(user_key))
            if user_count == 1 or int(client.ttl(user_key) or -1) < 0:
                client.expire(user_key, 7200)
            if user_count > max_user:
                client.decr(user_key)
                client.decr(conc_key)
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"User already has an active talk (max {max_user}).",
                    headers={"Retry-After": "30"},
                )

            client.sadd(f"ws-talk:embed:leases:{key_id}", lease_id)
            client.expire(f"ws-talk:embed:leases:{key_id}", 7200)
            client.setex(f"ws-talk:embed:lease-user:{lease_id}", 7200, user_id)
            return lease_id
        except HTTPException:
            raise
        except Exception as exc:
            logger.error("ws-talk concurrent reserve failed: %s", exc)
            raise HTTPException(status_code=503, detail="Talk is temporarily unavailable") from exc

    def release_concurrent(self, key_id: int, lease_id: Optional[str] = None) -> None:
        try:
            client = get_redis_service().client
            conc_key = f"ws-talk:embed:conc:{int(key_id)}"
            user_id = None
            if lease_id:
                removed = client.srem(f"ws-talk:embed:leases:{int(key_id)}", lease_id)
                if not removed:
                    return
                raw = client.get(f"ws-talk:embed:lease-user:{lease_id}")
                if raw is not None:
                    user_id = raw.decode() if isinstance(raw, bytes) else str(raw)
                    client.delete(f"ws-talk:embed:lease-user:{lease_id}")
            val = int(client.decr(conc_key))
            if val < 0:
                client.set(conc_key, 0)
            if user_id:
                uk = f"ws-talk:embed:conc:user:{int(key_id)}:{user_id}"
                uval = int(client.decr(uk))
                if uval < 0:
                    client.set(uk, 0)
        except Exception as exc:
            logger.debug("ws-talk concurrent release ignored: %s", exc)

    def _enforce_session_limits(
        self, record: Dict[str, Any], ip: str, *, user_id: str
    ) -> None:
        per_minute = int(record.get("rate_limit_per_minute") or _DEFAULT_RATE)
        daily = int(record.get("daily_quota") or _DEFAULT_DAILY)
        user_daily = int(record.get("per_user_daily_quota") or _DEFAULT_USER_DAILY)
        key_id = int(record["id"])
        day = datetime.now(_IST).strftime("%Y%m%d")
        try:
            client = get_redis_service().client
            ip_key = f"ws-talk:embed:rl:{key_id}:{ip}"
            day_key = f"ws-talk:embed:day:{key_id}:{day}"
            user_day_key = f"ws-talk:embed:day:user:{key_id}:{user_id}:{day}"
            user_rl_key = f"ws-talk:embed:rl:user:{key_id}:{user_id}"

            ip_count = int(client.incr(ip_key))
            if ip_count == 1 or int(client.ttl(ip_key) or -1) < 0:
                client.expire(ip_key, 60)

            user_rl = int(client.incr(user_rl_key))
            if user_rl == 1 or int(client.ttl(user_rl_key) or -1) < 0:
                client.expire(user_rl_key, 60)

            day_count = int(client.incr(day_key))
            if day_count == 1 or int(client.ttl(day_key) or -1) < 0:
                client.expire(day_key, 48 * 3600)

            user_day = int(client.incr(user_day_key))
            if user_day == 1 or int(client.ttl(user_day_key) or -1) < 0:
                client.expire(user_day_key, 48 * 3600)
        except Exception as exc:
            logger.error("ws-talk rate limit unavailable: %s", exc)
            raise HTTPException(status_code=503, detail="Talk is temporarily unavailable") from exc

        def _rollback() -> None:
            try:
                c = get_redis_service().client
                c.decr(day_key)
                c.decr(user_day_key)
            except Exception:
                pass

        # Per-user rate: max 2 starts/minute (hard fraud guard).
        if user_rl > 2:
            _rollback()
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many talk starts for this user. Wait a minute.",
                headers={"Retry-After": "60"},
            )
        if ip_count > per_minute:
            _rollback()
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Too many talk starts from this IP (max {per_minute}/min).",
                headers={"Retry-After": "60"},
            )
        if user_day > user_daily:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"User daily talk limit reached (max {user_daily}/day).",
                headers={"Retry-After": "3600"},
            )
        if day_count > daily:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Site daily talk quota reached (max {daily}/day).",
                headers={"Retry-After": "3600"},
            )

    async def _assert_vendor(self, vendor_id: int, tenant_id: str) -> None:
        vendor = await self._vendors.get_vendor(vendor_id, tenant_id=tenant_id)
        if not vendor:
            raise HTTPException(status_code=404, detail="Vendor not found")
        if str(vendor.get("status") or "").lower() != "active":
            raise HTTPException(status_code=400, detail="Vendor is not active")


_service: Optional[WsTalkEmbedService] = None


def get_ws_talk_embed_service() -> WsTalkEmbedService:
    global _service
    if _service is None:
        _service = WsTalkEmbedService()
    return _service
