# import json
# import logging
# import re
# from typing import Any, Dict, List, Optional

# from repositories.query_builder import get_query_builder, get_sqlalchemy_engine
# from sqlalchemy import text

# logger = logging.getLogger(__name__)


# def _serialize_did_numbers(value: Optional[Any]) -> Optional[str]:
#     if value is None:
#         return None
#     if isinstance(value, str):
#         parts = re.split(r"[\n,;]+", value)
#     elif isinstance(value, list):
#         parts = [str(x) for x in value]
#     else:
#         parts = [str(value)]
#     cleaned = [p.strip() for p in parts if p and p.strip()]
#     if not cleaned:
#         return None
#     try:
#         return json.dumps(cleaned)
#     except Exception as exc:
#         logger.warning("Failed to encode DID numbers %s: %s", cleaned, exc)
#         return None


# def _deserialize_did_numbers(value: Optional[str]) -> List[str]:
#     if not value:
#         return []
#     value = value.strip()
#     try:
#         parsed = json.loads(value)
#         if isinstance(parsed, list):
#             return [str(x) for x in parsed if str(x).strip()]
#     except Exception:
#         pass
#     parts = re.split(r"[\n,;]+", value)
#     return [p.strip() for p in parts if p.strip()]


# def _normalize_did(value: Optional[str]) -> str:
#     if not value:
#         return ""
#     return "".join(ch for ch in str(value) if ch.isdigit())


# def _did_matches(candidate: str, did: str) -> bool:
#     cand = _normalize_did(candidate)
#     target = _normalize_did(did)
#     if not cand or not target:
#         return False
#     if cand == target:
#         return True
#     if len(cand) >= 10 and len(target) >= 10 and cand[-10:] == target[-10:]:
#         return True
#     return False


# _TRUNK_SELECT_COLUMNS = """
#     trunk_id,
#     trunk_name,
#     mediant_server_ip,
#     channels,
#     did_numbers,
#     service_provider,
#     status,
#     transport,
#     route_type,
#     vendor_id,
#     websocket_url,
#     callback_url,
#     created_datetime,
#     modified_datetime
# """


# class TrunkRepository:
#     def __init__(self):
#         self._qb = get_query_builder()
#         self._engine = get_sqlalchemy_engine()

#     def _normalize_row(self, row: Dict[str, Any]) -> Dict[str, Any]:
#         normalized = dict(row)
#         for key in ("created_datetime", "modified_datetime"):
#             value = normalized.get(key)
#             if value and hasattr(value, "isoformat"):
#                 normalized[key] = value.isoformat()
#         normalized["did_numbers"] = _deserialize_did_numbers(normalized.get("did_numbers"))
#         return normalized

#     async def create_trunk(
#         self,
#         trunk_name: str,
#         mediant_server_ip: str,
#         channels: int = 1,
#         did_numbers: Optional[Any] = None,
#         service_provider: Optional[str] = None,
#         status: str = "active",
#         transport: str = "udp",
#         route_type: str = "inbound",
#         vendor_id: Optional[int] = None,
#         websocket_url: Optional[str] = None,
#         callback_url: Optional[str] = None,
#     ) -> Optional[int]:
#         loop = __import__("asyncio").get_event_loop()
#         return await loop.run_in_executor(
#             None,
#             self._create_trunk_sync,
#             trunk_name,
#             mediant_server_ip,
#             channels,
#             did_numbers,
#             service_provider,
#             status,
#             transport,
#             route_type,
#             vendor_id,
#             websocket_url,
#             callback_url,
#         )

#     def _create_trunk_sync(
#         self,
#         trunk_name: str,
#         mediant_server_ip: str,
#         channels: int,
#         did_numbers: Optional[Any],
#         service_provider: Optional[str],
#         status: str,
#         transport: str,
#         route_type: str,
#         vendor_id: Optional[int],
#         websocket_url: Optional[str],
#         callback_url: Optional[str],
#     ) -> Optional[int]:
#         try:
#             values = {
#                 "trunk_name": trunk_name,
#                 "mediant_server_ip": mediant_server_ip,
#                 "channels": channels,
#                 "service_provider": service_provider,
#                 "status": status,
#                 "transport": transport,
#                 "route_type": route_type,
#             }
#             if vendor_id is not None:
#                 values["vendor_id"] = vendor_id
#             if websocket_url:
#                 values["websocket_url"] = websocket_url
#             if callback_url:
#                 values["callback_url"] = callback_url
#             serialized = _serialize_did_numbers(did_numbers)
#             if serialized:
#                 values["did_numbers"] = serialized
#             return self._qb.execute_query("insert", "trunks", values=values)
#         except Exception as exc:
#             logger.error("Error inserting trunk %s: %s", trunk_name, exc)
#             return None

