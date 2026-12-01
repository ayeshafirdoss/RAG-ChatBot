
import logging
from typing import Optional
from repositories.db_helper import validate_client_exists, ClientNotFoundError
import asyncio

logger = logging.getLogger(__name__)


class ClientRepository:
    
    async def validate_client_exists(
        self,
        client_id: str
    ) -> bool:
        """
        Validate that a client exists in client_details table.
        Raises ClientNotFoundError if client does not exist.
        
        Args:
            client_id: The client ID to validate
            
        Returns:
            True if client exists
            
        Raises:
            ClientNotFoundError: If client does not exist
        """
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(
            None,
            validate_client_exists,
            client_id
        )
