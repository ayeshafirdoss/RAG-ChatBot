import logging
from typing import Optional, Dict, Any
from repositories.db_helper import (
    get_db_connection,
    return_db_connection,
    _insert_webhook_log_sync
)
import asyncio

logger = logging.getLogger(__name__)


class WebhookRepository:
    
    async def create_webhook_log(
        self,
        call_sid: str,
        webhook_url: str,
        event_type: str,
        call_status: str,
        payload: Dict[str, Any],
        response_code: Optional[int] = None,
        response_body: Optional[str] = None,
        retry_count: int = 0
    ) -> bool:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            _insert_webhook_log_sync,
            call_sid, webhook_url, event_type, call_status,
            payload, response_code, response_body, retry_count
        )
    
    async def update_webhook_log(
        self,
        call_sid: str,
        event_type: str,
        response_code: int,
        response_body: Optional[str] = None,
        retry_count: Optional[int] = None,
    ) -> bool:
        import pymysql
        conn = None
        max_retries = 2
        retry_count = 0
        
        while retry_count < max_retries:
            try:
                conn = get_db_connection()
                if not conn:
                    retry_count += 1
                    continue
                
                cursor = conn.cursor()
                if retry_count is None:
                    sql = """
                    UPDATE convoxccs_webhook_logs 
                    SET response_code = %s, response_body = %s 
                    WHERE call_sid = %s AND event_type = %s 
                    ORDER BY created_datetime DESC LIMIT 1
                    """
                    cursor.execute(sql, (response_code, response_body, call_sid, event_type))
                else:
                    sql = """
                    UPDATE convoxccs_webhook_logs 
                    SET response_code = %s, response_body = %s, retry_count = %s
                    WHERE call_sid = %s AND event_type = %s 
                    ORDER BY created_datetime DESC LIMIT 1
                    """
                    cursor.execute(sql, (response_code, response_body, retry_count, call_sid, event_type))
                conn.commit()
                return_db_connection(conn)
                return True
                
            except (pymysql.OperationalError, pymysql.InterfaceError) as e:
                logger.warning(f"Database connection error (retry {retry_count + 1}/{max_retries}): {e}")
                if conn:
                    try:
                        conn.rollback()
                        return_db_connection(conn)
                    except:
                        pass
                    conn = None
                retry_count += 1
                if retry_count < max_retries:
                    import time
                    time.sleep(0.1 * retry_count)
                continue
            except Exception as e:
                logger.error(f"Error updating webhook log: {e}", exc_info=True)
                if conn:
                    try:
                        conn.rollback()
                        return_db_connection(conn)
                    except:
                        pass
                return False
        
        return False
