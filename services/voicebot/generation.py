"""LLM response generation tracking and cancellation."""
import asyncio
from typing import Optional

def _invalidate_active_response(connection, reason: str = "superseded") -> int:
    connection.active_response_generation += 1
    connection.active_response_reason = reason
    active_task = getattr(connection, "active_response_task", None)
    current_task = None
    try:
        current_task = asyncio.current_task()
    except RuntimeError:
        current_task = None
    if active_task and active_task is not current_task and not active_task.done():
        active_task.cancel()
    return connection.active_response_generation


def _start_response_generation(connection, reason: str = "caller_turn") -> int:
    return _invalidate_active_response(connection, reason=reason)


def _response_generation_is_current(connection, generation_id: Optional[int]) -> bool:
    return generation_id is not None and generation_id == getattr(connection, "active_response_generation", None)
