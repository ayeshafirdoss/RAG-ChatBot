"""Persist and query SMS / OTP notification attempts."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import text

from repositories.query_builder import get_sqlalchemy_engine
from utils.datetime_utc import to_utc_iso

logger = logging.getLogger(__name__)

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS convoxccs_sms_notification_logs (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    phone_number VARCHAR(32) NOT NULL,
    message_type VARCHAR(50) NOT NULL DEFAULT 'OTP',
    provider VARCHAR(50) NOT NULL DEFAULT 'telsp',
    outcome VARCHAR(20) NOT NULL,
    success TINYINT(1) NOT NULL DEFAULT 0,
    error_message VARCHAR(512) NULL,
    error_category VARCHAR(64) NULL,
    http_status INT NULL,
    provider_code VARCHAR(32) NULL,
    provider_req_id VARCHAR(128) NULL,
    provider_response TEXT NULL,
    account_id VARCHAR(100) NULL,
    user_key VARCHAR(128) NULL,
    tenant_id VARCHAR(100) NULL,
    created_datetime DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_sms_created (created_datetime),
    INDEX idx_sms_phone (phone_number),
    INDEX idx_sms_outcome (outcome),
    INDEX idx_sms_tenant (tenant_id),
    INDEX idx_sms_account (account_id),
    INDEX idx_sms_success (success)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""


class SmsLogRepository:
    def __init__(self):
        self.engine = get_sqlalchemy_engine()
        self._table_ready = False

    def _ensure_table_sync(self) -> None:
        if self._table_ready:
            return
        try:
            with self.engine.begin() as conn:
                conn.execute(text(_CREATE_TABLE_SQL))
            self._table_ready = True
        except Exception as e:
            logger.error("Failed to ensure sms_notification_logs table: %s", e, exc_info=True)
            raise

    def insert_log_sync(self, entry: Dict[str, Any]) -> Optional[int]:
        try:
            self._ensure_table_sync()
            sql = text(
                """
                INSERT INTO convoxccs_sms_notification_logs (
                    phone_number, message_type, provider, outcome, success,
                    error_message, error_category, http_status, provider_code,
                    provider_req_id, provider_response, account_id, user_key, tenant_id
                ) VALUES (
                    :phone_number, :message_type, :provider, :outcome, :success,
                    :error_message, :error_category, :http_status, :provider_code,
                    :provider_req_id, :provider_response, :account_id, :user_key, :tenant_id
                )
                """
            )
            params = {
                "phone_number": (entry.get("phone_number") or "")[:32],
                "message_type": (entry.get("message_type") or "OTP")[:50],
                "provider": (entry.get("provider") or "telsp")[:50],
                "outcome": (entry.get("outcome") or ("success" if entry.get("success") else "error"))[:20],
                "success": 1 if entry.get("success") else 0,
                "error_message": (entry.get("error_message") or None),
                "error_category": (entry.get("error_category") or None),
                "http_status": entry.get("http_status"),
                "provider_code": (entry.get("provider_code") or None),
                "provider_req_id": (entry.get("provider_req_id") or None),
                "provider_response": entry.get("provider_response"),
                "account_id": entry.get("account_id"),
                "user_key": entry.get("user_key"),
                "tenant_id": entry.get("tenant_id"),
            }
            if params["error_message"] is not None:
                params["error_message"] = str(params["error_message"])[:512]
            if params["error_category"] is not None:
                params["error_category"] = str(params["error_category"])[:64]
            if params["provider_code"] is not None:
                params["provider_code"] = str(params["provider_code"])[:32]
            if params["provider_req_id"] is not None:
                params["provider_req_id"] = str(params["provider_req_id"])[:128]
            if params["provider_response"] is not None:
                params["provider_response"] = str(params["provider_response"])[:4000]
            if params["account_id"] is not None:
                params["account_id"] = str(params["account_id"])[:100]
            if params["user_key"] is not None:
                params["user_key"] = str(params["user_key"])[:128]
            if params["tenant_id"] is not None:
                params["tenant_id"] = str(params["tenant_id"])[:100]

            with self.engine.begin() as conn:
                result = conn.execute(sql, params)
                return int(result.lastrowid) if result.lastrowid else None
        except Exception as e:
            logger.error("Failed to insert SMS log: %s", e, exc_info=True)
            return None

    async def insert_log(self, entry: Dict[str, Any]) -> Optional[int]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.insert_log_sync, entry)

    def _get_sms_logs_sync(
        self,
        page: int,
        size: int,
        start_date: Optional[str],
        end_date: Optional[str],
        phone_number: Optional[str],
        outcome: Optional[str],
        message_type: Optional[str],
        provider_code: Optional[str],
        account_id: Optional[str],
        tenant_id: Optional[str],
    ) -> Tuple[List[Dict[str, Any]], int, Dict[str, int]]:
        try:
            self._ensure_table_sync()
            page = max(1, int(page or 1))
            size = max(1, min(100, int(size or 10)))
            offset = (page - 1) * size

            where_parts: List[str] = []
            params: Dict[str, Any] = {}

            if start_date:
                dt = datetime.strptime(start_date, "%Y-%m-%d")
                where_parts.append("created_datetime >= :start_dt")
                params["start_dt"] = dt

            if end_date:
                dt = datetime.strptime(end_date, "%Y-%m-%d") + timedelta(days=1)
                where_parts.append("created_datetime < :end_dt")
                params["end_dt"] = dt

            if phone_number:
                where_parts.append("phone_number LIKE :phone_like")
                params["phone_like"] = f"%{str(phone_number).strip()}%"

            if outcome:
                key = str(outcome).strip().lower()
                if key in ("success", "error"):
                    where_parts.append("outcome = :outcome")
                    params["outcome"] = key
                elif key == "failed":
                    where_parts.append("outcome = :outcome")
                    params["outcome"] = "error"

            if message_type:
                where_parts.append("message_type = :message_type")
                params["message_type"] = str(message_type).strip()[:50]

            if provider_code:
                where_parts.append("provider_code = :provider_code")
                params["provider_code"] = str(provider_code).strip()[:32]

            if account_id:
                where_parts.append("account_id = :account_id")
                params["account_id"] = str(account_id).strip()[:100]

            # SMS OTP is primarily a shared website path; list all matching
            # attempts for authenticated admins. tenant_id is stored for audit only.
            _ = tenant_id

            where_sql = f"WHERE {' AND '.join(where_parts)}" if where_parts else ""

            count_sql = text(f"SELECT COUNT(*) AS cnt FROM convoxccs_sms_notification_logs {where_sql}")
            stats_sql = text(
                f"""
                SELECT
                    COUNT(*) AS total,
                    COALESCE(SUM(CASE WHEN success = 1 THEN 1 ELSE 0 END), 0) AS success_count,
                    COALESCE(SUM(CASE WHEN success = 0 THEN 1 ELSE 0 END), 0) AS error_count
                FROM convoxccs_sms_notification_logs
                {where_sql}
                """
            )
            list_sql = text(
                f"""
                SELECT
                    id, phone_number, message_type, provider, outcome, success,
                    error_message, error_category, http_status, provider_code,
                    provider_req_id, provider_response, account_id, user_key,
                    tenant_id, created_datetime
                FROM convoxccs_sms_notification_logs
                {where_sql}
                ORDER BY created_datetime DESC, id DESC
                LIMIT :limit_n OFFSET :offset_n
                """
            )
            params["limit_n"] = size
            params["offset_n"] = offset

            with self.engine.connect() as conn:
                total = int(conn.execute(count_sql, params).scalar() or 0)
                stats_row = conn.execute(stats_sql, params).mappings().first() or {}
                rows = conn.execute(list_sql, params).mappings().all()

            records = []
            for row in rows:
                item = dict(row)
                if item.get("created_datetime") is not None:
                    item["created_datetime"] = to_utc_iso(item["created_datetime"])
                item["success"] = bool(item.get("success"))
                records.append(item)

            summary = {
                "total": int(stats_row.get("total") or total or 0),
                "success_count": int(stats_row.get("success_count") or 0),
                "error_count": int(stats_row.get("error_count") or 0),
            }
            return records, total, summary
        except Exception as e:
            logger.error("Failed to query SMS logs: %s", e, exc_info=True)
            return [], 0, {"total": 0, "success_count": 0, "error_count": 0}

    async def get_sms_logs(
        self,
        page: int = 1,
        size: int = 10,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        phone_number: Optional[str] = None,
        outcome: Optional[str] = None,
        message_type: Optional[str] = None,
        provider_code: Optional[str] = None,
        account_id: Optional[str] = None,
        tenant_id: Optional[str] = None,
    ) -> Tuple[List[Dict[str, Any]], int, Dict[str, int]]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._get_sms_logs_sync,
            page,
            size,
            start_date,
            end_date,
            phone_number,
            outcome,
            message_type,
            provider_code,
            account_id,
            tenant_id,
        )

    def get_log_by_id_sync(self, log_id: int) -> Optional[Dict[str, Any]]:
        try:
            self._ensure_table_sync()
            sql = text(
                """
                SELECT
                    id, phone_number, message_type, provider, outcome, success,
                    error_message, error_category, http_status, provider_code,
                    provider_req_id, provider_response, account_id, user_key,
                    tenant_id, created_datetime
                FROM convoxccs_sms_notification_logs
                WHERE id = :id
                LIMIT 1
                """
            )
            with self.engine.connect() as conn:
                row = conn.execute(sql, {"id": int(log_id)}).mappings().first()
            if not row:
                return None
            item = dict(row)
            if item.get("created_datetime") is not None:
                item["created_datetime"] = to_utc_iso(item["created_datetime"])
            item["success"] = bool(item.get("success"))
            return item
        except Exception as e:
            logger.error("Failed to get SMS log %s: %s", log_id, e, exc_info=True)
            return None

    async def get_log_by_id(self, log_id: int) -> Optional[Dict[str, Any]]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.get_log_by_id_sync, log_id)


_sms_log_repo: Optional[SmsLogRepository] = None


def get_sms_log_repository() -> SmsLogRepository:
    global _sms_log_repo
    if _sms_log_repo is None:
        _sms_log_repo = SmsLogRepository()
    return _sms_log_repo
