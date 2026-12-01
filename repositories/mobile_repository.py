import logging
from datetime import datetime
from typing import Optional, Dict, Any, List
from repositories.query_builder import get_query_builder
from utils.datetime_utc import utc_now
from utils.list_schedule import list_dialable_sql
import asyncio
import json
from sqlalchemy import MetaData, Table
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.exc import IntegrityError

from repositories.query_builder import get_sqlalchemy_engine

logger = logging.getLogger(__name__)


class MobileRepository:
    
    async def insert_mobile_number(
        self,
        mobile_number: str,
        campaign_id: Optional[int] = None,
        list_id: Optional[int] = None,
        job_id: Optional[int] = None,
        custom_fields: Optional[Dict[str, Any]] = None,
        status: str = "pending"
    ) -> Optional[int]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._insert_mobile_number_sync,
            mobile_number,
            campaign_id,
            list_id,
            job_id,
            custom_fields,
            status
        )
    
    def _insert_mobile_number_sync(
        self,
        mobile_number: str,
        campaign_id: Optional[int] = None,
        list_id: Optional[int] = None,
        job_id: Optional[int] = None,
        custom_fields: Optional[Dict[str, Any]] = None,
        status: str = "pending"
    ) -> Optional[int]:
        try:
            qb = get_query_builder()
            
            custom_fields_json = None
            if custom_fields:
                custom_fields_json = json.dumps(custom_fields)
            
            values = {
                'mobile_number': mobile_number,
                'campaign_id': campaign_id,
                'list_id': list_id,
                'job_id': job_id,
                'custom_fields': custom_fields_json,
                'status': status,
                'to_be_dialed': 1
            }
            
            inserted_id = qb.execute_query('insert', 'convoxccs_mobile_numbers', values=values)
            logger.debug(f"Inserted mobile number: {mobile_number} (ID: {inserted_id})")
            return inserted_id
            
        except Exception as e:
            logger.error(f"Error inserting mobile number {mobile_number}: {e}")
            return None
    
    async def bulk_insert_mobile_numbers(
        self,
        mobile_numbers: List[Dict[str, Any]],
        skip_duplicates: bool = False
    ) -> Dict[str, int]:
        existing_numbers = None
        if skip_duplicates:
            mobile_number_list = [r.get("mobile_number") for r in mobile_numbers if r.get("mobile_number")]
            existing_numbers = await self.check_existing_mobile_numbers(mobile_number_list)
        
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._bulk_insert_mobile_numbers_sync,
            mobile_numbers,
            skip_duplicates,
            existing_numbers
        )
    
    def _bulk_insert_mobile_numbers_sync(
        self,
        mobile_numbers: List[Dict[str, Any]],
        skip_duplicates: bool = False,
        existing_numbers: Optional[set] = None
    ) -> Dict[str, int]:
        inserted = 0
        failed = 0
        skipped = 0

        # Pre-compute duplicates in DB if requested.
        if skip_duplicates and existing_numbers is None:
            mobile_number_list = [r.get("mobile_number") for r in mobile_numbers if r.get("mobile_number")]
            existing_numbers = self._check_existing_mobile_numbers_sync(mobile_number_list)

        # Normalize and filter.
        to_insert: List[Dict[str, Any]] = []
        for record in mobile_numbers:
            mobile_number = record.get("mobile_number")
            if not mobile_number:
                skipped += 1
                continue

            if skip_duplicates and existing_numbers and mobile_number in existing_numbers:
                skipped += 1
                continue

            custom_fields = record.get("custom_fields")
            custom_fields_json = json.dumps(custom_fields) if custom_fields else None
            to_insert.append(
                {
                    "mobile_number": mobile_number,
                    "campaign_id": record.get("campaign_id"),
                    "list_id": record.get("list_id"),
                    "job_id": record.get("job_id"),
                    "custom_fields": custom_fields_json,
                    "status": record.get("status", "pending"),
                    "to_be_dialed": 1,
                }
            )
            if skip_duplicates and existing_numbers is not None:
                existing_numbers.add(mobile_number)

        if not to_insert:
            return {"inserted": 0, "failed": 0, "skipped": skipped}

        engine = get_sqlalchemy_engine()
        md = MetaData()
        table = Table("convoxccs_mobile_numbers", md, autoload_with=engine)

        def _insert_chunk_row_by_row(chunk: List[Dict[str, Any]]) -> None:
            nonlocal inserted, failed, skipped
            qb = get_query_builder()
            for values in chunk:
                try:
                    qb.execute_query("insert", "convoxccs_mobile_numbers", values=values)
                    inserted += 1
                except Exception as e:
                    error_str = str(e).lower()
                    if "duplicate" in error_str or "1062" in error_str:
                        if skip_duplicates:
                            skipped += 1
                        else:
                            failed += 1
                    else:
                        failed += 1

        chunk_size = 1000
        with engine.connect() as conn:
            for i in range(0, len(to_insert), chunk_size):
                chunk = to_insert[i : i + chunk_size]
                try:
                    if skip_duplicates:
                        stmt = mysql_insert(table).prefix_with("IGNORE")
                        result = conn.execute(stmt, chunk)
                        conn.commit()
                        inserted += int(getattr(result, "rowcount", 0) or 0)
                    else:
                        stmt = table.insert()
                        result = conn.execute(stmt, chunk)
                        conn.commit()
                        inserted += int(getattr(result, "rowcount", 0) or 0)
                except IntegrityError:
                    # Fallback to row-by-row for this chunk to preserve per-row error accounting.
                    try:
                        conn.rollback()
                    except Exception:
                        pass
                    _insert_chunk_row_by_row(chunk)
                except Exception:
                    try:
                        conn.rollback()
                    except Exception:
                        pass
                    failed += len(chunk)

        logger.info("Bulk insert completed: %s inserted, %s failed, %s skipped", inserted, failed, skipped)
        return {"inserted": inserted, "failed": failed, "skipped": skipped}
    
    async def check_existing_mobile_numbers(self, mobile_numbers: List[str]) -> set:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._check_existing_mobile_numbers_sync,
            mobile_numbers
        )
    
    def _check_existing_mobile_numbers_sync(self, mobile_numbers: List[str]) -> set:
        if not mobile_numbers:
            return set()
        
        try:
            qb = get_query_builder()
            results = qb.execute_query(
                'select',
                'convoxccs_mobile_numbers',
                columns=['mobile_number'],
                where={'mobile_number': {'operator': 'IN', 'value': mobile_numbers}}
            )
            return {row['mobile_number'] for row in results}
        except Exception as e:
            logger.error(f"Error checking existing mobile numbers: {e}")
            return set()
    
    # ==================== Batch Fetch Methods for Dialer ====================
    
    async def fetch_pending_numbers_for_campaign(
        self,
        campaign_id: Optional[int] = None,
        batch_size: int = 200,
        status: str = "pending"
    ) -> List[Dict[str, Any]]:
        """
        Fetch pending mobile numbers for a campaign (or NULL campaign_id)
        Used for batch loading into Redis queue
        
        Args:
            campaign_id: Campaign ID (None for NULL campaign_id)
            batch_size: Number of records to fetch
            status: Status to filter by (default: 'pending')
            
        Returns:
            List of mobile number records
        """
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._fetch_pending_numbers_for_campaign_sync,
            campaign_id,
            batch_size,
            status
        )

    async def claim_numbers_for_dial_queue(
        self,
        campaign_id: Optional[int],
        limit: int,
    ) -> List[Dict[str, Any]]:
        """
        Atomically claim up to `limit` numbers FROM convoxccs_mobile_numbers for a campaign:
        - selects rows with to_be_dialed=1 and status='pending'
        - flips to_be_dialed=0 to prevent re-selection
        - sets status='queued'

        Uses FOR UPDATE SKIP LOCKED to allow multiple refill workers safely.
        """
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._claim_numbers_for_dial_queue_sync, campaign_id, limit)

    def _claim_numbers_for_dial_queue_sync(
        self,
        campaign_id: Optional[int],
        limit: int,
    ) -> List[Dict[str, Any]]:
        from sqlalchemy import bindparam, text

        limit = max(0, int(limit or 0))
        if limit <= 0:
            return []

        qb = get_query_builder()
        with qb.engine.connect() as conn:
            tx = conn.begin()
            try:
                schedule_clause = list_dialable_sql("mn", "ml")
                if campaign_id is None:
                    rows = conn.execute(
                        text(
                            f"""
                            SELECT mn.id, mn.mobile_number, mn.campaign_id, mn.custom_fields, mn.list_id
                            FROM convoxccs_mobile_numbers mn
                            LEFT JOIN convoxccs_mobile_lists ml ON ml.list_id = mn.list_id
                            WHERE mn.campaign_id IS NULL
                              AND mn.status = 'pending'
                              AND mn.to_be_dialed = 1
                              AND {schedule_clause}
                            ORDER BY mn.id ASC
                            LIMIT :limit
                            FOR UPDATE SKIP LOCKED
                            """
                        ),
                        {"limit": limit},
                    ).fetchall()
                else:
                    rows = conn.execute(
                        text(
                            f"""
                            SELECT mn.id, mn.mobile_number, mn.campaign_id, mn.custom_fields, mn.list_id
                            FROM convoxccs_mobile_numbers mn
                            LEFT JOIN convoxccs_mobile_lists ml ON ml.list_id = mn.list_id
                            WHERE mn.campaign_id = :campaign_id
                              AND mn.status = 'pending'
                              AND mn.to_be_dialed = 1
                              AND {schedule_clause}
                            ORDER BY mn.id ASC
                            LIMIT :limit
                            FOR UPDATE SKIP LOCKED
                            """
                        ),
                        {"campaign_id": int(campaign_id), "limit": limit},
                    ).fetchall()

                selected = [dict(r._mapping) for r in rows]
                if not selected:
                    tx.commit()
                    return []

                ids = tuple(r["id"] for r in selected)
                conn.execute(
                    text(
                        """
                        UPDATE convoxccs_mobile_numbers
                        SET to_be_dialed = 0,
                            status = 'queued',
                            modified_datetime = CURRENT_TIMESTAMP
                        WHERE id IN :ids
                        """
                    ).bindparams(bindparam("ids", expanding=True)),
                    {"ids": list(ids)},
                )
                tx.commit()

                for r in selected:
                    if r.get("custom_fields"):
                        try:
                            r["custom_fields"] = json.loads(r["custom_fields"])
                        except Exception:
                            r["custom_fields"] = None
                    else:
                        r["custom_fields"] = None
                return selected
            except Exception:
                tx.rollback()
                raise

    async def reset_numbers_to_pending(self, number_ids: List[int]) -> int:
        """Reset numbers back to pending and make them dialable again."""
        if not number_ids:
            return 0
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._reset_numbers_to_pending_sync, number_ids)

    def _reset_numbers_to_pending_sync(self, number_ids: List[int]) -> int:
        try:
            qb = get_query_builder()
            values = {
                'status': 'pending',
                'to_be_dialed': 1,
                '__set_modified_datetime__': True,
            }
            rowcount = qb.execute_query(
                'update',
                'convoxccs_mobile_numbers',
                values=values,
                where={'id': {'operator': 'IN', 'value': number_ids}},
            )
            return rowcount
        except Exception as e:
            logger.error(f"Error resetting numbers to pending: {e}")
            return 0

    async def reset_numbers_by_job_ids(self, job_ids: List[int]) -> int:
        """Reset job numbers to fresh pending leads (clears DID retry state)."""
        if not job_ids:
            return 0
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._reset_numbers_by_job_ids_sync, job_ids)

    def _reset_numbers_by_job_ids_sync(self, job_ids: List[int]) -> int:
        try:
            qb = get_query_builder()
            rowcount = qb.execute_query(
                "update",
                "convoxccs_mobile_numbers",
                values={
                    "status": "pending",
                    "to_be_dialed": 1,
                    "did_attempt_count": 0,
                    "next_retry_at": None,
                    "last_did_used": None,
                    "call_sid": None,
                    "did_exhausted_at": None,
                    "__set_modified_datetime__": True,
                },
                where={"job_id": {"operator": "IN", "value": job_ids}},
            )
            return rowcount
        except Exception as e:
            logger.error("Error resetting numbers by job_ids=%s: %s", job_ids, e)
            return 0

    async def get_did_attempt_count(self, number_id: int) -> Optional[int]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._get_did_attempt_count_sync, number_id)

    def _get_did_attempt_count_sync(self, number_id: int) -> Optional[int]:
        try:
            qb = get_query_builder()
            results = qb.execute_query(
                "select",
                "convoxccs_mobile_numbers",
                columns=["did_attempt_count"],
                where={"id": int(number_id)},
                limit=1,
            )
            if not results:
                return None
            return int(results[0].get("did_attempt_count") or 0)
        except Exception as e:
            logger.debug("get_did_attempt_count failed number_id=%s: %s", number_id, e)
            return None
    
    def _fetch_pending_numbers_for_campaign_sync(
        self,
        campaign_id: Optional[int] = None,
        batch_size: int = 200,
        status: str = "pending"
    ) -> List[Dict[str, Any]]:
        """Synchronous version of fetch_pending_numbers_for_campaign"""
        try:
            qb = get_query_builder()
            
            # Build WHERE clause
            where_clause = {
                'status': status,
                'to_be_dialed': 1
            }
            if campaign_id is None:
                where_clause['campaign_id'] = None  # IS NULL
            else:
                where_clause['campaign_id'] = campaign_id
            
            results = qb.execute_query(
                'select',
                'convoxccs_mobile_numbers',
                columns=['id', 'mobile_number', 'campaign_id', 'custom_fields', 'status', 'to_be_dialed'],
                where=where_clause,
                order_by=['id'],
                order_desc=False,
                limit=batch_size,
                for_update=True,
                skip_locked=True
            )
            
            # Parse custom_fields JSON
            for record in results:
                if record.get("custom_fields"):
                    try:
                        record["custom_fields"] = json.loads(record["custom_fields"])
                    except (json.JSONDecodeError, TypeError):
                        record["custom_fields"] = None
                else:
                    record["custom_fields"] = None
            
            return results
            
        except Exception as e:
            logger.error(f"Error fetching pending numbers for campaign {campaign_id}: {e}")
            return []
    
    async def update_numbers_status_batch(
        self,
        number_ids: List[int],
        new_status: str,
        from_status: Optional[str] = None
    ) -> int:
        """
        Update status for multiple mobile numbers in batch
        
        Args:
            number_ids: List of mobile number IDs to update
            new_status: New status value
            from_status: Optional - only update if current status matches
            
        Returns:
            Number of rows updated
        """
        if not number_ids:
            return 0
        
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._update_numbers_status_batch_sync,
            number_ids,
            new_status,
            from_status
        )
    
    def _update_numbers_status_batch_sync(
        self,
        number_ids: List[int],
        new_status: str,
        from_status: Optional[str] = None
    ) -> int:
        """
        Synchronous version of update_numbers_status_batch
        Sets to_be_dialed = 0 when status changes to 'processing', 'completed', or 'failed'
        """
        try:
            qb = get_query_builder()
            
            # Set to_be_dialed = 0 when status changes to processing/completed/failed
            set_to_be_dialed = 0 if new_status in ['processing', 'completed', 'failed'] else None
            
            values = {
                'status': new_status,
                '__set_modified_datetime__': True
            }
            if set_to_be_dialed is not None:
                values['to_be_dialed'] = set_to_be_dialed
            
            where_clause = {'id': {'operator': 'IN', 'value': number_ids}}
            if from_status:
                where_clause['status'] = from_status
            
            rowcount = qb.execute_query(
                'update',
                'convoxccs_mobile_numbers',
                values=values,
                where=where_clause
            )
            
            logger.debug(f"Updated {rowcount} mobile numbers to status '{new_status}'")
            return rowcount
            
        except Exception as e:
            logger.error(f"Error updating numbers status batch: {e}")
            return 0
    
    async def update_number_status(
        self,
        number_id: int,
        new_status: str,
        call_sid: Optional[str] = None
    ) -> bool:
        """
        Update status for a single mobile number
        
        Args:
            number_id: Mobile number ID
            new_status: New status value
            call_sid: Optional call SID to associate
            
        Returns:
            True if updated successfully
        """
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._update_number_status_sync,
            number_id,
            new_status,
            call_sid
        )

    async def get_statuses_by_ids(self, number_ids: List[int]) -> Dict[int, str]:
        if not number_ids:
            return {}
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._get_statuses_by_ids_sync, number_ids)

    def _get_statuses_by_ids_sync(self, number_ids: List[int]) -> Dict[int, str]:
        try:
            qb = get_query_builder()
            results = qb.execute_query(
                'select',
                'convoxccs_mobile_numbers',
                columns=['id', 'status'],
                where={'id': {'operator': 'IN', 'value': number_ids}},
            )
            return {int(r['id']): r.get('status') for r in results if r.get('id') is not None}
        except Exception as e:
            logger.error(f"Error fetching statuses by ids: {e}")
            return {}

    async def update_number_status_by_call_sid(
        self,
        call_sid: str,
        new_status: str,
        last_did_used: Optional[str] = None,
    ) -> bool:
        """
        Update status for a mobile_number row by call_sid.
        Used to finalize mobile_numbers when the call is completed and moved to call_details.
        """
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._update_number_status_by_call_sid_sync,
            call_sid,
            new_status,
            last_did_used,
        )

    def _update_number_status_by_call_sid_sync(
        self,
        call_sid: str,
        new_status: str,
        last_did_used: Optional[str] = None,
    ) -> bool:
        try:
            if not call_sid:
                return False
            qb = get_query_builder()
            set_to_be_dialed = 0 if new_status in ['processing', 'completed', 'failed'] else None
            values = {
                'status': new_status,
                '__set_modified_datetime__': True
            }
            if set_to_be_dialed is not None:
                values['to_be_dialed'] = set_to_be_dialed
            if last_did_used:
                values['last_did_used'] = str(last_did_used).strip()
            rowcount = qb.execute_query(
                'update',
                'convoxccs_mobile_numbers',
                values=values,
                where={'call_sid': call_sid}
            )
            return rowcount > 0
        except Exception as e:
            logger.error(f"Error updating mobile_numbers by call_sid={call_sid}: {e}")
            return False
    
    def _update_number_status_sync(
        self,
        number_id: int,
        new_status: str,
        call_sid: Optional[str] = None
    ) -> bool:
        """
        Synchronous version of update_number_status
        Sets to_be_dialed = 0 when status changes to 'processing', 'completed', or 'failed'
        """
        try:
            qb = get_query_builder()
            
            # Set to_be_dialed = 0 when number is being processed or completed/failed
            set_to_be_dialed = 0 if new_status in ['processing', 'completed', 'failed'] else None
            
            values = {
                'status': new_status,
                '__set_modified_datetime__': True
            }
            if call_sid:
                values['call_sid'] = call_sid
            if set_to_be_dialed is not None:
                values['to_be_dialed'] = set_to_be_dialed
            
            rowcount = qb.execute_query(
                'update',
                'convoxccs_mobile_numbers',
                values=values,
                where={'id': number_id}
            )
            
            return rowcount > 0
            
        except Exception as e:
            logger.error(f"Error updating number {number_id} status: {e}")
            return False
    
    async def fetch_numbers_for_recovery(
        self,
        statuses: List[str] = None
    ) -> List[Dict[str, Any]]:
        """
        Fetch mobile numbers with specific statuses for recovery
        Used on application restart to reload queued/processing numbers
        
        Args:
            statuses: List of statuses to fetch (default: ['queued', 'processing'])
            
        Returns:
            List of mobile number records grouped by campaign_id
        """
        if statuses is None:
            statuses = ["queued", "processing"]
        
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._fetch_numbers_for_recovery_sync,
            statuses
        )
    
    def _fetch_numbers_for_recovery_sync(
        self,
        statuses: List[str]
    ) -> List[Dict[str, Any]]:
        """
        Synchronous version of fetch_numbers_for_recovery
        For 'queued' status: Only fetch numbers where to_be_dialed = 1
        For 'processing' status: Fetch all (in-flight calls need recovery)
        """
        try:
            qb = get_query_builder()
            
            # Build WHERE clause: for 'queued' status, also check to_be_dialed = 1
            # Use raw SQL for complex OR conditions
            from sqlalchemy import text
            
            if 'queued' in statuses and 'processing' in statuses:
                # Complex OR condition - use raw SQL
                with qb.engine.connect() as conn:
                    result = conn.execute(text("""
                        SELECT id, mobile_number, campaign_id, custom_fields, status, to_be_dialed
                        FROM convoxccs_mobile_numbers WHERE (
                            (status = 'queued' AND to_be_dialed = 1)
                            OR status = 'processing'
                        )
                        ORDER BY campaign_id, id ASC
                    """))
                    results = [dict(row._mapping) for row in result]
            elif 'queued' in statuses:
                results = qb.execute_query(
                    'select',
                    'convoxccs_mobile_numbers',
                    columns=['id', 'mobile_number', 'campaign_id', 'custom_fields', 'status', 'to_be_dialed'],
                    where={'status': 'queued', 'to_be_dialed': 1},
                    order_by=['campaign_id', 'id']
                )
            else:
                # Only 'processing' or other statuses
                results = qb.execute_query(
                    'select',
                    'convoxccs_mobile_numbers',
                    columns=['id', 'mobile_number', 'campaign_id', 'custom_fields', 'status', 'to_be_dialed'],
                    where={'status': {'operator': 'IN', 'value': statuses}},
                    order_by=['campaign_id', 'id']
                )
            
            # Parse custom_fields JSON
            for record in results:
                if record.get("custom_fields"):
                    try:
                        record["custom_fields"] = json.loads(record["custom_fields"])
                    except (json.JSONDecodeError, TypeError):
                        record["custom_fields"] = None
                else:
                    record["custom_fields"] = None
            
            return results
            
        except Exception as e:
            logger.error(f"Error fetching numbers for recovery: {e}")
            return []

    async def get_mobile_number_by_call_sid(self, call_sid: str) -> Optional[Dict[str, Any]]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._get_mobile_number_by_call_sid_sync, call_sid)

    def _get_mobile_number_by_call_sid_sync(self, call_sid: str) -> Optional[Dict[str, Any]]:
        if not call_sid:
            return None
        try:
            qb = get_query_builder()
            results = qb.execute_query(
                "select",
                "convoxccs_mobile_numbers",
                columns=[
                    "id",
                    "mobile_number",
                    "campaign_id",
                    "custom_fields",
                    "status",
                    "did_attempt_count",
                    "next_retry_at",
                    "last_did_used",
                    "call_sid",
                ],
                where={"call_sid": call_sid},
                limit=1,
            )
            return results[0] if results else None
        except Exception as e:
            logger.error("Error fetching mobile number by call_sid=%s: %s", call_sid, e)
            return None

    def _schedule_did_retry_sync(
        self,
        number_id: int,
        did_attempt_count: int,
        next_retry_at,
        last_did_used: Optional[str] = None,
        expected_did_attempt_count: Optional[int] = None,
    ) -> bool:
        try:
            qb = get_query_builder()
            values: Dict[str, Any] = {
                "status": "pending",
                "to_be_dialed": 0,
                "did_attempt_count": int(did_attempt_count),
                "next_retry_at": next_retry_at,
                "call_sid": None,
                "did_exhausted_at": None,
                "__set_modified_datetime__": True,
            }
            if last_did_used:
                values["last_did_used"] = last_did_used
            where: Dict[str, Any] = {"id": number_id}
            if expected_did_attempt_count is not None:
                where["did_attempt_count"] = int(expected_did_attempt_count)
            rowcount = qb.execute_query(
                "update",
                "convoxccs_mobile_numbers",
                values=values,
                where=where,
            )
            return rowcount > 0
        except Exception as e:
            logger.error("Error scheduling DID retry for number_id=%s: %s", number_id, e)
            return False

    def _update_last_did_used_sync(self, number_id: int, last_did_used: str) -> bool:
        try:
            if not number_id or not last_did_used:
                return False
            qb = get_query_builder()
            rowcount = qb.execute_query(
                "update",
                "convoxccs_mobile_numbers",
                values={
                    "last_did_used": str(last_did_used).strip(),
                    "__set_modified_datetime__": True,
                },
                where={"id": number_id},
            )
            return rowcount > 0
        except Exception as e:
            logger.error("Error updating last_did_used for number_id=%s: %s", number_id, e)
            return False

    def _mark_did_exhausted_sync(self, number_id: int, last_did_used: str) -> bool:
        try:
            if not number_id:
                return False
            qb = get_query_builder()
            values: Dict[str, Any] = {
                "did_exhausted_at": utc_now(),
                "__set_modified_datetime__": True,
            }
            if last_did_used:
                values["last_did_used"] = str(last_did_used).strip()
            rowcount = qb.execute_query(
                "update",
                "convoxccs_mobile_numbers",
                values=values,
                where={"id": int(number_id)},
            )
            return rowcount > 0
        except Exception as e:
            logger.error("Error marking DID exhausted for number_id=%s: %s", number_id, e)
            return False

    async def reset_did_exhausted_for_new_day(self, campaign_id: int, limit: int = 500) -> int:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._reset_did_exhausted_for_new_day_sync,
            campaign_id,
            limit,
        )

    def _reset_did_exhausted_for_new_day_sync(self, campaign_id: int, limit: int) -> int:
        from sqlalchemy import text

        from repositories.query_builder import get_sqlalchemy_engine

        limit = max(1, int(limit or 1))
        schedule_clause = list_dialable_sql("mn", "ml")
        try:
            engine = get_sqlalchemy_engine()
            with engine.connect() as conn:
                result = conn.execute(
                    text(
                        f"""
                        UPDATE convoxccs_mobile_numbers mn
                        LEFT JOIN convoxccs_mobile_lists ml ON ml.list_id = mn.list_id
                        SET mn.status = 'pending',
                            mn.to_be_dialed = 1,
                            mn.did_attempt_count = 0,
                            mn.next_retry_at = NULL,
                            mn.last_did_used = NULL,
                            mn.call_sid = NULL,
                            mn.did_exhausted_at = NULL,
                            mn.modified_datetime = CURRENT_TIMESTAMP
                        WHERE mn.campaign_id = :campaign_id
                          AND mn.did_exhausted_at IS NOT NULL
                          AND DATE(mn.did_exhausted_at) < CURDATE()
                          AND {schedule_clause}
                        LIMIT :limit
                        """
                    ),
                    {"campaign_id": int(campaign_id), "limit": limit},
                )
                conn.commit()
                return int(getattr(result, "rowcount", 0) or 0)
        except Exception as e:
            logger.warning(
                "reset_did_exhausted_for_new_day failed campaign_id=%s: %s",
                campaign_id,
                e,
            )
            return 0

    async def restore_did_retry_pending_for_schedule(self, number_id: int) -> bool:
        """Return a promoted DID retry to DB pending; eligible again when list window opens."""
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._restore_did_retry_pending_for_schedule_sync, number_id)

    def _restore_did_retry_pending_for_schedule_sync(self, number_id: int) -> bool:
        from sqlalchemy import text

        from repositories.query_builder import get_sqlalchemy_engine

        try:
            engine = get_sqlalchemy_engine()
            with engine.connect() as conn:
                result = conn.execute(
                    text(
                        """
                        UPDATE convoxccs_mobile_numbers
                        SET status = 'pending',
                            to_be_dialed = 0,
                            next_retry_at = NOW(),
                            modified_datetime = CURRENT_TIMESTAMP
                        WHERE id = :number_id
                        """
                    ),
                    {"number_id": int(number_id)},
                )
                conn.commit()
                return int(getattr(result, "rowcount", 0) or 0) > 0
        except Exception as e:
            logger.error("Error restoring DID retry for schedule number_id=%s: %s", number_id, e)
            return False

    async def restore_queued_number_for_schedule(self, number_id: int) -> bool:
        """Return a queued first-dial number to pending until its list window opens."""
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._restore_queued_number_for_schedule_sync, number_id)

    def _restore_queued_number_for_schedule_sync(self, number_id: int) -> bool:
        try:
            qb = get_query_builder()
            rowcount = qb.execute_query(
                "update",
                "convoxccs_mobile_numbers",
                values={
                    "status": "pending",
                    "to_be_dialed": 1,
                    "__set_modified_datetime__": True,
                },
                where={"id": int(number_id)},
            )
            return rowcount > 0
        except Exception as e:
            logger.error("Error restoring queued number for schedule number_id=%s: %s", number_id, e)
            return False

    async def get_list_id_for_number(self, number_id: int) -> Optional[int]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._get_list_id_for_number_sync, number_id)

    def _get_list_id_for_number_sync(self, number_id: int) -> Optional[int]:
        try:
            qb = get_query_builder()
            results = qb.execute_query(
                "select",
                "convoxccs_mobile_numbers",
                columns=["list_id"],
                where={"id": int(number_id)},
                limit=1,
            )
            if not results:
                return None
            list_id = results[0].get("list_id")
            return int(list_id) if list_id is not None else None
        except Exception as e:
            logger.debug("get_list_id_for_number failed number_id=%s: %s", number_id, e)
            return None

    async def fetch_due_did_retries(self, campaign_id: int, limit: int = 50) -> List[Dict[str, Any]]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._fetch_due_did_retries_sync, campaign_id, limit)

    def _fetch_due_did_retries_sync(self, campaign_id: int, limit: int) -> List[Dict[str, Any]]:
        from sqlalchemy import text

        from repositories.query_builder import get_sqlalchemy_engine

        limit = max(1, int(limit or 1))
        try:
            engine = get_sqlalchemy_engine()
            with engine.connect() as conn:
                schedule_clause = list_dialable_sql("mn", "ml")
                rows = conn.execute(
                    text(
                        f"""
                        SELECT mn.id, mn.mobile_number, mn.campaign_id, mn.custom_fields,
                               mn.did_attempt_count, mn.next_retry_at, mn.list_id
                        FROM convoxccs_mobile_numbers mn
                        INNER JOIN convoxccs_campaigns c
                          ON c.campaign_id = mn.campaign_id
                         AND c.did_management_enabled = 1
                        LEFT JOIN convoxccs_mobile_lists ml ON ml.list_id = mn.list_id
                        WHERE mn.campaign_id = :campaign_id
                          AND mn.status = 'pending'
                          AND mn.did_attempt_count > 0
                          AND mn.next_retry_at IS NOT NULL
                          AND mn.next_retry_at <= NOW()
                          AND {schedule_clause}
                        ORDER BY mn.next_retry_at ASC, mn.id ASC
                        LIMIT :limit
                        FOR UPDATE SKIP LOCKED
                        """
                    ),
                    {"campaign_id": int(campaign_id), "limit": limit},
                ).fetchall()
            selected = [dict(r._mapping) for r in rows]
            for record in selected:
                if record.get("custom_fields"):
                    try:
                        record["custom_fields"] = json.loads(record["custom_fields"])
                    except Exception:
                        record["custom_fields"] = None
                else:
                    record["custom_fields"] = None
            return selected
        except Exception as e:
            logger.debug("fetch_due_did_retries unavailable for campaign %s: %s", campaign_id, e)
            return []

    async def reset_number_for_retry_requeue(self, number_id: int) -> bool:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._reset_number_for_retry_requeue_sync, number_id)

    def _reset_number_for_retry_requeue_sync(self, number_id: int) -> bool:
        try:
            qb = get_query_builder()
            rowcount = qb.execute_query(
                "update",
                "convoxccs_mobile_numbers",
                values={
                    "status": "pending",
                    "to_be_dialed": 0,
                    "__set_modified_datetime__": True,
                },
                where={"id": number_id},
            )
            return rowcount > 0
        except Exception as e:
            logger.error("Error resetting retry number %s: %s", number_id, e)
            return False

    async def mark_did_retry_queued(self, number_ids: List[int]) -> int:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._mark_did_retry_queued_sync, number_ids)

    def _mark_did_retry_queued_sync(self, number_ids: List[int]) -> int:
        if not number_ids:
            return 0
        try:
            qb = get_query_builder()
            return qb.execute_query(
                "update",
                "convoxccs_mobile_numbers",
                values={
                    "status": "queued",
                    "to_be_dialed": 0,
                    "next_retry_at": None,
                    "__set_modified_datetime__": True,
                },
                where={"id": {"operator": "IN", "value": number_ids}},
            )
        except Exception as e:
            logger.error("Error marking DID retries queued: %s", e)
            return 0
