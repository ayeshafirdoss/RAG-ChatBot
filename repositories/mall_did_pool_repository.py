import logging
import re
from typing import List, Optional

from sqlalchemy import text

from repositories.query_builder import get_sqlalchemy_engine
from repositories.tenant_scope import table_has_column

logger = logging.getLogger(__name__)

_TABLE = "convoxccs_mall_did_pool"


class MallDidPoolRepository:
    def __init__(self):
        self._engine = get_sqlalchemy_engine()

    @staticmethod
    def _normalize_did(value: str) -> str:
        return re.sub(r"[^\d+]", "", str(value or "").strip())

    def table_exists(self) -> bool:
        try:
            with self._engine.connect() as conn:
                row = conn.execute(
                    text(
                        """
                        SELECT 1
                        FROM information_schema.tables
                        WHERE table_schema = DATABASE()
                          AND table_name = :table_name
                        LIMIT 1
                        """
                    ),
                    {"table_name": _TABLE},
                ).fetchone()
            return row is not None
        except Exception:
            return False

    async def allocate_dids(
        self,
        count: int,
        vendor_id: int,
        tenant_id: Optional[str] = None,
    ) -> List[str]:
        loop = __import__("asyncio").get_event_loop()
        return await loop.run_in_executor(
            None,
            self._allocate_dids_sync,
            count,
            vendor_id,
            tenant_id,
        )

    def _allocate_dids_sync(
        self,
        count: int,
        vendor_id: int,
        tenant_id: Optional[str] = None,
    ) -> List[str]:
        if not self.table_exists() or count <= 0:
            return []

        assigned: List[str] = []
        try:
            with self._engine.begin() as conn:
                tenant_sql = ""
                params = {"count": count}
                if tenant_id and table_has_column(_TABLE, "tenant_id"):
                    tenant_sql = " AND (tenant_id = :tenant_id OR tenant_id IS NULL)"
                    params["tenant_id"] = tenant_id

                rows = conn.execute(
                    text(
                        f"""
                        SELECT did_id, did_number
                        FROM {_TABLE}
                        WHERE status = 'available'{tenant_sql}
                        ORDER BY did_id ASC
                        LIMIT :count
                        FOR UPDATE
                        """
                    ),
                    params,
                ).fetchall()

                for row in rows:
                    did_id = int(row._mapping["did_id"])
                    did_number = self._normalize_did(row._mapping["did_number"])
                    if not did_number:
                        continue
                    conn.execute(
                        text(
                            f"""
                            UPDATE {_TABLE}
                            SET status = 'assigned',
                                vendor_id = :vendor_id,
                                assigned_at = CURRENT_TIMESTAMP
                            WHERE did_id = :did_id
                            """
                        ),
                        {"vendor_id": vendor_id, "did_id": did_id},
                    )
                    assigned.append(did_number)
            return assigned
        except Exception as exc:
            logger.error("Failed allocating mall DIDs for vendor %s: %s", vendor_id, exc)
            return assigned

    async def list_assigned_dids_for_vendor(
        self,
        vendor_id: int,
        tenant_id: Optional[str] = None,
    ) -> List[str]:
        loop = __import__("asyncio").get_event_loop()
        return await loop.run_in_executor(
            None,
            self._list_assigned_dids_for_vendor_sync,
            vendor_id,
            tenant_id,
        )

    def _list_assigned_dids_for_vendor_sync(
        self,
        vendor_id: int,
        tenant_id: Optional[str] = None,
    ) -> List[str]:
        if not self.table_exists():
            return []
        try:
            tenant_sql = ""
            params: dict = {"vendor_id": vendor_id}
            if tenant_id and table_has_column(_TABLE, "tenant_id"):
                tenant_sql = " AND (tenant_id = :tenant_id OR tenant_id IS NULL)"
                params["tenant_id"] = tenant_id

            with self._engine.connect() as conn:
                rows = conn.execute(
                    text(
                        f"""
                        SELECT did_number
                        FROM {_TABLE}
                        WHERE vendor_id = :vendor_id
                          AND status = 'assigned'{tenant_sql}
                        ORDER BY did_id ASC
                        """
                    ),
                    params,
                ).fetchall()

            dids: List[str] = []
            for row in rows:
                normalized = self._normalize_did(row._mapping["did_number"])
                if normalized:
                    dids.append(normalized)
            return dids
        except Exception as exc:
            logger.error(
                "Failed listing assigned DIDs for vendor %s: %s",
                vendor_id,
                exc,
            )
            return []

    async def release_vendor_dids(self, vendor_id: int) -> int:
        loop = __import__("asyncio").get_event_loop()
        return await loop.run_in_executor(None, self._release_vendor_dids_sync, vendor_id)

    def _release_vendor_dids_sync(self, vendor_id: int) -> int:
        if not self.table_exists():
            return 0
        try:
            with self._engine.begin() as conn:
                result = conn.execute(
                    text(
                        f"""
                        UPDATE {_TABLE}
                        SET status = 'available',
                            vendor_id = NULL,
                            assigned_at = NULL
                        WHERE vendor_id = :vendor_id
                        """
                    ),
                    {"vendor_id": vendor_id},
                )
                return int(result.rowcount or 0)
        except Exception as exc:
            logger.error("Failed releasing DIDs for vendor %s: %s", vendor_id, exc)
            return 0
