
import logging
from typing import Optional, Dict, Any
from repositories.db_helper import (
    get_db_connection,
    return_db_connection,
    _insert_api_request_log_sync
)
import asyncio

logger = logging.getLogger(__name__)


class ApiRequestRepository:
    
    async def create_api_request_log(
        self,
        request_id: str,
        call_sid: Optional[str],
        client_id: str,
        endpoint: str,
        method: str,
        request_payload: Dict[str, Any],
        response_code: int,
        response_payload: Optional[Dict[str, Any]] = None
    ) -> bool:
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            _insert_api_request_log_sync,
            request_id, call_sid, client_id, endpoint, method,
            request_payload, response_code, response_payload
        )
