"""List schedule service for dialer runtime checks."""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, Optional

from repositories.mobile_list_repository import MobileListRepository
from utils.list_schedule import is_list_row_dialable

logger = logging.getLogger(__name__)

_list_schedule_service: Optional["ListScheduleService"] = None


class ListScheduleService:
    def __init__(self, cache_ttl_sec: float = 30.0):
        self.list_repo = MobileListRepository()
        self.cache_ttl_sec = float(cache_ttl_sec)
        self._cache: Dict[int, Dict[str, Any]] = {}

    async def is_list_dialable(self, list_id: Optional[int]) -> bool:
        if not list_id:
            return True
        row = await self._get_list_cached(int(list_id))
        # If list row is missing (deleted), do NOT allow new calls.
        if not row:
            return False
        return is_list_row_dialable(row)

    async def _get_list_cached(self, list_id: int) -> Optional[Dict[str, Any]]:
        now = time.time()
        cached = self._cache.get(list_id)
        if cached and (now - float(cached.get("_cached_at") or 0)) < self.cache_ttl_sec:
            return cached
        row = await self.list_repo.get_list(list_id)
        if row:
            row = dict(row)
            row["_cached_at"] = now
            self._cache[list_id] = row
        else:
            # Ensure deleted lists don't remain dialable via stale cache.
            self._cache.pop(list_id, None)
        return row

    def invalidate_list(self, list_id: int) -> None:
        """Drop cached list row (used when list is updated/deleted)."""
        try:
            self._cache.pop(int(list_id), None)
        except Exception:
            pass


def get_list_schedule_service() -> ListScheduleService:
    global _list_schedule_service
    if _list_schedule_service is None:
        _list_schedule_service = ListScheduleService()
    return _list_schedule_service
