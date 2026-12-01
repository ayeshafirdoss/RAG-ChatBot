import asyncio
import logging
from typing import Optional

from repositories.db_helper import get_db_connection, return_db_connection
from services.redis_service import get_redis_service

logger = logging.getLogger(__name__)


class MetricsRepository:
    async def get_active_calls_count(self, tenant_id: Optional[str] = None) -> int:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._get_active_calls_count_sync, tenant_id)

    def _get_active_calls_count_sync(self, tenant_id: Optional[str] = None) -> int:
        # Primary path: Redis counter (fast, no DB load for 1s polling).
        try:
            redis_service = get_redis_service()
            redis_count = redis_service.get_live_calls_count()
            if redis_count is not None:
                return int(redis_count)
        except Exception as e:
            logger.warning(f"Redis live calls counter unavailable, fallback to DB: {e}")

        # Fallback path: DB count, then re-seed Redis counter.
        conn = get_db_connection()
        if not conn:
            return 0
        try:
            # Pooled connections run with autocommit=False; reset any prior transaction
            # snapshot so COUNT(*) reflects latest committed rows.
            try:
                conn.rollback()
            except Exception:
                pass
            cursor = conn.cursor()
            if tenant_id:
                cursor.execute(
                    "SELECT COUNT(*) AS cnt FROM convoxccs_live_calls WHERE tenant_id = %s",
                    (tenant_id,),
                )
            else:
                cursor.execute("SELECT COUNT(*) AS cnt FROM convoxccs_live_calls")
            row = cursor.fetchone()
            count = int(row.get("cnt") or 0) if isinstance(row, dict) else int(row[0] if row else 0)
            try:
                get_redis_service().set_live_calls_count(count)
            except Exception:
                pass
            return count
        except Exception as e:
            logger.error(f"Error counting live_calls: {e}")
            return 0
        finally:
            return_db_connection(conn)

    async def get_queue_size(self) -> int:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._get_queue_size_sync)

    def _get_queue_size_sync(self) -> int:
        try:
            redis_service = get_redis_service()
            campaign_ids = redis_service.get_active_campaigns()
            total = 0
            for cid in campaign_ids:
                total += int(redis_service.get_queue_length(redis_service.get_queue_key(cid)) or 0)
            return total
        except Exception as e:
            logger.error(f"Error counting redis queues: {e}")
            return 0
