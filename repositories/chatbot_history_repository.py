"""Persist closed chatbot widget sessions to MySQL."""
from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

import pymysql

from repositories.db_helper import get_db_connection, return_db_connection
from services.chatbot_billing import attach_session_billing

logger = logging.getLogger(__name__)

_CREATE_HISTORY_SQL = """
CREATE TABLE IF NOT EXISTS convoxccs_chatbot_history (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    session_id VARCHAR(80) NOT NULL,
    tenant_id VARCHAR(128) NOT NULL,
    bot_id INT NOT NULL,
    bot_name VARCHAR(255) NULL,
    interaction_mode VARCHAR(16) NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'closed',
    transcript JSON NULL,
    turn_count INT NOT NULL DEFAULT 0,
    total_tokens INT NOT NULL DEFAULT 0,
    metrics_json JSON NULL,
    started_at DATETIME NULL,
    ended_at DATETIME NULL,
    llm_model VARCHAR(128) NULL,
    prompt_tokens INT NOT NULL DEFAULT 0,
    completion_tokens INT NOT NULL DEFAULT 0,
    cost_usd DECIMAL(14,8) NOT NULL DEFAULT 0,
    chat_channel VARCHAR(16) NULL,
    query_count INT NOT NULL DEFAULT 0,
    query_rate DECIMAL(12,4) NULL,
    query_amount DECIMAL(14,4) NULL,
    created_datetime DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    modified_datetime DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uq_chatbot_history_session (session_id),
    KEY idx_chatbot_history_tenant_started (tenant_id, started_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""

_BILLING_COLUMNS = (
    "llm_model VARCHAR(128) NULL",
    "prompt_tokens INT NOT NULL DEFAULT 0",
    "completion_tokens INT NOT NULL DEFAULT 0",
    "cost_usd DECIMAL(14,8) NOT NULL DEFAULT 0",
    "chat_channel VARCHAR(16) NULL",
    "query_count INT NOT NULL DEFAULT 0",
    "query_rate DECIMAL(12,4) NULL",
    "query_amount DECIMAL(14,4) NULL",
)


class ChatbotHistoryRepository:
    def __init__(self) -> None:
        self._billing_ready = False

    def ensure_billing_columns(self) -> None:
        if self._billing_ready:
            return
        conn = get_db_connection()
        if not conn:
            return
        try:
            cursor = conn.cursor()
            cursor.execute(_CREATE_HISTORY_SQL)
            for column_sql in _BILLING_COLUMNS:
                name = column_sql.split()[0]
                cursor.execute(
                    """
                    SELECT COUNT(*) AS n
                    FROM information_schema.COLUMNS
                    WHERE TABLE_SCHEMA = DATABASE()
                      AND TABLE_NAME = 'convoxccs_chatbot_history'
                      AND COLUMN_NAME = %s
                    """,
                    (name,),
                )
                row = cursor.fetchone() or {}
                exists = int(row.get("n") or 0)
                if not exists:
                    cursor.execute(
                        f"ALTER TABLE convoxccs_chatbot_history ADD COLUMN {column_sql}"
                    )
            conn.commit()
            self._billing_ready = True
        except Exception as exc:
            logger.error("Failed to ensure chatbot billing columns: %s", exc, exc_info=True)
            try:
                conn.rollback()
            except Exception:
                pass
        finally:
            return_db_connection(conn)

    def insert_closed_session(self, session: Dict[str, Any]) -> bool:
        conn = get_db_connection()
        if not conn:
            return False

        turns: List[Dict[str, Any]] = session.get("turns") or []
        started_at = self._parse_dt(session.get("started_at"))
        ended_at = self._parse_dt(session.get("ended_at")) or datetime.utcnow()
        billing = attach_session_billing(session)
        metrics = session.get("aggregate_metrics") or {}
        self.ensure_billing_columns()

        try:
            cursor = conn.cursor(pymysql.cursors.DictCursor)
            cursor.execute(
                """
                INSERT INTO convoxccs_chatbot_history (
                    session_id, tenant_id, bot_id, bot_name, interaction_mode,
                    status, transcript, turn_count, total_tokens, metrics_json,
                    started_at, ended_at, llm_model, prompt_tokens, completion_tokens,
                    cost_usd, chat_channel, query_count, query_rate, query_amount
                ) VALUES (
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s
                )
                ON DUPLICATE KEY UPDATE
                    status = VALUES(status),
                    transcript = VALUES(transcript),
                    turn_count = VALUES(turn_count),
                    total_tokens = VALUES(total_tokens),
                    metrics_json = VALUES(metrics_json),
                    ended_at = VALUES(ended_at),
                    llm_model = VALUES(llm_model),
                    prompt_tokens = VALUES(prompt_tokens),
                    completion_tokens = VALUES(completion_tokens),
                    cost_usd = VALUES(cost_usd),
                    chat_channel = VALUES(chat_channel),
                    query_count = VALUES(query_count),
                    query_rate = VALUES(query_rate),
                    query_amount = VALUES(query_amount),
                    modified_datetime = CURRENT_TIMESTAMP
                """,
                (
                    session.get("session_id"),
                    session.get("tenant_id"),
                    int(session.get("bot_id") or 0),
                    session.get("bot_name"),
                    session.get("interaction_mode"),
                    session.get("status") or "closed",
                    json.dumps(turns),
                    len(turns),
                    int(billing.get("total_tokens") or session.get("total_tokens") or 0),
                    json.dumps(metrics) if metrics else None,
                    started_at,
                    ended_at,
                    billing.get("model") or None,
                    int(billing.get("prompt_tokens") or 0),
                    int(billing.get("completion_tokens") or 0),
                    float(billing.get("total_cost_usd") or 0),
                    billing.get("channel") or None,
                    int(session.get("query_count") or 0),
                    session.get("query_rate"),
                    session.get("query_amount"),
                ),
            )
            conn.commit()
            return True
        except Exception as exc:
            logger.error("Failed to persist chatbot history session_id=%s: %s", session.get("session_id"), exc, exc_info=True)
            try:
                conn.rollback()
            except Exception:
                pass
            return False
        finally:
            return_db_connection(conn)

    def list_sessions(
        self,
        tenant_id: str,
        *,
        bot_id: Optional[int] = None,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        conn = get_db_connection()
        if not conn:
            return []

        try:
            cursor = conn.cursor(pymysql.cursors.DictCursor)
            sql = """
                SELECT session_id, tenant_id, bot_id, bot_name, interaction_mode,
                       status, turn_count, total_tokens, started_at, ended_at, created_datetime
                FROM convoxccs_chatbot_history
                WHERE tenant_id = %s
            """
            params: List[Any] = [tenant_id]
            if bot_id is not None:
                sql += " AND bot_id = %s"
                params.append(bot_id)
            sql += " ORDER BY started_at DESC LIMIT %s"
            params.append(max(1, min(limit, 200)))

            cursor.execute(sql, tuple(params))
            rows = cursor.fetchall() or []
            for row in rows:
                for key in ("started_at", "ended_at", "created_datetime"):
                    value = row.get(key)
                    if hasattr(value, "isoformat"):
                        row[key] = value.isoformat()
            return rows
        except Exception as exc:
            logger.error("Failed to list chatbot history tenant_id=%s: %s", tenant_id, exc, exc_info=True)
            return []
        finally:
            return_db_connection(conn)

    def list_report(
        self,
        tenant_id: str,
        *,
        bot_id: Optional[int] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        page: int = 1,
        size: int = 20,
    ) -> Dict[str, Any]:
        self.ensure_billing_columns()
        page = max(1, int(page or 1))
        size = max(1, min(int(size or 20), 100))
        offset = (page - 1) * size
        where = "WHERE tenant_id = %s"
        params: List[Any] = [tenant_id]
        if bot_id is not None:
            where += " AND bot_id = %s"
            params.append(int(bot_id))
        if start_date:
            where += " AND started_at >= %s"
            params.append(f"{start_date} 00:00:00")
        if end_date:
            where += " AND started_at < DATE_ADD(%s, INTERVAL 1 DAY)"
            params.append(end_date)

        empty = {
            "records": [],
            "total": 0,
            "page": page,
            "size": size,
            "total_pages": 0,
            "summary": {
                "sessions": 0,
                "turns": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
                "cost_usd": 0.0,
            },
        }
        conn = get_db_connection()
        if not conn:
            return empty
        try:
            cursor = conn.cursor(pymysql.cursors.DictCursor)
            cursor.execute(
                f"""
                SELECT COUNT(*) AS sessions,
                       COALESCE(SUM(turn_count), 0) AS turns,
                       COALESCE(SUM(query_count), 0) AS query_count,
                       COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens,
                       COALESCE(SUM(completion_tokens), 0) AS completion_tokens,
                       COALESCE(SUM(total_tokens), 0) AS total_tokens,
                       COALESCE(SUM(cost_usd), 0) AS cost_usd,
                       COALESCE(SUM(query_amount), 0) AS query_amount
                FROM convoxccs_chatbot_history
                {where}
                """,
                tuple(params),
            )
            summary_row = cursor.fetchone() or {}
            cursor.execute(
                f"""
                SELECT session_id, tenant_id, bot_id, bot_name, interaction_mode,
                       status, turn_count, query_count, query_rate, query_amount,
                       total_tokens, prompt_tokens, completion_tokens,
                       cost_usd, llm_model, chat_channel, started_at, ended_at
                FROM convoxccs_chatbot_history
                {where}
                ORDER BY started_at DESC
                LIMIT %s OFFSET %s
                """,
                tuple(params + [size, offset]),
            )
            rows = [self._public_row(row) for row in (cursor.fetchall() or [])]
            total = int(summary_row.get("sessions") or 0)
            return {
                "records": rows,
                "total": total,
                "page": page,
                "size": size,
                "total_pages": (total + size - 1) // size if total else 0,
                "summary": {
                    "sessions": total,
                    "turns": int(summary_row.get("turns") or 0),
                    "prompt_tokens": int(summary_row.get("prompt_tokens") or 0),
                    "completion_tokens": int(summary_row.get("completion_tokens") or 0),
                    "total_tokens": int(summary_row.get("total_tokens") or 0),
                    "cost_usd": float(summary_row.get("cost_usd") or 0),
                    "query_count": int(summary_row.get("query_count") or 0),
                    "query_amount": float(summary_row.get("query_amount") or 0),
                },
            }
        except Exception as exc:
            logger.error("Failed to list chatbot report tenant_id=%s: %s", tenant_id, exc, exc_info=True)
            return empty
        finally:
            return_db_connection(conn)

    def get_session(self, session_id: str, tenant_id: str) -> Optional[Dict[str, Any]]:
        self.ensure_billing_columns()
        conn = get_db_connection()
        if not conn:
            return None

        try:
            cursor = conn.cursor(pymysql.cursors.DictCursor)
            cursor.execute(
                """
                SELECT session_id, tenant_id, bot_id, bot_name, interaction_mode,
                       status, transcript, turn_count, query_count, query_rate, query_amount,
                       total_tokens, metrics_json,
                       prompt_tokens, completion_tokens, cost_usd, llm_model, chat_channel,
                       started_at, ended_at, created_datetime
                FROM convoxccs_chatbot_history
                WHERE session_id = %s AND tenant_id = %s
                LIMIT 1
                """,
                (session_id, tenant_id),
            )
            row = cursor.fetchone()
            if not row:
                return None
            row["transcript"] = self._parse_json(row.get("transcript"), [])
            row["metrics_json"] = self._parse_json(row.get("metrics_json"), {})
            return self._public_row(row)
        except Exception as exc:
            logger.error("Failed to get chatbot history session_id=%s: %s", session_id, exc, exc_info=True)
            return None
        finally:
            return_db_connection(conn)

    @staticmethod
    def _public_row(row: Dict[str, Any]) -> Dict[str, Any]:
        item = dict(row)
        for key in ("started_at", "ended_at", "created_datetime"):
            value = item.get(key)
            if hasattr(value, "isoformat"):
                item[key] = value.isoformat()
        for key in ("prompt_tokens", "completion_tokens", "turn_count", "total_tokens", "bot_id", "query_count"):
            if key in item and item[key] is not None:
                item[key] = int(item[key] or 0)
        for key in ("cost_usd", "query_rate", "query_amount"):
            if key in item and item[key] is not None:
                item[key] = float(item[key])
        billing = (item.get("metrics_json") or {}).get("billing") if isinstance(item.get("metrics_json"), dict) else None
        if isinstance(billing, dict):
            item["billing"] = billing
        return item

    @staticmethod
    def _parse_json(raw_value: Any, default: Any) -> Any:
        if raw_value is None:
            return default
        if isinstance(raw_value, (dict, list)):
            return raw_value
        try:
            return json.loads(raw_value)
        except Exception:
            return default

    @staticmethod
    def _parse_dt(value: Any) -> Optional[datetime]:
        if value is None:
            return None
        if isinstance(value, datetime):
            return value
        text = str(value).strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1]
        try:
            return datetime.fromisoformat(text)
        except ValueError:
            return None
