import logging
from typing import Optional, Dict, Any, List
from datetime import datetime
import asyncio
import pymysql

from repositories.query_builder import get_query_builder
from repositories.db_helper import get_db_connection, return_db_connection

logger = logging.getLogger(__name__)


class MobileJobRepository:
    
    async def create_job(
        self,
        file_name: str,
        file_path: str,
        campaign_id: int,
        list_id: Optional[int] = None,
        duplicate_check: bool = False
    ) -> Optional[int]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._create_job_sync,
            file_name,
            file_path,
            campaign_id,
            list_id,
            duplicate_check
        )
    
    def _create_job_sync(
        self,
        file_name: str,
        file_path: str,
        campaign_id: int,
        list_id: Optional[int] = None,
        duplicate_check: bool = False
    ) -> Optional[int]:
        try:
            qb = get_query_builder()
            values = {
                'file_name': file_name,
                'file_path': file_path,
                'campaign_id': campaign_id,
                'list_id': list_id,
                'duplicate_check': duplicate_check,
                'status': 'processing'
            }
            job_id = qb.execute_query('insert', 'convoxccs_mobile_import_jobs', values=values)
            logger.info(f"Created import job: {job_id}")
            return job_id
        except Exception as e:
            logger.error(f"Error creating job: {e}")
            return None
    
    async def update_job_status(
        self,
        job_id: int,
        status: str,
        total_records: Optional[int] = None,
        valid_mobile_numbers: Optional[int] = None,
        invalid_mobile_numbers: Optional[int] = None,
        inserted_count: Optional[int] = None,
        failed_count: Optional[int] = None,
        skipped_count: Optional[int] = None,
        error_message: Optional[str] = None
    ) -> bool:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._update_job_status_sync,
            job_id,
            status,
            total_records,
            valid_mobile_numbers,
            invalid_mobile_numbers,
            inserted_count,
            failed_count,
            skipped_count,
            error_message
        )
    
    def _update_job_status_sync(
        self,
        job_id: int,
        status: str,
        total_records: Optional[int] = None,
        valid_mobile_numbers: Optional[int] = None,
        invalid_mobile_numbers: Optional[int] = None,
        inserted_count: Optional[int] = None,
        failed_count: Optional[int] = None,
        skipped_count: Optional[int] = None,
        error_message: Optional[str] = None
    ) -> bool:
        try:
            qb = get_query_builder()
            
            values = {'status': status}
            
            if total_records is not None:
                values['total_records'] = total_records
            if valid_mobile_numbers is not None:
                values['valid_mobile_numbers'] = valid_mobile_numbers
            if invalid_mobile_numbers is not None:
                values['invalid_mobile_numbers'] = invalid_mobile_numbers
            if inserted_count is not None:
                values['inserted_count'] = inserted_count
            if failed_count is not None:
                values['failed_count'] = failed_count
            if skipped_count is not None:
                values['skipped_count'] = skipped_count
            if error_message is not None:
                values['error_message'] = error_message
            
            if status in ['completed', 'failed']:
                values['__set_completed_datetime__'] = True
            
            rowcount = qb.execute_query(
                'update',
                'convoxccs_mobile_import_jobs',
                values=values,
                where={'job_id': job_id}
            )
            
            logger.debug(f"Updated job {job_id}: status={status}")
            return rowcount > 0
            
        except Exception as e:
            logger.error(f"Error updating job {job_id}: {e}")
            return False
    
    async def get_job(self, job_id: int) -> Optional[Dict[str, Any]]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._get_job_sync,
            job_id
        )
    
    def _get_job_sync(self, job_id: int) -> Optional[Dict[str, Any]]:
        conn = get_db_connection()
        if not conn:
            return None
        
        try:
            cursor = conn.cursor(pymysql.cursors.DictCursor)
            sql = "SELECT * FROM convoxccs_mobile_import_jobs WHERE job_id = %s LIMIT 1"
            cursor.execute(sql, (job_id,))
            result = cursor.fetchone()
            return result
        except Exception as e:
            logger.error(f"Error getting job {job_id}: {e}")
            return None
        finally:
            return_db_connection(conn)
    
    async def update_job_file_path(self, job_id: int, file_path: str) -> bool:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._update_job_file_path_sync,
            job_id,
            file_path
        )
    
    def _update_job_file_path_sync(self, job_id: int, file_path: str) -> bool:
        try:
            qb = get_query_builder()
            rowcount = qb.execute_query(
                'update',
                'convoxccs_mobile_import_jobs',
                values={'file_path': file_path},
                where={'job_id': job_id}
            )
            logger.debug(f"Updated job {job_id} file_path: {file_path}")
            return rowcount > 0
        except Exception as e:
            logger.error(f"Error updating job {job_id} file_path: {e}")
            return False
    
    async def get_jobs_by_status(self, status: str) -> List[Dict[str, Any]]:
        """Get all jobs with a specific status"""
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._get_jobs_by_status_sync,
            status
        )
    
    def _get_jobs_by_status_sync(self, status: str) -> List[Dict[str, Any]]:
        """Synchronous version of get_jobs_by_status"""
        try:
            qb = get_query_builder()
            results = qb.execute_query(
                'select',
                'convoxccs_mobile_import_jobs',
                columns=['*'],
                where={'status': status},
                order_by=['created_datetime']
            )
            return results
        except Exception as e:
            logger.error(f"Error getting jobs by status '{status}': {e}")
            return []

    async def get_latest_job_for_list(self, list_id: int) -> Optional[Dict[str, Any]]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._get_latest_job_for_list_sync,
            list_id
        )

    def _get_latest_job_for_list_sync(self, list_id: int) -> Optional[Dict[str, Any]]:
        try:
            qb = get_query_builder()
            results = qb.execute_query(
                'select',
                'convoxccs_mobile_import_jobs',
                columns=['*'],
                where={'list_id': list_id},
                order_by=['job_id'],
                order_desc=True,
                limit=1
            )
            return results[0] if results else None
        except Exception as e:
            logger.error(f"Error getting latest job for list {list_id}: {e}")
            return None

    async def get_jobs_for_list(self, list_id: int) -> List[Dict[str, Any]]:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._get_jobs_for_list_sync,
            list_id
        )

    def _get_jobs_for_list_sync(self, list_id: int) -> List[Dict[str, Any]]:
        try:
            qb = get_query_builder()
            results = qb.execute_query(
                'select',
                'convoxccs_mobile_import_jobs',
                columns=['job_id', 'file_name', 'file_path', 'campaign_id', 'list_id', 'status', 'created_datetime'],
                where={'list_id': list_id},
                order_by=['job_id'],
                order_desc=True
            )
            return results
        except Exception as e:
            logger.error(f"Error getting jobs for list {list_id}: {e}")
            return []

    async def delete_job(self, job_id: int) -> bool:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._delete_job_sync,
            job_id
        )

    def _delete_job_sync(self, job_id: int) -> bool:
        try:
            qb = get_query_builder()
            rowcount = qb.execute_query(
                'delete',
                'convoxccs_mobile_import_jobs',
                where={'job_id': job_id}
            )
            return rowcount > 0
        except Exception as e:
            logger.error(f"Error deleting job {job_id}: {e}")
            return False

    async def update_job_status_simple(self, job_id: int, status: str) -> bool:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            self._update_job_status_simple_sync,
            job_id,
            status
        )

    def _update_job_status_simple_sync(self, job_id: int, status: str) -> bool:
        try:
            qb = get_query_builder()
            values = {'status': status}
            if status in ['completed', 'failed']:
                values['__set_completed_datetime__'] = True
            rowcount = qb.execute_query(
                'update',
                'convoxccs_mobile_import_jobs',
                values=values,
                where={'job_id': job_id}
            )
            return rowcount > 0
        except Exception as e:
            logger.error(f"Error updating job {job_id}: {e}")
            return False
