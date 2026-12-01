"""
Inbound call queue and channel management using Redis.

Coordinates max concurrent channels per DID across multiple agent worker
processes. Waiting callers are kept in a FIFO queue until a channel frees up
or the queue timeout expires.
"""

from __future__ import annotations

import logging
import time
from typing import Optional

from services.redis_service import get_redis_service

logger = logging.getLogger(__name__)

_PREFIX = "inbound:queue"

# Atomic: acquire channel if under limit.
_ACQUIRE_SCRIPT = """
local active = redis.call('SCARD', KEYS[1])
if active >= tonumber(ARGV[2]) then
    return 0
end
redis.call('SADD', KEYS[1], ARGV[1])
return 1
"""

# Atomic: only the queue head may acquire when a slot is free.
_DEQUEUE_ACQUIRE_SCRIPT = """
local head = redis.call('LINDEX', KEYS[2], 0)
if head ~= ARGV[1] then
    return 0
end
local active = redis.call('SCARD', KEYS[1])
if active >= tonumber(ARGV[2]) then
    return 0
end
redis.call('LPOP', KEYS[2])
redis.call('SADD', KEYS[1], ARGV[1])
return 1
"""

# Release active slot and remove caller from wait queue if present.
_RELEASE_SCRIPT = """
redis.call('SREM', KEYS[1], ARGV[1])
redis.call('LREM', KEYS[2], 0, ARGV[1])
return 1
"""


def normalize_did_key(did: Optional[str]) -> str:
    digits = "".join(ch for ch in str(did or "") if ch.isdigit())
    return digits or str(did or "unknown").strip() or "unknown"


class InboundQueueService:
  def __init__(self):
      self._redis = get_redis_service()
      self._acquire = self._redis.client.register_script(_ACQUIRE_SCRIPT)
      self._dequeue_acquire = self._redis.client.register_script(_DEQUEUE_ACQUIRE_SCRIPT)
      self._release = self._redis.client.register_script(_RELEASE_SCRIPT)

  def _active_key(self, did: str) -> str:
      return f"{_PREFIX}:{did}:active"

  def _wait_key(self, did: str) -> str:
      return f"{_PREFIX}:{did}:wait"

  def try_acquire_channel(self, did: str, call_sid: str, max_channels: int) -> bool:
      if max_channels < 0:
          return True
      did_key = normalize_did_key(did)
      try:
          result = self._acquire(
              keys=[self._active_key(did_key)],
              args=[call_sid, str(max_channels)],
          )
          acquired = bool(int(result or 0))
          logger.info(
              "Inbound queue acquire did=%s call_sid=%s max=%s acquired=%s",
              did_key,
              call_sid,
              max_channels,
              acquired,
          )
          return acquired
      except Exception as exc:
          logger.warning(
              "Inbound queue acquire failed did=%s call_sid=%s: %s — allowing call",
              did_key,
              call_sid,
              exc,
          )
          return True

  def enqueue(self, did: str, call_sid: str) -> int:
      did_key = normalize_did_key(did)
      wait_key = self._wait_key(did_key)
      try:
          self._redis.client.rpush(wait_key, call_sid)
          position = int(self._redis.client.llen(wait_key) or 0)
          logger.info(
              "Inbound queue enqueue did=%s call_sid=%s position=%s",
              did_key,
              call_sid,
              position,
          )
          return position
      except Exception as exc:
          logger.warning("Inbound queue enqueue failed did=%s: %s", did_key, exc)
          return 0

  def try_acquire_from_queue(self, did: str, call_sid: str, max_channels: int) -> bool:
      did_key = normalize_did_key(did)
      try:
          result = self._dequeue_acquire(
              keys=[self._active_key(did_key), self._wait_key(did_key)],
              args=[call_sid, str(max_channels)],
          )
          acquired = bool(int(result or 0))
          if acquired:
              logger.info(
                  "Inbound queue dequeued did=%s call_sid=%s",
                  did_key,
                  call_sid,
              )
          return acquired
      except Exception as exc:
          logger.warning(
              "Inbound queue dequeue acquire failed did=%s call_sid=%s: %s",
              did_key,
              call_sid,
              exc,
          )
          return False

  def get_queue_position(self, did: str, call_sid: str) -> int:
      did_key = normalize_did_key(did)
      try:
          items = self._redis.client.lrange(self._wait_key(did_key), 0, -1) or []
          for idx, item in enumerate(items):
              if item == call_sid:
                  return idx + 1
      except Exception:
          pass
      return 0

  def waiting_count(self, dids: list) -> int:
      wanted = set()
      for did in dids or []:
          digits = normalize_did_key(did)
          if not digits or digits == "unknown":
              continue
          wanted.add(digits)
          wanted.add(digits.lstrip("0") or digits)
      if not wanted:
          return 0
      total = 0
      seen = set()
      try:
          cursor = 0
          while True:
              cursor, keys = self._redis.client.scan(
                  cursor=cursor,
                  match=f"{_PREFIX}:*:wait",
                  count=200,
              )
              for key in keys or []:
                  raw = key.decode() if isinstance(key, (bytes, bytearray)) else str(key)
                  if raw in seen:
                      continue
                  parts = raw.split(":")
                  did_key = parts[2] if len(parts) >= 4 else ""
                  variants = {did_key, did_key.lstrip("0") or did_key}
                  if not (variants & wanted):
                      continue
                  seen.add(raw)
                  total += int(self._redis.client.llen(raw) or 0)
              if cursor == 0:
                  break
      except Exception as exc:
          logger.warning("Inbound waiting count failed: %s", exc)
      return total

  def get_active_count(self, did: str) -> int:
      did_key = normalize_did_key(did)
      try:
          return int(self._redis.client.scard(self._active_key(did_key)) or 0)
      except Exception:
          return 0

  def release_channel(self, did: str, call_sid: str) -> None:
      did_key = normalize_did_key(did)
      try:
          self._release(
              keys=[self._active_key(did_key), self._wait_key(did_key)],
              args=[call_sid],
          )
          logger.info(
              "Inbound queue release did=%s call_sid=%s active=%s waiting=%s",
              did_key,
              call_sid,
              self.get_active_count(did_key),
              int(self._redis.client.llen(self._wait_key(did_key)) or 0),
          )
      except Exception as exc:
          logger.warning(
              "Inbound queue release failed did=%s call_sid=%s: %s",
              did_key,
              call_sid,
              exc,
          )

  async def wait_for_channel(
      self,
      did: str,
      call_sid: str,
      max_channels: int,
      timeout_seconds: int,
      poll_interval: float = 0.5,
  ) -> bool:
      deadline = time.monotonic() + max(1, int(timeout_seconds))
      while time.monotonic() < deadline:
          import asyncio

          acquired = await asyncio.to_thread(
              self.try_acquire_from_queue, did, call_sid, max_channels
          )
          if acquired:
              return True
          await asyncio.sleep(poll_interval)
      logger.info(
          "Inbound queue timeout did=%s call_sid=%s timeout=%ss",
          normalize_did_key(did),
          call_sid,
          timeout_seconds,
      )
      return False


_inbound_queue_service: Optional[InboundQueueService] = None


def get_inbound_queue_service() -> InboundQueueService:
    global _inbound_queue_service
    if _inbound_queue_service is None:
        _inbound_queue_service = InboundQueueService()
    return _inbound_queue_service