#     async def update_trunk(self, trunk_id: int, values: Dict[str, Any]) -> bool:
#         loop = __import__("asyncio").get_event_loop()
#         return await loop.run_in_executor(
#             None,
#             self._update_trunk_sync,
#             trunk_id,
#             values,
#         )

#     def _update_trunk_sync(self, trunk_id: int, values: Dict[str, Any]) -> bool:
#         try:
#             updated = dict(values)
#             if "did_numbers" in updated:
#                 serialized = _serialize_did_numbers(updated.get("did_numbers"))
#                 if serialized is None:
#                     updated.pop("did_numbers", None)
#                 else:
#                     updated["did_numbers"] = serialized
#             updated["__set_modified_datetime__"] = True
#             rowcount = self._qb.execute_query(
#                 "update",
#                 "trunks",
#                 values=updated,
#                 where={"trunk_id": trunk_id},
#             )
#             return rowcount > 0
#         except Exception as exc:
#             logger.error("Error updating trunk %s: %s", trunk_id, exc)
#             return False

#     async def get_trunk(self, trunk_id: int) -> Optional[Dict[str, Any]]:
#         loop = __import__("asyncio").get_event_loop()
#         return await loop.run_in_executor(
#             None,
#             self._get_trunk_sync,
#             trunk_id,
#         )

#     def _get_trunk_sync(self, trunk_id: int) -> Optional[Dict[str, Any]]:
#         try:
#             stmt = text(
#                 f"""
#                 SELECT
#                     {_TRUNK_SELECT_COLUMNS}
#                 FROM convoxccs_trunks
#                 WHERE trunk_id = :trunk_id
#                 LIMIT 1
#                 """
#             )
#             with self._engine.connect() as conn:
#                 row = conn.execute(stmt, {"trunk_id": trunk_id}).fetchone()
#             if not row:
#                 return None
#             return self._normalize_row(dict(row._mapping))
#         except Exception as exc:
#             logger.error("Error fetching trunk %s: %s", trunk_id, exc)
#             return None

#     async def list_trunks(
#         self,
#         limit: int = 100,
#         status: Optional[str] = None,
#         service_provider: Optional[str] = None,
#         transport: Optional[str] = None,
#         route_type: Optional[str] = None,
#     ) -> List[Dict[str, Any]]:
#         loop = __import__("asyncio").get_event_loop()
#         return await loop.run_in_executor(
#             None,
#             self._list_trunks_sync,
#             limit,
#             status,
#             service_provider,
#             transport,
#             route_type,
#         )

#     def _list_trunks_sync(
#         self,
#         limit: int,
#         status: Optional[str],
#         service_provider: Optional[str],
#         transport: Optional[str],
#         route_type: Optional[str],
#     ) -> List[Dict[str, Any]]:
#         try:
#             where_clauses = []
#             params: Dict[str, Any] = {}
#             if status:
#                 where_clauses.append("status = :status")
#                 params["status"] = status
#             if service_provider:
#                 where_clauses.append("service_provider = :service_provider")
#                 params["service_provider"] = service_provider
#             if transport:
#                 where_clauses.append("transport = :transport")
#                 params["transport"] = transport
#             if route_type:
#                 where_clauses.append("route_type = :route_type")
#                 params["route_type"] = route_type
#             where_sql = "WHERE " + " AND ".join(where_clauses) if where_clauses else ""
#             stmt = text(
#                 f"""
#                 SELECT
#                     {_TRUNK_SELECT_COLUMNS}
#                 FROM convoxccs_trunks
#                 {where_sql}
#                 ORDER BY trunk_id ASC
#                 LIMIT :limit
#                 """
#             )
#             params["limit"] = max(1, min(1000, limit))
#             with self._engine.connect() as conn:
#                 rows = conn.execute(stmt, params).fetchall()
#             return [self._normalize_row(dict(row._mapping)) for row in rows]
#         except Exception as exc:
#             logger.error("Error listing trunks: %s", exc)
#             return []

#     async def find_inbound_trunk_by_did(self, did: str) -> Optional[Dict[str, Any]]:
#         loop = __import__("asyncio").get_event_loop()
#         return await loop.run_in_executor(None, self._find_inbound_trunk_by_did_sync, did)

#     def _find_inbound_trunk_by_did_sync(self, did: str) -> Optional[Dict[str, Any]]:
#         try:
#             stmt = text(
#                 f"""
#                 SELECT
#                     {_TRUNK_SELECT_COLUMNS}
#                 FROM convoxccs_trunks
#                 WHERE route_type = 'inbound'
#                   AND status = 'active'
#                   AND websocket_url IS NOT NULL
#                   AND websocket_url != ''
#                 ORDER BY trunk_id ASC
#                 """
#             )
#             with self._engine.connect() as conn:
#                 rows = conn.execute(stmt).fetchall()
#             for row in rows:
#                 trunk = self._normalize_row(dict(row._mapping))
#                 did_numbers = trunk.get("did_numbers") or []
#                 if any(_did_matches(candidate, did) for candidate in did_numbers):
#                     return trunk
#             return None
#         except Exception as exc:
#             logger.error("Error finding inbound trunk for did %s: %s", did, exc)
#             return None

