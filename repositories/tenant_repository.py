import logging
from typing import List, Optional

from sqlalchemy import text

from repositories.query_builder import get_sqlalchemy_engine
from repositories.tenant_scope import table_has_column

logger = logging.getLogger(__name__)


class TenantRepository:
    def __init__(self):
        self._engine = get_sqlalchemy_engine()

    def get_client_ids_for_tenant(self, tenant_id: str) -> List[str]:
        if not tenant_id:
            return []

        client_ids: List[str] = []
        try:
            with self._engine.connect() as conn:
                if table_has_column("convoxccs_tenant_provider_config", "tenant_id"):
                    rows = conn.execute(
                        text(
                            """
                            SELECT client_id
                            FROM convoxccs_tenant_provider_config
                            WHERE tenant_id = :tenant_id AND status = 'active'
                            """
                        ),
                        {"tenant_id": tenant_id},
                    ).fetchall()
                    client_ids.extend(
                        str(row._mapping["client_id"])
                        for row in rows
                        if row._mapping.get("client_id")
                    )

                if table_has_column("convoxccs_client_details", "tenant_id"):
                    rows = conn.execute(
                        text(
                            """
                            SELECT client_id
                            FROM convoxccs_client_details
                            WHERE tenant_id = :tenant_id
                            """
                        ),
                        {"tenant_id": tenant_id},
                    ).fetchall()
                    client_ids.extend(
                        str(row._mapping["client_id"])
                        for row in rows
                        if row._mapping.get("client_id")
                    )

                if table_has_column("convoxccs_campaigns", "tenant_id"):
                    rows = conn.execute(
                        text(
                            """
                            SELECT DISTINCT client_id
                            FROM convoxccs_campaigns
                            WHERE tenant_id = :tenant_id AND client_id IS NOT NULL
                            """
                        ),
                        {"tenant_id": tenant_id},
                    ).fetchall()
                    client_ids.extend(
                        str(row._mapping["client_id"])
                        for row in rows
                        if row._mapping.get("client_id")
                    )
        except Exception as exc:
            logger.error("Error resolving client_ids for tenant %s: %s", tenant_id, exc)

        seen = set()
        ordered: List[str] = []
        for client_id in client_ids:
            if client_id and client_id not in seen:
                seen.add(client_id)
                ordered.append(client_id)
        return ordered

    def get_primary_client_id(self, tenant_id: str, fallback: str = "convox") -> str:
        client_ids = self.get_client_ids_for_tenant(tenant_id)
        if client_ids:
            return client_ids[0]
        return fallback

    def get_calling_feature(
        self,
        tenant_id: str,
        client_id: Optional[str] = None,
    ) -> Optional[str]:
        """
        Return calling_feature for a tenant/client pair.

        Priority:
        1) convoxccs_tenant_provider_config.calling_feature (tenant-scoped, preferred)
        2) convoxccs_client_details.calling_feature (fallback)

        Returns None when not found or column/table missing.
        """
        tenant_id = str(tenant_id or "").strip()
        client_id = str(client_id or "").strip() or None
        if not tenant_id:
            return None

        try:
            with self._engine.connect() as conn:
                # 1) Prefer tenant_provider_config (tenant-scoped).
                # Avoid relying solely on table_has_column() since it's memoized; attempt query and
                # gracefully fall back if the column/table doesn't exist.
                try:
                    where = ["tenant_id = :tenant_id"]
                    params = {"tenant_id": tenant_id}
                    if client_id:
                        where.append("client_id = :client_id")
                        params["client_id"] = client_id
                    row = conn.execute(
                        text(
                            f"""
                            SELECT calling_feature
                            FROM convoxccs_tenant_provider_config
                            WHERE {' AND '.join(where)}
                            LIMIT 1
                            """
                        ),
                        params,
                    ).fetchone()
                    if row:
                        value = str(row._mapping.get("calling_feature") or "").strip()
                        if value:
                            return value
                except Exception:
                    pass

                # 2) Fallback to client_details if it has calling_feature.
                if table_has_column("convoxccs_client_details", "calling_feature"):
                    where = []
                    params = {}

                    if client_id:
                        where.append("client_id = :client_id")
                        params["client_id"] = client_id

                    if table_has_column("convoxccs_client_details", "tenant_id"):
                        where.append("tenant_id = :tenant_id")
                        params["tenant_id"] = tenant_id

                    if where:
                        row = conn.execute(
                            text(
                                f"""
                                SELECT calling_feature
                                FROM convoxccs_client_details
                                WHERE {' AND '.join(where)}
                                LIMIT 1
                                """
                            ),
                            params,
                        ).fetchone()
                        if row:
                            value = row._mapping.get("calling_feature")
                            value = str(value or "").strip()
                            if value:
                                return value
        except Exception as exc:
            logger.error(
                "Error resolving calling_feature for tenant=%s client=%s: %s",
                tenant_id,
                client_id or "-",
                exc,
            )

        return None

    def get_client_calling_feature(
        self,
        tenant_id: str,
        preferred_client_id: Optional[str] = None,
    ) -> tuple[Optional[str], Optional[str]]:
        """
        Resolve (client_id, calling_feature) for a tenant.

        Why this exists:
        - Some tenants have multiple client_id rows across tables.
        - get_primary_client_id() may return a different client_id than the one
          where calling_feature is stored in convoxccs_client_details.

        Resolution order:
        1) preferred_client_id (exact match) if it yields calling_feature
        2) tenant_provider_config row for tenant with calling_feature set (if available)
        3) any convoxccs_client_details row for tenant with calling_feature set
        4) fallback: (preferred_client_id, None)
        """
        tenant_id = str(tenant_id or "").strip()
        preferred_client_id = str(preferred_client_id or "").strip() or None
        if not tenant_id:
            return None, None

        # 1) Exact preferred match.
        if preferred_client_id:
            cf = self.get_calling_feature(tenant_id, preferred_client_id)
            if cf:
                return preferred_client_id, cf

        # 2) Prefer tenant_provider_config (tenant-scoped) if it has calling_feature.
        try:
            with self._engine.connect() as conn:
                if table_has_column("convoxccs_tenant_provider_config", "calling_feature"):
                    row = conn.execute(
                        text(
                            """
                            SELECT client_id, calling_feature
                            FROM convoxccs_tenant_provider_config
                            WHERE tenant_id = :tenant_id
                              AND calling_feature IS NOT NULL
                              AND calling_feature <> ''
                            LIMIT 1
                            """
                        ),
                        {"tenant_id": tenant_id},
                    ).fetchone()
                    if row:
                        cid = str(row._mapping.get("client_id") or "").strip() or None
                        cf = str(row._mapping.get("calling_feature") or "").strip() or None
                        if cid and cf:
                            return cid, cf
        except Exception as exc:
            logger.error(
                "Error resolving tenant_provider_config calling_feature fallback for tenant=%s: %s",
                tenant_id,
                exc,
            )

        # 3) Search any client_details row for this tenant with calling_feature set.
        try:
            with self._engine.connect() as conn:
                if table_has_column("convoxccs_client_details", "calling_feature") and table_has_column(
                    "convoxccs_client_details", "tenant_id"
                ):
                    row = conn.execute(
                        text(
                            """
                            SELECT client_id, calling_feature
                            FROM convoxccs_client_details
                            WHERE tenant_id = :tenant_id
                              AND calling_feature IS NOT NULL
                              AND calling_feature <> ''
                            ORDER BY modified_datetime DESC
                            LIMIT 1
                            """
                        ),
                        {"tenant_id": tenant_id},
                    ).fetchone()
                    if row:
                        client_id = str(row._mapping.get("client_id") or "").strip() or None
                        calling_feature = str(row._mapping.get("calling_feature") or "").strip() or None
                        if client_id and calling_feature:
                            return client_id, calling_feature
        except Exception as exc:
            logger.error(
                "Error resolving tenant client calling_feature fallback for tenant=%s: %s",
                tenant_id,
                exc,
            )

        return preferred_client_id, None

    def get_tenant_id_for_client(self, client_id: str) -> Optional[str]:
        if not client_id:
            return None
        try:
            with self._engine.connect() as conn:
                if table_has_column("convoxccs_tenant_provider_config", "tenant_id"):
                    row = conn.execute(
                        text(
                            """
                            SELECT tenant_id
                            FROM convoxccs_tenant_provider_config
                            WHERE client_id = :client_id AND status = 'active'
                            LIMIT 1
                            """
                        ),
                        {"client_id": client_id},
                    ).fetchone()
                    if row and row._mapping.get("tenant_id"):
                        return str(row._mapping["tenant_id"])

                if table_has_column("convoxccs_client_details", "tenant_id"):
                    row = conn.execute(
                        text(
                            """
                            SELECT tenant_id
                            FROM convoxccs_client_details
                            WHERE client_id = :client_id
                            LIMIT 1
                            """
                        ),
                        {"client_id": client_id},
                    ).fetchone()
                    if row and row._mapping.get("tenant_id"):
                        return str(row._mapping["tenant_id"])

                if table_has_column("convoxccs_campaigns", "tenant_id"):
                    row = conn.execute(
                        text(
                            """
                            SELECT tenant_id
                            FROM convoxccs_campaigns
                            WHERE client_id = :client_id AND tenant_id IS NOT NULL
                            LIMIT 1
                            """
                        ),
                        {"client_id": client_id},
                    ).fetchone()
                    if row and row._mapping.get("tenant_id"):
                        return str(row._mapping["tenant_id"])
        except Exception as exc:
            logger.error("Error resolving tenant for client %s: %s", client_id, exc)
        return None

    def client_belongs_to_tenant(self, client_id: str, tenant_id: str) -> bool:
        if not client_id or not tenant_id:
            return False
        allowed = self.get_client_ids_for_tenant(tenant_id)
        if allowed:
            return client_id in allowed
        return True

    def campaign_belongs_to_tenant(self, campaign_id: int, tenant_id: str) -> bool:
        if not campaign_id or not tenant_id:
            return False
        if not table_has_column("convoxccs_campaigns", "tenant_id"):
            return True
        try:
            with self._engine.connect() as conn:
                row = conn.execute(
                    text(
                        """
                        SELECT tenant_id
                        FROM convoxccs_campaigns
                        WHERE campaign_id = :campaign_id
                        LIMIT 1
                        """
                    ),
                    {"campaign_id": campaign_id},
                ).fetchone()
            if not row:
                return False
            row_tenant = row._mapping.get("tenant_id")
            return row_tenant is None or str(row_tenant) == str(tenant_id)
        except Exception as exc:
            logger.error(
                "Error checking campaign %s for tenant %s: %s",
                campaign_id,
                tenant_id,
                exc,
            )
            return False

    def vendor_belongs_to_tenant(self, vendor_id: int, tenant_id: str) -> bool:
        if not vendor_id or not tenant_id:
            return False
        if not table_has_column("convoxccs_vendor_configuration", "tenant_id"):
            return True
        try:
            with self._engine.connect() as conn:
                row = conn.execute(
                    text(
                        """
                        SELECT tenant_id
                        FROM convoxccs_vendor_configuration
                        WHERE vendor_id = :vendor_id
                        LIMIT 1
                        """
                    ),
                    {"vendor_id": vendor_id},
                ).fetchone()
            if not row:
                return False
            row_tenant = row._mapping.get("tenant_id")
            return row_tenant is None or str(row_tenant) == str(tenant_id)
        except Exception as exc:
            logger.error(
                "Error checking vendor %s for tenant %s: %s", vendor_id, tenant_id, exc
            )
            return False

    def trunk_belongs_to_tenant(self, trunk_id: int, tenant_id: str) -> bool:
        if not trunk_id or not tenant_id:
            return False
        if not table_has_column("convoxccs_trunks", "tenant_id"):
            return True
        try:
            with self._engine.connect() as conn:
                row = conn.execute(
                    text(
                        """
                        SELECT tenant_id
                        FROM convoxccs_trunks
                        WHERE trunk_id = :trunk_id
                        LIMIT 1
                        """
                    ),
                    {"trunk_id": trunk_id},
                ).fetchone()
            if not row:
                return False
            row_tenant = row._mapping.get("tenant_id")
            return row_tenant is None or str(row_tenant) == str(tenant_id)
        except Exception as exc:
            logger.error(
                "Error checking trunk %s for tenant %s: %s", trunk_id, tenant_id, exc
            )
            return False

    def list_belongs_to_tenant(self, list_id: int, tenant_id: str) -> bool:
        if not list_id or not tenant_id:
            return False
        try:
            with self._engine.connect() as conn:
                if table_has_column("convoxccs_mobile_lists", "tenant_id"):
                    row = conn.execute(
                        text(
                            """
                            SELECT l.tenant_id, c.tenant_id AS campaign_tenant_id
                            FROM convoxccs_mobile_lists l
                            LEFT JOIN convoxccs_campaigns c ON c.campaign_id = l.campaign_id
                            WHERE l.list_id = :list_id
                            LIMIT 1
                            """
                        ),
                        {"list_id": list_id},
                    ).fetchone()
                else:
                    row = conn.execute(
                        text(
                            """
                            SELECT c.tenant_id AS campaign_tenant_id
                            FROM convoxccs_mobile_lists l
                            LEFT JOIN convoxccs_campaigns c ON c.campaign_id = l.campaign_id
                            WHERE l.list_id = :list_id
                            LIMIT 1
                            """
                        ),
                        {"list_id": list_id},
                    ).fetchone()
            if not row:
                return False
            mapping = row._mapping
            list_tenant = mapping.get("tenant_id")
            campaign_tenant = mapping.get("campaign_tenant_id")
            if list_tenant is not None:
                return str(list_tenant) == str(tenant_id)
            if campaign_tenant is not None:
                return str(campaign_tenant) == str(tenant_id)
            return True
        except Exception as exc:
            logger.error(
                "Error checking list %s for tenant %s: %s", list_id, tenant_id, exc
            )
            return False

    def crm_belongs_to_tenant(self, crm_id: int, tenant_id: str) -> bool:
        if not crm_id or not tenant_id:
            return False
        try:
            with self._engine.connect() as conn:
                if table_has_column("convoxccs_crm_details", "tenant_id"):
                    row = conn.execute(
                        text(
                            """
                            SELECT d.tenant_id, c.tenant_id AS campaign_tenant_id
                            FROM convoxccs_crm_details d
                            LEFT JOIN convoxccs_campaigns c ON c.campaign_id = d.campaign_id
                            WHERE d.crm_id = :crm_id
                            LIMIT 1
                            """
                        ),
                        {"crm_id": crm_id},
                    ).fetchone()
                else:
                    row = conn.execute(
                        text(
                            """
                            SELECT c.tenant_id AS campaign_tenant_id
                            FROM convoxccs_crm_details d
                            LEFT JOIN convoxccs_campaigns c ON c.campaign_id = d.campaign_id
                            WHERE d.crm_id = :crm_id
                            LIMIT 1
                            """
                        ),
                        {"crm_id": crm_id},
                    ).fetchone()
            if not row:
                return False
            mapping = row._mapping
            crm_tenant = mapping.get("tenant_id")
            campaign_tenant = mapping.get("campaign_tenant_id")
            if crm_tenant is not None:
                return str(crm_tenant) == str(tenant_id)
            if campaign_tenant is not None:
                return str(campaign_tenant) == str(tenant_id)
            return True
        except Exception as exc:
            logger.error("Error checking crm %s for tenant %s: %s", crm_id, tenant_id, exc)
            return False

    def bot_belongs_to_tenant(self, bot_id: int, tenant_id: str) -> bool:
        if not bot_id or not tenant_id:
            return False
        try:
            with self._engine.connect() as conn:
                row = conn.execute(
                    text(
                        """
                        SELECT b.tenant_id AS bot_tenant, c.tenant_id AS campaign_tenant
                        FROM convoxccs_bot_details b
                        LEFT JOIN convoxccs_campaigns c ON c.campaign_id = b.campaign_id
                        WHERE b.bot_id = :bot_id
                        LIMIT 1
                        """
                    ),
                    {"bot_id": bot_id},
                ).fetchone()
            if not row:
                return False
            bot_tenant = row._mapping.get("bot_tenant")
            campaign_tenant = row._mapping.get("campaign_tenant")
            if bot_tenant is not None and str(bot_tenant) == str(tenant_id):
                return True
            if campaign_tenant is not None and str(campaign_tenant) == str(tenant_id):
                return True
            # Legacy: neither set — allow (same as previous “campaign null” behavior)
            if bot_tenant is None and campaign_tenant is None:
                return True
            return False
        except Exception as exc:
            logger.error("Error checking bot %s for tenant %s: %s", bot_id, tenant_id, exc)
            return False

    def job_belongs_to_tenant(self, job_id: int, tenant_id: str) -> bool:
        if not job_id or not tenant_id:
            return False
        try:
            with self._engine.connect() as conn:
                row = conn.execute(
                    text(
                        """
                        SELECT j.list_id, j.campaign_id,
                               l.tenant_id AS list_tenant_id,
                               c.tenant_id AS campaign_tenant_id
                        FROM convoxccs_mobile_import_jobs j
                        LEFT JOIN convoxccs_mobile_lists l ON l.list_id = j.list_id
                        LEFT JOIN convoxccs_campaigns c ON c.campaign_id = j.campaign_id
                        WHERE j.job_id = :job_id
                        LIMIT 1
                        """
                    ),
                    {"job_id": job_id},
                ).fetchone()
            if not row:
                return False
            mapping = row._mapping
            list_tenant = mapping.get("list_tenant_id")
            campaign_tenant = mapping.get("campaign_tenant_id")
            if list_tenant is not None:
                return str(list_tenant) == str(tenant_id)
            if campaign_tenant is not None:
                return str(campaign_tenant) == str(tenant_id)
            return True
        except Exception as exc:
            logger.error("Error checking job %s for tenant %s: %s", job_id, tenant_id, exc)
            return False

    def call_belongs_to_tenant(self, call_sid: str, tenant_id: str) -> bool:
        if not call_sid or not tenant_id:
            return False
        try:
            with self._engine.connect() as conn:
                for table in ("convoxccs_live_calls", "convoxccs_call_details"):
                    if not table_has_column(table, "tenant_id"):
                        continue
                    row = conn.execute(
                        text(
                            f"""
                            SELECT tenant_id
                            FROM {table}
                            WHERE call_sid = :call_sid
                            LIMIT 1
                            """
                        ),
                        {"call_sid": call_sid},
                    ).fetchone()
                    if row:
                        row_tenant = row._mapping.get("tenant_id")
                        return row_tenant is None or str(row_tenant) == str(tenant_id)
            return True
        except Exception as exc:
            logger.error(
                "Error checking call %s for tenant %s: %s", call_sid, tenant_id, exc
            )
            return False
