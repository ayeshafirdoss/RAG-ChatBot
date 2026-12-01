"""Publishable website keys for public ws-talk (no tenant access token)."""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

from repositories.db_helper import get_db_connection, return_db_connection

logger = logging.getLogger(__name__)

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS convoxccs_ws_talk_embed_keys (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    tenant_id VARCHAR(100) NOT NULL,
    vendor_id INT NULL,
    key_prefix VARCHAR(24) NOT NULL,
    key_hash CHAR(64) NOT NULL,
    label VARCHAR(128) NULL,
    allowed_origins JSON NOT NULL,
    enabled TINYINT(1) NOT NULL DEFAULT 1,
    rate_limit_per_minute INT NOT NULL DEFAULT 5,
    max_concurrent INT NOT NULL DEFAULT 2,
    daily_quota INT NOT NULL DEFAULT 50,
    max_duration_sec INT NOT NULL DEFAULT 300,
    created_datetime DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    modified_datetime DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uq_ws_talk_embed_key_hash (key_hash),
    KEY idx_ws_talk_embed_tenant (tenant_id),
    KEY idx_ws_talk_embed_vendor (tenant_id, vendor_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""


class WsTalkEmbedRepository:
    def __init__(self) -> None:
        self._table_ready = False

    def ensure_table(self) -> None:
        if self._table_ready:
            return
        conn = get_db_connection()
        if not conn:
            raise RuntimeError("Database connection is not available")
        try:
            cursor = conn.cursor()
            cursor.execute(_CREATE_TABLE_SQL)
            # Multi-user fraud controls (safe to re-run).
            for stmt in (
                "ALTER TABLE convoxccs_ws_talk_embed_keys ADD COLUMN signing_secret VARCHAR(128) NULL",
                "ALTER TABLE convoxccs_ws_talk_embed_keys ADD COLUMN require_user_ticket TINYINT(1) NOT NULL DEFAULT 1",
                "ALTER TABLE convoxccs_ws_talk_embed_keys ADD COLUMN per_user_daily_quota INT NOT NULL DEFAULT 5",
                "ALTER TABLE convoxccs_ws_talk_embed_keys ADD COLUMN per_user_concurrent INT NOT NULL DEFAULT 1",
            ):
                try:
                    cursor.execute(stmt)
                except Exception:
                    pass
            conn.commit()
            self._table_ready = True
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            raise
        finally:
            return_db_connection(conn)

    def create(
        self,
        *,
        tenant_id: str,
        vendor_id: Optional[int],
        key_prefix: str,
        key_hash: str,
        label: str,
        allowed_origins: List[str],
        rate_limit_per_minute: int,
        max_concurrent: int,
        daily_quota: int,
        max_duration_sec: int,
        signing_secret: str,
        require_user_ticket: bool = True,
        per_user_daily_quota: int = 5,
        per_user_concurrent: int = 1,
    ) -> Dict[str, Any]:
        self.ensure_table()
        conn = get_db_connection()
        if not conn:
            raise RuntimeError("Database connection is not available")
        try:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO convoxccs_ws_talk_embed_keys (
                    tenant_id, vendor_id, key_prefix, key_hash, label,
                    allowed_origins, enabled, rate_limit_per_minute,
                    max_concurrent, daily_quota, max_duration_sec,
                    signing_secret, require_user_ticket,
                    per_user_daily_quota, per_user_concurrent
                ) VALUES (%s, %s, %s, %s, %s, %s, 1, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    tenant_id,
                    int(vendor_id) if vendor_id is not None else None,
                    key_prefix,
                    key_hash,
                    label or None,
                    json.dumps(allowed_origins),
                    int(rate_limit_per_minute),
                    int(max_concurrent),
                    int(daily_quota),
                    int(max_duration_sec),
                    signing_secret,
                    1 if require_user_ticket else 0,
                    int(per_user_daily_quota),
                    int(per_user_concurrent),
                ),
            )
            conn.commit()
            row_id = int(cursor.lastrowid)
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            raise
        finally:
            return_db_connection(conn)
        return self.get_by_id(row_id, tenant_id) or {"id": row_id}

    def get_by_id(self, key_id: int, tenant_id: str) -> Optional[Dict[str, Any]]:
        self.ensure_table()
        conn = get_db_connection()
        if not conn:
            return None
        try:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT id, tenant_id, vendor_id, key_prefix, label, allowed_origins,
                       enabled, rate_limit_per_minute, max_concurrent, daily_quota,
                       max_duration_sec, require_user_ticket, per_user_daily_quota,
                       per_user_concurrent, created_datetime, modified_datetime
                FROM convoxccs_ws_talk_embed_keys
                WHERE id = %s AND tenant_id = %s
                LIMIT 1
                """,
                (int(key_id), tenant_id),
            )
            row = cursor.fetchone()
            return self._normalize(row, include_secret=False)
        finally:
            return_db_connection(conn)

    def get_by_hash(self, key_hash: str) -> Optional[Dict[str, Any]]:
        self.ensure_table()
        conn = get_db_connection()
        if not conn:
            return None
        try:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT id, tenant_id, vendor_id, key_prefix, key_hash, label, allowed_origins,
                       enabled, rate_limit_per_minute, max_concurrent, daily_quota,
                       max_duration_sec, signing_secret, require_user_ticket,
                       per_user_daily_quota, per_user_concurrent,
                       created_datetime, modified_datetime
                FROM convoxccs_ws_talk_embed_keys
                WHERE key_hash = %s
                LIMIT 1
                """,
                (key_hash,),
            )
            row = cursor.fetchone()
            return self._normalize(row, include_secret=True)
        finally:
            return_db_connection(conn)

    def list_for_tenant(
        self, tenant_id: str, vendor_id: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        self.ensure_table()
        conn = get_db_connection()
        if not conn:
            return []
        try:
            cursor = conn.cursor()
            if vendor_id is not None:
                cursor.execute(
                    """
                    SELECT id, tenant_id, vendor_id, key_prefix, label, allowed_origins,
                           enabled, rate_limit_per_minute, max_concurrent, daily_quota,
                           max_duration_sec, require_user_ticket, per_user_daily_quota,
                           per_user_concurrent, created_datetime, modified_datetime
                    FROM convoxccs_ws_talk_embed_keys
                    WHERE tenant_id = %s AND vendor_id = %s
                    ORDER BY id DESC
                    """,
                    (tenant_id, int(vendor_id)),
                )
            else:
                cursor.execute(
                    """
                    SELECT id, tenant_id, vendor_id, key_prefix, label, allowed_origins,
                           enabled, rate_limit_per_minute, max_concurrent, daily_quota,
                           max_duration_sec, require_user_ticket, per_user_daily_quota,
                           per_user_concurrent, created_datetime, modified_datetime
                    FROM convoxccs_ws_talk_embed_keys
                    WHERE tenant_id = %s
                    ORDER BY id DESC
                    """,
                    (tenant_id,),
                )
            rows = cursor.fetchall() or []
            return [self._normalize(r, include_secret=False) for r in rows if r]
        finally:
            return_db_connection(conn)

    def update(
        self,
        key_id: int,
        tenant_id: str,
        *,
        label: Optional[str] = None,
        allowed_origins: Optional[List[str]] = None,
        enabled: Optional[bool] = None,
        rate_limit_per_minute: Optional[int] = None,
        max_concurrent: Optional[int] = None,
        daily_quota: Optional[int] = None,
        max_duration_sec: Optional[int] = None,
        vendor_id: Optional[int] = None,
        clear_vendor: bool = False,
        require_user_ticket: Optional[bool] = None,
        per_user_daily_quota: Optional[int] = None,
        per_user_concurrent: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        self.ensure_table()
        sets: List[str] = []
        params: List[Any] = []
        if label is not None:
            sets.append("label = %s")
            params.append(label or None)
        if allowed_origins is not None:
            sets.append("allowed_origins = %s")
            params.append(json.dumps(allowed_origins))
        if enabled is not None:
            sets.append("enabled = %s")
            params.append(1 if enabled else 0)
        if rate_limit_per_minute is not None:
            sets.append("rate_limit_per_minute = %s")
            params.append(int(rate_limit_per_minute))
        if max_concurrent is not None:
            sets.append("max_concurrent = %s")
            params.append(int(max_concurrent))
        if daily_quota is not None:
            sets.append("daily_quota = %s")
            params.append(int(daily_quota))
        if max_duration_sec is not None:
            sets.append("max_duration_sec = %s")
            params.append(int(max_duration_sec))
        if require_user_ticket is not None:
            sets.append("require_user_ticket = %s")
            params.append(1 if require_user_ticket else 0)
        if per_user_daily_quota is not None:
            sets.append("per_user_daily_quota = %s")
            params.append(int(per_user_daily_quota))
        if per_user_concurrent is not None:
            sets.append("per_user_concurrent = %s")
            params.append(int(per_user_concurrent))
        if clear_vendor:
            sets.append("vendor_id = NULL")
        elif vendor_id is not None:
            sets.append("vendor_id = %s")
            params.append(int(vendor_id))
        if not sets:
            return self.get_by_id(key_id, tenant_id)
        params.extend([int(key_id), tenant_id])
        conn = get_db_connection()
        if not conn:
            return None
        try:
            cursor = conn.cursor()
            cursor.execute(
                f"UPDATE convoxccs_ws_talk_embed_keys SET {', '.join(sets)} "
                "WHERE id = %s AND tenant_id = %s",
                tuple(params),
            )
            conn.commit()
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            raise
        finally:
            return_db_connection(conn)
        return self.get_by_id(key_id, tenant_id)

    def delete(self, key_id: int, tenant_id: str) -> bool:
        self.ensure_table()
        conn = get_db_connection()
        if not conn:
            return False
        try:
            cursor = conn.cursor()
            cursor.execute(
                "DELETE FROM convoxccs_ws_talk_embed_keys WHERE id = %s AND tenant_id = %s",
                (int(key_id), tenant_id),
            )
            conn.commit()
            return cursor.rowcount > 0
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            raise
        finally:
            return_db_connection(conn)

    def _normalize(
        self, row: Any, *, include_secret: bool = False
    ) -> Optional[Dict[str, Any]]:
        if not row:
            return None
        if not isinstance(row, dict):
            return None
        item = dict(row)
        origins = item.get("allowed_origins")
        if isinstance(origins, str):
            try:
                origins = json.loads(origins)
            except Exception:
                origins = []
        if not isinstance(origins, list):
            origins = []
        item["allowed_origins"] = [str(o) for o in origins]
        item["enabled"] = bool(item.get("enabled"))
        item["require_user_ticket"] = bool(item.get("require_user_ticket", 1))
        item.pop("key_hash", None)
        if not include_secret:
            item.pop("signing_secret", None)
        return item