#     async def delete_trunk(self, trunk_id: int) -> bool:
#         loop = __import__("asyncio").get_event_loop()
#         return await loop.run_in_executor(
#             None,
#             self._delete_trunk_sync,
#             trunk_id,
#         )

#     def _delete_trunk_sync(self, trunk_id: int) -> bool:
#         try:
#             rowcount = self._qb.execute_query(
#                 "delete",
#                 "trunks",
#                 where={"trunk_id": trunk_id},
#             )
#             return rowcount > 0
#         except Exception as exc:
#             logger.error("Error deleting trunk %s: %s", trunk_id, exc)
#             return False
import json
import logging
import re
from typing import Any, Dict, List, Optional

from repositories.query_builder import get_query_builder, get_sqlalchemy_engine
from sqlalchemy import inspect, text
from utils.datetime_utc import to_utc_iso

logger = logging.getLogger(__name__)


class TrunkDidValidationError(ValueError):
    """Raised when trunk DID numbers fail duplicate or format checks."""


class TrunkDatabaseUnavailable(RuntimeError):
    """Raised when MariaDB trunk lookup fails (distinct from DID not found)."""


def _parse_did_numbers_input(value: Optional[Any]) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return []
        return _deserialize_did_numbers(raw)
    if isinstance(value, list):
        return [str(x).strip() for x in value if str(x).strip()]
    raw = str(value).strip()
    return [raw] if raw else []


def _dids_match(did_a: Optional[str], did_b: Optional[str]) -> bool:
    return bool(_did_lookup_keys(did_a) & _did_lookup_keys(did_b))


def _find_duplicate_in_input(dids: List[str]) -> Optional[str]:
    for index, did in enumerate(dids):
        for other in dids[index + 1 :]:
            if _dids_match(did, other):
                return did
    return None


def _serialize_did_numbers(value: Optional[Any]) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, str):
        parts = re.split(r"[\n,;]+", value)
    elif isinstance(value, list):
        parts = [str(x) for x in value]
    else:
        parts = [str(value)]
    cleaned = [p.strip() for p in parts if p and p.strip()]
    if not cleaned:
        return None
    try:
        return json.dumps(cleaned)
    except Exception as exc:
        logger.warning("Failed to encode DID numbers %s: %s", cleaned, exc)
        return None


def _deserialize_did_numbers(value: Optional[str]) -> List[str]:
    if not value:
        return []
    value = value.strip()
    try:
        parsed = json.loads(value)
        if isinstance(parsed, list):
            return [str(x) for x in parsed if str(x).strip()]
    except Exception:
        pass
    parts = re.split(r"[\n,;]+", value)
    return [p.strip() for p in parts if p.strip()]


def _normalize_add_digits(value: Optional[Any]) -> Optional[str]:
    from utils.dial_prefix import normalize_add_digits

    return normalize_add_digits(str(value).strip() if value is not None else None)


def _did_lookup_keys(did: Optional[str]) -> set[str]:
    """Normalize DID for matching against trunk route config."""
    raw = str(did or "").strip()
    digits = "".join(ch for ch in raw if ch.isdigit())
    keys = {raw, digits}
    if len(digits) >= 10:
        keys.add(digits[-10:])
    return {k for k in keys if k}


