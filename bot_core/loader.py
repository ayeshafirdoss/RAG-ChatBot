"""Load BotConfig from database with graceful fallbacks."""
from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict, List, Optional

from bot_core.models import BotConfig, ToolDef, ValidationRule
from bot_core.dynamic_variables import (
    defaults_map,
    extract_definitions_from_bot,
    resolve_template,
)
from repositories.bot_repository import BotRepository
from repositories.bot_tool_repository import BotToolRepository
from repositories.bot_validation_repository import BotValidationRepository
from repositories.prompt_repository import PromptRepository
from services.voicebot.prompts import (
    get_short_voice_runtime_prompt,
    get_voice_call_runtime_prompt,
    get_voicebot_system_prompt,
)

logger = logging.getLogger(__name__)

DEFAULT_STRICT_POLICY = (
    "STRICT GUARDRAILS:\n"
    "- Use ONLY the business prompt, resolved call variables, and knowledge-base context.\n"
    "- Do not invent prices, balances, ticket IDs, payment confirmation, or policy outcomes.\n"
    "- If the caller asks outside scope or a fact is missing, stay polite and brief; "
    'prefer the out-of-scope style: "{out_of_scope}" when applicable, then offer human help only if allowed.\n'
    "- Never re-greet or restart the full flow after the call has opened.\n"
    "- Never re-ask details the caller already gave.\n"
    "- Never request ATM PIN, CVV, OTP, passwords, or full card secrets.\n"
    "- Keep replies short for phone; one question at a time.\n"
    "- Speak only in the configured or business-locked language.\n"
    "- STT may be imperfect — infer intent; never mention transcription errors.\n"
    "- Prefer spoken progress over premature transfer/end; use tools only when the flow truly requires them."
)

APPOINTMENT_STRICT_POLICY = (
    "STRICT POLICY:\n"
    "- Follow the appointment booking flow in the system prompt step by step.\n"
    "- Hospital branches, departments, and doctors mentioned in the flow are always in scope.\n"
    "- Do NOT re-greet or restart the flow once the conversation has started.\n"
    "- Do NOT re-ask for information already listed in COLLECTED BOOKING INFORMATION.\n"
    "- If the caller transcript is unclear, ask one short clarifying question — never refuse the request.\n"
    "- Keep responses polite, concise, and limited to one question per turn."
)


