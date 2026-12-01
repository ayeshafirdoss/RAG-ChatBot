"""
Bulk-connect dial worker (standalone process).

Consumes Redis queue `bulk:dial:queue` and dials via CallService.
Not the campaign dialer_tick_service.

  python -m services.bulk_dial_worker_service
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import sys
import time
from pathlib import Path
from typing import Any, Dict, Optional

# Ensure project root on path when run as module / systemd
_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from utils.config import apply_servers_to_environ

apply_servers_to_environ()

logging.basicConfig(
    level=getattr(logging, (os.environ.get("LOG_LEVEL") or "INFO").upper(), logging.INFO),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger("bulk_dial_worker")

# Max concurrent dials in this worker (admission-friendly).
BULK_DIAL_WORKER_CONCURRENCY = int(os.environ.get("BULK_DIAL_WORKER_CONCURRENCY", "20") or 20)
BULK_DIAL_WORKER_POP_TIMEOUT = int(os.environ.get("BULK_DIAL_WORKER_POP_TIMEOUT", "2") or 2)


class BulkDialWorker:
    def __init__(self) -> None:
        self._stop = asyncio.Event()
        self._sem = asyncio.Semaphore(max(1, BULK_DIAL_WORKER_CONCURRENCY))
        self._inflight = 0
        self._dialed = 0
        self._failed = 0

    def request_stop(self) -> None:
        self._stop.set()

    async def run(self) -> None:
        from services.bulk_dial_queue_service import get_bulk_dial_queue_service

        queue = get_bulk_dial_queue_service()
        logger.info(
            "bulk dial worker started queue=%s concurrency=%s",
            queue.queue_key,
            BULK_DIAL_WORKER_CONCURRENCY,
        )
        last_metrics = time.time()
        tasks = set()

        while not self._stop.is_set():
            if time.time() - last_metrics >= 30:
                logger.info(
                    "bulk dial worker metrics dialed=%s failed=%s inflight=%s queued=%s processing=%s",
                    self._dialed,
                    self._failed,
                    self._inflight,
                    queue.depth(),
                    queue.processing_depth(),
                )
                last_metrics = time.time()

            # Bound concurrent dials
            if self._inflight >= BULK_DIAL_WORKER_CONCURRENCY:
                await asyncio.sleep(0.05)
                continue

            job = await asyncio.to_thread(
                queue.pop_blocking, BULK_DIAL_WORKER_POP_TIMEOUT
            )
            if not job:
                await asyncio.sleep(0.05)
                continue

            await self._sem.acquire()
            self._inflight += 1
            task = asyncio.create_task(self._handle(job, queue))
            tasks.add(task)
            task.add_done_callback(tasks.discard)

        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        logger.info("bulk dial worker stopped")

    async def _handle(self, job: Dict[str, Any], queue) -> None:
        call_sid = str(job.get("call_sid") or "")
        try:
            await self._dial(job)
            self._dialed += 1
        except Exception as exc:
            self._failed += 1
            logger.error(
                "bulk dial worker failed call_sid=%s: %s",
                call_sid,
                exc,
                exc_info=True,
            )
            try:
                from services.bulk_call_capacity_service import get_bulk_call_capacity_service

                get_bulk_call_capacity_service().release_by_call_sid(call_sid)
                get_bulk_call_capacity_service().incr_metric("setup_failures")
            except Exception:
                pass
        finally:
            try:
                queue.ack_processing(job)
            except Exception:
                pass
            self._inflight = max(0, self._inflight - 1)
            self._sem.release()

    async def _dial(self, job: Dict[str, Any]) -> None:
        from api.dependencies.service_dependencies import get_call_service

        call_service = get_call_service()
        call_sid = str(job.get("call_sid") or "").strip()
        logger.info(
            "bulk dial worker dialing call_sid=%s from=%s to=%s mode=%s",
            call_sid,
            job.get("from_number"),
            job.get("to_number"),
            job.get("mode"),
        )
        await call_service.initiate_call(
            client_id=str(job.get("client_id") or "convox"),
            from_number=str(job.get("from_number") or ""),
            to_number=str(job.get("to_number") or ""),
            websocket_url=str(job.get("websocket_url") or ""),
            status_callback=job.get("status_callback"),
            custom_field=job.get("custom_field"),
            websocket_headers=job.get("websocket_headers"),
            tenant_id=job.get("tenant_id"),
            call_sid=call_sid or None,
            mode=str(job.get("mode") or "livekit"),
            auth_header=job.get("auth_header"),
        )


def main() -> int:
    worker = BulkDialWorker()
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    def _sig(*_args):
        logger.info("signal received, stopping bulk dial worker")
        worker.request_stop()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _sig)
        except NotImplementedError:
            signal.signal(sig, lambda *_: _sig())

    try:
        loop.run_until_complete(worker.run())
    finally:
        loop.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
