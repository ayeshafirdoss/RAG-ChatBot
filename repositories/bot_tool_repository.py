"""Bot tools repository."""
import json
import logging
from typing import Any, Dict, List

import pymysql

from repositories.db_helper import get_db_connection, return_db_connection

logger = logging.getLogger(__name__)


class BotToolRepository:
    def _parse_json(self, raw_value: Any, default: Any):
        if raw_value is None:
            return default
        if isinstance(raw_value, (dict, list)):
            return raw_value
        try:
            return json.loads(raw_value)
        except Exception:
            return default

    def list_for_bot(self, bot_id: int) -> List[Dict[str, Any]]:
        conn = get_db_connection()
        if not conn:
            return []
        try:
            cursor = conn.cursor(pymysql.cursors.DictCursor)
            cursor.execute(
                """
                SELECT tool_name, description, parameters_schema, handler_type,
                       handler_config, enabled, sort_order
                FROM convoxccs_bot_tools WHERE bot_id = %s AND enabled = 1
                ORDER BY sort_order ASC, tool_id ASC
                """,
                (bot_id,),
            )
            rows = cursor.fetchall() or []
            tools = []
            for row in rows:
                tools.append(
                    {
                        "tool_name": row["tool_name"],
                        "description": row.get("description") or "",
                        "parameters_schema": self._parse_json(
                            row.get("parameters_schema"), {"type": "object", "properties": {}}
                        ),
                        "handler_type": row.get("handler_type") or "builtin",
                        "handler_config": self._parse_json(row.get("handler_config"), {}),
                        "enabled": bool(row.get("enabled", 1)),
                    }
                )
            return tools
        except Exception as exc:
            logger.warning("bot_tools lookup failed for bot_id=%s: %s", bot_id, exc)
            return []
        finally:
            return_db_connection(conn)
