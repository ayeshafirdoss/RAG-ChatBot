"""Builtin tool catalog for the bot management UI."""
from __future__ import annotations

from typing import Any, Dict, List

TOOL_CATALOG: List[Dict[str, Any]] = [
    {
        "id": "transfer_call",
        "tool_name": "transfer_call",
        "label": "Transfer to Human Agent",
        "description": "Transfer the caller to a human agent when they ask for a person or need escalation.",
        "parameters_schema": {
            "type": "object",
            "properties": {
                "reason": {"type": "string", "description": "Brief reason for transfer"},
                "message": {"type": "string", "description": "Message spoken before transfer"},
            },
        },
        "handler_type": "builtin",
        "handler_config": {
            "handler": "transfer_call",
            "target": "",
        },
    },
    {
        "id": "end_call",
        "tool_name": "end_call",
        "label": "End Call",
        "description": "End the phone call politely when the conversation is complete.",
        "parameters_schema": {
            "type": "object",
            "properties": {
                "message": {"type": "string", "description": "Closing message before hangup"},
            },
        },
        "handler_type": "builtin",
        "handler_config": {"handler": "end_call"},
    },
    {
        "id": "create_ticket",
        "tool_name": "create_ticket",
        "label": "Create Support Ticket",
        "description": "Create a support ticket from the current call transcription.",
        "parameters_schema": {
            "type": "object",
            "properties": {
                "message": {"type": "string", "description": "Message spoken after ticket creation"},
            },
        },
        "handler_type": "builtin",
        "handler_config": {"handler": "create_ticket"},
    },
    {
        "id": "speak",
        "tool_name": "speak",
        "label": "Speak Fixed Message",
        "description": "Speak a configured message without ending the call.",
        "parameters_schema": {
            "type": "object",
            "properties": {
                "message": {"type": "string", "description": "Message to speak"},
            },
        },
        "handler_type": "builtin",
        "handler_config": {"handler": "speak"},
    },
]

VALIDATION_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "transfer_confirm_yes",
        "rule_name": "transfer_confirm_yes",
        "label": 'Transfer when caller says "yes"',
        "trigger_on": "user_input",
        "rule_type": "affirmative",
        "rule_config": {},
        "on_match": "tool",
        "on_match_tool": "transfer_call",
        "sort_order": 1,
    },
    {
        "id": "transfer_confirm_no",
        "rule_name": "transfer_confirm_no",
        "label": 'Decline transfer when caller says "no"',
        "trigger_on": "user_input",
        "rule_type": "negative",
        "rule_config": {},
        "on_match": "speak",
        "on_match_message": "Okay. Let me know if I can help with anything else.",
        "sort_order": 2,
    },
    {
        "id": "out_of_scope_reply",
        "rule_name": "out_of_scope_reply",
        "label": "Replace out-of-scope LLM replies",
        "trigger_on": "llm_output",
        "rule_type": "out_of_scope",
        "rule_config": {},
        "on_match": "speak",
        "on_match_message": "I don't have information about that.",
        "sort_order": 3,
    },
    {
        "id": "transfer_offer_detected",
        "rule_name": "transfer_offer_detected",
        "label": "Detect transfer offer from bot",
        "trigger_on": "llm_output",
        "rule_type": "transfer_offer",
        "rule_config": {},
        "on_match": "transfer_offer",
        "sort_order": 4,
    },
    {
        "id": "goodbye_detected",
        "rule_name": "goodbye_detected",
        "label": "End call on goodbye",
        "trigger_on": "llm_output",
        "rule_type": "goodbye",
        "rule_config": {},
        "on_match": "end_call",
        "sort_order": 5,
    },
]


def get_tool_catalog() -> List[Dict[str, Any]]:
    return list(TOOL_CATALOG)


def get_validation_presets() -> List[Dict[str, Any]]:
    return list(VALIDATION_PRESETS)
