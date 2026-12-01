import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import text

from repositories.sip_query_builder import get_sip_query_builder, get_sip_sqlalchemy_engine

logger = logging.getLogger(__name__)

_CTX_TABLE = "sip_peer_contexts"
_DP_TABLE = "sip_dialplans"
_AUDIT_TABLE = "sip_operations_audit"


def _normalize_row(row: Dict[str, Any]) -> Dict[str, Any]:
    normalized = dict(row)
    for key in ("created_at", "updated_at"):
        value = normalized.get(key)
        if value and hasattr(value, "isoformat"):
            normalized[key] = value.isoformat()
    for key in (
        "nat",
        "direct_media",
        "can_reinvite",
        "allow_transfer",
        "accept_refer",
        "generate_invite_on_refer",
        "handle_refer_locally",
        "promiscuous_redirect",
        "registration_required",
    ):
        if key in normalized and normalized[key] is not None:
            normalized[key] = bool(normalized[key])
    return normalized


def _bool_to_int(value: Any) -> int:
    return 1 if value else 0


def _normalize_status(value: Optional[str]) -> str:
    raw = str(value or "active").strip().lower()
    return raw if raw in ("active", "inactive", "pending") else "active"


class SipIntegrationRepository:
    def __init__(self):
        self._qb = get_sip_query_builder()
        self._engine = get_sip_sqlalchemy_engine()

    def _scope_params(self, tenant_id: str, client_id: str) -> Dict[str, str]:
        return {"tenant_id": tenant_id, "client_id": client_id}

    async def list_customers(self, tenant_id: str, client_id: str) -> List[Dict[str, Any]]:
        loop = __import__("asyncio").get_event_loop()
        return await loop.run_in_executor(
            None, self._list_customers_sync, tenant_id, client_id
        )

    def _list_customers_sync(self, tenant_id: str, client_id: str) -> List[Dict[str, Any]]:
        sql = text(
            f"""
            SELECT
              c.id,
              c.customer_name,
              c.server_type,
              c.server_ip,
              c.status,
              COALESCE(d.inbound_destination_type, d.outbound_destination_type, 'SIP') AS protocol,
              c.created_at,
              c.updated_at
            FROM {_CTX_TABLE} c
            LEFT JOIN {_DP_TABLE} d
              ON d.tenant_id = c.tenant_id
             AND d.client_id = c.client_id
             AND d.customer_name = c.customer_name
            WHERE c.tenant_id = :tenant_id AND c.client_id = :client_id
            ORDER BY c.updated_at DESC, c.id DESC
            """
        )
        with self._engine.connect() as conn:
            rows = conn.execute(sql, self._scope_params(tenant_id, client_id)).mappings().all()
        return [_normalize_row(dict(row)) for row in rows]

    async def get_customer(
        self, context_id: int, tenant_id: str, client_id: str
    ) -> Optional[Dict[str, Any]]:
        loop = __import__("asyncio").get_event_loop()
        return await loop.run_in_executor(
            None, self._get_customer_sync, context_id, tenant_id, client_id
        )

    def _get_customer_sync(
        self, context_id: int, tenant_id: str, client_id: str
    ) -> Optional[Dict[str, Any]]:
        ctx = self._get_context_sync(context_id, tenant_id, client_id)
        if not ctx:
            return None
        dialplan = self._get_dialplan_by_customer_sync(
            tenant_id, client_id, ctx["customer_name"]
        )
        return {
            "id": ctx["id"],
            "customer_name": ctx["customer_name"],
            "server_type": ctx.get("server_type"),
            "server_ip": ctx.get("server_ip"),
            "status": ctx.get("status"),
            "protocol": (
                (dialplan or {}).get("inbound_destination_type")
                or (dialplan or {}).get("outbound_destination_type")
                or "SIP"
            ),
            "context": self._context_to_api(ctx),
            "dialplan": self._dialplan_to_api(dialplan) if dialplan else None,
        }

    def _get_context_sync(
        self, context_id: int, tenant_id: str, client_id: str
    ) -> Optional[Dict[str, Any]]:
        sql = text(
            f"""
            SELECT * FROM {_CTX_TABLE}
            WHERE id = :id AND tenant_id = :tenant_id AND client_id = :client_id
            LIMIT 1
            """
        )
        params = {"id": context_id, **self._scope_params(tenant_id, client_id)}
        with self._engine.connect() as conn:
            row = conn.execute(sql, params).mappings().first()
        return _normalize_row(dict(row)) if row else None

    def _get_dialplan_by_customer_sync(
        self, tenant_id: str, client_id: str, customer_name: str
    ) -> Optional[Dict[str, Any]]:
        sql = text(
            f"""
            SELECT * FROM {_DP_TABLE}
            WHERE tenant_id = :tenant_id
              AND client_id = :client_id
              AND customer_name = :customer_name
            ORDER BY id DESC
            LIMIT 1
            """
        )
        params = {
            **self._scope_params(tenant_id, client_id),
            "customer_name": customer_name,
        }
        with self._engine.connect() as conn:
            row = conn.execute(sql, params).mappings().first()
        return _normalize_row(dict(row)) if row else None

    def _context_to_api(self, row: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "contextName": row.get("context_name") or "default",
            "peerName": row.get("peer_name") or "",
            "type": row.get("peer_type") or "peer",
            "username": row.get("username") or "",
            "password": row.get("secret") or "",
            "hostIp": row.get("host_ip") or "",
            "hostPort": str(row.get("host_port") or 5060),
            "fromUser": row.get("from_user") or "",
            "fromDomain": row.get("from_domain") or "",
            "authType": row.get("auth_type") or "userpass",
            "transport": row.get("transport") or "udp",
            "nat": bool(row.get("nat")),
            "directMedia": bool(row.get("direct_media")),
            "canReinvite": bool(row.get("can_reinvite")),
            "allowTransfer": bool(row.get("allow_transfer")),
            "acceptRefer": bool(row.get("accept_refer")),
            "referContext": row.get("refer_context") or "",
            "generateInviteOnRefer": bool(row.get("generate_invite_on_refer")),
            "handleReferLocally": bool(row.get("handle_refer_locally")),
            "promiscuousRedirect": bool(row.get("promiscuous_redirect")),
            "allowCodecs": row.get("allow_codecs") or "ulaw",
            "registrationRequired": bool(row.get("registration_required")),
        }

    def _dialplan_to_api(self, row: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "inboundDid": row.get("inbound_did") or "",
            "inboundDestinationType": row.get("inbound_destination_type") or "SIP",
            "inboundDestinationIp": row.get("inbound_destination_ip") or "",
            "inboundDialOptions": row.get("inbound_dial_options") or "tTo",
            "inboundTimeoutSeconds": int(row.get("inbound_timeout_seconds") or 30),
            "outboundDialPattern": row.get("outbound_dial_pattern") or "_X.",
            "outboundCallerIdNumber": row.get("outbound_caller_id_number") or "",
            "outboundDestinationType": row.get("outbound_destination_type") or "SIP",
            "outboundPublicIp": row.get("outbound_destination_public_ip") or "",
            "outboundDialOptions": row.get("outbound_dial_options") or "tTo",
            "outboundTimeoutSeconds": int(row.get("outbound_timeout_seconds") or 30),
        }

    def _context_from_api(
        self,
        payload: Dict[str, Any],
        customer_name: str,
        tenant_id: str,
        client_id: str,
        server_type: Optional[str],
        server_ip: Optional[str],
        status: Optional[str],
    ) -> Dict[str, Any]:
        ctx = payload or {}
        return {
            "tenant_id": tenant_id,
            "client_id": client_id,
            "customer_name": customer_name,
            "server_type": server_type,
            "server_ip": server_ip,
            "status": _normalize_status(status),
            "context_name": (ctx.get("contextName") or "default").strip() or "default",
            "peer_name": (ctx.get("peerName") or "AI").strip() or "AI",
            "peer_type": ctx.get("type") or "peer",
            "username": ctx.get("username") or "",
            "secret": ctx.get("password") or "",
            "host_ip": ctx.get("hostIp") or server_ip or "",
            "host_port": int(ctx.get("hostPort") or 5060),
            "from_user": ctx.get("fromUser") or "",
            "from_domain": ctx.get("fromDomain") or "",
            "auth_type": ctx.get("authType") or "userpass",
            "transport": ctx.get("transport") or "udp",
            "nat": _bool_to_int(ctx.get("nat", True)),
            "direct_media": _bool_to_int(ctx.get("directMedia", False)),
            "can_reinvite": _bool_to_int(ctx.get("canReinvite", False)),
            "allow_transfer": _bool_to_int(ctx.get("allowTransfer", True)),
            "accept_refer": _bool_to_int(ctx.get("acceptRefer", True)),
            "refer_context": ctx.get("referContext") or "",
            "generate_invite_on_refer": _bool_to_int(ctx.get("generateInviteOnRefer", False)),
            "handle_refer_locally": _bool_to_int(ctx.get("handleReferLocally", True)),
            "promiscuous_redirect": _bool_to_int(ctx.get("promiscuousRedirect", False)),
            "allow_codecs": ctx.get("allowCodecs") or "ulaw",
            "registration_required": _bool_to_int(ctx.get("registrationRequired", False)),
        }

    def _dialplan_from_api(
        self,
        payload: Dict[str, Any],
        customer_name: str,
        tenant_id: str,
        client_id: str,
        server_type: Optional[str],
        server_ip: Optional[str],
        status: Optional[str],
    ) -> Dict[str, Any]:
        dp = payload or {}
        return {
            "tenant_id": tenant_id,
            "client_id": client_id,
            "customer_name": customer_name,
            "server_type": server_type,
            "server_ip": server_ip,
            "status": _normalize_status(status),
            "inbound_did": dp.get("inboundDid") or "",
            "inbound_destination_type": dp.get("inboundDestinationType") or "SIP",
            "inbound_destination_ip": dp.get("inboundDestinationIp") or server_ip or "",
            "inbound_dial_options": dp.get("inboundDialOptions") or "tTo",
            "inbound_timeout_seconds": int(dp.get("inboundTimeoutSeconds") or 30),
            "outbound_dial_pattern": dp.get("outboundDialPattern") or "_X.",
            "outbound_caller_id_number": dp.get("outboundCallerIdNumber") or "",
            "outbound_destination_type": dp.get("outboundDestinationType") or "SIP",
            "outbound_destination_public_ip": dp.get("outboundPublicIp") or "",
            "outbound_dial_options": dp.get("outboundDialOptions") or "tTo",
            "outbound_timeout_seconds": int(dp.get("outboundTimeoutSeconds") or 30),
        }

    async def upsert_context(
        self,
        customer_name: str,
        context: Dict[str, Any],
        tenant_id: str,
        client_id: str,
        server_type: Optional[str] = None,
        server_ip: Optional[str] = None,
        status: Optional[str] = "active",
    ) -> Optional[int]:
        loop = __import__("asyncio").get_event_loop()
        return await loop.run_in_executor(
            None,
            self._upsert_context_sync,
            customer_name,
            context,
            tenant_id,
            client_id,
            server_type,
            server_ip,
            status,
        )

    def _upsert_context_sync(
        self,
        customer_name: str,
        context: Dict[str, Any],
        tenant_id: str,
        client_id: str,
        server_type: Optional[str],
        server_ip: Optional[str],
        status: Optional[str],
    ) -> Optional[int]:
        existing = self._get_context_by_customer_sync(tenant_id, client_id, customer_name)
        values = self._context_from_api(
            context, customer_name, tenant_id, client_id, server_type, server_ip, status
        )
        try:
            if existing:
                update_values = dict(values)
                update_values.pop("tenant_id", None)
                update_values.pop("client_id", None)
                self._qb.execute_query(
                    "update",
                    _CTX_TABLE,
                    values=update_values,
                    where={"id": existing["id"]},
                )
                return int(existing["id"])
            return self._qb.execute_query("insert", _CTX_TABLE, values=values)
        except Exception as exc:
            logger.error("Error upserting SIP context for %s: %s", customer_name, exc)
            return None

    def _get_context_by_customer_sync(
        self, tenant_id: str, client_id: str, customer_name: str
    ) -> Optional[Dict[str, Any]]:
        sql = text(
            f"""
            SELECT * FROM {_CTX_TABLE}
            WHERE tenant_id = :tenant_id
              AND client_id = :client_id
              AND customer_name = :customer_name
            ORDER BY id DESC
            LIMIT 1
            """
        )
        params = {
            **self._scope_params(tenant_id, client_id),
            "customer_name": customer_name,
        }
        with self._engine.connect() as conn:
            row = conn.execute(sql, params).mappings().first()
        return _normalize_row(dict(row)) if row else None

    async def update_context(
        self,
        context_id: int,
        context: Dict[str, Any],
        tenant_id: str,
        client_id: str,
        customer_name: Optional[str] = None,
        server_type: Optional[str] = None,
        server_ip: Optional[str] = None,
        status: Optional[str] = None,
    ) -> bool:
        loop = __import__("asyncio").get_event_loop()
        return await loop.run_in_executor(
            None,
            self._update_context_sync,
            context_id,
            context,
            tenant_id,
            client_id,
            customer_name,
            server_type,
            server_ip,
            status,
        )

    def _update_context_sync(
        self,
        context_id: int,
        context: Dict[str, Any],
        tenant_id: str,
        client_id: str,
        customer_name: Optional[str],
        server_type: Optional[str],
        server_ip: Optional[str],
        status: Optional[str],
    ) -> bool:
        existing = self._get_context_sync(context_id, tenant_id, client_id)
        if not existing:
            return False
        name = (customer_name or existing["customer_name"]).strip()
        values = self._context_from_api(
            context,
            name,
            tenant_id,
            client_id,
            server_type or existing.get("server_type"),
            server_ip or existing.get("server_ip"),
            status or existing.get("status"),
        )
        values.pop("tenant_id", None)
        values.pop("client_id", None)
        try:
            rowcount = self._qb.execute_query(
                "update",
                _CTX_TABLE,
                values=values,
                where={"id": context_id, "tenant_id": tenant_id, "client_id": client_id},
            )
            return rowcount > 0
        except Exception as exc:
            logger.error("Error updating SIP context %s: %s", context_id, exc)
            return False

    async def upsert_dialplan(
        self,
        customer_name: str,
        dialplan: Dict[str, Any],
        tenant_id: str,
        client_id: str,
        server_type: Optional[str] = None,
        server_ip: Optional[str] = None,
        status: Optional[str] = "active",
    ) -> bool:
        loop = __import__("asyncio").get_event_loop()
        return await loop.run_in_executor(
            None,
            self._upsert_dialplan_sync,
            customer_name,
            dialplan,
            tenant_id,
            client_id,
            server_type,
            server_ip,
            status,
        )

    def _upsert_dialplan_sync(
        self,
        customer_name: str,
        dialplan: Dict[str, Any],
        tenant_id: str,
        client_id: str,
        server_type: Optional[str],
        server_ip: Optional[str],
        status: Optional[str],
    ) -> bool:
        existing = self._get_dialplan_by_customer_sync(tenant_id, client_id, customer_name)
        values = self._dialplan_from_api(
            dialplan, customer_name, tenant_id, client_id, server_type, server_ip, status
        )
        try:
            if existing:
                update_values = dict(values)
                update_values.pop("tenant_id", None)
                update_values.pop("client_id", None)
                rowcount = self._qb.execute_query(
                    "update",
                    _DP_TABLE,
                    values=update_values,
                    where={"id": existing["id"]},
                )
                return rowcount > 0
            self._qb.execute_query("insert", _DP_TABLE, values=values)
            return True
        except Exception as exc:
            logger.error("Error upserting dialplan for %s: %s", customer_name, exc)
            return False

    async def record_operation(
        self,
        operation: str,
        tenant_id: str,
        client_id: str,
        customer_name: Optional[str] = None,
        request_payload: Optional[Dict[str, Any]] = None,
    ) -> Optional[int]:
        loop = __import__("asyncio").get_event_loop()
        return await loop.run_in_executor(
            None,
            self._record_operation_sync,
            operation,
            tenant_id,
            client_id,
            customer_name,
            request_payload,
        )

    def _record_operation_sync(
        self,
        operation: str,
        tenant_id: str,
        client_id: str,
        customer_name: Optional[str],
        request_payload: Optional[Dict[str, Any]],
    ) -> Optional[int]:
        import json

        values = {
            "tenant_id": tenant_id,
            "client_id": client_id,
            "customer_name": customer_name,
            "operation": operation,
            "request_payload": json.dumps(request_payload or {}),
            "status": "queued",
            "created_at": datetime.utcnow(),
        }
        try:
            return self._qb.execute_query("insert", _AUDIT_TABLE, values=values)
        except Exception as exc:
            logger.error("Error recording SIP operation %s: %s", operation, exc)
            return None
