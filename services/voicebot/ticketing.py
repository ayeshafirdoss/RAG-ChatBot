"""Ticketing integration disabled for this deployment."""

from typing import Optional


async def _initialize_ticketing_on_call_start(_connection) -> Optional[str]:
    return None


async def _speak_and_end_call(_connection, _message: str) -> None:
    return None


async def _create_ticket_from_call(_connection) -> bool:
    return False


def _append_assistant_message_to_log(_connection, _message: str) -> None:
    return None
