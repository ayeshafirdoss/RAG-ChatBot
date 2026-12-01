"""Orchestrate validations and tools around a voice turn."""
from __future__ import annotations

from typing import Any, Dict, Optional

from bot_core.models import BotConfig, ValidationOutcome
from bot_core.tool_registry import get_tool_registry
from bot_core.validation_engine import get_validation_engine


class ConversationEngine:
    def __init__(self):
        self._validator = get_validation_engine()
        self._tools = get_tool_registry()

    def pre_llm_validation(
        self, transcript: str, connection, config: BotConfig
    ) -> Optional[ValidationOutcome]:
        return self._validator.evaluate("user_input", transcript, config, connection)

    def post_llm_validation(
        self, reply: str, connection, config: BotConfig
    ) -> Optional[ValidationOutcome]:
        return self._validator.evaluate("llm_output", reply, config, connection)

    async def apply_outcome(
        self,
        outcome: ValidationOutcome,
        connection,
        config: BotConfig,
    ) -> Dict[str, Any]:
        action = outcome.action or "continue"
        result = {
            "handled": outcome.handled,
            "action": action,
            "message": outcome.message,
            "callstatus": "continue",
        }

        if action == "speak" and outcome.message:
            connection.is_streaming = True
            await connection.tts_queue.put(outcome.message)
            result["handled"] = True
            return result

        if action == "transfer_offer":
            connection.transfer_offer_pending = True
            if outcome.message:
                connection.is_streaming = True
                await connection.tts_queue.put(outcome.message)
            return result

        if action == "tool" and outcome.tool_name:
            tool_result = await self._tools.execute(
                outcome.tool_name, outcome.tool_args, connection, config
            )
            if tool_result.message and tool_result.action in ("speak", "transfer", "end_call"):
                if tool_result.action != "transfer" or not outcome.message:
                    await connection.tts_queue.put(tool_result.message)
            result["handled"] = True
            result["action"] = tool_result.action
            result["message"] = tool_result.message
            if tool_result.action == "end_call":
                result["callstatus"] = "endconversation"
            return result

        if action == "transfer":
            tool_result = await self._tools.execute("transfer_call", {}, connection, config)
            result["handled"] = True
            result["action"] = "transfer"
            result["message"] = tool_result.message
            return result

        if action == "end_call":
            if outcome.message:
                connection.is_streaming = True
                await connection.tts_queue.put(outcome.message)
            connection.conversation_active = False
            connection.pending_hangup = True
            result["handled"] = True
            result["callstatus"] = "endconversation"
            return result

        if action == "fallback" and outcome.message:
            connection.is_streaming = True
            await connection.tts_queue.put(outcome.message)
            result["handled"] = True
            return result

        return result

    async def execute_llm_tool_calls(
        self,
        tool_calls: list,
        connection,
        config: BotConfig,
    ) -> Optional[str]:
        messages = []
        for call in tool_calls or []:
            name = call.get("name") or call.get("tool_name")
            args = call.get("arguments") or call.get("args") or {}
            if isinstance(args, str):
                import json

                try:
                    args = json.loads(args)
                except Exception:
                    args = {}
            tool_result = await self._tools.execute(name, args, connection, config)
            if tool_result.message:
                messages.append(tool_result.message)
            if tool_result.action == "end_call":
                connection.pending_hangup = True
                connection.conversation_active = False
            if tool_result.action == "transfer":
                return tool_result.message
        return " ".join(messages).strip() or None


_engine_instance: ConversationEngine | None = None


def get_conversation_engine() -> ConversationEngine:
    global _engine_instance
    if _engine_instance is None:
        _engine_instance = ConversationEngine()
    return _engine_instance
