import logging
import json
from typing import Optional, Dict, Any, List
import asyncio

from repositories.query_builder import get_query_builder
from repositories.tenant_scope import merge_tenant_values, table_has_column

logger = logging.getLogger(__name__)

_CRM_TABLE = "convoxccs_crm_details"


class CRMDetailsRepository:
    async def create_crm_detail(
        self,
        crm_name: str,
        campaign_id: Optional[int],
        no_of_fields: int,
        general_json_fields: Optional[Dict[str, Any]],
        crm_json_fields: Optional[Dict[str, Any]],
        tenant_id: Optional[str] = None,
    ) -> Optional[int]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._create_crm_detail_sync,
            crm_name,
            campaign_id,
            no_of_fields,
            general_json_fields,
            crm_json_fields,
            tenant_id,
        )

    def _create_crm_detail_sync(
        self,
        crm_name: str,
        campaign_id: Optional[int],
        no_of_fields: int,
        general_json_fields: Optional[Dict[str, Any]],
        crm_json_fields: Optional[Dict[str, Any]],
        tenant_id: Optional[str],
    ) -> Optional[int]:
        try:
            qb = get_query_builder()
            values = merge_tenant_values(
                {
                    "crm_name": crm_name,
                    "campaign_id": campaign_id,
                    "no_of_fields": no_of_fields,
                    "general_json_fields": json.dumps(general_json_fields)
                    if general_json_fields is not None
                    else None,
                    "crm_json_fields": json.dumps(crm_json_fields)
                    if crm_json_fields is not None
                    else None,
                },
                tenant_id,
                _CRM_TABLE,
            )
            return qb.execute_query("insert", _CRM_TABLE, values=values)
        except Exception as e:
            logger.error(f"Error creating CRM detail: {e}")
            return None

    async def get_crm_details(self, tenant_id: Optional[str] = None) -> List[Dict[str, Any]]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._get_crm_details_sync, tenant_id)

    def _get_crm_details_sync(self, tenant_id: Optional[str] = None) -> List[Dict[str, Any]]:
        try:
            if tenant_id and table_has_column(_CRM_TABLE, "tenant_id"):
                from sqlalchemy import text
                from repositories.query_builder import get_sqlalchemy_engine

                engine = get_sqlalchemy_engine()
                sql = text(
                    f"""
                    SELECT d.crm_id, d.crm_name, d.campaign_id, d.no_of_fields,
                           d.general_json_fields, d.crm_json_fields,
                           d.created_datetime, d.modified_datetime
                    FROM {_CRM_TABLE} d
                    LEFT JOIN convoxccs_campaigns c ON c.campaign_id = d.campaign_id
                    WHERE d.tenant_id = :tenant_id OR c.tenant_id = :tenant_id
                    ORDER BY d.crm_id ASC
                    """
                )
                with engine.connect() as conn:
                    rows = conn.execute(sql, {"tenant_id": tenant_id}).fetchall()
                results = [dict(r._mapping) for r in rows]
            elif tenant_id and table_has_column("convoxccs_campaigns", "tenant_id"):
                from sqlalchemy import text
                from repositories.query_builder import get_sqlalchemy_engine

                engine = get_sqlalchemy_engine()
                sql = text(
                    f"""
                    SELECT d.crm_id, d.crm_name, d.campaign_id, d.no_of_fields,
                           d.general_json_fields, d.crm_json_fields,
                           d.created_datetime, d.modified_datetime
                    FROM {_CRM_TABLE} d
                    LEFT JOIN convoxccs_campaigns c ON c.campaign_id = d.campaign_id
                    WHERE d.campaign_id IS NULL OR c.tenant_id = :tenant_id
                    ORDER BY d.crm_id ASC
                    """
                )
                with engine.connect() as conn:
                    rows = conn.execute(sql, {"tenant_id": tenant_id}).fetchall()
                results = [dict(r._mapping) for r in rows]
            else:
                qb = get_query_builder()
                results = qb.execute_query(
                    "select",
                    _CRM_TABLE,
                    columns=[
                        "crm_id",
                        "crm_name",
                        "campaign_id",
                        "no_of_fields",
                        "general_json_fields",
                        "crm_json_fields",
                        "created_datetime",
                        "modified_datetime",
                    ],
                    order_by=["crm_id"],
                    order_desc=False,
                )
            for row in results:
                if row.get("created_datetime"):
                    try:
                        row["created_datetime"] = row["created_datetime"].isoformat(sep=" ")
                    except Exception:
                        pass
                if row.get("modified_datetime"):
                    try:
                        row["modified_datetime"] = row["modified_datetime"].isoformat(sep=" ")
                    except Exception:
                        pass
                for key in ("general_json_fields", "crm_json_fields"):
                    if row.get(key):
                        try:
                            row[key] = json.loads(row[key])
                        except (json.JSONDecodeError, TypeError):
                            pass
            return results
        except Exception as e:
            logger.error(f"Error fetching CRM details: {e}")
            return []

    async def update_crm_detail(
        self,
        crm_id: int,
        crm_name: Optional[str],
        campaign_id: Optional[int],
        no_of_fields: Optional[int],
        general_json_fields: Optional[Dict[str, Any]],
        crm_json_fields: Optional[Dict[str, Any]],
        tenant_id: Optional[str] = None,
    ) -> bool:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._update_crm_detail_sync,
            crm_id,
            crm_name,
            campaign_id,
            no_of_fields,
            general_json_fields,
            crm_json_fields,
            tenant_id,
        )

    def _update_crm_detail_sync(
        self,
        crm_id: int,
        crm_name: Optional[str],
        campaign_id: Optional[int],
        no_of_fields: Optional[int],
        general_json_fields: Optional[Dict[str, Any]],
        crm_json_fields: Optional[Dict[str, Any]],
        tenant_id: Optional[str],
    ) -> bool:
        try:
            qb = get_query_builder()
            values: Dict[str, Any] = {"__set_modified_datetime__": True}
            if crm_name is not None:
                values["crm_name"] = crm_name
            if campaign_id is not None:
                values["campaign_id"] = campaign_id
            if no_of_fields is not None:
                values["no_of_fields"] = no_of_fields
            if general_json_fields is not None:
                values["general_json_fields"] = json.dumps(general_json_fields)
            if crm_json_fields is not None:
                values["crm_json_fields"] = json.dumps(crm_json_fields)
            where: Dict[str, Any] = {"crm_id": crm_id}
            if tenant_id and table_has_column(_CRM_TABLE, "tenant_id"):
                where["tenant_id"] = tenant_id
            rowcount = qb.execute_query("update", _CRM_TABLE, values=values, where=where)
            return rowcount > 0
        except Exception as e:
            logger.error(f"Error updating CRM detail {crm_id}: {e}")
            return False

    async def delete_crm_detail(self, crm_id: int, tenant_id: Optional[str] = None) -> bool:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._delete_crm_detail_sync, crm_id, tenant_id)

    def _delete_crm_detail_sync(self, crm_id: int, tenant_id: Optional[str] = None) -> bool:
        try:
            qb = get_query_builder()
            where: Dict[str, Any] = {"crm_id": crm_id}
            if tenant_id and table_has_column(_CRM_TABLE, "tenant_id"):
                where["tenant_id"] = tenant_id
            rowcount = qb.execute_query("delete", _CRM_TABLE, where=where)
            return rowcount > 0
        except Exception as e:
            logger.error(f"Error deleting CRM detail {crm_id}: {e}")
            return False
