import asyncio
import json
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import bindparam, text

from repositories.query_builder import get_sqlalchemy_engine

logger = logging.getLogger(__name__)


class RetryQueueRepository:
    """
    DB-backed retry queue (retry_q).

    Key properties:
    - scheduled_time gate: only due items (scheduled_time <= NOW) are eligible
    - concurrency-safe claiming: SELECT ... FOR UPDATE SKIP LOCKED + status=processing
    """

    def __init__(self):
        self.engine = get_sqlalchemy_engine()

    async def enqueue(
        self,
        campaign_id: int,
        client_id: str,
        from_number: str,
        to_number: str,
        websocket_url: str,
        status_callback_url: Optional[str],
        custom_fields: Optional[Dict[str, Any]],
        scheduled_time: datetime,
        max_attempts: int = 3,
        original_call_sid: Optional[str] = None,
    ) -> Optional[int]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._enqueue_sync,
            campaign_id,
            client_id,
            from_number,
            to_number,
            websocket_url,
            status_callback_url,
            custom_fields,
            scheduled_time,
            max_attempts,
            original_call_sid,
        )

    def _enqueue_sync(
        self,
        campaign_id: int,
        client_id: str,
        from_number: str,
        to_number: str,
        websocket_url: str,
        status_callback_url: Optional[str],
        custom_fields: Optional[Dict[str, Any]],
        scheduled_time: datetime,
        max_attempts: int,
        original_call_sid: Optional[str],
    ) -> Optional[int]:
        try:
            payload_cf = json.dumps(custom_fields) if isinstance(custom_fields, (dict, list)) else None
            with self.engine.connect() as conn:
                result = conn.execute(
                    text(
                        """
                        INSERT INTO retry_q
                          (campaign_id, client_id, from_number, to_number, websocket_url, status_callback_url,
                           custom_fields, scheduled_time, max_attempts, original_call_sid)
                        VALUES
                          (:campaign_id, :client_id, :from_number, :to_number, :websocket_url, :status_callback_url,
                           :custom_fields, :scheduled_time, :max_attempts, :original_call_sid)
                        """
                    ),
                    {
                        "campaign_id": int(campaign_id),
                        "client_id": str(client_id),
                        "from_number": str(from_number),
                        "to_number": str(to_number),
                        "websocket_url": str(websocket_url),
                        "status_callback_url": status_callback_url,
                        "custom_fields": payload_cf,
                        "scheduled_time": scheduled_time,
                        "max_attempts": int(max_attempts or 0) if int(max_attempts or 0) > 0 else 3,
                        "original_call_sid": original_call_sid,
                    },
                )
                conn.commit()
                return int(getattr(result, "lastrowid", 0) or 0) or None
        except Exception as e:
            logger.error(f"Error enqueue retry_q: {e}", exc_info=True)
            return None

    async def pop_due_batch_for_campaign(self, campaign_id: int, limit: int) -> List[Dict[str, Any]]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._pop_due_batch_for_campaign_sync, campaign_id, limit)

    def _pop_due_batch_for_campaign_sync(self, campaign_id: int, limit: int) -> List[Dict[str, Any]]:
        limit = max(0, int(limit or 0))
        if limit <= 0:
            return []
        with self.engine.connect() as conn:
            tx = conn.begin()
            try:
                rows = conn.execute(
                    text(
                        """
                        SELECT id, campaign_id, client_id, from_number, to_number, websocket_url, status_callback_url,
                               custom_fields, scheduled_time, attempts, max_attempts, original_call_sid
                        FROM retry_q
                        WHERE campaign_id = :campaign_id
                          AND status = 'pending'
                          AND scheduled_time <= NOW()
                        ORDER BY scheduled_time ASC, id ASC
                        LIMIT :limit
                        FOR UPDATE SKIP LOCKED
                        """
                    ),
                    {"campaign_id": int(campaign_id), "limit": limit},
                ).fetchall()

                items = [dict(r._mapping) for r in rows]
                if not items:
                    tx.commit()
                    return []

                ids = [int(r["id"]) for r in items]
                conn.execute(
                    text(
                        """
                        UPDATE retry_q
                        SET status = 'processing'
                        WHERE id IN :ids
                        """
                    ).bindparams(bindparam("ids", expanding=True)),
                    {"ids": ids},
                )
                tx.commit()

                for it in items:
                    cf = it.get("custom_fields")
                    if cf and isinstance(cf, str):
                        try:
                            it["custom_fields"] = json.loads(cf)
                        except Exception:
                            it["custom_fields"] = None
                return items
            except Exception:
                tx.rollback()
                raise

    async def mark_completed(self, retry_id: int, last_call_sid: Optional[str] = None) -> bool:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._mark_completed_sync, retry_id, last_call_sid)

    def _mark_completed_sync(self, retry_id: int, last_call_sid: Optional[str]) -> bool:
        try:
            with self.engine.connect() as conn:
                conn.execute(
                    text(
                        """
                        UPDATE retry_q
                        SET status='completed',
                            last_call_sid=:last_call_sid,
                            last_attempt_time=NOW(),
                            last_error=NULL
                        WHERE id=:id
                        """
                    ),
                    {"id": int(retry_id), "last_call_sid": last_call_sid},
                )
                conn.commit()
            return True
        except Exception as e:
            logger.error(f"Error mark_completed retry_id={retry_id}: {e}")
            return False

    async def mark_attempt_started(self, retry_id: int, last_call_sid: str) -> bool:
        """
        Mark a retry row as in-flight for an attempt:
        - increments attempts
        - sets last_call_sid and last_attempt_time
        - keeps status='processing'
        """
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._mark_attempt_started_sync, retry_id, last_call_sid)

    def _mark_attempt_started_sync(self, retry_id: int, last_call_sid: str) -> bool:
        try:
            with self.engine.connect() as conn:
                conn.execute(
                    text(
                        """
                        UPDATE retry_q
                        SET attempts = attempts + 1,
                            last_call_sid = :last_call_sid,
                            last_attempt_time = NOW(),
                            last_error = NULL,
                            status = 'processing'
                        WHERE id = :id
                        """
                    ),
                    {"id": int(retry_id), "last_call_sid": str(last_call_sid)},
                )
                conn.commit()
            return True
        except Exception as e:
            logger.error(f"Error mark_attempt_started retry_id={retry_id}: {e}", exc_info=True)
            return False

    async def get_by_last_call_sid(self, last_call_sid: str) -> Optional[Dict[str, Any]]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._get_by_last_call_sid_sync, last_call_sid)

    def _get_by_last_call_sid_sync(self, last_call_sid: str) -> Optional[Dict[str, Any]]:
        try:
            with self.engine.connect() as conn:
                row = conn.execute(
                    text(
                        """
                        SELECT *
                        FROM retry_q
                        WHERE last_call_sid = :sid
                        ORDER BY id DESC
                        LIMIT 1
                        """
                    ),
                    {"sid": str(last_call_sid)},
                ).fetchone()
            return dict(row._mapping) if row else None
        except Exception as e:
            logger.error(f"Error get_by_last_call_sid sid={last_call_sid}: {e}", exc_info=True)
            return None

    async def mark_failed(self, retry_id: int, error_message: str) -> bool:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._mark_failed_sync, retry_id, error_message)

    def _mark_failed_sync(self, retry_id: int, error_message: str) -> bool:
        try:
            with self.engine.connect() as conn:
                conn.execute(
                    text(
                        """
                        UPDATE retry_q
                        SET status='failed',
                            last_error=:last_error,
                            last_attempt_time=NOW()
                        WHERE id=:id
                        """
                    ),
                    {"id": int(retry_id), "last_error": (error_message or "")[:2000]},
                )
                conn.commit()
            return True
        except Exception as e:
            logger.error(f"Error mark_failed retry_id={retry_id}: {e}", exc_info=True)
            return False

    async def delete_retry(self, retry_id: int) -> bool:
        """Hard-delete a retry row (used when the customer answered and no more retries are needed)."""
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._delete_retry_sync, retry_id)

    def _delete_retry_sync(self, retry_id: int) -> bool:
        try:
            with self.engine.connect() as conn:
                conn.execute(
                    text("DELETE FROM retry_q WHERE id = :id"),
                    {"id": int(retry_id)},
                )
                conn.commit()
            return True
        except Exception as e:
            logger.error(f"Error delete_retry retry_id={retry_id}: {e}", exc_info=True)
            return False

    async def reschedule_or_fail(
        self,
        retry_id: int,
        error_message: str,
        scheduled_time: datetime,
        attempts_inc: int = 1,
    ) -> bool:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._reschedule_or_fail_sync,
            retry_id,
            error_message,
            scheduled_time,
            attempts_inc,
        )

    def _reschedule_or_fail_sync(
        self,
        retry_id: int,
        error_message: str,
        scheduled_time: datetime,
        attempts_inc: int,
    ) -> bool:
        try:
            with self.engine.connect() as conn:
                row = conn.execute(
                    text("SELECT attempts, max_attempts FROM retry_q WHERE id=:id LIMIT 1"),
                    {"id": int(retry_id)},
                ).fetchone()
                if not row:
                    conn.commit()
                    return False
                attempts = int(row._mapping.get("attempts") or 0) + int(attempts_inc or 0)
                max_attempts = int(row._mapping.get("max_attempts") or 0) or 3

                new_status = "pending" if attempts < max_attempts else "failed"
                conn.execute(
                    text(
                        """
                        UPDATE retry_q
                        SET status=:status,
                            attempts=:attempts,
                            scheduled_time=:scheduled_time,
                            last_error=:last_error,
                            last_attempt_time=NOW()
                        WHERE id=:id
                        """
                    ),
                    {
                        "id": int(retry_id),
                        "status": new_status,
                        "attempts": attempts,
                        "scheduled_time": scheduled_time,
                        "last_error": (error_message or "")[:2000],
                    },
                )
                conn.commit()
            return True
        except Exception as e:
            logger.error(f"Error reschedule_or_fail retry_id={retry_id}: {e}", exc_info=True)
            return False

    async def has_due_retries(self) -> bool:
        """Fast check: is there ANY retry pending whose scheduled_time is due?"""
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._has_due_retries_sync)

    def _has_due_retries_sync(self) -> bool:
        try:
            with self.engine.connect() as conn:
                row = conn.execute(
                    text(
                        """
                        SELECT 1
                        FROM retry_q
                        WHERE status = 'pending'
                          AND scheduled_time <= NOW()
                        LIMIT 1
                        """
                    )
                ).fetchone()
            return bool(row)
        except Exception as e:
            logger.error(f"Error has_due_retries: {e}", exc_info=True)
            return False

    async def count_due_retries(self) -> int:
        """Count due retries (for metrics/logging)."""
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._count_due_retries_sync)

    def _count_due_retries_sync(self) -> int:
        try:
            with self.engine.connect() as conn:
                row = conn.execute(
                    text(
                        """
                        SELECT COUNT(*) AS cnt
                        FROM retry_q
                        WHERE status = 'pending'
                          AND scheduled_time <= NOW()
                        """
                    )
                ).fetchone()
            return int((row._mapping.get("cnt") if row else 0) or 0)
        except Exception as e:
            logger.error(f"Error count_due_retries: {e}", exc_info=True)
            return 0


