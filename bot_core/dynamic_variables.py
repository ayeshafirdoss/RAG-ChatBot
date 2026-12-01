"""Generic dynamic variables for bot prompts (call-time personalization).

Variable definitions are stored on the bot. Runtime values are supplied
when a call is initiated. No business-specific field names are assumed.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

# Placeholders: {{variable_name}} (preferred) and {variable_name} (legacy).
_DOUBLE_BRACE_RE = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}")
_SINGLE_BRACE_RE = re.compile(r"(?<!\{)\{([a-zA-Z_][a-zA-Z0-9_]*)\}(?!\})")

# Keys that may appear on call custom_parameters but are never user variables.
_RESERVED_CALL_KEYS = frozenset({
    "bot_id",
    "botId",
    "platform_agent_id",
    "public_key",
    "call_sid",
    "callSid",
    "sample_rate",
    "sampleRate",
    "tenant_id",
    "tenantId",
    "user_key",
    "test_call",
    "dynamic_variables",
    "dynamicVariables",
    "variables",
    "prompt_variables",
    "promptVariables",
})

_NAME_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


def _is_truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().lower() in {"1", "true", "yes", "y", "required", "on"}


def _as_str(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def normalize_variable_definition(raw: Any) -> Optional[Dict[str, Any]]:
    """Normalize one variable definition to a stable dict shape."""
    if not isinstance(raw, dict):
        return None
    name = _as_str(
        raw.get("name")
        or raw.get("variable_name")
        or raw.get("variableName")
        or raw.get("key")
        or raw.get("id")
    )
    if not name or not _NAME_RE.match(name):
        return None
    display = _as_str(
        raw.get("display_name")
        or raw.get("displayName")
        or raw.get("label")
        or name
    ) or name
    description = _as_str(raw.get("description") or raw.get("desc") or "")
    required = _is_truthy(raw.get("required") if "required" in raw else raw.get("is_required"))
    default_value = raw.get("default_value")
    if default_value is None:
        default_value = raw.get("default")
    if default_value is None:
        default_value = raw.get("value")
    default_value = _as_str(default_value) if default_value is not None else ""

    out: Dict[str, Any] = {
        "name": name,
        "display_name": display,
        "description": description,
        "required": required,
    }
    if default_value:
        out["default_value"] = default_value
    # Forward-compatible optional keys (ignored today, preserved if present).
    for key in ("data_type", "type", "format", "group"):
        if raw.get(key) is not None:
            out[key] = raw[key]
    return out


def normalize_variable_definitions(raw: Any) -> List[Dict[str, Any]]:
    """Normalize a list or legacy map of variable definitions."""
    if not raw:
        return []
    items: List[Dict[str, Any]] = []
    seen = set()

    if isinstance(raw, dict):
        # Legacy prompt_variables: {name: default_or_meta}
        for key, value in raw.items():
            name = _as_str(key)
            if not name:
                continue
            if isinstance(value, dict):
                entry = normalize_variable_definition({**value, "name": value.get("name") or name})
            else:
                entry = normalize_variable_definition({
                    "name": name,
                    "display_name": name.replace("_", " ").title(),
                    "required": False,
                    "default_value": value,
                })
            if entry and entry["name"] not in seen:
                seen.add(entry["name"])
                items.append(entry)
        return items

    if isinstance(raw, list):
        for row in raw:
            entry = normalize_variable_definition(row)
            if entry and entry["name"] not in seen:
                seen.add(entry["name"])
                items.append(entry)
        return items

    return items


def extract_definitions_from_bot(bot_or_voice: Any) -> List[Dict[str, Any]]:
    """Pull dynamic variable definitions from a bot dict or voice_settings."""
    if not isinstance(bot_or_voice, dict):
        return []

    # Accept top-level and nested shapes.
    candidates = [
        bot_or_voice.get("dynamic_variables"),
        bot_or_voice.get("dynamicVariables"),
    ]
    voice = bot_or_voice.get("voice_settings") if "voice_settings" in bot_or_voice else bot_or_voice
    if isinstance(voice, dict):
        candidates.extend([
            voice.get("dynamic_variables"),
            voice.get("dynamicVariables"),
        ])

    for candidate in candidates:
        if candidate:
            defs = normalize_variable_definitions(candidate)
            if defs:
                return defs

    # Fallback: legacy static prompt_variables as optional defaults (not required).
    legacy = None
    if isinstance(voice, dict):
        legacy = voice.get("prompt_variables") or voice.get("promptVariables")
    if legacy is None:
        legacy = bot_or_voice.get("prompt_variables") or bot_or_voice.get("promptVariables")
    if legacy:
        return normalize_variable_definitions(legacy)
    return []


def defaults_map(definitions: Sequence[Dict[str, Any]]) -> Dict[str, str]:
    """Map name -> default_value for definitions that have defaults."""
    out: Dict[str, str] = {}
    for d in definitions or []:
        name = _as_str(d.get("name"))
        if not name:
            continue
        default = d.get("default_value")
        if default is None:
            default = d.get("default")
        if default is not None and _as_str(default) != "":
            out[name] = _as_str(default)
    return out


def extract_runtime_values(
    custom_params: Any,
    definitions: Optional[Sequence[Dict[str, Any]]] = None,
) -> Dict[str, str]:
    """Extract runtime variable values from call custom_parameters / custom_field."""
    if not isinstance(custom_params, dict):
        return {}

    values: Dict[str, str] = {}
    allowed = {d.get("name") for d in (definitions or []) if d.get("name")}

    nested = (
        custom_params.get("dynamic_variables")
        or custom_params.get("dynamicVariables")
        or custom_params.get("variables")
        or custom_params.get("prompt_variables")
        or custom_params.get("promptVariables")
    )
    if isinstance(nested, dict):
        for key, value in nested.items():
            name = _as_str(key)
            if not name or name in _RESERVED_CALL_KEYS:
                continue
            if allowed and name not in allowed:
                continue
            values[name] = _as_str(value)

    for key, value in custom_params.items():
        name = _as_str(key)
        if not name or name in _RESERVED_CALL_KEYS:
            continue
        if isinstance(value, (dict, list)):
            continue
        if allowed and name not in allowed:
            continue
        # Prefer nested map when both present; only fill gap from top-level.
        if name not in values:
            values[name] = _as_str(value)

    return values


def validate_required_variables(
    definitions: Sequence[Dict[str, Any]],
    runtime_values: Dict[str, Any],
) -> List[str]:
    """Return list of required variable names that are missing or blank."""
    missing: List[str] = []
    values = {str(k): _as_str(v) for k, v in (runtime_values or {}).items()}
    for d in definitions or []:
        if not d.get("required"):
            continue
        name = _as_str(d.get("name"))
        if not name:
            continue
        if not values.get(name):
            missing.append(name)
    return missing


def resolve_template(
    template: str,
    values: Dict[str, Any],
    *,
    strip_unresolved: bool = True,
) -> str:
    """Replace {{name}} and {name} with values. Optionally clear leftover placeholders."""
    if not template:
        return ""
    str_values = {str(k): _as_str(v) for k, v in (values or {}).items()}

    def _double_sub(match: re.Match) -> str:
        key = match.group(1)
        if key in str_values:
            return str_values[key]
        return "" if strip_unresolved else match.group(0)

    def _single_sub(match: re.Match) -> str:
        key = match.group(1)
        if key in str_values:
            return str_values[key]
        # Leave platform single-brace macros unknown so we don't destroy JSON-like text.
        if strip_unresolved and key in str_values:
            return str_values[key]
        if strip_unresolved and key not in ("bot_id", "bot_name", "prompt_id"):
            # Only strip single-brace if it looks like a known dynamic variable key
            # we've already handled via doubles, or when explicitly in values.
            return match.group(0) if key not in str_values else str_values[key]
        return match.group(0)

    text = _DOUBLE_BRACE_RE.sub(_double_sub, template)
    # Apply single-brace for keys we have values for only.
    def _single_known(match: re.Match) -> str:
        key = match.group(1)
        if key in str_values:
            return str_values[key]
        return match.group(0)

    text = _SINGLE_BRACE_RE.sub(_single_known, text)
    if strip_unresolved:
        text = _DOUBLE_BRACE_RE.sub("", text)
    return text


def merge_values(
    definitions: Sequence[Dict[str, Any]],
    runtime_values: Optional[Dict[str, Any]] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, str]:
    """defaults < extra < runtime. Runtime wins for personalization."""
    merged: Dict[str, str] = {}
    merged.update(defaults_map(definitions))
    if extra:
        for k, v in extra.items():
            if k in _RESERVED_CALL_KEYS:
                continue
            merged[str(k)] = _as_str(v)
    if runtime_values:
        for k, v in runtime_values.items():
            merged[str(k)] = _as_str(v)
    return merged


def apply_values_to_config(
    config: Any,
    runtime_values: Optional[Dict[str, Any]] = None,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, str]:
    """Resolve dynamic placeholders on a BotConfig in place. Returns final values map."""
    definitions = getattr(config, "dynamic_variable_definitions", None) or []
    if not definitions and hasattr(config, "voice_settings"):
        definitions = extract_definitions_from_bot({"voice_settings": config.voice_settings or {}})

    values = merge_values(definitions, runtime_values, extra)
    # Built-ins for both syntaxes
    values.setdefault("bot_id", str(getattr(config, "bot_id", "") or ""))
    values.setdefault("bot_name", str(getattr(config, "bot_name", "") or ""))
    values.setdefault("prompt_id", str(getattr(config, "prompt_id", "") or ""))

    template_system = getattr(config, "system_prompt_template", None) or getattr(config, "system_prompt", "") or ""
    template_runtime = getattr(config, "runtime_prompt_template", None) or getattr(config, "runtime_prompt", "") or ""
    template_strict = getattr(config, "strict_policy_template", None) or getattr(config, "strict_policy", "") or ""

    config.system_prompt = resolve_template(template_system, values)
    config.runtime_prompt = resolve_template(template_runtime, values)
    config.strict_policy = resolve_template(template_strict, values)
    if hasattr(config, "variables"):
        config.variables = {**getattr(config, "variables", {}), **values}
    return values


def definitions_for_api(definitions: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Public shape for API/UI (no internal noise)."""
    out = []
    for d in definitions or []:
        item = {
            "name": d.get("name"),
            "display_name": d.get("display_name") or d.get("name"),
            "description": d.get("description") or "",
            "required": bool(d.get("required")),
        }
        if d.get("default_value"):
            item["default_value"] = d["default_value"]
        out.append(item)
    return out
