import logging
from typing import Any, Dict, List, Optional
import json

from repositories.query_builder import get_query_builder, get_sqlalchemy_engine
from repositories.tenant_scope import merge_tenant_values, table_has_column, tenant_filter_clause
from sqlalchemy import text
from utils.datetime_utc import to_utc_iso

logger = logging.getLogger(__name__)

_TABLE = "convoxccs_vendor_configuration"
_VENDOR_OPTIONAL_COLUMNS = (
    "callback_enabled",
    "call_end_api_enabled",
    "call_end_api_url",
    "call_end_api_method",
    "call_end_api_timeout_ms",
    "call_end_api_params",
    "transfer_notify_api_enabled",
    "transfer_notify_api_url",
    "transfer_notify_api_method",
    "transfer_notify_api_timeout_ms",
    "transfer_notify_api_params",
    "ws_failover_enabled",
    "ws_failover_transfer_to",
    "ws_failover_mode",
    "ws_failover_mediantip",
    "ws_failover_on",
    "url_type",
    "resolve_api_url",
    "resolve_api_method",
    "mandatory_params",
    "contact_email",
    "contact_phone",
    "platform_agent_id",
    "mall_enabled",
    "max_channels",
    "max_dids",
)

_JSON_COLUMNS = frozenset(
    {"mandatory_params", "call_end_api_params", "transfer_notify_api_params"}
)

_CALL_END_API_DDL = (
    "ALTER TABLE convoxccs_vendor_configuration "
    "ADD COLUMN call_end_api_enabled TINYINT(1) NOT NULL DEFAULT 0",
    "ALTER TABLE convoxccs_vendor_configuration "
    "ADD COLUMN call_end_api_url TEXT NULL",
    "ALTER TABLE convoxccs_vendor_configuration "
    "ADD COLUMN call_end_api_method ENUM('GET','POST','PUT') NOT NULL DEFAULT 'POST'",
    "ALTER TABLE convoxccs_vendor_configuration "
    "ADD COLUMN call_end_api_timeout_ms INT NOT NULL DEFAULT 10000",
    "ALTER TABLE convoxccs_vendor_configuration "
    "ADD COLUMN call_end_api_params JSON NULL",
)

_TRANSFER_NOTIFY_API_DDL = (
    "ALTER TABLE convoxccs_vendor_configuration "
    "ADD COLUMN transfer_notify_api_enabled TINYINT(1) NOT NULL DEFAULT 0",
    "ALTER TABLE convoxccs_vendor_configuration "
    "ADD COLUMN transfer_notify_api_url TEXT NULL",
    "ALTER TABLE convoxccs_vendor_configuration "
    "ADD COLUMN transfer_notify_api_method ENUM('GET','POST','PUT') NOT NULL DEFAULT 'POST'",
    "ALTER TABLE convoxccs_vendor_configuration "
    "ADD COLUMN transfer_notify_api_timeout_ms INT NOT NULL DEFAULT 10000",
    "ALTER TABLE convoxccs_vendor_configuration "
    "ADD COLUMN transfer_notify_api_params JSON NULL",
)

_WS_FAILOVER_DDL = (
    "ALTER TABLE convoxccs_vendor_configuration "
    "ADD COLUMN ws_failover_enabled TINYINT(1) NOT NULL DEFAULT 0",
    "ALTER TABLE convoxccs_vendor_configuration "
    "ADD COLUMN ws_failover_transfer_to VARCHAR(255) NULL",
    "ALTER TABLE convoxccs_vendor_configuration "
    "ADD COLUMN ws_failover_mode VARCHAR(32) NOT NULL DEFAULT 'cold'",
    "ALTER TABLE convoxccs_vendor_configuration "
    "ADD COLUMN ws_failover_mediantip VARCHAR(255) NULL",
    "ALTER TABLE convoxccs_vendor_configuration "
    "ADD COLUMN ws_failover_on VARCHAR(32) NOT NULL DEFAULT 'both'",
)


def ensure_call_end_api_schema() -> None:
    """Best-effort DDL for call-end API columns (idempotent)."""
    engine = get_sqlalchemy_engine()
    for statement in _CALL_END_API_DDL:
        try:
            with engine.begin() as conn:
                conn.execute(text(statement))
        except Exception as exc:
            message = str(exc).lower()
            if "duplicate column" in message or "already exists" in message:
                continue
            logger.debug("Call-end API schema skipped: %s (%s)", statement, exc)
    table_has_column.cache_clear()


def ensure_transfer_notify_api_schema() -> None:
    """Best-effort DDL for transfer-notify API columns (idempotent)."""
    engine = get_sqlalchemy_engine()
    for statement in _TRANSFER_NOTIFY_API_DDL:
        try:
            with engine.begin() as conn:
                conn.execute(text(statement))
        except Exception as exc:
            message = str(exc).lower()
            if "duplicate column" in message or "already exists" in message:
                continue
            logger.debug("Transfer-notify API schema skipped: %s (%s)", statement, exc)
    table_has_column.cache_clear()


