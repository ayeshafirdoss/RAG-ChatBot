import logging
import json
from typing import Optional, Dict, Any, List
from repositories.query_builder import get_query_builder
import asyncio
import pymysql

from repositories.db_helper import get_db_connection, return_db_connection
from repositories.tenant_scope import merge_tenant_values, table_has_column

logger = logging.getLogger(__name__)

_CAMPAIGNS_TABLE = "convoxccs_campaigns"


class CampaignRepository:
    def __init__(self):
        self._recording_enabled_column_cached: Optional[bool] = None
        self._did_management_columns_cached: Optional[bool] = None
        self._vendor_id_column_cached: Optional[bool] = None

    def _has_vendor_id_column(self) -> bool:
        if self._vendor_id_column_cached is not None:
            return self._vendor_id_column_cached

        conn = get_db_connection()
        if not conn:
            self._vendor_id_column_cached = False
            return False

        try:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT 1
                FROM information_schema.columns
                WHERE table_schema = DATABASE()
                  AND table_name = 'convoxccs_campaigns'
                  AND column_name = 'vendor_id'
                LIMIT 1
                """
            )
            exists = cursor.fetchone() is not None
        except Exception as e:
            logger.warning(f"Error checking vendor_id column: {e}")
            exists = False
        finally:
            return_db_connection(conn)

        self._vendor_id_column_cached = exists
        return exists

    def _append_optional_columns(self, columns: List[str]) -> None:
        if self._has_recording_enabled_column():
            insert_idx = columns.index('channels') + 1
            columns.insert(insert_idx, 'recording_enabled')
        if self._has_did_management_columns():
            insert_idx = columns.index('from_number') + 1
            columns.insert(insert_idx, 'did_management_enabled')
            columns.insert(insert_idx + 1, 'did_retry_interval_minutes')
        if self._has_vendor_id_column():
            client_idx = columns.index('client_id') + 1
            columns.insert(client_idx, 'vendor_id')

    def _has_did_management_columns(self) -> bool:
        if self._did_management_columns_cached is not None:
            return self._did_management_columns_cached

        conn = get_db_connection()
        if not conn:
            self._did_management_columns_cached = False
            return False

        try:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT 1
                FROM information_schema.columns
                WHERE table_schema = DATABASE()
                  AND table_name = 'convoxccs_campaigns'
                  AND column_name = 'did_management_enabled'
                LIMIT 1
                """
            )
            exists = cursor.fetchone() is not None
        except Exception as e:
            logger.warning(f"Error checking did_management columns: {e}")
            exists = False
        finally:
            return_db_connection(conn)

        self._did_management_columns_cached = exists
        return exists

    def _coerce_did_management_flags(self, result: Optional[Dict[str, Any]]):
        if result is None:
            return
        if self._has_did_management_columns():
            result["did_management_enabled"] = bool(result.get("did_management_enabled"))
            result["did_retry_interval_minutes"] = int(result.get("did_retry_interval_minutes") or 20)
        else:
            result["did_management_enabled"] = False
            result["did_retry_interval_minutes"] = 20

    def _has_recording_enabled_column(self) -> bool:
        if self._recording_enabled_column_cached is not None:
            return self._recording_enabled_column_cached

        conn = get_db_connection()
        if not conn:
            self._recording_enabled_column_cached = False
            return False

        try:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT 1
                FROM information_schema.columns
                WHERE table_schema = DATABASE()
                  AND table_name = 'convoxccs_campaigns'
                  AND column_name = 'recording_enabled'
                LIMIT 1
                """
            )
            exists = cursor.fetchone() is not None
        except Exception as e:
            logger.warning(f"Error checking recording_enabled column: {e}")
            exists = False
        finally:
            return_db_connection(conn)

        self._recording_enabled_column_cached = exists
        return exists

    def _coerce_recording_flag(self, result: Optional[Dict[str, Any]]):
        if result is None:
            return
        if 'recording_enabled' in result:
            result['recording_enabled'] = bool(result['recording_enabled'])
        else:
            result['recording_enabled'] = True

    async def campaign_exists(self, campaign_id: int) -> bool:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._campaign_exists_sync,
            campaign_id
        )
    
    def _campaign_exists_sync(self, campaign_id: int) -> bool:
        try:
            qb = get_query_builder()
            results = qb.execute_query(
                'select',
                'convoxccs_campaigns',
                columns=['campaign_id'],
                where={'campaign_id': campaign_id},
                limit=1
            )
            return len(results) > 0
        except Exception as e:
            logger.error(f"Error checking campaign existence: {e}")
            return False
    
    async def get_campaign(self, campaign_id: int, tenant_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Get campaign details by ID"""
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._get_campaign_sync,
            campaign_id,
            tenant_id,
        )
    
    def _get_campaign_sync(self, campaign_id: int, tenant_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Synchronous version of get_campaign"""
        conn = get_db_connection()
        if not conn:
            return None
        
        try:
            cursor = conn.cursor(pymysql.cursors.DictCursor)
            sql = """
            SELECT campaign_id, campaign_name, client_id, status, is_running,
                   channels, recording_enabled, websocket_url, status_callback_url, from_number,
                   custom_fields, processed_numbers, successful_calls, failed_calls
            """
            if self._has_did_management_columns():
                sql = """
                SELECT campaign_id, campaign_name, client_id, status, is_running,
                       channels, recording_enabled, websocket_url, status_callback_url, from_number,
                       did_management_enabled, did_retry_interval_minutes,
                       custom_fields, processed_numbers, successful_calls, failed_calls
                """
            if self._has_vendor_id_column():
                sql = sql.replace("client_id, status", "client_id, vendor_id, status", 1)
            sql += """
            FROM convoxccs_campaigns WHERE campaign_id = %s
            """
            params = [campaign_id]
            if tenant_id and table_has_column(_CAMPAIGNS_TABLE, "tenant_id"):
                sql += " AND tenant_id = %s"
                params.append(tenant_id)
            sql += " LIMIT 1"
            cursor.execute(sql, tuple(params))
            result = cursor.fetchone()
            
            if result and result.get('custom_fields'):
                try:
                    result['custom_fields'] = json.loads(result['custom_fields'])
                except (json.JSONDecodeError, TypeError):
                    result['custom_fields'] = None

            if result is not None:
                self._coerce_recording_flag(result)
                self._coerce_did_management_flags(result)
            
            return result
        except Exception as e:
            logger.error(f"Error getting campaign {campaign_id}: {e}")
            return None
        finally:
            return_db_connection(conn)
    
    async def set_campaign_running(self, campaign_id: int, is_running: bool) -> bool:
        """Set campaign is_running status"""
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._set_campaign_running_sync,
            campaign_id,
            is_running
        )
    
    def _set_campaign_running_sync(self, campaign_id: int, is_running: bool) -> bool:
        """Synchronous version of set_campaign_running"""
        try:
            qb = get_query_builder()
            
            if is_running:
                values = {
                    'is_running': True,
                    'status': 'active',
                    '__set_started_datetime__': True  # Use NOW() for started_datetime
                }
            else:
                values = {
                    'is_running': False,
                    '__set_completed_datetime__': True  # Use NOW() for completed_datetime
                }
            
            rowcount = qb.execute_query(
                'update',
                'convoxccs_campaigns',
                values=values,
                where={'campaign_id': campaign_id}
            )
            return rowcount > 0
        except Exception as e:
            logger.error(f"Error setting campaign {campaign_id} running status: {e}")
            return False
    
    async def get_running_campaigns(self, tenant_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Get all campaigns with is_running = TRUE"""
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._get_running_campaigns_sync,
            tenant_id,
        )

    async def get_all_campaigns(self, tenant_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Get all campaigns"""
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._get_all_campaigns_sync,
            tenant_id,
        )
    
    def _get_running_campaigns_sync(self, tenant_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Synchronous version of get_running_campaigns"""
        try:
            qb = get_query_builder()
            columns = [
                'campaign_id', 'campaign_name', 'client_id', 'status', 'is_running',
                'channels', 'websocket_url', 'status_callback_url', 'from_number',
                'custom_fields'
            ]
            self._append_optional_columns(columns)

            where = {'is_running': True}
            if tenant_id and table_has_column(_CAMPAIGNS_TABLE, "tenant_id"):
                where['tenant_id'] = tenant_id
            results = qb.execute_query(
                'select',
                _CAMPAIGNS_TABLE,
                columns=columns,
                where=where
            )
           
            # Parse custom_fields JSON
            for result in results:
                if result.get('custom_fields'):
                    try:
                        result['custom_fields'] = json.loads(result['custom_fields'])
                    except (json.JSONDecodeError, TypeError):
                        result['custom_fields'] = None
                self._coerce_recording_flag(result)
                self._coerce_did_management_flags(result)
            
            return results
        except Exception as e:
            logger.error(f"Error getting running campaigns: {e}")
            return []

    def _get_all_campaigns_sync(self, tenant_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Synchronous version of get_all_campaigns"""
        try:
            qb = get_query_builder()
            columns = [
                'campaign_id', 'campaign_name', 'client_id', 'status', 'is_running',
                'channels', 'websocket_url', 'status_callback_url', 'from_number',
                'custom_fields', 'processed_numbers', 'successful_calls', 'failed_calls',
                'created_datetime'
            ]
            self._append_optional_columns(columns)

            where = None
            if tenant_id and table_has_column(_CAMPAIGNS_TABLE, "tenant_id"):
                where = {'tenant_id': tenant_id}
            results = qb.execute_query(
                'select',
                _CAMPAIGNS_TABLE,
                columns=columns,
                where=where,
                order_by=['campaign_id'],
                order_desc=True
            )

            # Parse custom_fields JSON
            for result in results:
                if result.get('custom_fields'):
                    try:
                        result['custom_fields'] = json.loads(result['custom_fields'])
                    except (json.JSONDecodeError, TypeError):
                        result['custom_fields'] = None
                self._coerce_recording_flag(result)
                self._coerce_did_management_flags(result)

            return results
        except Exception as e:
            logger.error(f"Error getting all campaigns: {e}")
            return []

    async def create_campaign(
            self,
            campaign_name: str,
            client_id: str,
            websocket_url: str,
            channels: int = 1,
            status_callback_url: Optional[str] = None,
            from_number: Optional[str] = None,
            custom_fields: Optional[Dict[str, Any]] = None,
            recording_enabled: bool = True,
            tenant_id: Optional[str] = None,
            did_management_enabled: bool = False,
            did_retry_interval_minutes: int = 20,
            vendor_id: Optional[int] = None,
        ) -> Optional[int]:
        """Create a new campaign and return its ID"""
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._create_campaign_sync,
            campaign_name,
            client_id,
            websocket_url,
            channels,
            status_callback_url,
            from_number,
            custom_fields,
            recording_enabled,
            tenant_id,
            did_management_enabled,
            did_retry_interval_minutes,
            vendor_id,
        )

    def _create_campaign_sync(
        self,
        campaign_name: str,
        client_id: str,
        websocket_url: str,
        channels: int,
        status_callback_url: Optional[str],
        from_number: Optional[str],
        custom_fields: Optional[Dict[str, Any]],
        recording_enabled: bool,
        tenant_id: Optional[str],
        did_management_enabled: bool = False,
        did_retry_interval_minutes: int = 20,
        vendor_id: Optional[int] = None,
    ) -> Optional[int]:
        try:
            qb = get_query_builder()
            values = merge_tenant_values({
                "campaign_name": campaign_name,
                "client_id": client_id,
                "status": "draft",
                "is_running": False,
                "channels": channels,
                "websocket_url": websocket_url,
                "status_callback_url": status_callback_url,
                "from_number": from_number,
                "custom_fields": json.dumps(custom_fields) if custom_fields is not None else None,
            }, tenant_id, _CAMPAIGNS_TABLE)
            if self._has_recording_enabled_column():
                values["recording_enabled"] = bool(recording_enabled)
            if self._has_did_management_columns():
                values["did_management_enabled"] = bool(did_management_enabled)
                values["did_retry_interval_minutes"] = max(1, int(did_retry_interval_minutes or 20))
            if self._has_vendor_id_column() and vendor_id is not None:
                values["vendor_id"] = int(vendor_id)
            return qb.execute_query("insert", _CAMPAIGNS_TABLE, values=values)
        except Exception as e:
            logger.error(f"Error creating campaign: {e}")
            return None

    async def update_campaign(
        self,
        campaign_id: int,
        values: Dict[str, Any],
        tenant_id: Optional[str] = None,
    ) -> bool:
        """Update campaign fields"""
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._update_campaign_sync,
            campaign_id,
            values,
            tenant_id,
        )

    def _update_campaign_sync(self, campaign_id: int, values: Dict[str, Any], tenant_id: Optional[str] = None) -> bool:
        try:
            qb = get_query_builder()
            update_values = dict(values)
            if "custom_fields" in update_values:
                update_values["custom_fields"] = json.dumps(update_values["custom_fields"]) if update_values["custom_fields"] is not None else None
            if "recording_enabled" in update_values:
                if self._has_recording_enabled_column():
                    update_values["recording_enabled"] = bool(update_values["recording_enabled"])
                else:
                    update_values.pop("recording_enabled", None)
            if "did_management_enabled" in update_values:
                if self._has_did_management_columns():
                    update_values["did_management_enabled"] = bool(update_values["did_management_enabled"])
                else:
                    update_values.pop("did_management_enabled", None)
            if "did_retry_interval_minutes" in update_values:
                if self._has_did_management_columns():
                    update_values["did_retry_interval_minutes"] = max(
                        1, int(update_values["did_retry_interval_minutes"] or 20)
                    )
                else:
                    update_values.pop("did_retry_interval_minutes", None)
            if "vendor_id" in update_values:
                if self._has_vendor_id_column() and update_values["vendor_id"] is not None:
                    update_values["vendor_id"] = int(update_values["vendor_id"])
                else:
                    update_values.pop("vendor_id", None)
            update_values.pop("selected_dids", None)
            update_values["__set_modified_datetime__"] = True
            where = {"campaign_id": campaign_id}
            if tenant_id and table_has_column(_CAMPAIGNS_TABLE, "tenant_id"):
                where["tenant_id"] = tenant_id
            rowcount = qb.execute_query(
                "update",
                _CAMPAIGNS_TABLE,
                values=update_values,
                where=where
            )
            return rowcount > 0
        except Exception as e:
            logger.error(f"Error updating campaign {campaign_id}: {e}")
            return False

    async def delete_campaign(self, campaign_id: int, tenant_id: Optional[str] = None) -> bool:
        """Delete a campaign"""
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._delete_campaign_sync,
            campaign_id,
            tenant_id,
        )

    def _delete_campaign_sync(self, campaign_id: int, tenant_id: Optional[str] = None) -> bool:
        try:
            qb = get_query_builder()
            where = {"campaign_id": campaign_id}
            if tenant_id and table_has_column(_CAMPAIGNS_TABLE, "tenant_id"):
                where["tenant_id"] = tenant_id
            rowcount = qb.execute_query(
                "delete",
                _CAMPAIGNS_TABLE,
                where=where
            )
            return rowcount > 0
        except Exception as e:
            logger.error(f"Error deleting campaign {campaign_id}: {e}")
            return False
