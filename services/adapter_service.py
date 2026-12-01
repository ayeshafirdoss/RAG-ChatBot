
import logging
from typing import Optional, Dict, Any
from pathlib import Path
from adapters.livekit_adapter import LiveKitExotelAdapter
from utils.config import (
    get_livekit_ws_url,
    get_livekit_api_key,
    get_livekit_api_secret,
    get_calls_logs_dir
)

logger = logging.getLogger(__name__)


class AdapterService:
    
    def __init__(self, logs_dir: Path):
        if logs_dir.name == "logs" or str(logs_dir).endswith("/logs"):
            self.logs_dir = Path(get_calls_logs_dir())
        else:
            self.logs_dir = logs_dir
        self.active_adapters: Dict[str, LiveKitExotelAdapter] = {}
        self.livekit_ws_url = get_livekit_ws_url()
        self.livekit_api_key = get_livekit_api_key()
        self.livekit_api_secret = get_livekit_api_secret()
    
    def get_active_adapters(self) -> Dict[str, LiveKitExotelAdapter]:
        return self.active_adapters.copy()
    
    def get_adapter(self, room_name: str) -> Optional[LiveKitExotelAdapter]:
        return self.active_adapters.get(room_name)
    
    def create_adapter(
        self,
        room_name: str,
        websocket_url: str,
        call_sid: str,
        account_sid: str,
        custom_field: Optional[Dict[str, Any]] = None,
        status_callback: Optional[str] = None,
        from_number: Optional[str] = None,
        to_number: Optional[str] = None,
        recording_enabled: Optional[bool] = None,
        event_callback: Optional[Any] = None,
        websocket_headers: Optional[Dict[str, str]] = None,
    ) -> LiveKitExotelAdapter:
        log_dir_abs = self.logs_dir.resolve()
        
        custom_field_dict = None
        if custom_field:
            if hasattr(custom_field, 'model_dump'):
                custom_field_dict = custom_field.model_dump()
            elif hasattr(custom_field, 'dict'):
                custom_field_dict = custom_field.dict()
            else:
                custom_field_dict = dict(custom_field) if custom_field else None
        
        adapter = LiveKitExotelAdapter(
            room_name=room_name,
            ai_websocket_url=websocket_url,
            ai_websocket_headers=websocket_headers,
            livekit_url=self.livekit_ws_url,
            livekit_api_key=self.livekit_api_key,
            livekit_api_secret=self.livekit_api_secret,
            event_callback=event_callback,
            sample_rate=8000,
            num_channels=1,
            log_dir=str(log_dir_abs),
            log_format="json",
            log_file_uuid=call_sid,
            account_sid=account_sid,
            custom_field=custom_field_dict,
            status_callback=status_callback,
            call_sid=call_sid,
            from_number=from_number,
            to_number=to_number,
            recording_enabled=recording_enabled,
        )
        
        self.active_adapters[room_name] = adapter
        
        logger.info(f"Created adapter for room: {room_name}, call_sid: {call_sid}")
        return adapter
    
    async def start_adapter(self, adapter: LiveKitExotelAdapter) -> None:
        try:
            await adapter.start()
        except Exception as e:
            logger.error(f"Error in adapter: {e}", exc_info=True)
        finally:
            if adapter.room_name in self.active_adapters:
                del self.active_adapters[adapter.room_name]
            logger.info(f"Adapter stopped for room: {adapter.room_name}")
    
    async def validate_websocket_connection(
        self,
        websocket_url: str,
        room_name: str,
        call_sid: str,
        websocket_headers: Optional[Dict[str, str]] = None,
    ) -> tuple[bool, Optional[str]]:
        try:
            temp_adapter = LiveKitExotelAdapter(
                room_name=room_name,
                ai_websocket_url=websocket_url,
                ai_websocket_headers=websocket_headers,
                livekit_url=self.livekit_ws_url,
                livekit_api_key=self.livekit_api_key,
                livekit_api_secret=self.livekit_api_secret,
                event_callback=None,
                sample_rate=16000,
                num_channels=1,
                log_dir=str(self.logs_dir.resolve()),
                log_format="json",
                log_file_uuid=call_sid,
                account_sid="",
                custom_field=None,
                status_callback=None,
                call_sid=call_sid,
                from_number=None,
                to_number=None,
                recording_enabled=False,
            )
            
            websocket_valid, websocket_error = await temp_adapter.validate_websocket_connection()
            return websocket_valid, websocket_error
        
        except Exception as e:
            logger.error(f"Error validating WebSocket connection: {e}", exc_info=True)
            return False, str(e)
