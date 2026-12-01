"""Prompt template repository."""
import json
import logging
from typing import Any, Dict, Optional

import pymysql

from repositories.db_helper import get_db_connection, return_db_connection

logger = logging.getLogger(__name__)


class PromptRepository:
    def _parse_json(self, raw_value: Any, default: Any):
        if raw_value is None:
            return default
        if isinstance(raw_value, (dict, list)):
            return raw_value
        try:
            return json.loads(raw_value)
        except Exception:
            return default

    def get_prompt(self, prompt_id: str, channel: str = "voice") -> Optional[Dict[str, Any]]:
        if not prompt_id:
            return None
        conn = get_db_connection()
        if not conn:
            return None
        try:
            cursor = conn.cursor(pymysql.cursors.DictCursor)
            cursor.execute(
                """
                SELECT prompt_id, name, channel, system_prompt, runtime_prompt,
                       strict_policy, variables, version, status
                FROM convoxccs_prompt_templates WHERE prompt_id = %s AND status = 'active'
                  AND channel IN (%s, 'any')
                ORDER BY CASE WHEN channel = %s THEN 0 ELSE 1 END, version DESC
                LIMIT 1
                """,
                (prompt_id, channel, channel),
            )
            row = cursor.fetchone()
            if not row:
                return None
            return {
                "prompt_id": row["prompt_id"],
                "name": row.get("name"),
                "channel": row.get("channel"),
                "system_prompt": row.get("system_prompt") or "",
                "runtime_prompt": row.get("runtime_prompt"),
                "strict_policy": row.get("strict_policy"),
                "variables": self._parse_json(row.get("variables"), {}),
                "version": row.get("version"),
            }
        except Exception as exc:
            logger.warning("prompt_templates lookup failed for %s: %s", prompt_id, exc)
            return None
        finally:
            return_db_connection(conn)
