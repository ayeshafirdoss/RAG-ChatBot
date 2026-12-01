import logging
from typing import Optional, Dict, Any, List
import asyncio
from sqlalchemy import text

from repositories.query_builder import get_query_builder, get_sqlalchemy_engine

from repositories.tenant_scope import merge_tenant_values, table_has_column

logger = logging.getLogger(__name__)

_LISTS_TABLE = "convoxccs_mobile_lists"


def _tenant_list_filter(tenant_id: Optional[str]) -> tuple[str, dict]:
    if not tenant_id:
        return "", {}
    if table_has_column(_LISTS_TABLE, "tenant_id"):
        if table_has_column("convoxccs_campaigns", "tenant_id"):
            return (
                " AND (l.tenant_id = :tenant_id OR c.tenant_id = :tenant_id)",
                {"tenant_id": tenant_id},
            )
        return " AND l.tenant_id = :tenant_id", {"tenant_id": tenant_id}
    if table_has_column("convoxccs_campaigns", "tenant_id"):
        return " AND (l.campaign_id IS NULL OR c.tenant_id = :tenant_id)", {"tenant_id": tenant_id}
    return "", {}


class MobileListRepository:
    async def create_list(
        self,
        list_name: str,
        campaign_id: Optional[int],
        is_active: bool = True,
        start_time: Optional[str] = None,
        end_time: Optional[str] = None,
        multiple_dialing: bool = False,
        tenant_id: Optional[str] = None,
    ) -> Optional[int]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._create_list_sync,
            list_name,
            campaign_id,
            is_active,
            start_time,
            end_time,
            multiple_dialing,
            tenant_id,
        )

    def _create_list_sync(
        self,
        list_name: str,
        campaign_id: Optional[int],
        is_active: bool,
        start_time: Optional[str],
        end_time: Optional[str],
        multiple_dialing: bool,
        tenant_id: Optional[str],
    ) -> Optional[int]:
        try:
            qb = get_query_builder()
            values = merge_tenant_values(
                {
                    "list_name": list_name,
                    "campaign_id": campaign_id,
                    "is_active": 1 if is_active else 0,
                    "start_time": start_time,
                    "end_time": end_time,
                    "multiple_dialing": 1 if multiple_dialing else 0,
                },
                tenant_id,
                _LISTS_TABLE,
            )
            return qb.execute_query("insert", _LISTS_TABLE, values=values)
        except Exception as e:
            logger.error(f"Error creating mobile list: {e}")
            return None

    async def get_lists_with_progress(self, tenant_id: Optional[str] = None) -> List[Dict[str, Any]]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._get_lists_with_progress_sync,
            tenant_id,
        )

    def _get_lists_with_progress_sync(self, tenant_id: Optional[str] = None) -> List[Dict[str, Any]]:
        try:
            engine = get_sqlalchemy_engine()
            tenant_sql, tenant_params = _tenant_list_filter(tenant_id)
            sql = text(
                f"""
                SELECT
                    l.list_id,
                    l.list_name,
                    l.campaign_id,
                    l.is_active,
                    l.start_time,
                    l.end_time,
                    l.multiple_dialing,
                    l.created_datetime,
                    l.modified_datetime,
                    c.campaign_name,
                    j.job_id,
                    j.status AS job_status,
                    j.total_records,
                    j.valid_mobile_numbers,
                    j.invalid_mobile_numbers,
                    j.inserted_count,
                    j.failed_count,
                    j.skipped_count,
                    j.created_datetime AS job_created_datetime
                FROM convoxccs_mobile_lists l
                LEFT JOIN convoxccs_campaigns c ON c.campaign_id = l.campaign_id
                LEFT JOIN convoxccs_mobile_import_jobs j ON j.job_id = (
                        SELECT mj.job_id
                        FROM convoxccs_mobile_import_jobs mj
                        WHERE mj.list_id = l.list_id
                        ORDER BY mj.job_id DESC
                        LIMIT 1
                    )
                WHERE 1=1{tenant_sql}
                ORDER BY l.list_id DESC
                """
            )
            with engine.connect() as conn:
                rows = conn.execute(sql, tenant_params).fetchall()
            return [dict(r._mapping) for r in rows]
        except Exception as e:
            logger.error(f"Error fetching mobile lists with progress: {e}")
            return []

    async def get_lists(self, tenant_id: Optional[str] = None) -> List[Dict[str, Any]]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._get_lists_sync,
            tenant_id,
        )

    def _get_lists_sync(self, tenant_id: Optional[str] = None) -> List[Dict[str, Any]]:
        try:
            engine = get_sqlalchemy_engine()
            tenant_sql, tenant_params = _tenant_list_filter(tenant_id)
            sql = text(
                f"""
                SELECT
                    l.list_id,
                    l.list_name,
                    l.campaign_id,
                    l.is_active,
                    l.start_time,
                    l.end_time,
                    l.multiple_dialing,
                    l.created_datetime,
                    l.modified_datetime,
                    c.campaign_name,
                    (
                        SELECT mj.job_id
                        FROM convoxccs_mobile_import_jobs mj
                        WHERE mj.list_id = l.list_id
                        ORDER BY mj.job_id DESC
                        LIMIT 1
                    ) AS latest_job_id
                FROM convoxccs_mobile_lists l
                LEFT JOIN convoxccs_campaigns c ON c.campaign_id = l.campaign_id
                WHERE 1=1{tenant_sql}
                ORDER BY l.list_id DESC
                """
            )
            with engine.connect() as conn:
                rows = conn.execute(sql, tenant_params).fetchall()
                return [dict(r._mapping) for r in rows]
        except Exception as e:
            logger.error(f"Error fetching mobile lists: {e}")
            return []

    async def get_list_stats(self, list_id: int) -> Dict[str, Any]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._get_list_stats_sync,
            list_id,
        )

    def _get_list_stats_sync(self, list_id: int) -> Dict[str, Any]:
        try:
            engine = get_sqlalchemy_engine()
            status_sql = text(
                """
                SELECT status, COUNT(*) AS cnt
                FROM convoxccs_mobile_numbers WHERE list_id = :list_id
                GROUP BY status
                """
            )
            total_sql = text(
                """
                SELECT COUNT(*) AS cnt
                FROM convoxccs_mobile_numbers WHERE list_id = :list_id
                """
            )
            with engine.connect() as conn:
                status_rows = conn.execute(status_sql, {"list_id": list_id}).fetchall()
                total_row = conn.execute(total_sql, {"list_id": list_id}).fetchone()
            by_status = {str(r._mapping["status"]): int(r._mapping["cnt"] or 0) for r in status_rows}
            total = int((total_row._mapping["cnt"] if total_row else 0) or 0)
            return {
                "by_status": by_status,
                "total": total,
            }
        except Exception as e:
            logger.error(f"Error fetching stats for list {list_id}: {e}")
            return {"by_status": {}, "total": 0}

    async def get_list(self, list_id: int) -> Optional[Dict[str, Any]]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._get_list_sync,
            list_id,
        )

    def _get_list_sync(self, list_id: int) -> Optional[Dict[str, Any]]:
        try:
            qb = get_query_builder()
            results = qb.execute_query(
                "select",
                _LISTS_TABLE,
                columns=["list_id", "list_name", "campaign_id", "is_active", "start_time", "end_time", "multiple_dialing"],
                where={"list_id": list_id},
                limit=1
            )
            return results[0] if results else None
        except Exception as e:
            logger.error(f"Error getting list {list_id}: {e}")
            return None

    async def reset_list(self, list_id: int) -> int:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._reset_list_sync,
            list_id,
        )

    def _reset_list_sync(self, list_id: int) -> int:
        try:
            engine = get_sqlalchemy_engine()
            sql = text("DELETE FROM convoxccs_mobile_numbers WHERE list_id = :list_id")
            with engine.connect() as conn:
                result = conn.execute(sql, {"list_id": list_id})
                conn.commit()
                return int(getattr(result, "rowcount", 0) or 0)
        except Exception as e:
            logger.error(f"Error resetting list {list_id}: {e}")
            return 0

    async def update_list(self, list_id: int, values: Dict[str, Any]) -> bool:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._update_list_sync,
            list_id,
            values,
        )

    def _update_list_sync(self, list_id: int, values: Dict[str, Any]) -> bool:
        try:
            qb = get_query_builder()
            update_values = dict(values)
            update_values["__set_modified_datetime__"] = True
            rowcount = qb.execute_query(
                "update",
                _LISTS_TABLE,
                values=update_values,
                where={"list_id": list_id}
            )
            return rowcount > 0
        except Exception as e:
            logger.error(f"Error updating list {list_id}: {e}")
            return False

    async def delete_list(self, list_id: int) -> bool:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._delete_list_sync,
            list_id,
        )

    def _delete_list_sync(self, list_id: int) -> bool:
        try:
            qb = get_query_builder()
            rowcount = qb.execute_query(
                "delete",
                _LISTS_TABLE,
                where={"list_id": list_id}
            )
            return rowcount > 0
        except Exception as e:
            logger.error(f"Error deleting list {list_id}: {e}")
            return False
