"""
Redis queue for POST /Calls/bulk-connect async dialing.

Separate from campaign dial_queue / dialer_tick_service.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any, Dict, Optional

from services.redis_service import get_redis_service

logger = logging.getLogger(__name__)

BULK_DIAL_QUEUE_KEY = (os.environ.get("BULK_DIAL_QUEUE_KEY") or "bulk:dial:queue").strip()
BULK_DIAL_PROCESSING_KEY = (
    os.environ.get("BULK_DIAL_PROCESSING_KEY") or "bulk:dial:processing"
).strip()
BULK_DIAL_QUEUE_MAX = int(os.environ.get("BULK_DIAL_QUEUE_MAX", "5000") or 5000)


class BulkDialQueueService:
    def __init__(self) -> None:
        self._redis = get_redis_service()
        self.queue_key = BULK_DIAL_QUEUE_KEY
        self.processing_key = BULK_DIAL_PROCESSING_KEY
        self.max_depth = max(1, BULK_DIAL_QUEUE_MAX)

    def depth(self) -> int:
        try:
            return int(self._redis.get_queue_length(self.queue_key) or 0)
        except Exception:
            return 0

    def processing_depth(self) -> int:
        try:
            return int(self._redis.get_queue_length(self.processing_key) or 0)
        except Exception:
            return 0

    def enqueue(self, job: Dict[str, Any]) -> bool:
        """Push dial job. Returns False if queue full or Redis error."""
        depth = self.depth()
        if depth >= self.max_depth:
            logger.warning(
                "bulk dial queue full depth=%s max=%s", depth, self.max_depth
            )
            return False
        payload = dict(job)
        payload.setdefault("enqueued_at", time.time())
        ok = self._redis.push_to_queue(self.queue_key, payload)
        if ok:
            logger.info(
                "bulk dial enqueued call_sid=%s depth=%s",
                payload.get("call_sid"),
                depth + 1,
            )
        return bool(ok)

    def pop_blocking(self, timeout: int = 1) -> Optional[Dict[str, Any]]:
        """
        Move one job queue -> processing (BRPOPLPUSH) and return parsed job.
        Caller must ack_processing() after dial finishes.
        """
        raw = self._redis.brpoplpush_raw(
            self.queue_key, self.processing_key, timeout=timeout
        )
        if not raw:
            return None
        try:
            import json

            job = json.loads(raw)
            if isinstance(job, dict):
                job["_raw"] = raw if isinstance(raw, str) else raw.decode("utf-8", "replace")
                return job
        except Exception as exc:
            logger.error("bulk dial bad job payload: %s", exc)
            try:
                self._redis.client.lrem(self.processing_key, 1, raw)
            except Exception:
                pass
        return None

    def ack_processing(self, job: Dict[str, Any]) -> None:
        raw = job.get("_raw")
        if not raw:
            return
        try:
            self._redis.client.lrem(self.processing_key, 1, raw)
        except Exception as exc:
            logger.warning("bulk dial ack failed call_sid=%s: %s", job.get("call_sid"), exc)


_bulk_dial_queue: Optional[BulkDialQueueService] = None


def get_bulk_dial_queue_service() -> BulkDialQueueService:
    global _bulk_dial_queue
    if _bulk_dial_queue is None:
        _bulk_dial_queue = BulkDialQueueService()
    return _bulk_dial_queue
