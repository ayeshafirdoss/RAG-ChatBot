"""Publishable website keys for the external chatbot API."""
from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

import pymysql

from repositories.db_helper import get_db_connection, return_db_connection

logger = logging.getLogger(__name__)

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS convoxccs_chatbot_embed_keys (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    tenant_id VARCHAR(100) NOT NULL,
    bot_id INT NOT NULL,
    key_prefix VARCHAR(24) NOT NULL,
    key_hash CHAR(64) NOT NULL,
    label VARCHAR(128) NULL,
    allowed_origins JSON NOT NULL,
    enabled TINYINT(1) NOT NULL DEFAULT 1,
    rate_limit_per_minute INT NOT NULL DEFAULT 30,
    created_datetime DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    modified_datetime DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uq_chatbot_embed_key_hash (key_hash),
    KEY idx_chatbot_embed_tenant_bot (tenant_id, bot_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""


class ChatbotEmbedRepository:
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
        bot_id: int,
        key_prefix: str,
        key_hash: str,
        label: str,
        allowed_origins: List[str],
        rate_limit_per_minute: int,
    ) -> Dict[str, Any]:
        self.ensure_table()
        conn = get_db_connection()
        if not conn:
            raise RuntimeError("Database connection is not available")
        try:
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO convoxccs_chatbot_embed_keys (
                    tenant_id, bot_id, key_prefix, key_hash, label,
                    allowed_origins, enabled, rate_limit_per_minute
                ) VALUES (%s, %s, %s, %s, %s, %s, 1, %s)
                """,
                (
                    tenant_id,
                    int(bot_id),
                    key_prefix,
                    key_hash,
                    label or None,
                    json.dumps(allowed_origins),
                    int(rate_limit_per_minute),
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
        created = self.get_by_id(row_id, tenant_id)
        if not created:
            raise RuntimeError("Embed key was not saved")
        return created

    def get_by_id(self, key_id: int, tenant_id: str) -> Optional[Dict[str, Any]]:
        self.ensure_table()
        conn = get_db_connection()
        if not conn:
            return None
        try:
            cursor = conn.cursor(pymysql.cursors.DictCursor)
            cursor.execute(
                """
                SELECT id, tenant_id, bot_id, key_prefix, label, allowed_origins,
                       enabled, rate_limit_per_minute, created_datetime, modified_datetime
                FROM convoxccs_chatbot_embed_keys
                WHERE id = %s AND tenant_id = %s
                LIMIT 1
                """,
                (int(key_id), tenant_id),
            )
            return self._row(cursor.fetchone())
        finally:
            return_db_connection(conn)

    def get_by_hash(self, key_hash: str) -> Optional[Dict[str, Any]]:
        self.ensure_table()
        conn = get_db_connection()
        if not conn:
            return None
        try:
            cursor = conn.cursor(pymysql.cursors.DictCursor)
            cursor.execute(
                """
                SELECT id, tenant_id, bot_id, key_prefix, key_hash, label, allowed_origins,
                       enabled, rate_limit_per_minute, created_datetime, modified_datetime
                FROM convoxccs_chatbot_embed_keys
                WHERE key_hash = %s
                LIMIT 1
                """,
                (key_hash,),
            )
            return self._row(cursor.fetchone())
        finally:
            return_db_connection(conn)

    def list_for_tenant(self, tenant_id: str, bot_id: Optional[int] = None) -> List[Dict[str, Any]]:
        self.ensure_table()
        conn = get_db_connection()
        if not conn:
            return []
        try:
            cursor = conn.cursor(pymysql.cursors.DictCursor)
            sql = """
                SELECT id, tenant_id, bot_id, key_prefix, label, allowed_origins,
                       enabled, rate_limit_per_minute, created_datetime, modified_datetime
                FROM convoxccs_chatbot_embed_keys
                WHERE tenant_id = %s
            """
            params: List[Any] = [tenant_id]
            if bot_id is not None:
                sql += " AND bot_id = %s"
                params.append(int(bot_id))
            sql += " ORDER BY id DESC"
            cursor.execute(sql, tuple(params))
            return [row for row in (self._row(item) for item in (cursor.fetchall() or [])) if row]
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
    ) -> Optional[Dict[str, Any]]:
        self.ensure_table()
        sets = []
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
        if not sets:
            return self.get_by_id(key_id, tenant_id)

        conn = get_db_connection()
        if not conn:
            return None
        try:
            cursor = conn.cursor()
            params.extend([int(key_id), tenant_id])
            cursor.execute(
                f"UPDATE convoxccs_chatbot_embed_keys SET {', '.join(sets)} WHERE id = %s AND tenant_id = %s",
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
                "DELETE FROM convoxccs_chatbot_embed_keys WHERE id = %s AND tenant_id = %s",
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

    @staticmethod
    def _row(row: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if not row:
            return None
        origins = row.get("allowed_origins")
        if isinstance(origins, str):
            try:
                origins = json.loads(origins)
            except json.JSONDecodeError:
                origins = []
        if not isinstance(origins, list):
            origins = []
        item = dict(row)
        item.pop("key_hash", None)
        item["allowed_origins"] = [str(origin) for origin in origins]
        item["enabled"] = bool(item.get("enabled"))
        item["bot_id"] = int(item.get("bot_id") or 0)
        item["id"] = int(item.get("id") or 0)
        item["rate_limit_per_minute"] = int(item.get("rate_limit_per_minute") or 30)
        for key in ("created_datetime", "modified_datetime"):
            value = item.get(key)
            if isinstance(value, datetime):
                item[key] = value.isoformat()
        return item
