"""
Service Dependencies
Dependency injection for services
"""

from pathlib import Path
from services.call_service import CallService
from utils.config import get_calls_logs_dir

# Initialize services (singleton pattern)
_logs_dir = Path(get_calls_logs_dir())
_call_service: CallService = None


def get_call_service() -> CallService:
    """Get or create CallService instance"""
    global _call_service
    if _call_service is None:
        _call_service = CallService(_logs_dir)
    return _call_service
