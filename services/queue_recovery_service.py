"""
Queue Recovery Service (Redis processing queue safety)

Responsibilities:
- Scan processing queues for active campaigns
- If a mobile_number is still queued (not processing) in DB, requeue it
- If a mobile_number is already processing/completed/failed, remove stale entry from processing list

This is a long-running process meant to be managed by systemd.
"""

import asyncio
import logging
import os
import signal
import time
import json

from repositories.mobile_repository import MobileRepository
from services.redis_service import get_redis_service

logger = logging.getLogger(__name__)


class QueueRecoveryService:
    def __init__(self, poll_interval_sec: float = 5.0):
        self.redis = get_redis_service()
        self.mobile_repo = MobileRepository()
        self.poll_interval_sec = float(poll_interval_sec)
        self._running = False

    async def run(self):
        self._running = True
        logger.info(f"QueueRecoveryService started (poll={self.poll_interval_sec}s)")

        while self._running:
            try:
                active_campaigns = self.redis.get_active_campaigns()
                for cid in active_campaigns:
                    queue_pairs = (
                        (self.redis.get_processing_queue_key(cid), self.redis.get_queue_key(cid)),
                        (
                            self.redis.get_retry_processing_queue_key(cid),
                            self.redis.get_retry_queue_key(cid),
                        ),
                    )
                    for processing_key, queue_key in queue_pairs:
                        raw_items = self.redis.client.lrange(processing_key, 0, -1) or []
                        if not raw_items:
                            continue

                        items = []
                        ids = []
                        for raw in raw_items:
                            try:
                                item = json.loads(raw)
                                mid = int(item.get("mobile_number_id"))
                                items.append((raw, item))
                                ids.append(mid)
                            except Exception:
                                self.redis.lrem(processing_key, raw, count=1)

                        if not ids:
                            continue

                        status_map = await self.mobile_repo.get_statuses_by_ids(ids)
                        for raw, item in items:
                            mid = int(item.get("mobile_number_id"))
                            status = status_map.get(mid)
                            if status in ("processing", "completed", "failed"):
                                self.redis.lrem(processing_key, raw, count=1)
                                continue
                            if item.get("is_retry"):
                                await self.mobile_repo.reset_number_for_retry_requeue(mid)
                            else:
                                await self.mobile_repo.reset_numbers_to_pending([mid])
                            self.redis.lrem(processing_key, raw, count=1)
                            self.redis.rpush_raw(queue_key, raw)

            except Exception as e:
                logger.error(f"Recovery loop error: {e}", exc_info=True)

            await asyncio.sleep(self.poll_interval_sec)

        logger.info("QueueRecoveryService stopped")

    def stop(self):
        self._running = False


def _setup_logging():
    level = os.environ.get("LOG_LEVEL", "INFO").upper()
    log_file = os.environ.get("LOG_FILE")
    handlers = []
    if log_file:
        try:
            from pathlib import Path
            Path(log_file).parent.mkdir(parents=True, exist_ok=True)
            handlers.append(logging.FileHandler(log_file))
        except Exception:
            handlers = []
    handlers.append(logging.StreamHandler())
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        handlers=handlers,
    )


async def _main():
    _setup_logging()
    svc = QueueRecoveryService(
        poll_interval_sec=float(os.environ.get("QUEUE_RECOVERY_POLL_SEC", "5.0") or "5.0"),
    )
    loop = asyncio.get_running_loop()

    def _handle_signal(sig):
        logger.info(f"Received signal {sig}, stopping...")
        svc.stop()

    for s in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(s, lambda s=s: _handle_signal(s))
        except NotImplementedError:
            pass

    await svc.run()


if __name__ == "__main__":
    asyncio.run(_main())