class BotConfigLoader:
    def __init__(self):
        self._bots = BotRepository()
        self._prompts = PromptRepository()
        self._tools = BotToolRepository()
        self._validations = BotValidationRepository()

    def load(self, bot_id: int, channel: str = "voice", client_id: str = "default") -> Optional[BotConfig]:
        bot = self._bots.get_bot(bot_id)
        if not bot:
            logger.warning("Bot %s not found", bot_id)
            return None

        prompt_row = self._prompts.get_prompt(str(bot.get("prompt_id") or ""), channel=channel)
        voice_settings = bot.get("voice_settings") or {}
        system_prompt_template = self._resolve_system_prompt_template(bot, prompt_row, client_id)
        runtime_prompt_template = self._resolve_runtime_prompt(bot, prompt_row)
        strict_policy_template = self._resolve_strict_policy(bot, prompt_row)

        dynamic_defs = extract_definitions_from_bot(bot)
        default_vars = defaults_map(dynamic_defs)
        # Legacy static map may add extra defaults not listed as definitions.
        legacy_vars = (prompt_row or {}).get("variables") or {}
        if not isinstance(legacy_vars, dict):
            legacy_vars = {}
        if not legacy_vars:
            voice_vars = voice_settings.get("prompt_variables") or voice_settings.get("promptVariables")
            if isinstance(voice_vars, dict):
                # Only string defaults; skip structured definition objects nested wrongly.
                legacy_vars = {
                    str(k): str(v)
                    for k, v in voice_vars.items()
                    if not isinstance(v, (dict, list))
                }

        variables = {**legacy_vars, **default_vars}
        variables.setdefault("bot_id", str(bot_id))
        variables.setdefault("bot_name", str(bot.get("bot_name") or ""))
        variables.setdefault("prompt_id", str(bot.get("prompt_id") or ""))

        # Resolve only known defaults at load; call-time values are applied later.
        system_prompt = resolve_template(system_prompt_template, variables, strip_unresolved=False)
        runtime_prompt = resolve_template(runtime_prompt_template, variables, strip_unresolved=False)
        strict_raw = resolve_template(strict_policy_template, variables, strip_unresolved=False)

        tools = self._load_tools(bot_id, bot)
        validations = self._load_validations(bot_id, bot)
        out_of_scope = (
            voice_settings.get("out_of_scope_response")
            or voice_settings.get("outOfScopeResponse")
            or "I don't have information about it."
        )

        models = bot.get("models") or {}
        temperature = float(
            bot.get("temperature")
            or models.get("temperature")
            or models.get("llm_temperature")
            or 0.3
        )
        max_tokens = int(
            bot.get("max_tokens")
            or models.get("max_completion_tokens")
            or models.get("max_tokens")
            or 120
        )

        try:
            strict_policy = strict_raw.format(out_of_scope=out_of_scope)
        except Exception:
            strict_policy = strict_raw

        return BotConfig(
            bot_id=bot_id,
            prompt_id=bot.get("prompt_id"),
            bot_name=bot.get("bot_name"),
            system_prompt=system_prompt,
            runtime_prompt=runtime_prompt,
            strict_policy=strict_policy,
            models=models,
            voice_settings=voice_settings,
            variables=variables,
            dynamic_variable_definitions=dynamic_defs,
            system_prompt_template=system_prompt_template,
            runtime_prompt_template=runtime_prompt_template,
            strict_policy_template=strict_policy_template,
            tools=tools,
            validations=validations,
            rag_documents=bot.get("rag_documents") or [],
            temperature=temperature,
            max_tokens=max_tokens,
            out_of_scope_response=out_of_scope,
            source="db" if prompt_row else "bot_details",
        )

    def _resolve_system_prompt_template(
        self, bot: Dict[str, Any], prompt_row: Optional[Dict[str, Any]], client_id: str
    ) -> str:
        """Return the raw system prompt template (may contain {{variables}})."""
        if prompt_row and (prompt_row.get("system_prompt") or "").strip():
            return str(prompt_row["system_prompt"]).strip()
        inline = (bot.get("system_prompt") or "").strip()
        if inline:
            return inline
        prompt_file = (bot.get("prompt_file") or "").strip()
        if prompt_file and os.path.exists(prompt_file):
            try:
                with open(prompt_file, "r", encoding="utf-8") as handle:
                    payload = json.load(handle)
                file_prompt = (payload.get("system_prompt") or "").strip()
                if file_prompt:
                    return file_prompt
            except Exception as exc:
                logger.warning("Failed reading prompt_file %s: %s", prompt_file, exc)
        return get_voicebot_system_prompt(client_id)

    def _resolve_runtime_prompt(self, bot: Dict[str, Any], prompt_row: Optional[Dict[str, Any]]) -> str:
        if prompt_row and (prompt_row.get("runtime_prompt") or "").strip():
            return str(prompt_row["runtime_prompt"]).strip()
        inline = (bot.get("runtime_prompt") or "").strip()
        if inline:
            return inline
        voice_settings = bot.get("voice_settings") or {}
        custom = voice_settings.get("runtime_prompt") or voice_settings.get("runtimePrompt")
        if custom:
            return str(custom).strip()
        # Panel bots with a custom system prompt should not inherit the long legacy runtime block.
        if (bot.get("system_prompt") or "").strip():
            return get_short_voice_runtime_prompt()
        return get_voice_call_runtime_prompt()

    def _resolve_strict_policy(self, bot: Dict[str, Any], prompt_row: Optional[Dict[str, Any]]) -> str:
        if prompt_row and (prompt_row.get("strict_policy") or "").strip():
            return str(prompt_row["strict_policy"]).strip()
        inline = (bot.get("strict_policy") or "").strip()
        if inline:
            return inline
        voice_settings = bot.get("voice_settings") or {}
        custom = voice_settings.get("strict_policy") or voice_settings.get("strictPolicy")
        if custom:
            return str(custom).strip()
        prompt_text = (
            (prompt_row or {}).get("system_prompt") or bot.get("system_prompt") or ""
        ).lower()
        if "appointment booking" in prompt_text:
            return APPOINTMENT_STRICT_POLICY
        return DEFAULT_STRICT_POLICY

    def _render(self, template: str, bot: Dict[str, Any], variables: Dict[str, Any]) -> str:
        """Legacy single-brace render kept for callers; prefer resolve_template."""
        context = {
            "bot_id": bot.get("bot_id"),
            "bot_name": bot.get("bot_name") or "",
            "prompt_id": bot.get("prompt_id") or "",
            **(variables or {}),
        }
        return resolve_template(template, context, strip_unresolved=False)

    def _load_tools(self, bot_id: int, bot: Dict[str, Any]) -> List[ToolDef]:
        rows = self._tools.list_for_bot(bot_id)
        if not rows:
            rows = bot.get("tools") or []
            if isinstance(rows, dict):
                rows = list(rows.values())
        tools: List[ToolDef] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            name = row.get("tool_name") or row.get("name")
            if not name:
                continue
            tools.append(
                ToolDef(
                    tool_name=str(name),
                    description=str(row.get("description") or ""),
                    parameters_schema=row.get("parameters_schema")
                    or row.get("parametersSchema")
                    or {"type": "object", "properties": {}},
                    handler_type=str(row.get("handler_type") or row.get("handlerType") or "builtin"),
                    handler_config=row.get("handler_config") or row.get("handlerConfig") or {},
                    enabled=bool(row.get("enabled", True)),
                )
            )
        return tools

    def _load_validations(self, bot_id: int, bot: Dict[str, Any]) -> List[ValidationRule]:
        rows = self._validations.list_for_bot(bot_id)
        if not rows:
            rows = bot.get("validations") or []
            if isinstance(rows, dict):
                rows = list(rows.values())
        rules: List[ValidationRule] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            rules.append(
                ValidationRule(
                    rule_name=str(row.get("rule_name") or row.get("name") or "rule"),
                    trigger_on=str(row.get("trigger_on") or row.get("triggerOn") or "user_input"),
                    rule_type=str(row.get("rule_type") or row.get("ruleType") or "contains"),
                    rule_config=row.get("rule_config") or row.get("ruleConfig") or {},
                    on_match=str(row.get("on_match") or row.get("onMatch") or "continue"),
                    on_match_message=row.get("on_match_message") or row.get("onMatchMessage"),
                    on_match_tool=row.get("on_match_tool") or row.get("onMatchTool"),
                    on_no_match=row.get("on_no_match") or row.get("onNoMatch"),
                    on_no_match_message=row.get("on_no_match_message") or row.get("onNoMatchMessage"),
                    enabled=bool(row.get("enabled", True)),
                    sort_order=int(row.get("sort_order") or row.get("sortOrder") or 0),
                )
            )
        return sorted(rules, key=lambda item: item.sort_order)


_loader: Optional[BotConfigLoader] = None


def get_bot_config_loader() -> BotConfigLoader:
    global _loader
    if _loader is None:
        _loader = BotConfigLoader()
    return _loader
