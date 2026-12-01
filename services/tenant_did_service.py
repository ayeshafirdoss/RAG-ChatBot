"""List DIDs available to a tenant from mall pool and active trunks."""

import logging
import re
from typing import List, Optional

from repositories.mall_did_pool_repository import MallDidPoolRepository
from repositories.trunk_repository import TrunkRepository
from sqlalchemy import text

from repositories.query_builder import get_sqlalchemy_engine
from repositories.tenant_scope import table_has_column

logger = logging.getLogger(__name__)


class TenantDidService:
    def __init__(self) -> None:
        self.mall_did_repo = MallDidPoolRepository()
        self.trunk_repo = TrunkRepository()
        self._engine = get_sqlalchemy_engine()

    @staticmethod
    def _normalize_did(value: str) -> str:
        return re.sub(r"[^\d+]", "", str(value or "").strip())

    async def list_tenant_dids(
        self,
        tenant_id: Optional[str] = None,
        vendor_id: Optional[int] = None,
    ) -> List[str]:
        if vendor_id:
            from services.vendor_did_service import get_vendor_did_service

            return await get_vendor_did_service().list_vendor_dids(vendor_id, tenant_id=tenant_id)

        loop = __import__("asyncio").get_event_loop()
        return await loop.run_in_executor(None, self._list_tenant_dids_sync, tenant_id)

    def _list_tenant_dids_sync(self, tenant_id: Optional[str]) -> List[str]:
        seen: set[str] = set()
        ordered: List[str] = []

        def _add(raw: str) -> None:
            did = self._normalize_did(raw)
            if did and did not in seen:
                seen.add(did)
                ordered.append(did)

        if self.mall_did_repo.table_exists():
            try:
                tenant_sql = ""
                params: dict = {}
                if tenant_id and table_has_column("convoxccs_mall_did_pool", "tenant_id"):
                    tenant_sql = " AND (tenant_id = :tenant_id OR tenant_id IS NULL)"
                    params["tenant_id"] = tenant_id
                with self._engine.connect() as conn:
                    rows = conn.execute(
                        text(
                            f"""
                            SELECT did_number
                            FROM convoxccs_mall_did_pool
                            WHERE status IN ('available', 'assigned'){tenant_sql}
                            ORDER BY did_id ASC
                            """
                        ),
                        params,
                    ).fetchall()
                for row in rows:
                    _add(str(row._mapping.get("did_number") or ""))
            except Exception as exc:
                logger.warning("Failed listing mall DIDs for tenant %s: %s", tenant_id, exc)

        try:
            trunks = self.trunk_repo._list_trunks_sync(
                client_id=None,
                limit=500,
                status="active",
                service_provider=None,
                transport=None,
                route_type=None,
                tenant_id=tenant_id,
            )
            for trunk in trunks:
                for did in trunk.get("did_numbers") or []:
                    _add(str(did))
        except Exception as exc:
            logger.warning("Failed listing trunk DIDs for tenant %s: %s", tenant_id, exc)

        return ordered


_tenant_did_service: Optional[TenantDidService] = None


def get_tenant_did_service() -> TenantDidService:
    global _tenant_did_service
    if _tenant_did_service is None:
        _tenant_did_service = TenantDidService()
    return _tenant_did_service