def ensure_ws_failover_schema() -> None:
    """Best-effort DDL for WebSocket failover-to-live-agent columns (idempotent)."""
    engine = get_sqlalchemy_engine()
    for statement in _WS_FAILOVER_DDL:
        try:
            with engine.begin() as conn:
                conn.execute(text(statement))
        except Exception as exc:
            message = str(exc).lower()
            if "duplicate column" in message or "already exists" in message:
                continue
            logger.debug("WS failover schema skipped: %s (%s)", statement, exc)
    table_has_column.cache_clear()


def ensure_vendor_name_unique_per_tenant() -> None:
    """Replace global vendor_name unique with (tenant_id, vendor_name).

    Allows the same vendor name (e.g. kapture) for different tenants.
    """
    engine = get_sqlalchemy_engine()
    try:
        with engine.begin() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT INDEX_NAME
                    FROM information_schema.STATISTICS
                    WHERE TABLE_SCHEMA = DATABASE()
                      AND TABLE_NAME = 'convoxccs_vendor_configuration'
                      AND INDEX_NAME IN ('uk_vendor_name', 'uk_vendor_tenant_name')
                    """
                )
            ).fetchall()
            names = {str(r[0]) for r in rows}
            if "uk_vendor_name" in names:
                conn.execute(text("ALTER TABLE convoxccs_vendor_configuration DROP INDEX uk_vendor_name"))
            if "uk_vendor_tenant_name" not in names:
                conn.execute(
                    text(
                        "ALTER TABLE convoxccs_vendor_configuration "
                        "ADD UNIQUE KEY uk_vendor_tenant_name (tenant_id, vendor_name)"
                    )
                )
    except Exception as exc:
        message = str(exc).lower()
        if "duplicate" in message or "already exists" in message:
            return
        logger.debug("Vendor tenant-name unique schema skipped: %s", exc)


def ensure_vendor_api_schema() -> None:
    ensure_call_end_api_schema()
    ensure_transfer_notify_api_schema()
    ensure_ws_failover_schema()
    ensure_vendor_name_unique_per_tenant()


def _as_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


class VendorRepository:
    _schema_ensured = False

    def __init__(self):
        self._qb = get_query_builder()
        self._engine = get_sqlalchemy_engine()
        if not VendorRepository._schema_ensured:
            try:
                ensure_vendor_api_schema()
            except Exception as exc:
                logger.debug("Vendor API schema ensure at repository init failed: %s", exc)
            VendorRepository._schema_ensured = True

    def _normalize_row(self, row: Dict[str, Any]) -> Dict[str, Any]:
        normalized = dict(row)
        for key in ("created_datetime", "modified_datetime"):
            value = normalized.get(key)
            if value:
                normalized[key] = to_utc_iso(value)
        for json_key in _JSON_COLUMNS:
            raw_params = normalized.get(json_key)
            if isinstance(raw_params, str):
                try:
                    normalized[json_key] = json.loads(raw_params)
                except Exception:
                    pass
        if "callback_enabled" in normalized:
            normalized["callback_enabled"] = _as_bool(normalized.get("callback_enabled"), default=False)
        else:
            normalized["callback_enabled"] = False
        if "call_end_api_enabled" in normalized:
            normalized["call_end_api_enabled"] = _as_bool(
                normalized.get("call_end_api_enabled"), default=False
            )
        else:
            normalized["call_end_api_enabled"] = False
        if "call_end_api_method" in normalized:
            method = str(normalized.get("call_end_api_method") or "POST").strip().upper()
            normalized["call_end_api_method"] = method if method in {"GET", "POST", "PUT"} else "POST"
        if "call_end_api_timeout_ms" in normalized:
            try:
                normalized["call_end_api_timeout_ms"] = int(
                    normalized.get("call_end_api_timeout_ms") or 10000
                )
            except (TypeError, ValueError):
                normalized["call_end_api_timeout_ms"] = 10000
        if "call_end_api_params" not in normalized:
            normalized["call_end_api_params"] = []
        elif not isinstance(normalized.get("call_end_api_params"), list):
            # keep dict form from older data if any
            pass
        if "transfer_notify_api_enabled" in normalized:
            normalized["transfer_notify_api_enabled"] = _as_bool(
                normalized.get("transfer_notify_api_enabled"), default=False
            )
        else:
            normalized["transfer_notify_api_enabled"] = False
        if "transfer_notify_api_method" in normalized:
            method = str(
                normalized.get("transfer_notify_api_method") or "POST"
            ).strip().upper()
            normalized["transfer_notify_api_method"] = (
                method if method in {"GET", "POST", "PUT"} else "POST"
            )
        if "transfer_notify_api_timeout_ms" in normalized:
            try:
                normalized["transfer_notify_api_timeout_ms"] = int(
                    normalized.get("transfer_notify_api_timeout_ms") or 10000
                )
            except (TypeError, ValueError):
                normalized["transfer_notify_api_timeout_ms"] = 10000
        if "transfer_notify_api_params" not in normalized:
            normalized["transfer_notify_api_params"] = []
        elif not isinstance(normalized.get("transfer_notify_api_params"), list):
            pass
        if "ws_failover_enabled" in normalized:
            normalized["ws_failover_enabled"] = _as_bool(
                normalized.get("ws_failover_enabled"), default=False
            )
        else:
            normalized["ws_failover_enabled"] = False
        mode = str(normalized.get("ws_failover_mode") or "cold").strip().lower()
        if mode in {"warm", "warm_transfer", "warm-transfer"}:
            normalized["ws_failover_mode"] = "warm"
        elif mode in {"soft", "auto"}:
            normalized["ws_failover_mode"] = mode
        else:
            normalized["ws_failover_mode"] = "cold"
        on_val = str(normalized.get("ws_failover_on") or "both").strip().lower()
        if on_val not in {"connect_fail", "mid_call_drop", "both"}:
            on_val = "both"
        normalized["ws_failover_on"] = on_val
        if "ws_failover_transfer_to" not in normalized:
            normalized["ws_failover_transfer_to"] = ""
        else:
            normalized["ws_failover_transfer_to"] = str(
                normalized.get("ws_failover_transfer_to") or ""
            ).strip()
        if "ws_failover_mediantip" not in normalized:
            normalized["ws_failover_mediantip"] = ""
        else:
            normalized["ws_failover_mediantip"] = str(
                normalized.get("ws_failover_mediantip") or ""
            ).strip()
        return normalized

    def _vendor_select_columns(self) -> str:
        columns = [
            "v.vendor_id",
            "v.vendor_name",
            "v.websocket_url",
            "v.callback_url",
            "v.status",
            "v.created_datetime",
            "v.modified_datetime",
        ]
        for column in _VENDOR_OPTIONAL_COLUMNS:
            if table_has_column(_TABLE, column):
                columns.append(f"v.{column}")
        return ",\n                    ".join(columns)

    def _tenant_where(self, tenant_id: Optional[str]) -> tuple[str, Dict[str, Any]]:
        if not tenant_id:
            return "", {}
        clause, ok = tenant_filter_clause("v", _TABLE)
        if not ok:
            return "", {}
        return f" AND {clause}", {"tenant_id": tenant_id}

    async def create_vendor(
        self,
        vendor_name: str,
        websocket_url: str,
        callback_url: str,
        status: str = "active",
        tenant_id: Optional[str] = None,
        extra_fields: Optional[Dict[str, Any]] = None,
    ) -> Optional[int]:
        loop = __import__("asyncio").get_event_loop()
        return await loop.run_in_executor(
            None,
            self._create_vendor_sync,
            vendor_name,
            websocket_url,
            callback_url,
            status,
            tenant_id,
            extra_fields or {},
        )

    def _create_vendor_sync(
        self,
        vendor_name: str,
        websocket_url: str,
        callback_url: str,
        status: str,
        tenant_id: Optional[str],
        extra_fields: Optional[Dict[str, Any]] = None,
    ) -> Optional[int]:
        try:
            values = merge_tenant_values(
                {
                    "vendor_name": vendor_name,
                    "websocket_url": websocket_url,
                    "callback_url": callback_url,
                    "status": status,
                },
                tenant_id,
                _TABLE,
            )
            for key, value in (extra_fields or {}).items():
                if value is not None and table_has_column(_TABLE, key):
                    if key in _JSON_COLUMNS and not isinstance(value, str):
                        values[key] = json.dumps(value)
                    else:
                        values[key] = value
            return self._qb.execute_query("insert", _TABLE, values=values)
        except Exception as exc:
            logger.error("Error inserting vendor %s: %s", vendor_name, exc)
            return None

    async def update_vendor(
        self,
        vendor_id: int,
        values: Dict[str, Any],
        tenant_id: Optional[str] = None,
    ) -> bool:
        loop = __import__("asyncio").get_event_loop()
        return await loop.run_in_executor(
            None,
            self._update_vendor_sync,
            vendor_id,
            values,
            tenant_id,
        )

    def _update_vendor_sync(
        self,
        vendor_id: int,
        values: Dict[str, Any],
        tenant_id: Optional[str],
    ) -> bool:
        try:
            if tenant_id and not self._get_vendor_sync(vendor_id, tenant_id):
                return False
            updated = dict(values)
            for json_key in _JSON_COLUMNS:
                if json_key in updated and not isinstance(updated[json_key], str):
                    updated[json_key] = json.dumps(updated[json_key])
            updated["__set_modified_datetime__"] = True
            where = {"vendor_id": vendor_id}
            if tenant_id and table_has_column(_TABLE, "tenant_id"):
                where["tenant_id"] = tenant_id
            rowcount = self._qb.execute_query(
                "update",
                _TABLE,
                values=updated,
                where=where,
            )
            return rowcount > 0
        except Exception as exc:
            logger.error("Error updating vendor %s: %s", vendor_id, exc)
            return False

    async def get_vendor(
        self,
        vendor_id: int,
        tenant_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        loop = __import__("asyncio").get_event_loop()
        return await loop.run_in_executor(None, self._get_vendor_sync, vendor_id, tenant_id)

    def _get_vendor_sync(
        self,
        vendor_id: int,
        tenant_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        try:
            tenant_sql, params = self._tenant_where(tenant_id)
            params["vendor_id"] = vendor_id
            stmt = text(
                f"""
                SELECT
                    {self._vendor_select_columns()}
                FROM {_TABLE} v
                WHERE v.vendor_id = :vendor_id{tenant_sql}
                LIMIT 1
                """
            )
            with self._engine.connect() as conn:
                row = conn.execute(stmt, params).fetchone()
            if not row:
                return None
            return self._normalize_row(dict(row._mapping))
        except Exception as exc:
            logger.error("Error fetching vendor %s: %s", vendor_id, exc)
            return None

    async def get_vendor_by_name(
        self,
        vendor_name: str,
        tenant_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        loop = __import__("asyncio").get_event_loop()
        return await loop.run_in_executor(
            None,
            self._get_vendor_by_name_sync,
            vendor_name,
            tenant_id,
        )

    def _get_vendor_by_name_sync(
        self,
        vendor_name: str,
        tenant_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        try:
            normalized_name = (vendor_name or "").strip()
            if not normalized_name:
                return None
            tenant_sql, params = self._tenant_where(tenant_id)
            params["vendor_name"] = normalized_name
            stmt = text(
                f"""
                SELECT
                    {self._vendor_select_columns()}
                FROM {_TABLE} v
                WHERE LOWER(v.vendor_name) = LOWER(:vendor_name){tenant_sql}
                LIMIT 1
                """
            )
            with self._engine.connect() as conn:
                row = conn.execute(stmt, params).fetchone()
            if not row:
                return None
            return self._normalize_row(dict(row._mapping))
        except Exception as exc:
            logger.error("Error fetching vendor by name %s: %s", vendor_name, exc)
            return None

    async def list_vendors(
        self,
        limit: int = 100,
        status: Optional[str] = None,
        tenant_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        loop = __import__("asyncio").get_event_loop()
        return await loop.run_in_executor(
            None,
            self._list_vendors_sync,
            limit,
            status,
            tenant_id,
        )

    def _list_vendors_sync(
        self,
        limit: int,
        status: Optional[str],
        tenant_id: Optional[str],
    ) -> List[Dict[str, Any]]:
        try:
            where_clauses = []
            params: Dict[str, Any] = {}
            tenant_sql, tenant_params = self._tenant_where(tenant_id)
            if tenant_sql:
                where_clauses.append(tenant_sql.replace(" AND ", "", 1))
                params.update(tenant_params)
            if status:
                where_clauses.append("v.status = :status")
                params["status"] = status
            where_sql = "WHERE " + " AND ".join(where_clauses) if where_clauses else ""
            stmt = text(
                f"""
                SELECT
                    {self._vendor_select_columns()}
                FROM {_TABLE} v
                {where_sql}
                ORDER BY v.vendor_id ASC
                LIMIT :limit
                """
            )
            params["limit"] = max(1, min(1000, limit))
            with self._engine.connect() as conn:
                rows = conn.execute(stmt, params).fetchall()
            return [self._normalize_row(dict(row._mapping)) for row in rows]
        except Exception as exc:
            logger.error("Error listing vendors: %s", exc)
            return []

    async def delete_vendor(
        self,
        vendor_id: int,
        tenant_id: Optional[str] = None,
    ) -> bool:
        loop = __import__("asyncio").get_event_loop()
        return await loop.run_in_executor(None, self._delete_vendor_sync, vendor_id, tenant_id)

    def _delete_vendor_sync(self, vendor_id: int, tenant_id: Optional[str]) -> bool:
        try:
            if tenant_id and not self._get_vendor_sync(vendor_id, tenant_id):
                return False
            where = {"vendor_id": vendor_id}
            if tenant_id and table_has_column(_TABLE, "tenant_id"):
                where["tenant_id"] = tenant_id
            rowcount = self._qb.execute_query("delete", _TABLE, where=where)
            return rowcount > 0
        except Exception as exc:
            logger.error("Error deleting vendor %s: %s", vendor_id, exc)
            return False