class TrunkRepository:
    def __init__(self):
        self._qb = get_query_builder()
        self._engine = get_sqlalchemy_engine()
        self._client_id_column: Optional[bool] = None
        self._vendor_columns: Optional[bool] = None
        self._queue_columns: Optional[bool] = None

    def _supports_vendor_assignment(self) -> bool:
        if self._vendor_columns is not None:
            return self._vendor_columns
        try:
            inspector = inspect(self._engine)
            trunk_columns = {column["name"] for column in inspector.get_columns('convoxccs_trunks')}
            self._vendor_columns = {
                "vendor_id",
                "websocket_url",
                "callback_url",
            }.issubset(trunk_columns)
        except Exception as exc:
            logger.warning("Unable to inspect trunk vendor schema: %s", exc)
            self._vendor_columns = False
        return self._vendor_columns

    def _supports_bot_assignment(self) -> bool:
        try:
            inspector = inspect(self._engine)
            if not inspector.has_table('convoxccs_bot_details'):
                return False
            trunk_columns = {column["name"] for column in inspector.get_columns('convoxccs_trunks')}
            return "bot_id" in trunk_columns
        except Exception as exc:
            logger.warning("Unable to inspect trunk bot assignment schema: %s", exc)
            return False

    def _has_client_id_column(self) -> bool:
        if self._client_id_column is not None:
            return self._client_id_column
        try:
            inspector = inspect(self._engine)
            trunk_columns = {column["name"] for column in inspector.get_columns('convoxccs_trunks')}
            self._client_id_column = "client_id" in trunk_columns
        except Exception as exc:
            logger.warning("Unable to inspect trunk client ownership schema: %s", exc)
            self._client_id_column = False
        return self._client_id_column

    def _vendor_select_sql(self) -> str:
        if self._supports_vendor_assignment():
            return "trunks.vendor_id, trunks.websocket_url, trunks.callback_url,"
        return ""
    
    def _supports_queue_columns(self) -> bool:
        # Don't cache a negative result forever; schema can change after deploy/migration.
        # Cache only the positive case to avoid missing new columns until restart.
        if self._queue_columns is True:
            return True
        try:
            # Use information_schema-based check (avoids SQLAlchemy Inspector caching
            # after ALTER TABLE in long-running processes).
            from repositories.tenant_scope import table_has_column

            supported = all(
                table_has_column("convoxccs_trunks", column_name)
                for column_name in (
                    "queue_timeout_seconds",
                    "waiting_ivr_path",
                    "timeout_ivr_path",
                )
            )
        except Exception as exc:
            logger.warning("Unable to inspect trunk queue schema: %s", exc)
            supported = False
        self._queue_columns = True if supported else None
        return supported

    def _scope_select_sql(self) -> str:
        """Include tenant_id when the column exists."""
        from repositories.tenant_scope import table_has_column

        if table_has_column("convoxccs_trunks", "tenant_id"):
            return "trunks.tenant_id,"
        return "NULL AS tenant_id,"

    def _queue_select_sql(self) -> str:
        if self._supports_queue_columns():
            return (
                "trunks.queue_timeout_seconds, "
                "trunks.waiting_ivr_path, "
                "trunks.timeout_ivr_path,"
            )
        return ""

    def _normalize_row(self, row: Dict[str, Any]) -> Dict[str, Any]:
        normalized = dict(row)
        for key in ("created_datetime", "modified_datetime"):
            value = normalized.get(key)
            if value:
                normalized[key] = to_utc_iso(value)
        normalized["did_numbers"] = _deserialize_did_numbers(normalized.get("did_numbers"))
        if "queue_timeout_seconds" not in normalized or normalized.get("queue_timeout_seconds") is None:
            normalized["queue_timeout_seconds"] = 180
        else:
            try:
                normalized["queue_timeout_seconds"] = int(normalized["queue_timeout_seconds"])
            except (TypeError, ValueError):
                normalized["queue_timeout_seconds"] = 180
        return normalized

    def _validate_trunk_did_numbers(
        self,
        did_numbers: Optional[Any],
        tenant_id: Optional[str] = None,
        exclude_trunk_id: Optional[int] = None,
    ) -> Optional[List[str]]:
        parsed = _parse_did_numbers_input(did_numbers)
        if not parsed:
            return None

        duplicate = _find_duplicate_in_input(parsed)
        if duplicate:
            raise TrunkDidValidationError(
                f"Duplicate DID in request: {duplicate}"
            )

        trunks = self._list_trunks_sync(
            client_id=None,
            limit=1000,
            status=None,
            service_provider=None,
            transport=None,
            route_type=None,
            tenant_id=tenant_id,
        )
        for new_did in parsed:
            for trunk in trunks:
                trunk_id = trunk.get("trunk_id")
                if exclude_trunk_id is not None and trunk_id == exclude_trunk_id:
                    continue
                existing_dids = trunk.get("did_numbers") or []
                for existing_did in existing_dids:
                    if _dids_match(new_did, existing_did):
                        trunk_label = trunk.get("trunk_name") or f"Route #{trunk_id}"
                        raise TrunkDidValidationError(
                            f"DID {new_did} is already assigned to route '{trunk_label}' (ID {trunk_id})"
                        )

        return parsed

    async def create_trunk(
        self,
        client_id: Optional[str],
        trunk_name: str,
        mediant_server_ip: str,
        channels: int = 1,
        did_numbers: Optional[Any] = None,
        bot_id: Optional[int] = None,
        service_provider: Optional[str] = None,
        status: str = "active",
        transport: str = "udp",
        route_type: str = "inbound",
        vendor_id: Optional[int] = None,
        websocket_url: Optional[str] = None,
        callback_url: Optional[str] = None,
        add_digits: Optional[str] = None,
        tenant_id: Optional[str] = None,
        queue_timeout_seconds: Optional[int] = 180,
        waiting_ivr_path: Optional[str] = None,
        timeout_ivr_path: Optional[str] = None,
    ) -> Optional[int]:
        loop = __import__("asyncio").get_event_loop()
        return await loop.run_in_executor(
            None,
            self._create_trunk_sync,
            client_id,
            trunk_name,
            mediant_server_ip,
            channels,
            did_numbers,
            bot_id,
            service_provider,
            status,
            transport,
            route_type,
            vendor_id,
            websocket_url,
            callback_url,
            add_digits,
            queue_timeout_seconds,
            waiting_ivr_path,
            timeout_ivr_path,
            tenant_id,
        )

    def _create_trunk_sync(
        self,
        client_id: Optional[str],
        trunk_name: str,
        mediant_server_ip: str,
        channels: int,
        did_numbers: Optional[Any],
        bot_id: Optional[int],
        service_provider: Optional[str],
        status: str,
        transport: str,
        route_type: str,
        vendor_id: Optional[int],
        websocket_url: Optional[str],
        callback_url: Optional[str],
        add_digits: Optional[str],
        queue_timeout_seconds: Optional[int] = None,
        waiting_ivr_path: Optional[str] = None,
        timeout_ivr_path: Optional[str] = None,
        tenant_id: Optional[str] = None,
    ) -> Optional[int]:
        try:
            from repositories.tenant_scope import merge_tenant_values
            values = merge_tenant_values(
                {
                    "trunk_name": trunk_name,
                    "mediant_server_ip": mediant_server_ip,
                    "channels": channels,
                    "service_provider": service_provider,
                    "status": status,
                    "transport": transport,
                    "route_type": route_type,
                    "add_digits": _normalize_add_digits(add_digits),
                },
                tenant_id,
                "convoxccs_trunks",
            )
            if self._supports_queue_columns():
                if queue_timeout_seconds is not None:
                    values["queue_timeout_seconds"] = max(30, int(queue_timeout_seconds))
                if waiting_ivr_path:
                    values["waiting_ivr_path"] = waiting_ivr_path
                if timeout_ivr_path:
                    values["timeout_ivr_path"] = timeout_ivr_path
            if client_id and self._has_client_id_column():
                values["client_id"] = client_id
            if self._supports_bot_assignment():
                values["bot_id"] = bot_id
            if self._supports_vendor_assignment():
                if vendor_id is not None:
                    values["vendor_id"] = vendor_id
                if websocket_url:
                    values["websocket_url"] = websocket_url
                if callback_url:
                    values["callback_url"] = callback_url
            if did_numbers is not None and str(did_numbers).strip():
                validated_dids = self._validate_trunk_did_numbers(
                    did_numbers,
                    tenant_id=tenant_id,
                )
                serialized = _serialize_did_numbers(validated_dids)
            else:
                serialized = _serialize_did_numbers(did_numbers)
            if serialized:
                values["did_numbers"] = serialized
            return self._qb.execute_query("insert", "convoxccs_trunks", values=values)
        except TrunkDidValidationError:
            raise
        except Exception as exc:
            logger.error("Error inserting trunk %s: %s", trunk_name, exc)
            return None

    async def update_trunk(
        self,
        trunk_id: int,
        values: Dict[str, Any],
        client_id: Optional[str] = None,
        tenant_id: Optional[str] = None,
    ) -> bool:
        loop = __import__("asyncio").get_event_loop()
        return await loop.run_in_executor(
            None,
            self._update_trunk_sync,
            trunk_id,
            values,
            client_id,
            tenant_id,
        )

    def _update_trunk_sync(
        self,
        trunk_id: int,
        values: Dict[str, Any],
        client_id: Optional[str] = None,
        tenant_id: Optional[str] = None,
    ) -> bool:
        try:
            if not self._get_trunk_sync(trunk_id, client_id=client_id, tenant_id=tenant_id):
                return False
            updated = dict(values)
            if "bot_id" in updated and not self._supports_bot_assignment():
                updated.pop("bot_id", None)
            if not self._supports_queue_columns():
                for key in ("queue_timeout_seconds", "waiting_ivr_path", "timeout_ivr_path"):
                    updated.pop(key, None)
            if "did_numbers" in updated:
                raw_dids = updated.get("did_numbers")
                if raw_dids is not None and str(raw_dids).strip():
                    validated_dids = self._validate_trunk_did_numbers(
                        raw_dids,
                        tenant_id=tenant_id,
                        exclude_trunk_id=trunk_id,
                    )
                    serialized = _serialize_did_numbers(validated_dids)
                else:
                    serialized = _serialize_did_numbers(raw_dids)
                if serialized is None:
                    updated.pop("did_numbers", None)
                else:
                    updated["did_numbers"] = serialized
            if "add_digits" in updated:
                updated["add_digits"] = _normalize_add_digits(updated.get("add_digits"))
            updated["__set_modified_datetime__"] = True
            rowcount = self._qb.execute_query(
                "update",
                "convoxccs_trunks",
                values=updated,
                where={"trunk_id": trunk_id},
            )
            return rowcount > 0
        except TrunkDidValidationError:
            raise
        except Exception as exc:
            logger.error("Error updating trunk %s: %s", trunk_id, exc)
            return False

    async def get_trunk(
        self,
        trunk_id: int,
        client_id: Optional[str] = None,
        tenant_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        loop = __import__("asyncio").get_event_loop()
        return await loop.run_in_executor(
            None,
            self._get_trunk_sync,
            trunk_id,
            client_id,
            tenant_id,
        )

    def _get_trunk_sync(
        self,
        trunk_id: int,
        client_id: Optional[str] = None,
        tenant_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        try:
            where_clauses = ["trunks.trunk_id = :trunk_id"]
            params: Dict[str, Any] = {"trunk_id": trunk_id}
            if client_id:
                if self._has_client_id_column():
                    where_clauses.append("trunks.client_id = :client_id")
                elif self._supports_bot_assignment():
                    where_clauses.append("c.client_id = :client_id")
                else:
                    return None
                params["client_id"] = client_id
            if tenant_id:
                from repositories.tenant_scope import table_has_column
                if table_has_column("convoxccs_trunks", "tenant_id"):
                    where_clauses.append("trunks.tenant_id = :tenant_id")
                    params["tenant_id"] = tenant_id
            where_sql = "WHERE " + " AND ".join(where_clauses)
            client_id_select = "trunks.client_id," if self._has_client_id_column() else "NULL AS client_id,"
            vendor_select = self._vendor_select_sql()
            queue_select = self._queue_select_sql()
            scope_select = self._scope_select_sql()
            if self._supports_bot_assignment():
                stmt = text(
                    f"""
                    SELECT
                        trunks.trunk_id,
                        trunks.trunk_name,
                        trunks.mediant_server_ip,
                        trunks.channels,
                        {queue_select}
                        trunks.did_numbers,
                        {client_id_select}
                        {scope_select}
                        {vendor_select}
                        trunks.bot_id,
                        bot_details.bot_name AS assigned_bot_name,
                        trunks.service_provider,
                        trunks.status,
                        trunks.transport,
                        trunks.route_type,
                        trunks.add_digits,
                        trunks.created_datetime,
                        trunks.modified_datetime
                    FROM convoxccs_trunks trunks LEFT JOIN convoxccs_bot_details bot_details ON bot_details.bot_id = trunks.bot_id
                    LEFT JOIN convoxccs_campaigns c ON c.campaign_id = bot_details.campaign_id
                    {where_sql}
                    LIMIT 1
                    """
                )
            else:
                stmt = text(
                    f"""
                    SELECT
                        trunks.trunk_id,
                        trunks.trunk_name,
                        trunks.mediant_server_ip,
                        trunks.channels,
                        {queue_select}
                        trunks.did_numbers,
                        {client_id_select}
                        {scope_select}
                        {vendor_select}
                        trunks.service_provider,
                        trunks.status,
                        trunks.transport,
                        trunks.route_type,
                        trunks.add_digits,
                        trunks.created_datetime,
                        trunks.modified_datetime
                    FROM convoxccs_trunks trunks
                    {where_sql}
                    LIMIT 1
                    """
                )
            with self._engine.connect() as conn:
                row = conn.execute(stmt, params).fetchone()
            if not row:
                return None
            return self._normalize_row(dict(row._mapping))
        except Exception as exc:
            logger.error("Error fetching trunk %s: %s", trunk_id, exc)
            return None

    async def list_trunks(
        self,
        client_id: Optional[str],
        limit: int = 100,
        status: Optional[str] = None,
        service_provider: Optional[str] = None,
        transport: Optional[str] = None,
        route_type: Optional[str] = None,
        tenant_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        loop = __import__("asyncio").get_event_loop()
        return await loop.run_in_executor(
            None,
            self._list_trunks_sync,
            client_id,
            limit,
            status,
            service_provider,
            transport,
            route_type,
            tenant_id,
        )

    def _list_trunks_sync(
        self,
        client_id: Optional[str],
        limit: int,
        status: Optional[str],
        service_provider: Optional[str],
        transport: Optional[str],
        route_type: Optional[str],
        tenant_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        try:
            where_clauses = []
            params: Dict[str, Any] = {}
            if client_id:
                if self._has_client_id_column():
                    where_clauses.append("trunks.client_id = :client_id")
                elif self._supports_bot_assignment():
                    where_clauses.append("c.client_id = :client_id")
                else:
                    return []
                params["client_id"] = client_id
            if status:
                where_clauses.append("trunks.status = :status")
                params["status"] = status
            if service_provider:
                where_clauses.append("trunks.service_provider = :service_provider")
                params["service_provider"] = service_provider
            if transport:
                where_clauses.append("trunks.transport = :transport")
                params["transport"] = transport
            if route_type:
                where_clauses.append("trunks.route_type = :route_type")
                params["route_type"] = route_type
            if tenant_id:
                from repositories.tenant_scope import table_has_column
                if table_has_column("convoxccs_trunks", "tenant_id"):
                    where_clauses.append("trunks.tenant_id = :tenant_id")
                    params["tenant_id"] = tenant_id
            where_sql = "WHERE " + " AND ".join(where_clauses) if where_clauses else ""
            client_id_select = "trunks.client_id," if self._has_client_id_column() else "NULL AS client_id,"
            vendor_select = self._vendor_select_sql()
            queue_select = self._queue_select_sql()
            scope_select = self._scope_select_sql()
            if self._supports_bot_assignment():
                stmt = text(
                    f"""
                    SELECT
                        trunks.trunk_id,
                        trunks.trunk_name,
                        trunks.mediant_server_ip,
                        trunks.channels,
                        {queue_select}
                        trunks.did_numbers,
                        {client_id_select}
                        {scope_select}
                        {vendor_select}
                        trunks.bot_id,
                        bot_details.bot_name AS assigned_bot_name,
                        trunks.service_provider,
                        trunks.status,
                        trunks.transport,
                        trunks.route_type,
                        trunks.add_digits,
                        trunks.created_datetime,
                        trunks.modified_datetime
                    FROM convoxccs_trunks trunks LEFT JOIN convoxccs_bot_details bot_details ON bot_details.bot_id = trunks.bot_id
                    LEFT JOIN convoxccs_campaigns c ON c.campaign_id = bot_details.campaign_id
                    {where_sql}
                    ORDER BY trunks.trunk_id ASC
                    LIMIT :limit
                    """
                )
            else:
                stmt = text(
                    f"""
                    SELECT
                        trunks.trunk_id,
                        trunks.trunk_name,
                        trunks.mediant_server_ip,
                        trunks.channels,
                        {queue_select}
                        trunks.did_numbers,
                        {client_id_select}
                        {scope_select}
                        {vendor_select}
                        trunks.service_provider,
                        trunks.status,
                        trunks.transport,
                        trunks.route_type,
                        trunks.add_digits,
                        trunks.created_datetime,
                        trunks.modified_datetime
                    FROM convoxccs_trunks trunks
                    {where_sql}
                    ORDER BY trunks.trunk_id ASC
                    LIMIT :limit
                    """
                )
            params["limit"] = max(1, min(1000, limit))
            with self._engine.connect() as conn:
                rows = conn.execute(stmt, params).fetchall()
            return [self._normalize_row(dict(row._mapping)) for row in rows]
        except Exception as exc:
            logger.error("Error listing trunks: %s", exc)
            return []

    async def find_inbound_route_by_did(self, did: Optional[str],tenant_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Find active inbound trunk route whose DID list contains the called number."""
        loop = __import__("asyncio").get_event_loop()
        return await loop.run_in_executor(None, self._find_inbound_route_by_did_sync, did,tenant_id)

    def _find_inbound_route_by_did_sync(self, did: Optional[str], tenant_id: Optional[str]) -> Optional[Dict[str, Any]]:
        keys = _did_lookup_keys(did)
        if not keys:
            return None
        try:
            rows = self._list_trunks_sync(
                client_id=None,
                limit=500,
                status="active",
                service_provider=None,
                transport=None,
                route_type="inbound",
                tenant_id=tenant_id,
            )
            for row in rows:
                route_dids = row.get("did_numbers") or []
                if not isinstance(route_dids, list):
                    route_dids = _deserialize_did_numbers(route_dids)
                for route_did in route_dids:
                    if _did_lookup_keys(route_did) & keys:
                        return row
            return None
        except Exception as exc:
            logger.error("Error resolving inbound route for DID %s: %s", did, exc)
            return None

    async def find_inbound_trunk_by_did(self, did: Optional[str],tenant_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        return await self.find_inbound_route_by_did(did, tenant_id=tenant_id)

    async def find_route_by_did(self, did: Optional[str],tenant_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Find active route whose DID list contains the number (prefers outbound)."""
        loop = __import__("asyncio").get_event_loop()
        return await loop.run_in_executor(None, self._find_route_by_did_sync, did,tenant_id)

    def _find_route_by_did_sync(self, did: Optional[str], tenant_id: Optional[str]) -> Optional[Dict[str, Any]]:
        keys = _did_lookup_keys(did)
        if not keys:
            return None
        try:
            rows = self._list_trunks_sync(
                client_id=None,
                limit=500,
                status="active",
                service_provider=None,
                transport=None,
                route_type=None,
                tenant_id=tenant_id,
            )
            inbound_match: Optional[Dict[str, Any]] = None
            for row in rows:
                route_dids = row.get("did_numbers") or []
                if not isinstance(route_dids, list):
                    route_dids = _deserialize_did_numbers(route_dids)
                for route_did in route_dids:
                    if _did_lookup_keys(route_did) & keys:
                        if row.get("route_type") == "outbound":
                            return row
                        if inbound_match is None:
                            inbound_match = row
                        break
            return inbound_match
        except Exception as exc:
            logger.error("Error resolving route for DID %s: %s", did, exc)
            return None

    async def find_trunk_by_did_any_status(
        self,
        did: Optional[str],
        tenant_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Find trunk whose DID list contains `did`, regardless of status.

        Prefer active outbound, then any active, then inactive outbound, then any match.
        Raises TrunkDatabaseUnavailable on DB failure so callers can return 503.
        """
        loop = __import__("asyncio").get_event_loop()
        return await loop.run_in_executor(
            None, self._find_trunk_by_did_any_status_sync, did, tenant_id
        )

    def _find_trunk_by_did_any_status_sync(
        self,
        did: Optional[str],
        tenant_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        keys = _did_lookup_keys(did)
        if not keys:
            return None
        try:
            rows = self._list_trunks_sync(
                client_id=None,
                limit=500,
                status=None,
                service_provider=None,
                transport=None,
                route_type=None,
                tenant_id=tenant_id,
            )
            matches: List[Dict[str, Any]] = []
            for row in rows:
                route_dids = row.get("did_numbers") or []
                if not isinstance(route_dids, list):
                    route_dids = _deserialize_did_numbers(route_dids)
                for route_did in route_dids:
                    if _did_lookup_keys(route_did) & keys:
                        matches.append(row)
                        break
            if not matches:
                return None

            def _rank(row: Dict[str, Any]) -> tuple:
                status = str(row.get("status") or "").strip().lower()
                route_type = str(row.get("route_type") or "").strip().lower()
                is_active = 0 if status == "active" else 1
                is_outbound = 0 if route_type == "outbound" else 1
                return (is_active, is_outbound, int(row.get("trunk_id") or 0))

            matches.sort(key=_rank)
            return matches[0]
        except Exception as exc:
            logger.error("Error resolving trunk (any status) for DID %s: %s", did, exc)
            raise TrunkDatabaseUnavailable(str(exc)) from exc

    async def find_outbound_route_by_did(self, did: Optional[str]) -> Optional[Dict[str, Any]]:
        """Find active outbound route whose DID list contains the caller/from number."""
        loop = __import__("asyncio").get_event_loop()
        return await loop.run_in_executor(None, self._find_outbound_route_by_did_sync, did)

    def _find_outbound_route_by_did_sync(self, did: Optional[str]) -> Optional[Dict[str, Any]]:
        keys = _did_lookup_keys(did)
        if not keys:
            return None
        try:
            rows = self._list_trunks_sync(
                client_id=None,
                limit=500,
                status="active",
                service_provider=None,
                transport=None,
                route_type="outbound",
            )
            for row in rows:
                route_dids = row.get("did_numbers") or []
                if not isinstance(route_dids, list):
                    route_dids = _deserialize_did_numbers(route_dids)
                for route_did in route_dids:
                    if _did_lookup_keys(route_did) & keys:
                        return row
            return None
        except Exception as exc:
            logger.error("Error resolving outbound route for DID %s: %s", did, exc)
            return None

    async def delete_trunk(
        self,
        trunk_id: int,
        client_id: Optional[str] = None,
        tenant_id: Optional[str] = None,
    ) -> bool:
        loop = __import__("asyncio").get_event_loop()
        return await loop.run_in_executor(
            None,
            self._delete_trunk_sync,
            trunk_id,
            client_id,
            tenant_id,
        )

    def _delete_trunk_sync(
        self,
        trunk_id: int,
        client_id: Optional[str] = None,
        tenant_id: Optional[str] = None,
    ) -> bool:
        try:
            if not self._get_trunk_sync(trunk_id, client_id=client_id, tenant_id=tenant_id):
                return False
            where: Dict[str, Any] = {"trunk_id": trunk_id}
            if tenant_id:
                from repositories.tenant_scope import table_has_column
                if table_has_column("convoxccs_trunks", "tenant_id"):
                    where["tenant_id"] = tenant_id
            rowcount = self._qb.execute_query(
                "delete",
                "convoxccs_trunks",
                where=where,
            )
            return rowcount > 0
        except Exception as exc:
            logger.error("Error deleting trunk %s: %s", trunk_id, exc)
            return False
