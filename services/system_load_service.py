"""
Lightweight background service that samples system metrics for the dashboard.

The service periodically polls psutil (CPU, memory, root disk) and caches the latest
values. The dashboard reads the cached snapshot so incoming API calls never trigger
expensive system calls.
"""

import asyncio
import logging
import os
import time
from typing import Dict, Optional

try:
    import psutil
except ImportError:  # pragma: no cover
    psutil = None

logger = logging.getLogger(__name__)


class SystemLoadService:
    def __init__(self, interval_secs: int = 5):
        self._interval_secs = max(1, int(interval_secs))
        self._metrics: Dict[str, Optional[float]] = {
            "cpu_percent": None,
            "memory_percent": None,
            "disk_percent": None,
            "updated_at": None,
        }
        self._task: Optional[asyncio.Task] = None
        self._lock = asyncio.Lock()
        self._stopping = False

    async def start(self) -> None:
        if not psutil:
            logger.warning("psutil not installed; system load monitoring disabled")
            return
        if self._task and not self._task.done():
            return
        self._stopping = False
        self._task = asyncio.create_task(self._run())
        logger.info("SystemLoadService started (interval=%ss)", self._interval_secs)

    async def stop(self) -> None:
        if not self._task:
            return
        self._stopping = True
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        logger.info("SystemLoadService stopped")

    async def _run(self) -> None:
        while not self._stopping:
            cpu = psutil.cpu_percent(interval=None)
            mem = psutil.virtual_memory().percent
            disk = psutil.disk_usage(os.getenv("SYSTEM_LOAD_DISK_PATH", "/")).percent
            async with self._lock:
                self._metrics.update(
                    cpu_percent=cpu,
                    memory_percent=mem,
                    disk_percent=disk,
                    updated_at=time.time(),
                )
            await asyncio.sleep(self._interval_secs)

    async def get_metrics(self) -> Dict[str, Optional[float]]:
        async with self._lock:
            return dict(self._metrics)


_SERVICE: Optional[SystemLoadService] = None


def get_system_load_service() -> SystemLoadService:
    global _SERVICE
    if _SERVICE is None:
        interval = int(os.getenv("SYSTEM_LOAD_POLL_INTERVAL_SEC", "5"))
        _SERVICE = SystemLoadService(interval_secs=interval)
    return _SERVICE
