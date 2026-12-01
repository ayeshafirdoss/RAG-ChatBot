"""
Atomic per-trunk channel reservation for bulk-connect.

Redis is concurrency control only. Capacity comes from MariaDB
convoxccs_trunks.channels. Invariant: active + reserved <= channels.
"""

from __future__ import annotations

import logging
import os
import time
import uuid
from dataclasses import dataclass
from typing import Any, Dict, Optional

import redis

from services.redis_service import get_redis_service

logger = logging.getLogger(__name__)

BULK_CALL_RESERVATION_TTL_SEC = int(os.environ.get("BULK_CALL_RESERVATION_TTL_SEC", "120"))
_METRICS_PREFIX = "bulk:metrics"


class RedisUnavailableError(RuntimeError):
    """Raised when Redis cannot be used (fail closed)."""


@dataclass
class ReservationResult:
    success: bool
    reservation_id: Optional[str]
    active_calls: int
    reserved_slots: int  # internal only — never expose to clients
    capacity: int
    available_channels: int
    reason: Optional[str] = None


# KEYS[1]=reserved ZSET, KEYS[2]=active SET
# ARGV[1]=now, ARGV[2]=capacity, ARGV[3]=reservation_id, ARGV[4]=expiry_ts
_RESERVE_SCRIPT = """
local now = tonumber(ARGV[1])
local capacity = tonumber(ARGV[2])
local reservation_id = ARGV[3]
local expiry = tonumber(ARGV[4])

redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now)
local active = redis.call('SCARD', KEYS[2])
local reserved = redis.call('ZCARD', KEYS[1])

if (active + reserved) >= capacity then
    return {0, active, reserved, capacity}
end

redis.call('ZADD', KEYS[1], expiry, reservation_id)
reserved = reserved + 1
return {1, active, reserved, capacity}
"""

# KEYS[1]=reserved, KEYS[2]=active, KEYS[3]=call_sid→trunk map
# ARGV[1]=reservation_id, ARGV[2]=call_sid, ARGV[3]=trunk_id, ARGV[4]=now
_CONFIRM_SCRIPT = """
local reservation_id = ARGV[1]
local call_sid = ARGV[2]
local trunk_id = ARGV[3]
local now = tonumber(ARGV[4])

redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now)
redis.call('ZREM', KEYS[1], reservation_id)
redis.call('SADD', KEYS[2], call_sid)
-- Safety TTL so orphaned call maps expire if hangup misses release.
redis.call('SET', KEYS[3], trunk_id, 'EX', 14400)
local active = redis.call('SCARD', KEYS[2])
local reserved = redis.call('ZCARD', KEYS[1])
return {1, active, reserved}
"""

# KEYS[1]=reserved
# ARGV[1]=reservation_id, ARGV[2]=now
_RELEASE_RESERVATION_SCRIPT = """
local now = tonumber(ARGV[2])
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now)
local removed = redis.call('ZREM', KEYS[1], ARGV[1])
local reserved = redis.call('ZCARD', KEYS[1])
return {removed, reserved}
"""

# KEYS[1]=call_sid→trunk, KEYS[2]=active key prefix "bulk:cap:", KEYS[3]=reserved prefix unused
# Actually we pass: KEYS[1]=call map key, and we need trunk from value to build active key.
# Simpler: pass active and reserved keys when known, or store trunk in call map.
# KEYS[1]=call:{sid}, KEYS[2]=active for that trunk (we resolve trunk first in Python)
# For release_by_call_sid we need to look up trunk_id first.
# KEYS[1]=call_sid map, KEYS[2] unused placeholder
# We return trunk_id and let a second script release — or single script with key pattern.
# Use: GET KEYS[1]; if nil return 0; SREM constructed active; DEL map.
# Redis Lua cannot build arbitrary keys from values safely for CLUSTER but OK for single Redis.
# KEYS[1]=call map key. ARGV[1]=active key prefix "bulk:cap:" ARGV[2]=":active" ARGV[3]=reserved prefix...
_RELEASE_BY_CALL_SID_SCRIPT = """
local trunk_id = redis.call('GET', KEYS[1])
if not trunk_id then
    return {0, 0, 0}
end
local active_key = ARGV[1] .. trunk_id .. ARGV[2]
local reserved_key = ARGV[1] .. trunk_id .. ARGV[3]
local now = tonumber(ARGV[4])
redis.call('ZREMRANGEBYSCORE', reserved_key, '-inf', now)
local removed = redis.call('SREM', active_key, ARGV[5])
redis.call('DEL', KEYS[1])
local active = redis.call('SCARD', active_key)
local reserved = redis.call('ZCARD', reserved_key)
return {removed, active, reserved, tonumber(trunk_id) or 0}
"""


