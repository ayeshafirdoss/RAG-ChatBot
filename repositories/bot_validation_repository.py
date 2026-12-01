"""Bot validation rules repository."""
import json
import logging
from typing import Any, Dict, List

import pymysql

from repositories.db_helper import get_db_connection, return_db_connection

logger = logging.getLogger(__name__)


class BotValidationRepository:
    def _parse_json(self, raw_value: Any, default: Any):
        if raw_value is None:
            return default
        if isinstance(raw_value, (dict, list)):
            return raw_value
        try:
            return json.loads(raw_value)
        except Exception:
            return default

    def list_for_bot(self, bot_id: int, trigger_on: str | None = None) -> List[Dict[str, Any]]:
        conn = get_db_connection()
        if not conn:
            return []
        try:
            cursor = conn.cursor(pymysql.cursors.DictCursor)
            params: List[Any] = [bot_id]
            trigger_sql = ""
            if trigger_on:
                trigger_sql = "AND trigger_on = %s"
                params.append(trigger_on)
            cursor.execute(
                f"""
                SELECT rule_name, trigger_on, rule_type, rule_config,
                       on_match, on_match_message, on_match_tool,
                       on_no_match, on_no_match_message, enabled, sort_order
                FROM convoxccs_bot_validations WHERE bot_id = %s AND enabled = 1
                {trigger_sql}
                ORDER BY sort_order ASC, validation_id ASC
                """,
                tuple(params),
            )
            rows = cursor.fetchall() or []
            rules = []
            for row in rows:
                rules.append(
                    {
                        "rule_name": row["rule_name"],
                        "trigger_on": row["trigger_on"],
                        "rule_type": row["rule_type"],
                        "rule_config": self._parse_json(row.get("rule_config"), {}),
                        "on_match": row.get("on_match") or "continue",
                        "on_match_message": row.get("on_match_message"),
                        "on_match_tool": row.get("on_match_tool"),
                        "on_no_match": row.get("on_no_match"),
                        "on_no_match_message": row.get("on_no_match_message"),
                        "enabled": bool(row.get("enabled", 1)),
                        "sort_order": int(row.get("sort_order") or 0),
                    }
                )
            return rules
        except Exception as exc:
            logger.warning("bot_validations lookup failed for bot_id=%s: %s", bot_id, exc)
            return []
        finally:
            return_db_connection(conn)
