import asyncio
import logging
from typing import Any, Dict, List, Optional

from sqlalchemy import text

from repositories.query_builder import get_sqlalchemy_engine
from repositories.tenant_scope import table_has_column

logger = logging.getLogger(__name__)

_CAMPAIGN_DIDS_TABLE = "convoxccs_campaign_dids"
_CAMPAIGNS_TABLE = "convoxccs_campaigns"


class CampaignDidRepository:
    def __init__(self) -> None:
        self._engine = get_sqlalchemy_engine()
        self._table_exists_cached: Optional[bool] = None

    def table_exists(self) -> bool:
        if self._table_exists_cached is not None:
            return self._table_exists_cached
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
                    {"table_name": _CAMPAIGN_DIDS_TABLE},
                ).fetchone()
            self._table_exists_cached = row is not None
        except Exception:
            self._table_exists_cached = False
        return self._table_exists_cached

    async def list_campaign_dids(
        self,
        campaign_id: int,
        active_only: bool = True,
    ) -> List[str]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._list_campaign_dids_sync,
            campaign_id,
            active_only,
        )

    def _list_campaign_dids_sync(
        self,
        campaign_id: int,
        active_only: bool,
    ) -> List[str]:
        if not self.table_exists():
            return []
        try:
            status_sql = " AND status = 'active'" if active_only else ""
            with self._engine.connect() as conn:
                rows = conn.execute(
                    text(
                        f"""
                        SELECT did_number
                        FROM {_CAMPAIGN_DIDS_TABLE}
                        WHERE campaign_id = :campaign_id{status_sql}
                        ORDER BY priority ASC, id ASC
                        """
                    ),
                    {"campaign_id": int(campaign_id)},
                ).fetchall()
            return [str(r._mapping["did_number"]).strip() for r in rows if r._mapping.get("did_number")]
        except Exception as exc:
            logger.error("Error listing campaign DIDs for campaign %s: %s", campaign_id, exc)
            return []

    async def replace_campaign_dids(
        self,
        campaign_id: int,
        did_numbers: List[str],
        tenant_id: Optional[str] = None,
    ) -> bool:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._replace_campaign_dids_sync,
            campaign_id,
            did_numbers,
            tenant_id,
        )

    def _replace_campaign_dids_sync(
        self,
        campaign_id: int,
        did_numbers: List[str],
        tenant_id: Optional[str] = None,
    ) -> bool:
        if not self.table_exists():
            return False
        normalized: List[str] = []
        seen: set[str] = set()
        for raw in did_numbers or []:
            did = str(raw or "").strip()
            if not did or did in seen:
                continue
            seen.add(did)
            normalized.append(did)
        try:
            with self._engine.begin() as conn:
                conn.execute(
                    text(f"DELETE FROM {_CAMPAIGN_DIDS_TABLE} WHERE campaign_id = :campaign_id"),
                    {"campaign_id": int(campaign_id)},
                )
                for idx, did in enumerate(normalized):
                    params: Dict[str, Any] = {
                        "campaign_id": int(campaign_id),
                        "did_number": did,
                        "priority": idx,
                    }
                    tenant_sql = ""
                    if tenant_id and table_has_column(_CAMPAIGN_DIDS_TABLE, "tenant_id"):
                        tenant_sql = ", tenant_id"
                        params["tenant_id"] = tenant_id
                    conn.execute(
                        text(
                            f"""
                            INSERT INTO {_CAMPAIGN_DIDS_TABLE}
                                (campaign_id, did_number, priority, status{tenant_sql})
                            VALUES
                                (:campaign_id, :did_number, :priority, 'active'{", :tenant_id" if tenant_sql else ""})
                            """
                        ),
                        params,
                    )
            return True
        except Exception as exc:
            logger.error("Error replacing campaign DIDs for campaign %s: %s", campaign_id, exc)
            return False

    async def get_did_management_config(self, campaign_id: int) -> Dict[str, Any]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._get_did_management_config_sync, campaign_id)

    def _get_did_management_config_sync(self, campaign_id: int) -> Dict[str, Any]:
        cfg = {
            "did_management_enabled": False,
            "did_retry_interval_minutes": 20,
            "did_numbers": [],
        }
        try:
            with self._engine.connect() as conn:
                row = conn.execute(
                    text(
                        f"""
                        SELECT did_management_enabled, did_retry_interval_minutes
                        FROM {_CAMPAIGNS_TABLE}
                        WHERE campaign_id = :campaign_id
                        LIMIT 1
                        """
                    ),
                    {"campaign_id": int(campaign_id)},
                ).fetchone()
                if row:
                    mapping = dict(row._mapping)
                    cfg["did_management_enabled"] = bool(mapping.get("did_management_enabled"))
                    cfg["did_retry_interval_minutes"] = int(mapping.get("did_retry_interval_minutes") or 20)
        except Exception as exc:
            logger.debug("DID management columns unavailable for campaign %s: %s", campaign_id, exc)
            return cfg

        cfg["did_numbers"] = self._list_campaign_dids_sync(campaign_id, active_only=True)
        return cfg