class BulkCallCapacityService:
    """Per-trunk_id Redis reservation / confirm / release."""

    def __init__(self, redis_service=None, reservation_ttl_sec: Optional[int] = None):
        self._redis = redis_service or get_redis_service()
        self._ttl = int(
            reservation_ttl_sec
            if reservation_ttl_sec is not None
            else BULK_CALL_RESERVATION_TTL_SEC
        )
        self._reserve_script = None
        self._confirm_script = None
        self._release_res_script = None
        self._release_call_script = None

    def _client(self):
        try:
            return self._redis.client
        except Exception as exc:
            raise RedisUnavailableError(str(exc)) from exc

    def _scripts(self, client):
        if self._reserve_script is None:
            self._reserve_script = client.register_script(_RESERVE_SCRIPT)
            self._confirm_script = client.register_script(_CONFIRM_SCRIPT)
            self._release_res_script = client.register_script(_RELEASE_RESERVATION_SCRIPT)
            self._release_call_script = client.register_script(_RELEASE_BY_CALL_SID_SCRIPT)
        return (
            self._reserve_script,
            self._confirm_script,
            self._release_res_script,
            self._release_call_script,
        )

    @staticmethod
    def _reserved_key(trunk_id: int) -> str:
        return f"bulk:cap:{trunk_id}:reserved"

    @staticmethod
    def _active_key(trunk_id: int) -> str:
        return f"bulk:cap:{trunk_id}:active"

    @staticmethod
    def _call_key(call_sid: str) -> str:
        return f"bulk:cap:call:{call_sid}"

    def incr_metric(self, name: str, delta: int = 1) -> None:
        try:
            self._client().incrby(f"{_METRICS_PREFIX}:{name}", delta)
        except Exception:
            pass

    def get_metrics(self) -> Dict[str, int]:
        names = [
            "received",
            "accepted",
            "queued",
            "queue_full",
            "rate_limited",
            "capacity_rejected",
            "invalid",
            "setup_failures",
            "calls_initiated",
            "calls_completed",
            "redis_unavailable",
            "database_unavailable",
            "did_not_found",
            "trunk_inactive",
            "duplicate_request",
        ]
        out: Dict[str, int] = {}
        try:
            client = self._client()
            for name in names:
                raw = client.get(f"{_METRICS_PREFIX}:{name}")
                out[name] = int(raw or 0)
        except Exception:
            for name in names:
                out.setdefault(name, 0)
        return out

    def reserve(self, trunk_id: int, capacity: int) -> ReservationResult:
        if capacity <= 0:
            return ReservationResult(
                success=False,
                reservation_id=None,
                active_calls=0,
                reserved_slots=0,
                capacity=capacity,
                available_channels=0,
                reason="channel_capacity_exhausted",
            )
        reservation_id = str(uuid.uuid4())
        now = time.time()
        expiry = now + self._ttl
        try:
            client = self._client()
            reserve_script, _, _, _ = self._scripts(client)
            result = reserve_script(
                keys=[self._reserved_key(trunk_id), self._active_key(trunk_id)],
                args=[now, int(capacity), reservation_id, expiry],
            )
            ok = int(result[0]) == 1
            active = int(result[1])
            reserved = int(result[2])
            cap = int(result[3]) if len(result) > 3 else int(capacity)
            available = max(0, cap - active - reserved)
            logger.info(
                "bulk capacity reserve trunk_id=%s capacity=%s ok=%s active=%s reserved=%s reservation_id=%s",
                trunk_id,
                cap,
                ok,
                active,
                reserved,
                reservation_id if ok else None,
            )
            return ReservationResult(
                success=ok,
                reservation_id=reservation_id if ok else None,
                active_calls=active,
                reserved_slots=reserved,
                capacity=cap,
                available_channels=available,
                reason=None if ok else "channel_capacity_exhausted",
            )
        except RedisUnavailableError:
            raise
        except (redis.ConnectionError, redis.TimeoutError) as exc:
            raise RedisUnavailableError(str(exc)) from exc
        except Exception as exc:
            logger.error("bulk capacity reserve failed: %s", exc, exc_info=True)
            raise RedisUnavailableError(str(exc)) from exc

    def confirm(self, trunk_id: int, reservation_id: str, call_sid: str) -> ReservationResult:
        now = time.time()
        try:
            client = self._client()
            _, confirm_script, _, _ = self._scripts(client)
            result = confirm_script(
                keys=[
                    self._reserved_key(trunk_id),
                    self._active_key(trunk_id),
                    self._call_key(call_sid),
                ],
                args=[reservation_id, call_sid, str(trunk_id), now],
            )
            active = int(result[1])
            reserved = int(result[2])
            logger.info(
                "bulk capacity confirm trunk_id=%s call_sid=%s reservation_id=%s active=%s reserved=%s",
                trunk_id,
                call_sid,
                reservation_id,
                active,
                reserved,
            )
            return ReservationResult(
                success=True,
                reservation_id=reservation_id,
                active_calls=active,
                reserved_slots=reserved,
                capacity=0,
                available_channels=max(0, active),  # caller overlays capacity
            )
        except RedisUnavailableError:
            raise
        except (redis.ConnectionError, redis.TimeoutError) as exc:
            raise RedisUnavailableError(str(exc)) from exc
        except Exception as exc:
            logger.error("bulk capacity confirm failed: %s", exc, exc_info=True)
            raise RedisUnavailableError(str(exc)) from exc

    def release_reservation(self, trunk_id: int, reservation_id: str) -> None:
        now = time.time()
        try:
            client = self._client()
            _, _, release_res, _ = self._scripts(client)
            result = release_res(
                keys=[self._reserved_key(trunk_id)],
                args=[reservation_id, now],
            )
            logger.info(
                "bulk capacity release_reservation trunk_id=%s reservation_id=%s removed=%s reserved=%s",
                trunk_id,
                reservation_id,
                result[0] if result else None,
                result[1] if result and len(result) > 1 else None,
            )
        except Exception as exc:
            logger.error(
                "bulk capacity release_reservation failed trunk_id=%s reservation_id=%s: %s",
                trunk_id,
                reservation_id,
                exc,
                exc_info=True,
            )

    def release_by_call_sid(self, call_sid: str) -> bool:
        """Idempotent active-slot release. Returns True if a slot was released."""
        if not call_sid:
            return False
        now = time.time()
        try:
            client = self._client()
            _, _, _, release_call = self._scripts(client)
            result = release_call(
                keys=[self._call_key(call_sid)],
                args=["bulk:cap:", ":active", ":reserved", now, call_sid],
            )
            removed = int(result[0]) if result else 0
            logger.info(
                "bulk capacity release_by_call_sid call_sid=%s removed=%s active=%s reserved=%s trunk_id=%s",
                call_sid,
                removed,
                result[1] if result and len(result) > 1 else None,
                result[2] if result and len(result) > 2 else None,
                result[3] if result and len(result) > 3 else None,
            )
            if removed:
                self.incr_metric("calls_completed")
            return bool(removed)
        except Exception as exc:
            logger.error(
                "bulk capacity release_by_call_sid failed call_sid=%s: %s",
                call_sid,
                exc,
                exc_info=True,
            )
            return False

    def check_idempotency(self, idempotency_key: str) -> Optional[Dict[str, Any]]:
        """Return stored payload if key already exists (pending or success)."""
        if not idempotency_key:
            return None
        try:
            raw = self._client().get(f"bulk:idem:{idempotency_key}")
            if not raw:
                return None
            import json

            return json.loads(raw)
        except RedisUnavailableError:
            raise
        except (redis.ConnectionError, redis.TimeoutError) as exc:
            raise RedisUnavailableError(str(exc)) from exc
        except Exception as exc:
            logger.error("idempotency check failed: %s", exc)
            raise RedisUnavailableError(str(exc)) from exc

    def claim_idempotency(self, idempotency_key: str, request_id: str, ttl: int = 86400) -> bool:
        """
        Atomically claim an idempotency key (SETNX pending).
        Returns True if claimed, False if key already exists.
        """
        if not idempotency_key:
            return True
        try:
            import json

            return bool(
                self._client().set(
                    f"bulk:idem:{idempotency_key}",
                    json.dumps({"status": "pending", "request_id": request_id}),
                    nx=True,
                    ex=ttl,
                )
            )
        except RedisUnavailableError:
            raise
        except (redis.ConnectionError, redis.TimeoutError) as exc:
            raise RedisUnavailableError(str(exc)) from exc
        except Exception as exc:
            raise RedisUnavailableError(str(exc)) from exc

    def complete_idempotency(
        self, idempotency_key: str, payload: Dict[str, Any], ttl: int = 86400
    ) -> None:
        """Mark idempotency key as successfully completed."""
        if not idempotency_key:
            return
        try:
            import json

            data = dict(payload)
            data["status"] = "success"
            self._client().set(f"bulk:idem:{idempotency_key}", json.dumps(data), ex=ttl)
        except Exception as exc:
            logger.warning("complete_idempotency failed key=%s: %s", idempotency_key, exc)

    def clear_idempotency(self, idempotency_key: str) -> None:
        """Clear pending claim after a failed attempt so the client can retry."""
        if not idempotency_key:
            return
        try:
            self._client().delete(f"bulk:idem:{idempotency_key}")
        except Exception as exc:
            logger.warning("clear_idempotency failed key=%s: %s", idempotency_key, exc)

    def store_idempotency(self, idempotency_key: str, payload: Dict[str, Any], ttl: int = 86400) -> bool:
        """SETNX success record. Returns False if key already existed."""
        if not idempotency_key:
            return True
        try:
            import json

            return bool(
                self._client().set(
                    f"bulk:idem:{idempotency_key}",
                    json.dumps(payload),
                    nx=True,
                    ex=ttl,
                )
            )
        except RedisUnavailableError:
            raise
        except (redis.ConnectionError, redis.TimeoutError) as exc:
            raise RedisUnavailableError(str(exc)) from exc
        except Exception as exc:
            raise RedisUnavailableError(str(exc)) from exc


_capacity_service: Optional[BulkCallCapacityService] = None


def get_bulk_call_capacity_service() -> BulkCallCapacityService:
    global _capacity_service
    if _capacity_service is None:
        _capacity_service = BulkCallCapacityService()
    return _capacity_service
