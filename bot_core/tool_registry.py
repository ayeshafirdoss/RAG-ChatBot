"""Execute built-in and configured bot tools."""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from bot_core.models import BotConfig, ToolDef, ToolResult

logger = logging.getLogger(__name__)


class ToolRegistry:
    async def execute(
        self,
        tool_name: str,
        args: Dict[str, Any],
        connection,
        config: Optional[BotConfig] = None,
    ) -> ToolResult:
        tool_def = self._find_tool(config, tool_name)
        handler_key = tool_name
        if tool_def and tool_def.handler_config.get("handler"):
            handler_key = str(tool_def.handler_config["handler"])

        handler = getattr(self, f"_tool_{handler_key}", None)
        if handler is None:
            logger.warning("Unknown tool handler: %s", tool_name)
            return ToolResult(success=False, message=f"Tool {tool_name} is not available.", action="continue")

        try:
            return await handler(args or {}, connection, config, tool_def)
        except Exception as exc:
            logger.error("Tool %s failed: %s", tool_name, exc, exc_info=True)
            return ToolResult(
                success=False,
                message="I could not complete that action right now.",
                action="continue",
            )

    def _find_tool(self, config: Optional[BotConfig], tool_name: str) -> Optional[ToolDef]:
        if not config:
            return None
        for tool in config.tools:
            if tool.tool_name == tool_name:
                return tool
        return None

    async def _tool_transfer_call(self, args, connection, config, tool_def) -> ToolResult:
        from services.voicebot.call_control import _send_transfer_event, resolve_transfer_target
        from services.voicebot.intent import get_sales_consent_message, _is_third_person_narration

        handler_config = (tool_def.handler_config if tool_def else None) or {}
        voice_settings = (config.voice_settings if config else None) or {}
        default_announce = (
            voice_settings.get("transfer_announce_message")
            or voice_settings.get("transferAnnounceMessage")
            or "Sure, I will transfer your call to a human agent now."
        )
        message = (
            args.get("message")
            or handler_config.get("message")
            or default_announce
        )
        if _is_third_person_narration(str(message)):
            message = default_announce
        target = (
            args.get("target")
            or args.get("to")
            or args.get("target_number")
            or handler_config.get("target")
            or handler_config.get("transfer_to")
            or handler_config.get("target_number")
            or handler_config.get("to")
            or None
        )
        resolved = resolve_transfer_target(
            connection,
            target=str(target).strip() if target else None,
        )
        if not resolved:
            spoken = str(message or "").strip()
            if (
                not spoken
                or spoken == default_announce
                or _is_third_person_narration(spoken)
            ):
                spoken = get_sales_consent_message(voice_settings)
            connection.sales_offer_pending = True
            connection.transfer_offer_pending = False
            connection.is_streaming = True
            logger.info(
                "[%s] transfer_call has no target; offering sales/callback consent instead",
                getattr(connection, "uuid", "?"),
            )
            return ToolResult(success=True, message=str(spoken), action="speak")

        await _send_transfer_event(
            connection,
            reason=args.get("reason") or "tool_transfer_call",
            target=resolved,
        )
        connection.transfer_initiated = True
        connection.transfer_offer_pending = False
        connection.sales_offer_pending = False
        return ToolResult(success=True, message=str(message), action="transfer")

    async def _tool_end_call(self, args, connection, config, tool_def) -> ToolResult:
        message = (
            args.get("message")
            or (tool_def.handler_config or {}).get("message")
            or "Thank you for calling. Have a great day."
        )
        connection.conversation_active = False
        connection.is_streaming = True
        connection.pending_hangup = True
        return ToolResult(success=True, message=message, action="end_call")

    async def _tool_create_ticket(self, args, connection, config, tool_def) -> ToolResult:
        from services.voicebot.ticketing import (
            TICKET_CREATED_SUCCESS_MESSAGE,
            _append_assistant_message_to_log,
            _create_ticket_from_call,
        )

        created = await _create_ticket_from_call(connection)
        if not created:
            from services.voicebot.call_control import _send_transfer_event

            await _send_transfer_event(connection, reason="ticket_creation_failed")
            return ToolResult(success=False, action="transfer", message="Transferring you to support.")

        message = args.get("message") or TICKET_CREATED_SUCCESS_MESSAGE
        _append_assistant_message_to_log(connection, message)
        connection.ticket_closing_message_spoken = True
        connection.conversation_active = False
        connection.pending_hangup = True
        return ToolResult(success=True, message=message, action="end_call")

    async def _tool_speak(self, args, connection, config, tool_def) -> ToolResult:
        message = args.get("message") or (tool_def.handler_config or {}).get("message") or ""
        if not message:
            return ToolResult(success=False, action="continue")
        connection.is_streaming = True
        return ToolResult(success=True, message=message, action="speak")


_registry: ToolRegistry | None = None


def get_tool_registry() -> ToolRegistry:
    global _registry
    if _registry is None:
        _registry = ToolRegistry()
    return _registry
