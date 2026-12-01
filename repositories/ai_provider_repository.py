import json
import logging
from typing import Any, Dict, List, Optional

from sqlalchemy import text

from repositories.query_builder import get_query_builder, get_sqlalchemy_engine

logger = logging.getLogger(__name__)

_PROVIDER_TYPES = ("stt", "tts", "llm")


class AIProviderRepository:
    def __init__(self):
        self._engine = get_sqlalchemy_engine()
        self._qb = get_query_builder()

    def list_providers(
        self,
        provider_type: Optional[str] = None,
        active_only: bool = True,
    ) -> List[Dict[str, Any]]:
        clauses = []
        params: Dict[str, Any] = {}
        if provider_type:
            clauses.append("provider_type = :provider_type")
            params["provider_type"] = provider_type.strip().lower()
        if active_only:
            clauses.append("status = 'active'")
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = text(
            f"""
            SELECT provider_id, provider_type, provider_key, display_name,
                   models_json, secret_fields_json, status, sort_order
            FROM convoxccs_ai_providers
            {where_sql}
            ORDER BY sort_order ASC, display_name ASC
            """
        )
        try:
            with self._engine.connect() as conn:
                rows = conn.execute(sql, params).fetchall()
            return [self._normalize_row(dict(r._mapping)) for r in rows]
        except Exception as exc:
            logger.error("Error listing AI providers: %s", exc)
            return []

    def get_provider(self, provider_type: str, provider_key: str) -> Optional[Dict[str, Any]]:
        sql = text(
            """
            SELECT provider_id, provider_type, provider_key, display_name,
                   models_json, secret_fields_json, status, sort_order
            FROM convoxccs_ai_providers
            WHERE provider_type = :provider_type AND provider_key = :provider_key
            LIMIT 1
            """
        )
        try:
            with self._engine.connect() as conn:
                row = conn.execute(
                    sql,
                    {
                        "provider_type": provider_type.strip().lower(),
                        "provider_key": provider_key.strip().lower(),
                    },
                ).fetchone()
            return self._normalize_row(dict(row._mapping)) if row else None
        except Exception as exc:
            logger.error("Error fetching provider %s/%s: %s", provider_type, provider_key, exc)
            return None

    def _normalize_row(self, row: Dict[str, Any]) -> Dict[str, Any]:
        for key in ("models_json", "secret_fields_json"):
            raw = row.get(key)
            if isinstance(raw, str):
                try:
                    row[key] = json.loads(raw)
                except Exception:
                    row[key] = []
            elif raw is None:
                row[key] = []
        row["models"] = row.get("models_json") or []
        row["secret_fields"] = row.get("secret_fields_json") or []
        return row
