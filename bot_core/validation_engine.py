"""Evaluate DB-driven validation rules."""
from __future__ import annotations

import re
from typing import List, Optional

from bot_core.models import BotConfig, ValidationOutcome, ValidationRule
from bot_core.session_state import is_appointment_booking_bot
from services.voicebot.intent import (
    _is_affirmative,
    _is_goodbye_text,
    _is_negative,
    _is_out_of_scope_reply,
    _is_transfer_offer,
    detect_conversation_ending_intent,
    get_human_transfer_offer_message,
    offer_human_on_out_of_scope,
)


class ValidationEngine:
    def evaluate(
        self,
        trigger_on: str,
        text: str,
        config: BotConfig,
        connection=None,
    ) -> Optional[ValidationOutcome]:
        rules = [
            rule
            for rule in (config.validations or [])
            if rule.enabled and rule.trigger_on == trigger_on
        ]
        if not rules:
            return self._legacy_fallback(trigger_on, text, config, connection)

        for rule in rules:
            if rule.rule_type in ("affirmative", "negative") and connection:
                if not getattr(connection, "transfer_offer_pending", False):
                    continue
            matched = self._matches(rule, text, config, connection)
            if matched:
                outcome = self._outcome_from_rule(rule, matched=True, config=config)
                if outcome.action != "continue" or outcome.message or outcome.tool_name:
                    return outcome
        return None

    def _legacy_fallback(
        self, trigger_on: str, text: str, config: BotConfig, connection
    ) -> Optional[ValidationOutcome]:
        if trigger_on == "user_input":
            if connection and getattr(connection, "transfer_offer_pending", False):
                if _is_affirmative(text):
                    return ValidationOutcome(
                        matched=True,
                        action="tool",
                        tool_name="transfer_call",
                        stop_processing=True,
                        rule_name="legacy_transfer_confirm",
                    )
                if _is_negative(text):
                    return ValidationOutcome(
                        matched=True,
                        action="speak",
                        message="Okay. Let me know if I can help with anything else.",
                        stop_processing=True,
                        rule_name="legacy_transfer_decline",
                    )
            if detect_conversation_ending_intent(text):
                return ValidationOutcome(
                    matched=True,
                    action="end_call",
                    stop_processing=False,
                    rule_name="legacy_end_intent",
                )
        if trigger_on == "llm_output":
            if config and is_appointment_booking_bot(config):
                if _is_transfer_offer(text):
                    return ValidationOutcome(
                        matched=True,
                        action="transfer_offer",
                        stop_processing=False,
                        rule_name="legacy_transfer_offer",
                    )
                if _is_goodbye_text(text):
                    return ValidationOutcome(
                        matched=True,
                        action="end_call",
                        stop_processing=False,
                        rule_name="legacy_goodbye",
                    )
                return None
            if _is_out_of_scope_reply(text) and not _is_transfer_offer(text):
                vs = (config.voice_settings if config else None) or {}
                if offer_human_on_out_of_scope(vs):
                    return ValidationOutcome(
                        matched=True,
                        action="transfer_offer",
                        message=get_human_transfer_offer_message(vs),
                        stop_processing=False,
                        rule_name="legacy_out_of_scope_transfer_offer",
                    )
                return ValidationOutcome(
                    matched=True,
                    action="speak",
                    message=config.out_of_scope_response,
                    stop_processing=False,
                    rule_name="legacy_out_of_scope",
                )
            if _is_transfer_offer(text):
                return ValidationOutcome(
                    matched=True,
                    action="transfer_offer",
                    stop_processing=False,
                    rule_name="legacy_transfer_offer",
                )
            if _is_goodbye_text(text):
                return ValidationOutcome(
                    matched=True,
                    action="end_call",
                    stop_processing=False,
                    rule_name="legacy_goodbye",
                )
        return None

    def _matches(self, rule: ValidationRule, text: str, config: BotConfig, connection) -> bool:
        cfg = rule.rule_config or {}
        value = text or ""
        lower = value.lower().strip()
        rule_type = (rule.rule_type or "").lower()

        if rule_type == "regex":
            pattern = cfg.get("pattern") or cfg.get("regex") or ""
            return bool(pattern and re.search(pattern, value, flags=re.IGNORECASE))
        if rule_type == "contains":
            phrases = cfg.get("phrases") or cfg.get("keywords") or []
            return any(str(p).lower() in lower for p in phrases)
        if rule_type == "not_contains":
            phrases = cfg.get("phrases") or cfg.get("keywords") or []
            return not any(str(p).lower() in lower for p in phrases)
        if rule_type == "max_length":
            return len(value) > int(cfg.get("max", cfg.get("limit", 0)))
        if rule_type == "min_length":
            return len(value.strip()) < int(cfg.get("min", cfg.get("limit", 0)))
        if rule_type == "ending_intent":
            return detect_conversation_ending_intent(value)
        if rule_type == "out_of_scope":
            return _is_out_of_scope_reply(value)
        if rule_type == "transfer_offer":
            return _is_transfer_offer(value)
        if rule_type == "affirmative":
            return _is_affirmative(value)
        if rule_type == "negative":
            return _is_negative(value)
        if rule_type == "goodbye":
            return _is_goodbye_text(value)
        if rule_type == "equals":
            target = str(cfg.get("value") or "").lower()
            return lower == target
        return False

    def _outcome_from_rule(
        self, rule: ValidationRule, matched: bool, config: Optional[BotConfig] = None
    ) -> ValidationOutcome:
        if matched:
            action = rule.on_match or "continue"
            message = rule.on_match_message
            if (rule.rule_type or "").lower() == "out_of_scope" and config:
                vs = config.voice_settings or {}
                if offer_human_on_out_of_scope(vs):
                    action = "transfer_offer"
                    message = get_human_transfer_offer_message(vs)
            return ValidationOutcome(
                matched=True,
                action=action,
                message=message,
                tool_name=rule.on_match_tool,
                rule_name=rule.rule_name,
                stop_processing=action not in ("continue", "transfer_offer", "end_call"),
            )
        action = rule.on_no_match or "continue"
        return ValidationOutcome(
            matched=False,
            action=action,
            message=rule.on_no_match_message,
            rule_name=rule.rule_name,
            stop_processing=action not in ("continue",),
        )


_engine: ValidationEngine | None = None


def get_validation_engine() -> ValidationEngine:
    global _engine
    if _engine is None:
        _engine = ValidationEngine()
    return _engine
